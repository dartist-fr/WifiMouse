# À exécuter en administrateur une seule fois. Crée une CA locale et un certificat serveur.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$CertDir = Join-Path $Root "certs"
New-Item -ItemType Directory -Force -Path $CertDir | Out-Null
$HostName = "wifimouse.local"
$Port = 8766
$ip = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } | Select-Object -First 1 -ExpandProperty IPv4Address | Where-Object { $_.IPAddress -notlike "169.254*" } | Select-Object -First 1 -ExpandProperty IPAddress)
if (-not $ip) { throw "Impossible de détecter l’adresse IPv4 du PC." }
$ca = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Subject -eq "CN=WiFiMouse Local Root CA" -and $_.HasPrivateKey } | Select-Object -First 1
if (-not $ca) { $ca = New-SelfSignedCertificate -Subject "CN=WiFiMouse Local Root CA" -CertStoreLocation "Cert:\CurrentUser\My" -KeyAlgorithm RSA -KeyLength 3072 -KeyUsage CertSign,CRLSign,DigitalSignature -KeyExportPolicy Exportable -NotAfter (Get-Date).AddYears(5) -TextExtension @("2.5.29.19={critical}{text}ca=1&pathlength=1") }
$caPath = Join-Path $CertDir "wifimouse-root-ca.cer"
Export-Certificate -Cert $ca -FilePath $caPath -Force | Out-Null
$server = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Subject -eq "CN=$HostName" -and $_.Issuer -eq $ca.Subject -and $_.NotAfter -gt (Get-Date).AddDays(30) } | Select-Object -First 1
if (-not $server) { $san = "2.5.29.17={text}DNS=$HostName&IPAddress=$ip"; $server = New-SelfSignedCertificate -Subject "CN=$HostName" -DnsName $HostName -CertStoreLocation "Cert:\CurrentUser\My" -Signer $ca -KeyAlgorithm RSA -KeyLength 2048 -KeyExportPolicy Exportable -NotAfter (Get-Date).AddYears(2) -TextExtension @($san) }
$password = [Convert]::ToBase64String((1..36 | ForEach-Object { Get-Random -Maximum 256 } | ForEach-Object { [byte]$_ }))
$secure = ConvertTo-SecureString -String $password -AsPlainText -Force
Export-PfxCertificate -Cert $server -FilePath (Join-Path $CertDir "server.pfx") -Password $secure -Force | Out-Null
Set-Content -Path (Join-Path $CertDir "pfx-password.txt") -Value $password -NoNewline -Encoding ascii
$hosts = Join-Path $env:SystemRoot "System32\drivers\etc\hosts"
$lines = @(Get-Content $hosts | Where-Object { $_ -notmatch "\bwifimouse\.local\b" })
$lines += "$ip`t$HostName"
Set-Content -Path $hosts -Value $lines -Encoding ascii
ipconfig /flushdns | Out-Null
Write-Host ""
Write-Host "Configuration créée."
Write-Host ("PC : https://" + $HostName + ":" + $Port)
Write-Host ("IP : https://" + $ip + ":" + $Port)
Write-Host ("Certificat public à installer sur le Pixel : " + $caPath)
Write-Host "Ne partage jamais le dossier certs complet : il contient la clé privée du serveur."
Write-Host "Sur Android : Paramètres > Sécurité et confidentialité > Autres paramètres de sécurité > Chiffrement et identifiants > Installer un certificat > Certificat CA."

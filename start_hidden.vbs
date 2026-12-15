Option Explicit

Dim fso, shell, folder, command, checkCommand, installCommand, probe, output, paths, candidate, pythonPath, i, exitCode
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

folder = fso.GetParentFolderName(WScript.ScriptFullName)
If Right(folder, 1) <> "\" Then folder = folder & "\"

' pyw.exe est le lanceur Python sans console fourni avec Python pour Windows.
Set probe = shell.Exec("cmd /c where pyw 2>nul")
output = probe.StdOut.ReadAll
If probe.ExitCode = 0 And Len(Trim(output)) > 0 Then
  command = "pyw -3 " & Chr(34) & folder & "server.py" & Chr(34)
  checkCommand = "pyw -3 -c ""import aiohttp, pynput, mss, PIL"""
  installCommand = "pyw -3 -m pip install -q --disable-pip-version-check -r " & Chr(34) & folder & "requirements.txt" & Chr(34)
Else
  ' Repli : cherche pythonw.exe à côté de chaque python.exe détecté.
  Set probe = shell.Exec("cmd /c where python 2>nul")
  output = probe.StdOut.ReadAll
  If probe.ExitCode = 0 Then
    paths = Split(output, vbCrLf)
    For i = 0 To UBound(paths)
      candidate = Trim(paths(i))
      If LCase(Right(candidate, 10)) = "python.exe" Then
        pythonPath = Left(candidate, Len(candidate) - 10) & "pythonw.exe"
        If fso.FileExists(pythonPath) Then Exit For
        pythonPath = ""
      End If
    Next
  End If
  If Len(pythonPath) = 0 Then
    MsgBox "Python est introuvable. Lancez start.bat une première fois et vérifiez l'installation de Python.", vbExclamation, "WiFiMouse"
    WScript.Quit 1
  End If
  command = Chr(34) & pythonPath & Chr(34) & " " & Chr(34) & folder & "server.py" & Chr(34)
  checkCommand = Chr(34) & pythonPath & Chr(34) & " -c ""import aiohttp, pynput, mss, PIL"""
  installCommand = Chr(34) & pythonPath & Chr(34) & " -m pip install -q --disable-pip-version-check -r " & Chr(34) & folder & "requirements.txt" & Chr(34)
End If

shell.CurrentDirectory = folder

' Dépendances : contrairement à start.bat, ce lanceur ne réinstallait rien.
' Si un module requis manque pour CE Python, le serveur mourait en silence à
' chaque démarrage. On vérifie donc les imports, et on n'installe que si
' nécessaire (aucun pip quand tout est déjà en place).
exitCode = shell.Run(checkCommand, 0, True)
If exitCode <> 0 Then
  exitCode = shell.Run(installCommand, 0, True)
  If exitCode <> 0 Then
    MsgBox "WiFiMouse : dépendances Python manquantes et installation impossible. Lancez start.bat une fois pour voir l'erreur.", vbExclamation, "WiFiMouse"
    WScript.Quit 1
  End If
End If

shell.Run command, 0, False

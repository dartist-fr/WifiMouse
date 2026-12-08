Option Explicit

Dim fso, shell, folder, command, probe, output, pythonPath
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

folder = fso.GetParentFolderName(WScript.ScriptFullName)
If Right(folder, 1) <> "\" Then folder = folder & "\"

' pyw.exe est le lanceur Python sans console fourni avec Python pour Windows.
Set probe = shell.Exec("cmd /c where pyw 2>nul")
output = probe.StdOut.ReadAll
If probe.ExitCode = 0 And Len(Trim(output)) > 0 Then
  command = "pyw -3 " & Chr(34) & folder & "server.py" & Chr(34)
Else
  ' Repli : pythonw.exe situé à côté de python.exe.
  Set probe = shell.Exec("cmd /c where python 2>nul")
  output = probe.StdOut.ReadAll
  If probe.ExitCode <> 0 Or Len(Trim(output)) = 0 Then
    MsgBox "Python est introuvable. Lancez d'abord start.bat pour vérifier l'installation.", vbExclamation, "WiFiMouse"
    WScript.Quit 1
  End If
  pythonPath = Trim(Split(output, vbCrLf)(0))
  pythonPath = Replace(pythonPath, "python.exe", "pythonw.exe")
  If Not fso.FileExists(pythonPath) Then
    MsgBox "pythonw.exe est introuvable. Réinstallez Python en activant le lanceur Python.", vbExclamation, "WiFiMouse"
    WScript.Quit 1
  End If
  command = Chr(34) & pythonPath & Chr(34) & " " & Chr(34) & folder & "server.py" & Chr(34)
End If

shell.CurrentDirectory = folder
shell.Run command, 0, False

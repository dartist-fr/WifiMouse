Option Explicit

Dim fso, shell, folder, command, probe, output, paths, candidate, pythonPath, i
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
End If

shell.CurrentDirectory = folder
shell.Run command, 0, False

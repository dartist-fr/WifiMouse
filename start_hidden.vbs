Option Explicit

Dim fso, shell, folder, command, launcher
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

folder = fso.GetParentFolderName(WScript.ScriptFullName)
If Right(folder, 1) <> "\" Then folder = folder & "\"

' Le lanceur pyw démarre Python sans créer de fenêtre console.
Set launcher = shell.Exec("cmd /c where pyw 2>nul")
If launcher.Status = 0 Then
  command = "pyw -3 " & Chr(34) & folder & "server.py" & Chr(34)
Else
  ' Repli : recherche python.exe puis utilise pythonw.exe du même dossier.
  Set launcher = shell.Exec("cmd /c where python 2>nul")
  If launcher.Status <> 0 Then
    MsgBox "Python est introuvable. Lancez d'abord start.bat pour installer Python et les dépendances.", vbExclamation, "WiFiMouse"
    WScript.Quit 1
  End If
  Dim pythonPath
  pythonPath = Trim(Split(launcher.StdOut.ReadAll, vbCrLf)(0))
  pythonPath = Replace(pythonPath, "python.exe", "pythonw.exe")
  If Not fso.FileExists(pythonPath) Then
    MsgBox "pythonw.exe est introuvable. Réinstallez Python en activant le lanceur Python.", vbExclamation, "WiFiMouse"
    WScript.Quit 1
  End If
  command = Chr(34) & pythonPath & Chr(34) & " " & Chr(34) & folder & "server.py" & Chr(34)
End If

shell.CurrentDirectory = folder
shell.Run command, 0, False

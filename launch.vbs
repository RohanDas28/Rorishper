Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")

appDir = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = appDir

pythonw = appDir & "\.venv\Scripts\pythonw.exe"
appScript = appDir & "\app.py"

If fso.FileExists(pythonw) Then
    WshShell.Run """" & pythonw & """ """ & appScript & """", 0, False
Else
    WshShell.Run """" & appDir & "\run.bat""", 1, False
End If

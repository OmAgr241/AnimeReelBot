' AnimeReelBot — launch to the system tray with NO terminal window.
' Double-click this file. The bot appears only as a tray icon (bottom-right,
' near the clock). To quit, right-click the tray icon and choose Quit.
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = scriptDir
pythonw = scriptDir & "\.venv\Scripts\pythonw.exe"
mainpy  = scriptDir & "\main.py"
sh.Run """" & pythonw & """ """ & mainpy & """", 0, False

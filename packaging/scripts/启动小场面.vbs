' 小场面 · no-console launcher
' ASCII-only on purpose: Windows Script Host may mis-parse a UTF-8 script
' containing CJK string literals. The actual Chinese launcher lives in start.bat.
Option Explicit
Dim fso, sh, root, batch
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
batch = root & "\start.bat"
If Not fso.FileExists(batch) Then
  MsgBox "Launcher not found: " & batch, 16, "XiaoChangMian"
  WScript.Quit 1
End If
sh.Run "cmd.exe /c " & Chr(34) & batch & Chr(34), 0, False

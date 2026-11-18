' 小场面 · no-console launcher
' Runs the batch launcher in a hidden window so double-clicking the desktop
' shortcut never flashes a black cmd window.
Option Explicit
Dim fso, sh, root, batch, command
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
batch = root & "\启动小场面.bat"
If Not fso.FileExists(batch) Then
  MsgBox "找不到启动脚本：" & batch, 16, "小场面"
  WScript.Quit 1
End If
command = "cmd.exe /c " & Chr(34) & batch & Chr(34)
sh.Run command, 0, False

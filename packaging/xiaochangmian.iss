; 小场面 Windows installer
; Build: "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\xiaochangmian.iss
; Requires dist\小场面-server from PyInstaller.

#define MyAppName "小场面"
#define MyAppVersion "0.1.1"
#define MyAppPublisher "小场面"
#define MyAppExeName "xiaochangmian-launcher.exe"

[Setup]
AppId={{B2C0F3B4-7D1A-4F4E-9A4C-8A5A7A9F3A11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\小场面
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=XiaoChangMian-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\youpu-app-icon.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "default"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\小场面-server\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "scripts\启动小场面.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "scripts\start.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "scripts\停止小场面.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\web\youpu-app-icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\data\feedback_config.json"; DestDir: "{localappdata}\Youpu\data"; Flags: ignoreversion onlyifdoesntexist
Source: "..\dist\xiaochangmian-launcher.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\小场面"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\youpu-app-icon.ico"
Name: "{group}\停止小场面"; Filename: "{sys}\cmd.exe"; Parameters: "/c """"{app}\停止小场面.bat"""""; WorkingDir: "{app}"
Name: "{autodesktop}\小场面"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\youpu-app-icon.ico"

[Run]
Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Description: "启动小场面"; Flags: nowait postinstall skipifsilent

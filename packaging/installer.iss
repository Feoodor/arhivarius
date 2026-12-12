; Inno Setup: установщик «Архивариуса» для Windows (без прав администратора, в профиль пользователя).
; Сборка: iscc /DAppVer=2.1.0 packaging\installer.iss  (после pyinstaller; берёт dist\Arhivarius)
#ifndef AppVer
  #define AppVer "2.1.0"
#endif
[Setup]
AppId={{6B0C7E2A-3F1D-4B8E-9A51-9C2D41E7B605}
AppName=Архивариус
AppVersion={#AppVer}
AppPublisher=Архивариус
DefaultDirName={localappdata}\Programs\Arhivarius
DefaultGroupName=Архивариус
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Arhivarius-{#AppVer}-setup
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
WizardStyle=modern
SetupIconFile=arhivarius.ico
UninstallDisplayIcon={app}\Arhivarius.exe
DisableProgramGroupPage=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Ярлык на рабочем столе"; Flags: unchecked
Name: "autostart"; Description: "Запускать вместе с Windows"; Flags: unchecked

[Files]
Source: "..\dist\Arhivarius\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Архивариус"; Filename: "{app}\Arhivarius.exe"
Name: "{userdesktop}\Архивариус"; Filename: "{app}\Arhivarius.exe"; Tasks: desktopicon
Name: "{userstartup}\Архивариус"; Filename: "{app}\Arhivarius.exe"; Tasks: autostart

[Run]
Filename: "{app}\Arhivarius.exe"; Description: "Запустить Архивариус"; Flags: nowait postinstall skipifsilent

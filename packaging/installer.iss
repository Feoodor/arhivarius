; Inno Setup: установщик «Архивариуса» для Windows. По умолчанию – без прав администратора, в профиль пользователя;
; можно выбрать «для всех пользователей», папку программы и папку для рабочих данных (пишется в {app}\config.json).
; Сборка: iscc /DAppVer=2.3.0 packaging\installer.iss  (после pyinstaller; берёт dist\Arhivarius)
#ifndef AppVer
  #define AppVer "2.3.0"
#endif
[Setup]
AppId={{6B0C7E2A-3F1D-4B8E-9A51-9C2D41E7B605}
AppName=Архивариус
AppVersion={#AppVer}
AppPublisher=Архивариус
DefaultDirName={autopf}\Arhivarius
DisableDirPage=no
UsePreviousAppDir=yes
DefaultGroupName=Архивариус
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=Arhivarius-{#AppVer}-setup
Compression=lzma2
SolidCompression=yes
CloseApplications=no
WizardStyle=modern
SetupIconFile=arhivarius.ico
WizardImageFile=wizard.bmp
WizardSmallImageFile=wizard_small.bmp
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
Name: "{autodesktop}\Архивариус"; Filename: "{app}\Arhivarius.exe"; Tasks: desktopicon
Name: "{autostartup}\Архивариус"; Filename: "{app}\Arhivarius.exe"; Tasks: autostart

[UninstallDelete]
Type: files; Name: "{app}\config.json"

[Run]
Filename: "{app}\Arhivarius.exe"; Description: "Запустить Архивариус"; Flags: nowait postinstall skipifsilent

[Code]
var
  DataPage: TInputDirWizardPage;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  rc: Integer;
begin
  Result := '';
  { Программа без окна не закрывается штатно: останавливаем задачу автозапуска и саму программу }
  Exec('schtasks.exe', '/End /TN "Arhivarius server"', '', SW_HIDE, ewWaitUntilTerminated, rc);
  Exec('taskkill.exe', '/IM Arhivarius.exe /T', '', SW_HIDE, ewWaitUntilTerminated, rc);
  Sleep(3000);
  Exec('taskkill.exe', '/F /IM Arhivarius.exe /T', '', SW_HIDE, ewWaitUntilTerminated, rc);
  Sleep(1500);
  { 0 – закрыта; 128 – уже не запущена }
  if (rc <> 0) and (rc <> 128) then
    Result := 'Не удалось остановить программу Архивариус. Закройте её в диспетчере задач и повторите установку.';
end;

procedure InitializeWizard;
var
  def: String;
begin
  DataPage := CreateInputDirPage(wpSelectDir, 'Папка для данных', 'Где хранить рабочие данные Архивариуса?',
    'Здесь программа хранит индекс, тексты документов и миниатюры фото – со временем это несколько гигабайт. ' +
    'Ваши файлы при этом остаются на своих местах. Если на диске C: мало места, выберите другой диск.',
    False, 'Arhivarius');
  DataPage.Add('Папка для данных:');
  def := ExpandConstant('{param:DATADIR|}');
  if def = '' then
    def := ExpandConstant('{localappdata}\Arhivarius\data');
  DataPage.Values[0] := GetPreviousData('DataDir', def);
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'DataDir', DataPage.Values[0]);
end;

function JsonPath(p: String): String;
begin
  StringChangeEx(p, '\', '\\', True);
  StringChangeEx(p, '"', '', True);
  Result := '"' + p + '"';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  lines: TArrayOfString;
begin
  if CurStep = ssPostInstall then
  begin
    ForceDirectories(DataPage.Values[0]);
    { При обновлении config.json не трогаем: в нём могут быть свои пути (например, диск Google) }
    if not FileExists(ExpandConstant('{app}\config.json')) then
    begin
      SetArrayLength(lines, 1);
      lines[0] := '{"data_dir": ' + JsonPath(DataPage.Values[0]) + ', "secrets_dir": ' +
        JsonPath(AddBackslash(DataPage.Values[0]) + 'secrets') + '}';
      SaveStringsToUTF8File(ExpandConstant('{app}\config.json'), lines, False);
    end;
  end;
end;

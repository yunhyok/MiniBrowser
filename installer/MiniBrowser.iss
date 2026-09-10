#ifndef MyAppId
  #define MyAppId "MiniBrowser"
#endif
#ifndef MyAppName
  #define MyAppName "MiniBrowser"
#endif
#ifndef MyOutputBaseFilename
  #define MyOutputBaseFilename "MiniBrowserSetup"
#endif
#ifndef MyAppVersion
  #error MyAppVersion must be defined by the build
#endif

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=Yunhyok
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableDirPage=auto
DisableProgramGroupPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename={#MyOutputBaseFilename}
SetupIconFile=..\assets\minibrowser.ico
UninstallDisplayIcon={app}\MiniBrowser.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\MiniBrowser\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: filesandordirs; Name: "{app}\runtime\chrome-win64"
Type: files; Name: "{app}\runtime\manifest.json"
Type: dirifempty; Name: "{app}\runtime"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\MiniBrowser.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\MiniBrowser.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\MiniBrowser.exe"; Description: "{cm:LaunchProgram,{#MyAppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
var
  LegacyInstallLocation: String;
  LegacyKey: String;
begin
  if (CurStep <> ssPostInstall) or ('{#MyAppId}' <> 'MiniBrowser') then
    Exit;

  LegacyKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\MiniBrowser';
  if RegQueryStringValue(HKCU, LegacyKey, 'InstallLocation', LegacyInstallLocation) and
     (CompareText(ExpandFileName(LegacyInstallLocation), ExpandFileName(ExpandConstant('{app}'))) = 0) then
  begin
    RegDeleteKeyIncludingSubkeys(HKCU, LegacyKey);
    DeleteFile(ExpandConstant('{app}\uninstall.ps1'));
  end;
end;

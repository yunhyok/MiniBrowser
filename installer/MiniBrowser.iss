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
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableDirPage=no
DisableProgramGroupPage=auto
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog commandline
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
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes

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

[Registry]
; Register choices only: Windows Settings owns the user's default assignments.
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#MyAppId}"; ValueData: "Software\Clients\StartMenuInternet\{#MyAppId}\Capabilities"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}"; ValueType: string; ValueData: "{#MyAppName}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\DefaultIcon"; ValueType: string; ValueData: """{app}\MiniBrowser.exe"",0"
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\shell\open\command"; ValueType: string; ValueData: """{app}\MiniBrowser.exe"""
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#MyAppName}"
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Browse HTTP and HTTPS websites and open HTML files with {#MyAppName}."
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\Capabilities"; ValueType: string; ValueName: "ApplicationIcon"; ValueData: """{app}\MiniBrowser.exe"",0"
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\Capabilities\URLAssociations"; ValueType: string; ValueName: "http"; ValueData: "{#MyAppId}.URL"
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\Capabilities\URLAssociations"; ValueType: string; ValueName: "https"; ValueData: "{#MyAppId}.URL"
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".htm"; ValueData: "{#MyAppId}.HTML"
Root: HKCU; Subkey: "Software\Clients\StartMenuInternet\{#MyAppId}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".html"; ValueData: "{#MyAppId}.HTML"
Root: HKCU; Subkey: "Software\Classes\{#MyAppId}.URL"; ValueType: string; ValueData: "{#MyAppName} URL"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\{#MyAppId}.URL"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\{#MyAppId}.URL\DefaultIcon"; ValueType: string; ValueData: """{app}\MiniBrowser.exe"",0"
Root: HKCU; Subkey: "Software\Classes\{#MyAppId}.URL\shell\open\command"; ValueType: string; ValueData: """{app}\MiniBrowser.exe"" --open-url ""%1"""
Root: HKCU; Subkey: "Software\Classes\{#MyAppId}.HTML"; ValueType: string; ValueData: "{#MyAppName} HTML Document"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\{#MyAppId}.HTML\DefaultIcon"; ValueType: string; ValueData: """{app}\MiniBrowser.exe"",0"
Root: HKCU; Subkey: "Software\Classes\{#MyAppId}.HTML\shell\open\command"; ValueType: string; ValueData: """{app}\MiniBrowser.exe"" --open-file ""%1"""

[Run]
Filename: "{app}\MiniBrowser.exe"; Description: "{cm:LaunchProgram,{#MyAppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent runasoriginaluser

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

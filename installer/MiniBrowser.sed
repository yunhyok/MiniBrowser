[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=0
HideExtractAnimation=1
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=
DisplayLicense=
FinishMessage=
TargetName=D:\codes\MniBrowser\dist\MiniBrowserSetup.exe
FriendlyName=MiniBrowser Installer
AppLaunched=PowerShell.exe -ExecutionPolicy Bypass -NoProfile -File install.ps1
PostInstallCmd=<None>
AdminQuietInstCmd=PowerShell.exe -ExecutionPolicy Bypass -NoProfile -File install.ps1
UserQuietInstCmd=PowerShell.exe -ExecutionPolicy Bypass -NoProfile -File install.ps1
SourceFiles=SourceFiles
[SourceFiles]
SourceFiles0=D:\codes\MniBrowser\installer
[SourceFiles0]
%FILE0%=
%FILE1%=
[Strings]
FILE0=install.ps1
FILE1=MiniBrowser-payload.zip

$ErrorActionPreference = "Stop"

$packageRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$payloadZip = Join-Path $packageRoot "MiniBrowser-payload.zip"
$installRoot = Join-Path $env:LOCALAPPDATA "Programs\MiniBrowser"
$appExe = Join-Path $installRoot "MiniBrowser.exe"
$startMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\MiniBrowser"
$desktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "MiniBrowser.lnk"
$startMenuShortcut = Join-Path $startMenuDir "MiniBrowser.lnk"

if (-not (Test-Path -LiteralPath $payloadZip)) {
    throw "Installer payload was not found: $payloadZip"
}

if (Test-Path -LiteralPath $installRoot) {
    Remove-Item -LiteralPath $installRoot -Recurse -Force
}

New-Item -ItemType Directory -Path $installRoot -Force | Out-Null
Expand-Archive -LiteralPath $payloadZip -DestinationPath $installRoot -Force

New-Item -ItemType Directory -Path $startMenuDir -Force | Out-Null
$shell = New-Object -ComObject WScript.Shell

$shortcut = $shell.CreateShortcut($startMenuShortcut)
$shortcut.TargetPath = $appExe
$shortcut.WorkingDirectory = $installRoot
$shortcut.IconLocation = "$appExe,0"
$shortcut.Save()

$shortcut = $shell.CreateShortcut($desktopShortcut)
$shortcut.TargetPath = $appExe
$shortcut.WorkingDirectory = $installRoot
$shortcut.IconLocation = "$appExe,0"
$shortcut.Save()

$uninstallScript = Join-Path $installRoot "uninstall.ps1"
@"
`$ErrorActionPreference = "Stop"
Remove-Item -LiteralPath "$startMenuDir" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath "$desktopShortcut" -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\MiniBrowser" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath "$installRoot" -Recurse -Force -ErrorAction SilentlyContinue
"@ | Set-Content -LiteralPath $uninstallScript -Encoding UTF8

$uninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\MiniBrowser"
New-Item -Path $uninstallKey -Force | Out-Null
Set-ItemProperty -Path $uninstallKey -Name DisplayName -Value "MiniBrowser"
Set-ItemProperty -Path $uninstallKey -Name DisplayVersion -Value "1.0.0"
Set-ItemProperty -Path $uninstallKey -Name Publisher -Value "MiniBrowser"
Set-ItemProperty -Path $uninstallKey -Name InstallLocation -Value $installRoot
Set-ItemProperty -Path $uninstallKey -Name DisplayIcon -Value $appExe
Set-ItemProperty -Path $uninstallKey -Name UninstallString -Value "powershell.exe -ExecutionPolicy Bypass -NoProfile -File `"$uninstallScript`""

Start-Process -FilePath $appExe

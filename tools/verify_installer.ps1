param([string]$ISCC = "", [switch]$KeepInstalled)
$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if (-not $ISCC) { $ISCC = (Get-Command ISCC.exe -ErrorAction Stop).Source }
$validationName = "MiniBrowser.Validation.$([guid]::NewGuid().ToString('N'))"
$validationRoot = Join-Path ([IO.Path]::GetTempPath()) $validationName
$installDir = Join-Path $validationRoot "Install"
$registryKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\${validationName}_is1"
$shell = New-Object -ComObject WScript.Shell
$desktopLink = Join-Path ($shell.SpecialFolders.Item('Desktop')) "$validationName.lnk"
$startMenuDir = Join-Path ($shell.SpecialFolders.Item('Programs')) $validationName
$versionMatch = Select-String -LiteralPath (Join-Path $root "mini_browser.py") -Pattern '^APP_VERSION = "([^"]+)"$'
$version = $versionMatch.Matches.Groups[1].Value
if (-not $version) { throw "Could not read APP_VERSION." }
foreach ($path in @($validationRoot, $registryKey, $desktopLink, $startMenuDir)) {
    if (Test-Path -LiteralPath $path) { throw "Validation target already exists: $path" }
}
New-Item -ItemType Directory -Path $validationRoot | Out-Null

function Invoke-CheckedInstaller($Executable, $Arguments) {
    $process = Start-Process -FilePath $Executable -ArgumentList $Arguments -WindowStyle Hidden -PassThru
    if (-not $process.WaitForExit(120000)) { throw "Installer did not finish within 120 seconds: $Executable" }
    if ($process.ExitCode -ne 0) { throw "Installer exit code: $($process.ExitCode). Logs: $validationRoot" }
}

function Assert-Installed {
    $installedExe = Join-Path $installDir "MiniBrowser.exe"
    if ((Get-FileHash -LiteralPath $installedExe).Hash -ne (Get-FileHash -LiteralPath (Join-Path $root "dist\MiniBrowser\MiniBrowser.exe")).Hash) {
        throw "Installed executable differs from the packaged executable."
    }
    if (Test-Path -LiteralPath (Join-Path $installDir "runtime")) {
        throw "Obsolete bundled browser remains in the installation."
    }
    $registration = Get-ItemProperty -LiteralPath $registryKey
    if ($registration.DisplayVersion -ne $version -or $registration.InstallLocation.TrimEnd('\') -ne $installDir) {
        throw "Windows uninstall registration is incorrect."
    }
    foreach ($link in @($desktopLink, (Join-Path $startMenuDir "$validationName.lnk"))) {
        if (-not (Test-Path -LiteralPath $link)) { throw "Missing shortcut: $link" }
        if ($shell.CreateShortcut($link).TargetPath -ne $installedExe) { throw "Wrong shortcut target: $link" }
    }
}

& $ISCC /Qp "/O$validationRoot" "/DMyAppId=$validationName" "/DMyAppName=$validationName" `
    /DMyOutputBaseFilename=MiniBrowserValidation "/DMyAppVersion=$version" (Join-Path $root "installer\MiniBrowser.iss")
if ($LASTEXITCODE -ne 0) { throw "Validation installer compilation failed." }
$setup = Join-Path $validationRoot "MiniBrowserValidation.exe"
$arguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOCLOSEAPPLICATIONS', '/NORESTARTAPPLICATIONS',
    "/DIR=`"$installDir`"", "/GROUP=`"$validationName`"", '/TASKS=desktopicon')
Invoke-CheckedInstaller $setup ($arguments + "/LOG=`"$validationRoot\install.log`"")
Assert-Installed
Write-Output "PASS: fresh install without bundled Chrome, registry, Desktop and Start Menu shortcuts"
# Seed the exact obsolete payload layout without downloading or executing Chrome.
$oldChrome = Join-Path $installDir "runtime\chrome-win64"
New-Item -ItemType Directory -Path $oldChrome | Out-Null
Set-Content -LiteralPath (Join-Path $oldChrome "chrome.exe") -Value "obsolete runtime test fixture"
Set-Content -LiteralPath (Join-Path $oldChrome "chrome.dll") -Value "obsolete library test fixture"
Set-Content -LiteralPath (Join-Path $installDir "runtime\manifest.json") -Value '{}'
Invoke-CheckedInstaller $setup ($arguments + "/LOG=`"$validationRoot\upgrade.log`"")
Assert-Installed
Write-Output "PASS: upgrade removed obsolete Chrome payload with stable install identity"

$uninstaller = Join-Path $installDir "unins000.exe"
if ($KeepInstalled) {
    Write-Output "Retained for installed GUI verification: $installDir"
    Write-Output "Uninstall after GUI verification: $uninstaller /VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
} else {
    Invoke-CheckedInstaller $uninstaller @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$validationRoot\uninstall.log`"")
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while ((Test-Path -LiteralPath $installDir) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 200 }
    foreach ($path in @($installDir, $registryKey, $desktopLink, $startMenuDir)) {
        if (Test-Path -LiteralPath $path) { throw "Uninstall left a registered component: $path" }
    }
    Write-Output "PASS: uninstall removed application, registration and shortcuts"
}
Write-Output "Installer logs retained: $validationRoot"

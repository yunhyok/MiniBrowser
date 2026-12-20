param([string]$ISCC = "", [switch]$KeepInstalled)
$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if (-not $ISCC) { $ISCC = (Get-Command ISCC.exe -ErrorAction Stop).Source }
$validationName = "MiniBrowser.Validation.$([guid]::NewGuid().ToString('N'))"
$validationRoot = Join-Path ([IO.Path]::GetTempPath()) $validationName
$installDir = Join-Path $validationRoot "Custom install 테스트"
$registryKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\${validationName}_is1"
$browserKey = "HKCU:\Software\Clients\StartMenuInternet\$validationName"
$capabilitiesPath = "Software\Clients\StartMenuInternet\$validationName\Capabilities"
$registeredAppsKey = "HKCU:\Software\RegisteredApplications"
$progIdKeys = @("HKCU:\Software\Classes\$validationName.URL", "HKCU:\Software\Classes\$validationName.HTML")
$shell = New-Object -ComObject WScript.Shell
$desktopLink = Join-Path ($shell.SpecialFolders.Item('Desktop')) "$validationName.lnk"
$startMenuDir = Join-Path ($shell.SpecialFolders.Item('Programs')) $validationName
$versionMatch = Select-String -LiteralPath (Join-Path $root "mini_browser.py") -Pattern '^APP_VERSION = "([^"]+)"$'
$version = $versionMatch.Matches.Groups[1].Value
if (-not $version) { throw "Could not read APP_VERSION." }
foreach ($path in @($validationRoot, $registryKey, $desktopLink, $startMenuDir, $browserKey) + $progIdKeys) {
    if (Test-Path -LiteralPath $path) { throw "Validation target already exists: $path" }
}
if ((Test-Path -LiteralPath $registeredAppsKey) -and (Get-Item -LiteralPath $registeredAppsKey).GetValueNames().Contains($validationName)) {
    throw "Validation RegisteredApplications value already exists."
}
New-Item -ItemType Directory -Path $validationRoot | Out-Null

function Get-DefaultChoices {
    $paths = @(
        'HKCU:\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice',
        'HKCU:\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice',
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.htm\UserChoice',
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.html\UserChoice'
    )
    $snapshot = foreach ($path in $paths) {
        $exists = Test-Path -LiteralPath $path
        $values = if ($exists) {
            $key = Get-Item -LiteralPath $path
            foreach ($name in ($key.GetValueNames() | Sort-Object)) {
                [ordered]@{ Name = $name; Kind = $key.GetValueKind($name).ToString(); Value = $key.GetValue($name) }
            }
        }
        [ordered]@{ Path = $path; Exists = $exists; Values = @($values) }
    }
    ConvertTo-Json -InputObject @($snapshot) -Depth 5 -Compress
}

$defaultChoicesBefore = Get-DefaultChoices

function Assert-DefaultChoices {
    if ((Get-DefaultChoices) -cne $defaultChoicesBefore) {
        throw "Installer changed HTTP, HTTPS or HTML UserChoice defaults. Logs: $validationRoot"
    }
}

function Assert-RegistryValue($Path, $Name, $Expected) {
    if (-not (Test-Path -LiteralPath $Path)) { throw "Missing registration key: $Path" }
    $key = Get-Item -LiteralPath $Path
    if (-not $key.GetValueNames().Contains($Name) -or $key.GetValue($Name) -cne $Expected -or $key.GetValueKind($Name).ToString() -ne 'String') {
        throw "Incorrect registry value: $Path [$Name]"
    }
}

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
    Assert-RegistryValue $registeredAppsKey $validationName $capabilitiesPath
    Assert-RegistryValue $browserKey '' $validationName
    Assert-RegistryValue "$browserKey\shell\open\command" '' ('"{0}"' -f $installedExe)
    Assert-RegistryValue "$browserKey\DefaultIcon" '' ('"{0}",0' -f $installedExe)
    Assert-RegistryValue "$browserKey\Capabilities" 'ApplicationName' $validationName
    Assert-RegistryValue "$browserKey\Capabilities" 'ApplicationDescription' "Browse HTTP and HTTPS websites and open HTML files with $validationName."
    Assert-RegistryValue "$browserKey\Capabilities" 'ApplicationIcon' ('"{0}",0' -f $installedExe)
    foreach ($scheme in @('http', 'https')) {
        Assert-RegistryValue "$browserKey\Capabilities\URLAssociations" $scheme "$validationName.URL"
    }
    foreach ($extension in @('.htm', '.html')) {
        Assert-RegistryValue "$browserKey\Capabilities\FileAssociations" $extension "$validationName.HTML"
    }
    Assert-RegistryValue $progIdKeys[0] '' "$validationName URL"
    Assert-RegistryValue $progIdKeys[0] 'URL Protocol' ''
    Assert-RegistryValue "$($progIdKeys[0])\shell\open\command" '' ('"{0}" --open-url "%1"' -f $installedExe)
    Assert-RegistryValue $progIdKeys[1] '' "$validationName HTML Document"
    Assert-RegistryValue "$($progIdKeys[1])\shell\open\command" '' ('"{0}" --open-file "%1"' -f $installedExe)
    foreach ($progIdKey in $progIdKeys) {
        Assert-RegistryValue "$progIdKey\DefaultIcon" '' ('"{0}",0' -f $installedExe)
    }
    Assert-DefaultChoices
}

& $ISCC /Qp "/O$validationRoot" "/DMyAppId=$validationName" "/DMyAppName=$validationName" `
    /DMyOutputBaseFilename=MiniBrowserValidation "/DMyAppVersion=$version" (Join-Path $root "installer\MiniBrowser.iss")
if ($LASTEXITCODE -ne 0) { throw "Validation installer compilation failed." }
$setup = Join-Path $validationRoot "MiniBrowserValidation.exe"
$arguments = @('/CURRENTUSER', '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOCLOSEAPPLICATIONS', '/NORESTARTAPPLICATIONS',
    "/DIR=`"$installDir`"", "/GROUP=`"$validationName`"", '/TASKS=desktopicon')
Invoke-CheckedInstaller $setup ($arguments + "/LOG=`"$validationRoot\install.log`"")
Assert-Installed
Write-Output "PASS: fresh install, browser capabilities and quoted handlers, unchanged UserChoice, shortcuts"
# Seed the exact obsolete payload layout without downloading or executing Chrome.
$oldChrome = Join-Path $installDir "runtime\chrome-win64"
New-Item -ItemType Directory -Path $oldChrome | Out-Null
Set-Content -LiteralPath (Join-Path $oldChrome "chrome.exe") -Value "obsolete runtime test fixture"
Set-Content -LiteralPath (Join-Path $oldChrome "chrome.dll") -Value "obsolete library test fixture"
Set-Content -LiteralPath (Join-Path $installDir "runtime\manifest.json") -Value '{}'
Invoke-CheckedInstaller $setup ($arguments + "/LOG=`"$validationRoot\upgrade.log`"")
Assert-Installed
Write-Output "PASS: upgrade removed obsolete Chrome payload, retained browser registration and UserChoice"

$uninstaller = Join-Path $installDir "unins000.exe"
if ($KeepInstalled) {
    Write-Output "Retained for installed GUI verification: $installDir"
    Write-Output "Uninstall after GUI verification: $uninstaller /VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
} else {
    Invoke-CheckedInstaller $uninstaller @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$validationRoot\uninstall.log`"")
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    while ((Test-Path -LiteralPath $installDir) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 200 }
    foreach ($path in @($installDir, $registryKey, $desktopLink, $startMenuDir, $browserKey) + $progIdKeys) {
        if (Test-Path -LiteralPath $path) { throw "Uninstall left a registered component: $path" }
    }
    if ((Test-Path -LiteralPath $registeredAppsKey) -and (Get-Item -LiteralPath $registeredAppsKey).GetValueNames().Contains($validationName)) {
        throw "Uninstall left the RegisteredApplications value."
    }
    Assert-DefaultChoices
    Write-Output "PASS: uninstall removed application, owned browser registration and shortcuts; UserChoice unchanged"
}
Write-Output "Installer logs retained: $validationRoot"

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$distApp = Join-Path $root "dist\MiniBrowser"
$payload = Join-Path $root "installer\MiniBrowser-payload.zip"
$setup = Join-Path $root "dist\MiniBrowserSetup.exe"
$installerScript = Join-Path $root "installer\install_mini_browser.py"
$installerWork = Join-Path $root "build\MiniBrowserSetup"
$verificationBase = Join-Path $root "build\MiniBrowserSetupVerification"
$verificationRoot = Join-Path $verificationBase "MiniBrowser"
$verificationLocalAppData = Join-Path $verificationBase "LocalAppData"
$verificationAppData = Join-Path $verificationBase "AppData"
$verificationProfile = Join-Path $verificationBase "BrowserData"
$icon = Join-Path $root "assets\minibrowser.ico"
$requiredRuntimeFiles = @(
    "MiniBrowser.exe",
    "_internal\PyQt6\QtCore.pyd",
    "_internal\PyQt6\Qt6\bin\Qt6Core.dll",
    "_internal\PyQt6\Qt6\plugins\platforms\qwindows.dll",
    "_internal\PyQt6\Qt6\bin\QtWebEngineProcess.exe",
    "_internal\PyQt6\Qt6\resources\qtwebengine_resources.pak",
    "_internal\PyQt6\Qt6\resources\icudtl.dat"
)
$resolvedBuildRoot = [System.IO.Path]::GetFullPath((Join-Path $root "build"))
foreach ($destructiveTarget in @($installerWork, $verificationBase)) {
    $resolvedTarget = [System.IO.Path]::GetFullPath($destructiveTarget)
    if (-not $resolvedTarget.StartsWith($resolvedBuildRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Unsafe build cleanup path: $resolvedTarget"
    }
}

python -m unittest discover -v -s $root
if ($LASTEXITCODE -ne 0) {
    throw "Tests failed; the installer was not rebuilt."
}

python (Join-Path $root "tools\generate_icon.py")
if ($LASTEXITCODE -ne 0) {
    throw "Icon generation failed."
}

python -m PyInstaller --noconfirm (Join-Path $root "MiniBrowser.spec")
if ($LASTEXITCODE -ne 0) {
    throw "MiniBrowser packaging failed."
}

foreach ($relativePath in $requiredRuntimeFiles) {
    $runtimePath = Join-Path $distApp $relativePath
    if (-not (Test-Path -LiteralPath $runtimePath -PathType Leaf)) {
        throw "Required runtime file was not found: $runtimePath"
    }
}

Remove-Item -LiteralPath $payload -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $setup -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $installerWork -Recurse -Force -ErrorAction SilentlyContinue

Compress-Archive -Path (Join-Path $distApp "*") -DestinationPath $payload -Force

python -m PyInstaller `
    --noconfirm `
    --onefile `
    --windowed `
    --name MiniBrowserSetup `
    --distpath (Join-Path $root "dist") `
    --workpath $installerWork `
    --specpath (Join-Path $root "installer") `
    --icon $icon `
    --add-data "$payload;." `
    $installerScript
if ($LASTEXITCODE -ne 0) {
    throw "Installer packaging failed."
}

if (-not (Test-Path -LiteralPath $setup)) {
    throw "Installer was not created: $setup"
}

Remove-Item -LiteralPath $verificationBase -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $verificationLocalAppData, $verificationAppData -Force | Out-Null
$oldLocalAppData = $env:LOCALAPPDATA
$oldAppData = $env:APPDATA
$oldBrowserData = $env:MINIBROWSER_APP_DATA_DIR
$oldQtPlatform = $env:QT_QPA_PLATFORM
$oldQtOpenGl = $env:QT_OPENGL
try {
    $env:LOCALAPPDATA = $verificationLocalAppData
    $env:APPDATA = $verificationAppData
    $quotedVerificationRoot = '"' + $verificationRoot + '"'
    $verificationArguments = @(
        "--no-launch",
        "--install-root",
        $quotedVerificationRoot,
        "--no-shell-integration",
        "--quiet"
    )
    $verificationProcess = Start-Process `
        -FilePath $setup `
        -ArgumentList $verificationArguments `
        -WindowStyle Hidden `
        -PassThru `
        -Wait
    if ($verificationProcess.ExitCode -ne 0) {
        throw "Packaged installer verification failed with exit code $($verificationProcess.ExitCode)."
    }

    $sourceFiles = @{}
    Get-ChildItem -LiteralPath $distApp -Recurse -File | ForEach-Object {
        $relativePath = $_.FullName.Substring($distApp.Length + 1)
        $sourceFiles[$relativePath] = $_.Length
    }
    $verifiedFiles = @{}
    Get-ChildItem -LiteralPath $verificationRoot -Recurse -File | ForEach-Object {
        $relativePath = $_.FullName.Substring($verificationRoot.Length + 1)
        $verifiedFiles[$relativePath] = $_.Length
    }
    $manifestDifferences = @()
    foreach ($relativePath in ($sourceFiles.Keys + $verifiedFiles.Keys | Sort-Object -Unique)) {
        if (
            -not $sourceFiles.ContainsKey($relativePath) -or
            -not $verifiedFiles.ContainsKey($relativePath) -or
            $sourceFiles[$relativePath] -ne $verifiedFiles[$relativePath]
        ) {
            $manifestDifferences += $relativePath
        }
    }
    if ($manifestDifferences.Count -gt 0) {
        throw "Packaged installer manifest mismatch: $($manifestDifferences[0..([Math]::Min(4, $manifestDifferences.Count - 1))] -join ', ')"
    }

    $env:MINIBROWSER_APP_DATA_DIR = $verificationProfile
    $env:QT_QPA_PLATFORM = "offscreen"
    $env:QT_OPENGL = "software"
    $installedSmoke = Start-Process `
        -FilePath (Join-Path $verificationRoot "MiniBrowser.exe") `
        -ArgumentList @("about:blank", "--smoke-test") `
        -WorkingDirectory $verificationRoot `
        -WindowStyle Hidden `
        -PassThru `
        -Wait
    if ($installedSmoke.ExitCode -ne 0) {
        throw "Installed MiniBrowser smoke test failed with exit code $($installedSmoke.ExitCode)."
    }
} finally {
    $env:LOCALAPPDATA = $oldLocalAppData
    $env:APPDATA = $oldAppData
    $env:MINIBROWSER_APP_DATA_DIR = $oldBrowserData
    $env:QT_QPA_PLATFORM = $oldQtPlatform
    $env:QT_OPENGL = $oldQtOpenGl
    Remove-Item -LiteralPath $verificationBase -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "Installer created: $setup"
Write-Host "Packaged installer fresh-install and installed-app smoke verification passed."

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$distApp = Join-Path $root "dist\MiniBrowser"
$payload = Join-Path $root "installer\MiniBrowser-payload.zip"
$setup = Join-Path $root "dist\MiniBrowserSetup.exe"
$installerScript = Join-Path $root "installer\install_mini_browser.py"
$installerWork = Join-Path $root "build\MiniBrowserSetup"
$icon = Join-Path $root "assets\minibrowser.ico"

python (Join-Path $root "tools\generate_icon.py")

python -m PyInstaller --noconfirm (Join-Path $root "MiniBrowser.spec")

if (-not (Test-Path -LiteralPath (Join-Path $distApp "MiniBrowser.exe"))) {
    throw "PyInstaller output was not found: $distApp"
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

if (-not (Test-Path -LiteralPath $setup)) {
    throw "Installer was not created: $setup"
}

Write-Host "Installer created: $setup"

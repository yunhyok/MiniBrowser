param(
    [string]$Python = "",
    [string]$ISCC = "",
    [string]$MyAppId = "MiniBrowser",
    [string]$MyAppName = "MiniBrowser",
    [string]$MyOutputBaseFilename = "MiniBrowserSetup",
    [switch]$SkipRemoteRuntime,
    [switch]$SkipAppBuild
)
$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath($PSScriptRoot)
if (-not $Python) { $Python = Join-Path $root ".venv\Scripts\python.exe" }
$Python = (Get-Command $Python -ErrorAction Stop).Source
if (-not $ISCC) {
    $ISCC = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
}
$ISCC = (Get-Command $ISCC -ErrorAction Stop).Source

$versionMatch = Select-String -LiteralPath (Join-Path $root "mini_browser.py") -Pattern '^APP_VERSION = "([^"]+)"$'
$appVersion = $versionMatch.Matches.Groups[1].Value
if (-not $appVersion) { throw "Could not read APP_VERSION from mini_browser.py." }
if ([IO.Path]::GetFileName($MyOutputBaseFilename) -ne $MyOutputBaseFilename) {
    throw "MyOutputBaseFilename must be a file name, not a path."
}

$distApp = Join-Path $root "dist\MiniBrowser"
$setup = Join-Path $root "dist\$MyOutputBaseFilename.exe"
$portable = Join-Path $root "dist\MiniBrowser-$appVersion-portable.zip"
$oldPath = $env:PATH
Push-Location $root
try {
    # Keep foreign Qt/Poppler DLLs out of the frozen application.
    $env:PATH = "$(Split-Path -Parent $Python);$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
    if (-not $SkipAppBuild) {
        if (-not $SkipRemoteRuntime) {
            & $Python (Join-Path $root "tools\prepare_remote_runtime.py")
            if ($LASTEXITCODE -ne 0) { throw "Remote browser preparation failed." }
        }
        & $Python -m PyInstaller --noconfirm --clean (Join-Path $root "MiniBrowser.spec")
        if ($LASTEXITCODE -ne 0) { throw "Application build failed." }
        if (-not $SkipRemoteRuntime) {
            Copy-Item -LiteralPath (Join-Path $root "runtime") -Destination (Join-Path $distApp "runtime") -Recurse
        }
    }

    if (-not (Test-Path -LiteralPath (Join-Path $distApp "MiniBrowser.exe"))) {
        throw "Application executable was not created: $distApp"
    }
    if (-not $SkipRemoteRuntime -and -not (Test-Path -LiteralPath (Join-Path $distApp "runtime\chrome-win64\chrome.exe"))) {
        throw "The bundled Chrome runtime is missing: $distApp\runtime"
    }

    Compress-Archive -Path (Join-Path $distApp "*") -DestinationPath $portable -Force
    & $ISCC /Qp "/DMyAppId=$MyAppId" "/DMyAppName=$MyAppName" `
        "/DMyOutputBaseFilename=$MyOutputBaseFilename" "/DMyAppVersion=$appVersion" `
        (Join-Path $root "installer\MiniBrowser.iss")
    if ($LASTEXITCODE -ne 0) { throw "Installer build failed." }
    if (-not (Test-Path -LiteralPath $setup)) { throw "Installer was not created: $setup" }
    Get-FileHash -Algorithm SHA256 -LiteralPath $setup, $portable
}
finally {
    $env:PATH = $oldPath
    Pop-Location
}

param([Parameter(Mandatory=$true)][string]$App)
$ErrorActionPreference = 'Stop'
# Start the packaged program as a person would, and see that it shows a page and ends cleanly.
$App = (Resolve-Path -LiteralPath $App).Path
$match = Select-String -LiteralPath (Join-Path (Split-Path -Parent $PSScriptRoot) 'app_version.py') -Pattern '^APP_VERSION = "([^"]+)"$'
if (-not $match) { throw 'Could not read APP_VERSION from app_version.py.' }
$version = $match.Matches.Groups[1].Value
$base = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$root = Join-Path $base ('packaged-start-' + [Guid]::NewGuid().ToString('N'))
# Folder and file names with a space, as in many Windows user folders.
$data = Join-Path $root 'local app data'
$page = Join-Path $root 'opened by the check.html'
New-Item -ItemType Directory -Path $data -Force | Out-Null
Set-Content -LiteralPath $page -Encoding utf8 -Value '<!doctype html><meta charset="utf-8"><title>MiniBrowser start check</title><p>MiniBrowser start check</p>'
# The window title is the page title, a dash and the program name with its version.
$expected = "MiniBrowser start check * MiniBrowser $version"

# The program keeps its profile and settings under LOCALAPPDATA. The check uses a folder of its own,
# so it never reads or changes a real profile and never hands its page to a MiniBrowser that is already running.
$saved = $env:LOCALAPPDATA
$env:LOCALAPPDATA = $data
try {
    $process = Start-Process -FilePath $App -ArgumentList @('--open-file', "`"$page`"") -PassThru
} finally {
    $env:LOCALAPPDATA = $saved
}
$null = $process.Handle  # Without this the exit code cannot be read later.
try {
    $title = ''
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        $process.Refresh()
        if ($process.HasExited) { throw "The program ended by itself with exit code $($process.ExitCode)." }
        $title = $process.MainWindowTitle
        if ($title -like $expected) { break }
    }
    if ($title -notlike $expected) { throw "The window did not show the test page within 90 seconds. Its title was '$title'." }
    if (-not $process.CloseMainWindow()) { throw 'The window did not take the request to close.' }
    if (-not $process.WaitForExit(60000)) { throw 'The program was still running 60 seconds after its window was asked to close.' }
    if ($process.ExitCode -ne 0) { throw "The program ended with exit code $($process.ExitCode)." }
    $state = Join-Path $data 'MiniBrowser'
    $log = Join-Path $state 'error.log'
    if (Test-Path -LiteralPath $log) { throw "The program recorded an unexpected error:`n$(Get-Content -LiteralPath $log -Raw)" }
    if (-not (Test-Path -LiteralPath (Join-Path $state 'profile'))) { throw "The program did not keep its profile in the folder of this check: $state" }
    Write-Host "PASS started, showed a page as '$title' and ended cleanly: $App"
} catch {
    Write-Host "Files of the failed start check remain in $root"
    throw
} finally {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }
}
Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue

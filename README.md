# MiniBrowser 0.2.2

MiniBrowser is a small PyQt6 / Qt WebEngine browser utility.

## Install and run

For a normal Windows installation, run **MiniBrowserSetup.exe** and follow the Korean or English wizard. It installs for the current user without administrator access. The portable package works when installation is unavailable:

1. Extract **MiniBrowser-0.2.2-portable.zip** into a new writable folder.
2. Run `MiniBrowser.exe`; keep `_internal` beside it.

Version 0.2.2 adds a Downloads button at the right of the address bar and places New Tab immediately after the last tab. Ordinary tabs use Qt WebEngine; Chrome is not bundled.

When upgrading an installed copy, close MiniBrowser and any old remote browser windows, then run the new installer. It removes the old `runtime\chrome-win64` payload and its manifest. For portable copies, use a fresh extraction folder and remove the old application's `runtime` folder after closing it.

## Controls and fixes

- Matching Windows line icons and a house-shaped Home button. The title bar includes the application name and version.
- New Tab follows the last tab as tabs open, close, or change title. On narrow windows, the tab strip scrolls while New Tab stays reachable.
- The Downloads button turns blue and shows the active count as soon as a download is accepted. Click it or press `Ctrl+J` for live progress, completion, cancellation, and failure details. Completed entries open their saved folder; the menu also opens the current downloads folder. Completion no longer interrupts browsing with a dialog. The menu keeps all active downloads and the last 20 finished downloads for the current session.
- The address field has an accessible label. Back/Forward reflect actual history; Reload switches to Stop while loading.
- `Ctrl+L` address, `Ctrl+T` new tab, `Ctrl+W` close tab, `Ctrl+Tab` / `Ctrl+Shift+Tab` switch tabs, `Esc` stop, `Alt+Home` home.
- Persistent web profile and saved home page restored on startup; atomic settings saves report failures.
- Existing and concurrent same-name downloads are preserved. Popup pages are released on close; external application links require a user click and confirmation.

The [0.2.0 review and validation notes](docs/review-2026-09-10.md) are historical; their remote-desktop integration was removed in 0.2.1.

## Project Layout

- `mini_browser.py`: main source file
- `MiniBrowser.spec`: PyInstaller spec file
- `assets\minibrowser.ico`: application and installer icon
- `tools\generate_icon.py`: regenerates `assets\minibrowser.ico` and preview PNG
- `build_installer.ps1`: rebuilds the app and creates `dist\MiniBrowserSetup.exe`
- `installer\MiniBrowser.iss`: native Inno Setup wizard, shortcuts, upgrades and uninstaller
- `tools\verify_installer.ps1`: isolated install, upgrade and uninstall validation

Build outputs are generated under `build\` and `dist\`.

## Run From Source

```powershell
uv venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements-build.txt
.venv\Scripts\python.exe .\mini_browser.py
```

To open a specific URL:

```powershell
.venv\Scripts\python.exe .\mini_browser.py https://www.google.com/
```

## Build and validate

Install [Inno Setup 6](https://jrsoftware.org/isinfo.php) on the build computer, then run from this project directory:

```powershell
.\build_installer.ps1
.venv\Scripts\python.exe -m unittest -v
.\tools\verify_installer.ps1 -ISCC "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
```

The installer is created at:

```text
dist\MiniBrowserSetup.exe
```

The same build also creates `dist\MiniBrowser-0.2.2-portable.zip` and `dist\MiniBrowser\MiniBrowser.exe`. The installer defaults to `%LOCALAPPDATA%\Programs\MiniBrowser`, offers an optional Desktop shortcut, and registers an uninstaller in Windows Installed apps. Installation and removal preserve `%LOCALAPPDATA%\MiniBrowser`, including settings, the Qt profile, and any old `remote-profile` data. That old profile is no longer used by the application.

The verifier compiles the same installer with a unique test identity, installs in a temporary directory, checks the executable, registry and shortcut targets, confirms Chrome is absent, seeds an obsolete Chrome payload, upgrades to check its removal, then uninstalls. It leaves the actual MiniBrowser installation untouched. Installer logs remain in the reported temporary directory. GitHub Actions runs the unit tests and real Qt regression tests on Windows for every PR.

`-SkipAppBuild` can reuse a previously built application. Packaging rejects an old output folder containing `runtime`; rebuild normally to create a clean package.

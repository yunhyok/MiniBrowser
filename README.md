# MiniBrowser 0.2.0

MiniBrowser is a small PyQt6 / Qt WebEngine browser utility.

## Use without installing Chrome

For a normal Windows installation, run **MiniBrowserSetup.exe** and follow the Korean or English wizard. It installs for the current user without administrator access. The portable package works when installation is unavailable:

1. Extract **MiniBrowser-0.2.0-portable.zip** into a writable folder.
2. Run `MiniBrowser.exe`; keep `_internal` and `runtime` beside it.
3. Click **Remote Desktop** or press **Ctrl+Shift+R**.
4. Sign in to Google in the included browser, choose your remote computer, and enter its PIN.

This opens the **actual Google Chrome Remote Desktop service**, using the included full Chrome for Testing browser in its own window. It does not depend on an installed Chrome, install a host service, or emulate another remote-desktop protocol. The remote computer must already have Chrome Remote Desktop host access configured. **Remote > Connect with a support code** opens Google's official support-code client.

The included browser uses `%LOCALAPPDATA%\MiniBrowser\remote-profile`. MiniBrowser does not read its passwords, cookies, or tokens. Closing MiniBrowser does not terminate an active remote session; disconnect in the remote window. Normal MiniBrowser tabs keep their separate Qt profile.

**Validation on 2026-09-10:** the user confirmed Google login, remote connection, display, mouse, and keyboard control with the included runtime. The runtime is Chrome for Testing Stable **153.0.8010.36**. This is a tested integration, not a Google-supported SDK embedded in a Qt tab. Qt-embedded Google authentication is not used.

Chrome for Testing is a test distribution and **does not auto-update**. Use this runtime for the remote service; update it through a fresh build before relying on an old package. Installation-free execution does not override an organization's executable or network restrictions. The local personal build downloads the official Google binary. Permission to redistribute that binary to others is not established here; the CfT repository license is not a license for the entire Chrome binary.

Sources: [Google remote access instructions](https://support.google.com/chrome/answer/1649523), [Google OAuth browser policy](https://developers.google.com/identity/protocols/oauth2/policies#use-secure-browsers), [Chrome for Testing](https://developer.chrome.com/docs/automation-and-testing/chrome-for-testing), [Chrome terms](https://www.google.com/chrome/terms/).

## Controls and fixes

- Matching Windows line icons, a house-shaped Home button, and a labeled Remote Desktop button.
- New Tab in the tab strip; address field has an accessible label. Back/Forward reflect actual history; Reload switches to Stop while loading.
- `Ctrl+L` address, `Ctrl+T` new tab, `Ctrl+W` close tab, `Ctrl+Tab` / `Ctrl+Shift+Tab` switch tabs, `Esc` stop, `Alt+Home` home.
- Persistent web profile and saved home page restored on startup; atomic settings saves report failures.
- Existing and concurrent same-name downloads are preserved. Popup pages are released on close; external application links require a user click and confirmation.

See [review and validation notes](docs/review-2026-09-10.md).

## Project Layout

- `mini_browser.py`: main source file
- `MiniBrowser.spec`: PyInstaller spec file
- `assets\minibrowser.ico`: application and installer icon
- `tools\generate_icon.py`: regenerates `assets\minibrowser.ico` and preview PNG
- `build_installer.ps1`: rebuilds the app and creates `dist\MiniBrowserSetup.exe`
- `installer\MiniBrowser.iss`: native Inno Setup wizard, shortcuts, upgrades and uninstaller
- `tools\verify_installer.ps1`: isolated install, upgrade and uninstall validation
- `remote_desktop.py`: included-browser client launcher
- `tools\prepare_remote_runtime.py`: prepare/update the official standalone browser
- `runtime\manifest.json`: runtime version, source, integrity hashes, and actual signature status (generated; excluded from Git)

Build outputs are generated under `build\` and `dist\`.

## Run From Source

```powershell
uv venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements-build.txt
.venv\Scripts\python.exe tools\prepare_remote_runtime.py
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
.\tools\verify_installer.ps1
```

The installer is created at:

```text
dist\MiniBrowserSetup.exe
```

The same build also creates `dist\MiniBrowser-0.2.0-portable.zip` and `dist\MiniBrowser\MiniBrowser.exe`. The installer defaults to `%LOCALAPPDATA%\Programs\MiniBrowser`, offers an optional Desktop shortcut, and registers an uninstaller in Windows Installed apps. Installation and removal preserve `%LOCALAPPDATA%\MiniBrowser`, including settings and the dedicated remote browser profile. Close active remote sessions before updating or removing their runtime.

The verifier compiles the same installer with a unique test identity, installs in a temporary directory, checks the executable, runtime, registry and shortcut targets, upgrades, then uninstalls. It leaves the actual MiniBrowser installation untouched. Installer logs remain in the reported temporary directory. GitHub Actions runs the unit tests and real Qt regression tests on Windows for every PR.

The build checks the current official Stable metadata, validates Google storage's MD5 and records SHA-256, then stages a complete runtime before replacing the old one. Current CfT Windows binaries are unsigned; the manifest records `NotSigned`, never a claimed Google signature. A running runtime cannot be replaced. Browser profile data is outside the package and survives updates. `-SkipRemoteRuntime` builds only the ordinary Qt browser; its remote button reports that the full package is required.

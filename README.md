# MiniBrowser 0.1.0

MiniBrowser is a small PyQt6 / Qt WebEngine browser utility.

## Project Layout

- `mini_browser.py`: main source file
- `MiniBrowser.spec`: PyInstaller spec file
- `assets\minibrowser.ico`: application and installer icon
- `tools\generate_icon.py`: regenerates `assets\minibrowser.ico` and preview PNG
- `build_installer.ps1`: rebuilds the app and creates `dist\MiniBrowserSetup.exe`
- `installer\install.ps1`: local-user installer payload script

Build outputs are generated under `build\`, `dist\`, and `installer\MiniBrowser-payload.zip`.

## Run From Source

```powershell
python .\mini_browser.py
```

To open a specific URL:

```powershell
python .\mini_browser.py https://www.google.com/
```

## Rebuild

Run from this project directory:

```powershell
python -m PyInstaller --noconfirm .\MiniBrowser.spec
```

The rebuilt executable is created at:

```text
dist\MiniBrowser\MiniBrowser.exe
```

## Build Installer

Run from this project directory:

```powershell
.\build_installer.ps1
```

The installer is created at:

```text
dist\MiniBrowserSetup.exe
```

It installs MiniBrowser for the current Windows user under `%LOCALAPPDATA%\Programs\MiniBrowser`.

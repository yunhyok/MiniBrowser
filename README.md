# MiniBrowser 0.3.0

MiniBrowser is a small PyQt6 / Qt WebEngine browser utility.

## Favorites and clipboard access

- Use the star button or **Ctrl+D** to save the current HTTP(S) page. Saved favorites are
  stored in `settings.json`, deduplicated, and available from the **Favorites** menu.
- Excel Online and other Microsoft 365 pages can request clipboard read/write access. HTTPS
  Office, OneDrive, and SharePoint origins are identified clearly in the confirmation prompt;
  every valid HTTPS request requires an explicit approval. Non-HTTPS requests are denied.

## Saved sign-ins

- MiniBrowser uses one shared profile for every website. Site-designated persistent cookies
  and local website storage are kept under `%LOCALAPPDATA%\MiniBrowser\profile`, so supported
  sign-ins can survive a normal restart. This data can preserve account access and should be
  treated as sensitive. MiniBrowser does not save account passwords in `settings.json`.
- Google may reject sign-in inside an embedded browser. Microsoft work or school accounts
  may require a system browser because of organization policy, Conditional Access, or
  passwordless sign-in requirements.
- Use **Settings > Clear Saved Sign-ins...** to delete persistent cookies, local website
  storage, and cache for every site before the next start, while keeping home-page and
  download-folder settings.
- Normal upgrades preserve this profile; uninstalling MiniBrowser removes it.

## Project Layout

- `mini_browser.py`: main source file
- `MiniBrowser.spec`: PyInstaller spec file
- `assets\minibrowser.ico`: application and installer icon
- `tools\generate_icon.py`: regenerates `assets\minibrowser.ico` and preview PNG
- `build_installer.ps1`: rebuilds the app and creates `dist\MiniBrowserSetup.exe`
- `installer\install_mini_browser.py`: transactional local-user installer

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
The installer refuses to replace files while MiniBrowser is running, validates the complete
Qt runtime in a staging folder, and preserves the previous installation if validation fails.

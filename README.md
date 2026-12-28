# MiniBrowser 0.9.0

MiniBrowser is a small PyQt6 / Qt WebEngine browser utility.

## ChatGPT, Claude and Codex

| Button | Shortcut | Action |
| :---: | --- | --- |
| <img src="assets/logos/chatgpt.png" width="20" alt="ChatGPT"> | **Ctrl+Shift+G** | Open [ChatGPT](https://chatgpt.com/) in a web tab or return to the most recently viewed ChatGPT tab. |
| <img src="assets/logos/claude.png" width="20" alt="Claude"> | **Ctrl+Shift+L** | Open [Claude](https://claude.ai/) in a web tab or return to the most recently viewed Claude tab. |
| <img src="assets/logos/codex.png" width="20" alt="Codex"> | **Ctrl+Shift+K** | Open the native Codex tab. Press again to return to the last web page. |
| <img src="assets/logos/antigravity.png" width="20" alt="Antigravity"> | **Ctrl+Shift+A** | Open the native Antigravity tab or return to the last web page. |

Each toolbar button shows the service's logo. Its tooltip and the **File** menu give the name and shortcut. A tab of one of these services shows the logo followed by the name, for example **Claude · 주간 보고**. A web tab gets them only on the exact HTTPS host `chatgpt.com` or `claude.ai`. ChatGPT and Claude are ordinary web pages with their own sign-in, and MiniBrowser adds nothing to them. While the Codex or Antigravity tab is in view, its button turns into a globe that returns to the last web page.

Select a trusted local folder in **Codex** to connect to the installed [Codex CLI](https://developers.openai.com/codex/cli/) via [app-server](https://developers.openai.com/codex/app-server/) over private standard input and output. Run `codex login` in PowerShell if needed. The CLI and ChatGPT website have separate sign-ins. The web page cannot invoke the local agent.

- New, resumed and forked Codex conversations start in **Read-only**. Choose **Workspace write** to let Codex edit files in the project. Changes can be immediate. If Codex requests approval, review the command or file changes before allowing it once.
- Choose a model and reasoning effort, attach text or images, steer or interrupt a task, review file changes and compare them with disk. Reopening a thread shows up to the 40 most recent turns.
- The native file editor saves your manual changes independently of the agent's mode. Your CLI account, policies, hooks and service limits still apply.

[한국어 사용 안내 · ChatGPT와 Codex](docs/codex-ko.md)

![Codex tab showing a sample edit and one-time permission request](docs/codex-review.png)

The picture was taken in 0.8.0. Since 0.9.0 the buttons at the top right show logos without text, and the tabs show the same logos.

## Antigravity

Choose **Antigravity** in the toolbar or press **Ctrl+Shift+A**. Choose **프로젝트 없이 대화** to chat without selecting a project, or **프로젝트 폴더 열기** to work in a trusted local folder. Install the [Antigravity CLI](https://antigravity.google/docs/ide/extensions/acp/) separately and run `agy login` if needed. Web browsing works independently.

- Press **Ctrl+N** on the welcome screen to start a general chat. Inside a project, the same shortcut starts a chat there.
- Use **프로젝트 추가** or **Ctrl+O** to keep several projects open. The sidebar groups general chats and conversations by project. Click a title to switch, **+** to start a chat in that group, or **Ctrl+Shift+F** to search across groups. Toggle the list with **Ctrl+B**.
- After a normal exit, MiniBrowser reopens the Antigravity tab if you left it open. It restores your groups, selection, panel settings and unsent text. Select a conversation or **대화 이어가기** to reconnect. The CLI supplies saved messages. Attachments, running tasks and pending approvals are excluded.
- General chats share a dedicated working folder at `%LOCALAPPDATA%\MiniBrowser\antigravity-chat`. It stays out of recent projects. Normal CLI permissions apply, including file changes and command execution.
- **한도 N%** in the header is the tightest remaining limit of the model group that the selected model belongs to. While the tab is in view, MiniBrowser reads [account usage](https://antigravity.google/docs/cli/commands/usage/) with `agy usage --json` every 5 minutes and after each answer. Click it, or choose **사용량 확인**, to see each group's remaining share and the time until it resets. If a refresh fails, the last answer stays for up to 30 minutes and is marked as old. The context percentage below the editor measures the current conversation separately.
- When the tab is first shown and every 6 hours after that, MiniBrowser compares `agy --version` with the version that the CLI's own updater offers for this computer. It reads that from `https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/windows_amd64.json` (or the file for your platform), the address in [Google's install script](https://antigravity.google/cli/install.ps1), so the notice names the version that `agy update` installs. A newer version adds an **업데이트** button to the header and the welcome screen. It runs [`agy update`](https://antigravity.google/docs/cli/reference/), then asks the CLI for its version again and reports whether it changed. Reconnect open conversations to use the new version. You can also run it at any time from **CLI 업데이트 확인**.
- The version request names your operating system and processor type in its address. It carries no cookies and no account or project data. Neither feature needs the Antigravity desktop app. If your network or security software blocks the address, the download or the new executable, the window says what could not be done.
- Select any web tab in the same strip or press **Ctrl+Shift+A** again to return to the last web page. Drafts and active requests stay open. A search or address entered from Antigravity opens in a new web tab.
- Fork a discussion, monitor background tasks and export messages to Markdown.
- Choose the model, thinking level and mode offered by your account. Send additional instructions while a task runs, or stop the turn.
- Hover over the current mode or a menu item to see its original CLI name and how it handles file edits and approvals.
- Attach files and clipboard images. Inspect plans and tool output, review individual permission requests, compare proposed changes to disk and edit small text files.

The CLI uses its own permissions, project hooks and signed-in account. Requests and project content may reach the AI service. All chats in one folder share the same files. The tab does not expose a local web server or let ordinary web pages issue CLI requests. Windows protects the saved workspace, including titles and drafts, for the current user in `%LOCALAPPDATA%\MiniBrowser\antigravity-projects.state`.

[한국어 사용 안내 및 지원 범위](docs/antigravity-ko.md)

![General chats and two open projects in the Antigravity sidebar with sample conversations](docs/antigravity-sidebar.png)

## Logos

The pictures in `assets/logos` identify the services that the toolbar buttons open. ChatGPT and Codex are marks of OpenAI, Claude of Anthropic and Antigravity of Google. MiniBrowser is not affiliated with or endorsed by them. [assets/logos/NOTICE.md](assets/logos/NOTICE.md) lists where each picture comes from.

## Using AI services while external access is blocked

On Windows, install both MiniBrowser and [Toggle External Connection 0.4.1 or later](https://github.com/yunhyok/toggle-external-connection/releases/latest). Close old windows after saving your work, then open MiniBrowser normally. No change to your default browser is required.

- In Toggle External Connection, save the **ChatGPT Web**, **Claude Web** or **Gemini Web** selections before enabling the block. Reload any disconnected tab. To change the selection, turn blocking off, save the changes and turn it back on. The same window picks up the new selection.
- **Antigravity** and **Codex** tabs use the separate CLI selections. The Antigravity tab reads the newest CLI version in a request of its own, which the block may stop. It then shows no update notice, and `agy update` can still be started from **CLI 업데이트 확인**. Ordinary websites remain subject to the network block. GitHub Web uses its own window from the tray.
- The installed browser starts a local helper for AI destinations only. It reuses the normal profile and does not change system proxy settings. Automatic setup is skipped for explicit proxy settings, portable copies and unsupported installations. The tray shortcuts remain available for registered browsers.

## Install and run

Run **MiniBrowserSetup.exe** and follow the Korean or English wizard. Choose all users or just your Windows account, then select the destination folder. To use the portable package, follow these steps.

1. Extract **MiniBrowser-0.9.0-portable.zip** into a new writable folder.
2. Run `MiniBrowser.exe` with `_internal` beside it.

Ordinary tabs use Qt WebEngine. Only one MiniBrowser process can own a profile at a time. Close older versions before starting the portable build.

When upgrading an installed copy, close MiniBrowser and any old remote browser windows, then run the new installer. It removes the old `runtime\chrome-win64` payload and its manifest. For portable copies, use a fresh extraction folder and remove the old application's `runtime` folder after closing it.

## Set as the default browser

The installer registers MiniBrowser for the current user as a candidate for HTTP, HTTPS, `.htm`, and `.html` on Windows 10 and 11. It does not change your chosen defaults. After installation, choose **Settings > Default Browser Settings...** in MiniBrowser to open **Windows Settings > Apps > Default apps**. On Windows 10, choose MiniBrowser under **Web browser**; on Windows 11, select MiniBrowser and choose **Set default**, or select the individual associations. Portable and source copies do not register themselves.

Links opened by other applications use a new tab in the running MiniBrowser, preserving its cookies and login session. Starting MiniBrowser again without an address brings the existing window forward. Only one process opens the same user profile at a time.

Authentication pages may return to the original application through a custom protocol after you confirm the prompt. The original application must already register that protocol. HTTP callbacks to a local application also work as ordinary web navigation. This does not bypass authentication providers that reject embedded browsers, or change apps that use their own browser or authentication window.

## Find, zoom and fullscreen in web tabs

| Shortcut | Action |
| --- | --- |
| **Ctrl+F** | Find text in the page. **Enter** or **F3** goes to the next match, **Shift+Enter** or **Shift+F3** to the previous one. **Esc** in the find field closes the bar. |
| **Ctrl++** / **Ctrl+-** / **Ctrl+0** | Zoom the current tab in or out in browser steps from 25% to 500%, or return to 100%. **Ctrl+=** and **Ctrl+wheel** also zoom. The status bar shows the new level. |
| **Esc** | Leave a fullscreen page, or stop a page that is still loading. Otherwise the key goes to the page. |

The same commands are in the **View** menu. Videos and slides can use the whole screen from their own fullscreen button. MiniBrowser then names the site and shows how to leave. Switching or closing the tab also returns the window to its previous size. Find and the address shortcut are off while a page fills the screen. A tab keeps its zoom level when it moves to another site. A search ends when its page is replaced or another tab comes to the front.

- A tab or popup that a site opens only to start a download closes by itself once the download begins. A page can close its own tab with `window.close()`, except the last one. When the tab in front closes, the keyboard focus goes to the page shown next instead of the tab strip.
- A form posted to an address that looks like a file, such as an export ending in `.zip`, keeps its method and fields.
- Closing MiniBrowser while downloads are running asks first. **Cancel downloads in progress** in the Downloads menu stops all of them.
- Page titles and bookmark names appear as plain text in tabs and tooltips, even when they contain `&` or HTML.
- After an unexpected error in the interface, MiniBrowser keeps tabs, downloads and CLI sessions open. It records the time, version, error type and code location in `%LOCALAPPDATA%\MiniBrowser\error.log`, never page addresses or message text.

## Clipboard access and saved sign-ins

- A site that wants to read the clipboard, for example for its own Paste button, now causes a question that names the site. Before this, such a request never got an answer. Only HTTPS sites and pages from this computer can ask. The answer applies to that site until MiniBrowser closes. `Ctrl+V` and copying by a click work without the question.
- **Settings > Clear Saved Sign-ins...** signs out of every website. MiniBrowser closes, and deletes all cookies, website data and cache the next time it starts. Bookmarks, settings, downloaded files and the CLI sign-ins stay. If a remaining process still holds the files, MiniBrowser says so, does not start and tries again at the next start.

[한국어 사용 안내 · 웹 탭](docs/browser-ko.md)

## Controls and fixes

- Matching Windows line icons and a house-shaped Home button. The title bar includes the application name and version.
- New Tab follows the last tab as tabs open, close, or change title. On narrow windows, the tab strip scrolls while New Tab stays reachable.
- The Downloads button turns blue and shows the active count as soon as a download is accepted. Click it or press `Ctrl+J` for live progress, completion, cancellation, and failure details. Completed entries open their saved folder; the menu also opens the current downloads folder. Completion no longer interrupts browsing with a dialog. The menu keeps all active downloads and the last 20 finished downloads for the current session.
- The address field has an accessible label. Back/Forward reflect actual history; Reload switches to Stop while loading.
- `Ctrl+L` address, `Ctrl+T` new tab, `Ctrl+W` close tab, `Ctrl+Tab` / `Ctrl+Shift+Tab` switch tabs, `Ctrl+F` find, `Ctrl++` / `Ctrl+-` / `Ctrl+0` zoom, `Esc` stop loading, `Alt+Home` home.
- Persistent web profile and saved home page restored on startup; atomic settings saves report failures.
- Existing and concurrent same-name downloads are preserved. Popup pages are released on close; external application links from clicks or main-frame web redirects require confirmation.

The [0.2.0 review and validation notes](docs/review-2026-09-10.md) are historical; their remote-desktop integration was removed in 0.2.1.

## Project Layout

The native tab starts in `antigravity_tab.py`. The `agy_*.py` modules handle workspace state, Qt widgets, local files and Agent Client Protocol messages. Tests use a temporary project and a local stand-in for the CLI, so CI needs no account or access to a model.

- `mini_browser.py`: main source file
- `app_version.py`: the version shown in the window, sent to both CLIs and read by the build scripts and the release workflow
- `browser_instance.py`: profile lock and forwarding external launches to the running browser
- `MiniBrowser.spec`: PyInstaller spec file
- `assets\minibrowser.ico`: application and installer icon
- `tools\generate_icon.py`: regenerates `assets\minibrowser.ico` and preview PNG
- `build_installer.ps1`: rebuilds the app and creates `dist\MiniBrowserSetup.exe`
- `installer\MiniBrowser.iss`: native Inno Setup wizard, shortcuts, upgrades and uninstaller
- `tools\verify_installer.ps1`: isolated install, upgrade and uninstall validation
- `scripts\test-packaged-start.ps1`: starts the packaged program once and checks that it shows a page and closes cleanly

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
.\scripts\test-packaged-start.ps1 -App dist\MiniBrowser\MiniBrowser.exe
.venv\Scripts\python.exe -m unittest -v
.\tools\verify_installer.ps1 -ISCC "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
```

The installer is created at:

```text
dist\MiniBrowserSetup.exe
```

The same build creates `dist\MiniBrowser-0.9.0-portable.zip` and `dist\MiniBrowser\MiniBrowser.exe`. The default all-user folder is `%ProgramFiles%\MiniBrowser`. Installation and removal preserve `%LOCALAPPDATA%\MiniBrowser`, including browser settings, the Qt profile and each native tab's recent projects.

The verifier compiles the same installer with a unique test identity, installs in a temporary directory, checks the executable, registry and shortcut targets, confirms Chrome is absent, seeds an obsolete Chrome payload, upgrades to check its removal, then uninstalls. It also checks browser capabilities and quoted launch commands, removal of the test registration, and preservation of existing UserChoice associations. It leaves the actual MiniBrowser installation untouched. Installer logs remain in the reported temporary directory. GitHub Actions runs the unit tests and real Qt regression tests on Windows for every PR.

The start check runs the packaged `MiniBrowser.exe` with a temporary data folder and a local test page. It waits until the window title shows that page and this version, closes the window, and expects the program to end without an error and without an `error.log`. Your own profile and settings are not used, and a MiniBrowser that is already running is left alone.

To publish a release, change `app_version.py`, add `docs/release-notes/v<version>.md` and run the **Installer release** workflow with the tag `v<version>`. The first line of that file is the release title and the rest is the description. The workflow runs the tests, builds the program, starts it once and verifies the installer. Only then does it create the tag and the release. Clear **publish** to build and verify without releasing.

`-SkipAppBuild` can reuse a previously built application. Packaging rejects an old output folder containing `runtime`; rebuild normally to create a clean package.

## Installer 0.2.4

The destination page is shown on fresh installs and reinstalls, with a Browse button for another drive or folder. New all-user installs default to Windows Program Files. Existing install mode, selected path and user settings are preserved. Choosing the current-user mode keeps its per-user default and needs no administrator rights.

## Compatibility 0.2.5

Configures standard Chromium-compatible `Accept-Language` (derived from the OS locale), `User-Agent` (stripping the non-standard `QtWebEngine` token while keeping the real Chromium version), and `Sec-CH-UA` Client Hints on the browser profile to prevent false-positive WAF blocks on websites that reject missing language headers or embedded WebEngine tokens.

## Bookmarks and Fixes 0.2.6

- Adds bookmarks saved in `settings.json`: toggle the current page with the toolbar star button or `Ctrl+D`, open or manage saved pages from the `Bookmarks` menu and toggleable Bookmarks Bar (`Ctrl+Shift+B`, middle-click to open in a background tab, right-click to open in a new tab, rename, or delete).
- Opens `target="_blank"` and middle-clicked links in foreground/background tabs instead of `"Login"` popup windows, keeping popup windows for OAuth/dialog flows with real page titles.
- Closes owned popup and source windows when exiting the main window, enables copy-to-clipboard for web pages (keeping paste disabled), keeps long URLs scrolled to the domain start, and guards empty download filenames.

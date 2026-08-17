<p align="center">
  <a href="./README.md">中文</a> · <a href="./README.en.md"><b>English</b></a>
</p>

<p align="center">
  <img src="assets/deskpack.png" alt="DeskPack" width="96" />
</p>

<h1 align="center">DeskPack</h1>

<p align="center">
  Package and restore your Windows virtual-desktop workspace: application
  windows, folders, Office documents, VS Code workspaces, browser tabs, and
  Windows Terminal.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/DeskPack-0.1.2-1f6b4f" alt="DeskPack version" />
  <img src="https://img.shields.io/badge/extension-0.1.3-1f6b4f" alt="Browser extension version" />
  <img src="https://img.shields.io/badge/Windows-11-blue" alt="Windows 11" />
  <img src="https://img.shields.io/badge/Python-3.9-blue" alt="Python 3.9" />
  <img src="https://img.shields.io/badge/tests-50%20passed-brightgreen" alt="Tests" />
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="License" />
</p>

## About

When studying or working, we often create several Windows virtual desktops —
one per subject, assignment, or project — each with many applications, folders,
and web pages open. Keeping all of those windows and desktops around after a
phase ends wastes resources and distracts attention.

DeskPack saves the working state of the current (or all) virtual desktop(s)
into a local `.wspack` package, so you can safely close environments you no
longer need and restore them later with one click. Each package keeps the last
10 revisions, supports bundling file copies, relocating paths across machines,
and safety checks for imported packages.

- **Main app**: Python 3.9 + PySide6, portable (no install), Chinese UI, tray-resident
- **Browser extension**: Edge / Chrome Manifest V3, talks to the app via Native Messaging
- **Storage**: local, unencrypted ZIP; never stores cookies, passwords, or browser login data

## Key features

**Capture**

- Current desktop or all desktops; saves window positions, monitors, virtual desktops, Z-order, launch arguments, and recognizable resource paths
- Top-level visible windows are classified automatically: Explorer, Word/Excel/PowerPoint, VS Code, Windows Terminal, Edge/Chrome, and generic apps
- Browser tabs, order, active tab, pinned tabs, and tab groups per window
- Windows Terminal windows, tabs, profiles, PowerShell working directories, tab order, and the active tab
- Files are referenced by their original path by default; optionally bundle copies into the package (SHA-256 deduplicated)

**Restore**

- Prefers reusing already-open matching windows or tabs and only creates what is missing
- HiDPI-aware coordinate conversion so window placement stays accurate on scaled displays
- When a target virtual desktop no longer exists, DeskPack never degrades silently — it asks you to confirm
- Missing programs, files, and folders can be relocated one by one

**Safety**

- Unencrypted ZIP with atomic replacement and a `.bak` backup; the last 10 revisions are kept per package
- Rejects path traversal, absolute entries, symlinks, duplicate entries, abnormal compression ratios, and oversized content
- Imported packages are checked for high-risk launchers; trust records are bound to the package SHA-256, so modified packages must be re-confirmed before restore
- Every program is started with an explicit executable and argv list — never through a shell
- Single instance: launching again activates the existing window instead of starting a second instance and piling up tray icons
- The browser link uses a per-user named pipe only; no HTTP/WebSocket ports are opened

## Supported applications

| Type | Capabilities |
| --- | --- |
| Explorer | Captures and restores folder paths via Shell COM (tab grouping is not restored) |
| Word / Excel / PowerPoint | Binds documents to HWNDs via Office COM; saves real absolute paths and unsaved state |
| Windows Terminal | Captures windows, tabs, profiles, PowerShell directories, tab order, and the active tab; restores safely and repositions the window |
| VS Code | Captures launch arguments and recognizable folder/workspace paths |
| Edge / Chrome | Tabs, order, active/pinned tabs, tab groups, and window ownership; restore reuses already-open URLs |
| QQ and other generic apps | Saves the executable, arguments, working directory, and window position |

> JetBrains, WPS, EndNote, Obsidian, Anaconda/Jupyter, and WinSCP are not adapted
> yet; the latter four are candidates for the next batch.

## Quick start

### 1. Download and run (no install)

Download `DeskPack-<version>-portable-win64.zip` from
[Releases](https://github.com/DMPoolM/DeskPack/releases), extract it, and run
`DeskPack.exe` directly.

- Fully portable, no installation; the default package library lives at `%USERPROFILE%\Documents\DeskPack`
- The EXE is unsigned: if SmartScreen blocks the first run, click "More info" → "Run anyway"
- Closing the main window keeps the app in the system tray so the browser connection stays alive; launching again only activates the existing window

### 2. Install the browser extension (optional, required for browser tabs)

1. Open `edge://extensions` in Edge (or `chrome://extensions` in Chrome) and enable "Developer mode"
2. Choose "Load unpacked" and select `browser_extension` inside the extracted folder
3. Back in DeskPack, click the computer icon in the toolbar ("Register browser connection")
4. Reload the extension or restart the browser until DeskPack shows the browser as connected

Enable "Allow access to file URLs" in the extension's details page if you want
to save local pages or `file://` URLs.

### 3. Save and restore

1. Enter a package name, pick "Current virtual desktop" or "All virtual desktops", and write context notes
2. Click "Save only" or "Save and close", and exclude unwanted windows in the preview
3. To restore, select a package on the left and click Restore; follow the prompts for missing desktops and path relocation

> Building from source is covered in [Build & test](#build--test).

## Architecture

```text
PySide6 main app
  |-- Win32 / psutil: windows, processes, monitors, and positions
  |-- pyvda: query and move windows across existing virtual desktops
  |-- Shell/Office COM: resource semantics for Explorer and Office
  |-- Terminal state/settings: tabs, profiles, PowerShell directories, safe wt arguments
  |-- .wspack: manifest, revisions, notes, and optional attachments
  |
  `-- per-user named pipe
        `-- DeskPack Native Messaging Host
              `-- Edge / Chrome Manifest V3 extension
```

Key modules:

| File | Responsibility |
| --- | --- |
| `models.py` | Package, window, browser, and restore-report models |
| `package_io.py` | ZIP read/write, safety validation, revisions, and attachments |
| `platform_win.py` | Win32 windows, monitors, DPI, and coordinate handling |
| `virtual_desktops.py` | Virtual desktop queries, resolution, and window moves |
| `adapters.py` | Explorer, VS Code, and generic app recognition |
| `office_adapter.py` | Word/Excel/PowerPoint COM capture, matching, and reuse |
| `terminal_adapter.py` | Terminal state, profiles, settings, preflight, and safe command building |
| `capture.py` / `restore.py` | Capture and restore orchestration (per-item fault tolerance) |
| `native_messaging.py` | Native Messaging frames, host, and registry registration |
| `browser_bridge.py` | Named-pipe service and browser resource conversion |
| `tasks.py` | Background task wrapper that keeps the Qt main thread responsive |
| `ui.py` | Chinese main window, preview, package library, and tray |
| `browser_extension/background.js` | Tab, group, and browser window operations |

Package layout (schema v2, reads v1):

```text
manifest.json
context.md
revisions/<revision-id>.json
assets/<sha256>/<filename>
```

## Boundaries

- Never recreates virtual desktops that no longer exist; it asks you to restore onto the current desktop or cancel
- Does not save PDF page numbers, video playback progress, or in-app edit positions
- Terminal command lines, output, history, environment variables, and running tasks are not saved or restored
- Cookies, passwords, login tokens, incognito windows, and browser-internal pages are never saved
- Packages are unencrypted ZIP files — do not store secrets in context notes or bundled files

## Build & test

```powershell
python -m pytest -q -p no:cacheprovider
node --check browser_extension\background.js
.\build.ps1
```

`build.ps1` installs the locked dependencies, runs the tests, checks the
extension's JavaScript syntax, cleans the previous output, runs PyInstaller,
copies the browser extension, and runs a frozen `--self-test` (including an
offscreen UI smoke check). Pick a specific interpreter with
`-Python 'E:\Anaconda\envs\codeagent\python.exe'` or the `DESKPACK_PYTHON`
environment variable. Output:

```text
dist\DeskPack\
  DeskPack.exe
  browser_extension\
  _internal\
```

Development mode:

```powershell
pip install -e .
python -m deskpack
```

> The dev interpreter cannot be registered as the Native Messaging host; the
> browser connection must be registered from the built EXE.

The dependency lock is generated by `tools/make_lock.py` (pins the full
transitive closure, extras excluded), and the app icon is generated by
`tools/make_icon.py` into `assets\deskpack.ico`. The version number has a single
source of truth in `src/deskpack/__init__.py`.

## Roadmap

- Real-machine Edge extension capture tests, plus broader Chrome restore, close, and multi-profile tests
- Revision history selection and per-revision restore UI
- Clearer batch path-mapping rules for cross-machine restore
- Evaluate the next batch of tools: EndNote, Obsidian, Anaconda/Jupyter, WinSCP
- Deeper state: PDF page numbers, Office edit positions, current PowerPoint slide
- Installer, code signing, auto-update, and official extension distribution
- Automated integration tests for multi-monitor, mixed-DPI, desktop deletion, and multi-browser-window scenarios

## References

The following projects were consulted during research only; DeskPack is an
independent implementation:

- [PersistentWindows](https://github.com/kangyu-california/PersistentWindows) — window position restoration
- [Docksy](https://github.com/bozokopic/docksy) — application and browser workspace saving

## License

This project is open source under the [MIT License](LICENSE), copyright Fanze Meng.

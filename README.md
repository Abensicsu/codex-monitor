# Codex Monitor

A lightweight, local Windows dashboard for Codex chats. Keep the compact bar above your work and click a counter to expand straight into the matching chats.

![Compact Codex Monitor toolbar with activity counters and an exit button](docs/compact.png)

## Run on Windows

Install the Codex desktop app and Python 3.11 with Tk (included in the standard Windows Python installer). Open PowerShell in the cloned repository.

```powershell
python desktop.py
```

To create a **Codex Monitor** shortcut on your desktop, run `.\Install-Shortcut.ps1`. It uses `pythonw.exe` to launch without a console. If you move the clone, run the installer again. Both Python executables should be on your PATH.

## Using the monitor

- Click **Busy**, **Running**, **Finished**, or **Awaiting feedback** to filter by activity. Selecting another counter, including **Unread**, replaces the current selection. Click the active counter again to clear it. Project buttons, time ranges, and search narrow the list further.
- Double-click a chat to open it in Codex. With **Always on top** enabled, opening a chat also collapses the dashboard.
- Drag the dotted grip to move the window or an edge to resize. The **×** button saves the dimensions for full and compact views and exits the monitor.
- Select a chat to mark it as read or archive it through the installed Codex app-server. Archiving retains the transcript.

For a one-time terminal listing, run `python desktop.py --list`. For the optional local browser dashboard, run `python monitor.py` and open `http://127.0.0.1:47831/`. The native window uses neither a browser nor a background web service.

## Data and compatibility

The monitor reads the local Codex SQLite index and recent session logs under `CODEX_HOME` (normally `~/.codex`). It refreshes every five seconds and includes the latest 80 unarchived interactive chats plus older unread chats. Read receipts come from Codex. **Busy** means a recent tool call has no matching result in the scanned log. **Running** means other recent turn activity. After ten minutes without activity either can appear quiet. **Finished** refers to the latest turn.

The optional web dashboard serves chat titles and excerpts on loopback. The repository screenshot uses fictional data. No API key or third-party Python packages are required to run the monitor.

An unofficial community project, independent of OpenAI. Local Codex schemas, events, and app-server methods may change between releases. See [architecture](ARCHITECTURE.md) and the [MIT license](LICENSE).

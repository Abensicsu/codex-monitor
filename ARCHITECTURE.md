# Codex Monitor

Reviewed 2026-12-15 against 57bd34f and the project filter changes.

A per-user Windows activity dashboard built with Python 3.11 standard library and plain browser HTML, CSS and JavaScript. Start the web dashboard with `python monitor.py`. The shortcut created by `Install-Shortcut.ps1` launches `desktop.py` with pythonw. The native Tk window reads the same snapshot directly every five seconds and exits when closed. Run `python desktop.py --list` for a one-shot console listing. It reuses the listener on 127.0.0.1:47831. Closing the browser leaves the process available. Signing out ends it. To reload Python changes, stop this monitor.py process and launch again. Page changes take effect on browser reload.

## Data path

`monitor.py` queries the current Codex user's state_5.sqlite in read-only mode, resolves project names and reads the last 512 KiB of each selected session log. Project membership uses the database project name, explicit standalone and project assignments from the local Codex global state, then the closest registered project root. Unmatched chats share the Standalone group. The query selects the latest 80 unarchived interactive chats by index update time. Parsed tails are cached by path, size and modification time. All state belongs to Codex. The schema and event names are internal and may change with Codex releases.

`GET /api/chats` returns display metadata, inferred activity and a short excerpt. Native activity counters split recent activity into Busy (an unmatched tool call in the scanned tail) and Running (other recent activity). Waiting takes precedence. The ten-minute quiet threshold applies to both. Clicking a counter expands compact mode. Recent activity is evidence of a recently written active-turn log. An outstanding request_user_input call or accepted request_user_input_async prompt in the scanned tail marks a chat as awaiting feedback. A user message or turn boundary clears this inference. The feedback count is a filter in both dashboards and is mutually exclusive with the other status counters. Project, time and search still narrow the results. The native window restores the full dimensions, compact orientation, horizontal width and vertical height. Compact mode sizes the other axis to its controls. It saves the current view mode and window dimensions in %LOCALAPPDATA%/CodexMonitor/window.json on close. Unread is independent of activity. Each snapshot checks the Codex thread_read_receipts table for a nonempty first_unread_turn. The snapshot also includes older unread unarchived interactive chats. The count covers all such unread chats and selecting Unread clears the other status filters. Older schemas without read receipts report unread as unavailable. A task_complete record marks a finished turn. Long-running silent work, pending approvals and incomplete log tails can have ambiguous status. Filesystem times reflect writes on this machine.

`index.html` refreshes every five seconds, filters locally and builds Codex deep links. Only loopback clients with the expected Host header are served. No remote resources or package dependencies.

The native Archive selected chat action passes the chosen thread ID to the installed Codex app-server through its thread/archive request over stdio. The helper runs only for the archive operation. Mark as read sends thread/readState/update to the bundled desktop app-server with the revision shown by the snapshot. Dashboard database access stays read-only.

## Verification

Start with `python monitor.py --background` and fetch `/health`, `/` and `/api/chats` at the address above. Use the desktop shortcut for interactive startup. To move the folder, rerun the shortcut installer from the new location.

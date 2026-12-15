import json
import os
import re
import sqlite3
import sys
import time
import webbrowser
from contextlib import closing
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PureWindowsPath
from urllib.request import urlopen

PORT = 47831
URL = f"http://127.0.0.1:{PORT}"
HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
ROOT = Path(__file__).resolve().parent

@lru_cache(maxsize=160)
def read_tail(filename, stamp, size):
    phase, detail = "unknown", ""
    pending = {}
    tool_calls = set()
    with open(filename, "rb") as stream:
        stream.seek(max(0, size - 512 * 1024))
        if stream.tell():
            stream.readline()
        for line in stream:
            try:
                entry = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            payload = entry.get("payload") or {}
            kind = payload.get("type")
            if entry.get("type") == "event_msg":
                if kind in ("task_started", "user_message", "task_complete", "turn_aborted"):
                    pending.clear()
                    tool_calls.clear()
                if kind in ("task_started", "user_message"):
                    phase, detail = "recent", ""
                elif kind == "agent_message":
                    phase, detail = "recent", str(payload.get("message", ""))[:220]
                elif kind == "task_complete":
                    phase, detail = "finished", str(payload.get("last_agent_message") or detail)[:220]
                elif kind == "turn_aborted":
                    phase, detail = "stopped", "Turn interrupted"
            elif entry.get("type") == "response_item" and kind in (
                "function_call", "custom_tool_call", "function_call_output", "custom_tool_call_output"
            ):
                call_id = payload.get("call_id")
                name = (payload.get("name") or "").split(".")[-1]
                if call_id:
                    if kind.endswith("call"):
                        tool_calls.add(call_id)
                    else:
                        tool_calls.discard(call_id)
                if call_id and kind.endswith("call") and name in ("request_user_input", "request_user_input_async"):
                    pending[call_id] = name
                elif call_id in pending and kind.endswith("output"):
                    accepted = False
                    if pending[call_id] == "request_user_input_async":
                        try:
                            result = json.loads(payload.get("output") or "null")
                            accepted = isinstance(result, dict) and result.get("accepted") is True
                        except (TypeError, ValueError):
                            pass
                    if not accepted:
                        del pending[call_id]
                phase = "recent"
                if kind.endswith("call") and not detail:
                    detail = "Using " + str(payload.get("name") or "a tool").split(".")[-1]
    if pending:
        return "waiting", "Codex requested your input"
    if phase == "recent" and tool_calls:
        return "busy", detail
    return phase, detail

def workspace_path(value):
    return PureWindowsPath(value.removeprefix("\\\\?\\"))


@lru_cache(maxsize=1)
def project_overrides(path, stamp):
    state = json.loads(path.read_text(encoding="utf8"))
    projects = state.get("local-projects", {})
    assigned = {}
    for ident, assignment in state.get("thread-project-assignments", {}).items():
        project = projects.get(assignment.get("projectId"))
        if project and project.get("name"):
            assigned[ident] = project["name"]
    return assigned, set(state.get("projectless-thread-ids", []))


def resolve_project(ident, name, cwd, roots, assigned, standalone):
    if name:
        return name
    if ident in standalone:
        return None
    if ident in assigned:
        return assigned[ident]
    if cwd:
        folder = workspace_path(cwd)
        for candidate in (folder, *folder.parents):
            if candidate in roots:
                return roots[candidate]
            # Codex creates individual scratch folders under Documents/Codex/YYYY-MM-DD.
            # Stop before a broad parent workspace can absorb those chats.
            if (candidate.parent.name.casefold() == "codex"
                    and re.fullmatch(r"\d{4}-\d{2}-\d{2}", candidate.name)):
                break
    return None


def snapshot():
    with closing(sqlite3.connect((HOME / "state_5.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        roots = {}
        if db.execute("PRAGMA table_info(project_roots)").fetchone():
            for path, name in db.execute("SELECT path, name FROM project_roots JOIN projects ON projects.id=project_id"):
                if path and name:
                    roots[workspace_path(path)] = name
        receipt_columns = {column[1] for column in db.execute("PRAGMA table_info(thread_read_receipts)")}
        supports_unread = {"thread_id", "first_unread_turn"} <= receipt_columns
        receipt_join = "LEFT JOIN thread_read_receipts r ON r.thread_id=t.id" if supports_unread else ""
        unread_expr = "coalesce(r.first_unread_turn, '') <> ''" if supports_unread else "NULL"
        revision_expr = "r.revision" if supports_unread and "revision" in receipt_columns else "NULL"
        extra_unread = ("UNION SELECT thread_id FROM thread_read_receipts WHERE length(first_unread_turn)>0"
                        if supports_unread else "")
        rows = db.execute(f"""
            WITH recent AS (
                SELECT id FROM threads WHERE archived=0 AND source IN ('cli','vscode','appServer')
                ORDER BY updated_at DESC, id LIMIT 80
            ), included AS (SELECT id FROM recent {extra_unread})
            SELECT t.id, coalesce(nullif(t.name,''), t.title), coalesce(p.name,''), t.cwd,
                   t.rollout_path, t.updated_at, {unread_expr}, {revision_expr}
            FROM included JOIN threads t ON t.id=included.id LEFT JOIN projects p ON p.id=t.project_id
            {receipt_join}
            WHERE t.archived=0 AND t.source IN ('cli','vscode','appServer')
            ORDER BY t.updated_at DESC
        """).fetchall()
    state_file = HOME / ".codex-global-state.json"
    try:
        assigned, standalone = project_overrides(state_file, state_file.stat().st_mtime_ns)
    except (OSError, ValueError, AttributeError, TypeError):
        assigned, standalone = {}, set()
    cards = []
    for ident, title, project, cwd, filename, updated, unread, revision in rows:
        try:
            stat = Path(filename).stat()
            phase, detail = read_tail(filename, stat.st_mtime_ns, stat.st_size)
            updated = stat.st_mtime
        except (OSError, TypeError):
            phase, detail = "unknown", ""
        if phase in ("recent", "busy") and time.time() - updated > 600:
            phase = "quiet"
        name = resolve_project(ident, project, cwd, roots, assigned, standalone)
        cards.append(dict(id=ident, title=(title or "Untitled chat")[:140],
                          project=name or "Standalone", standalone=name is None,
                          phase=phase, detail=detail, updated=updated, read_revision=revision, unread=None if unread is None else bool(unread)))
    return sorted(cards, key=lambda card: card["updated"], reverse=True)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            self.send_error(403)
            return
        try:
            if self.path == "/":
                body, mime = (ROOT / "index.html").read_bytes(), "text/html"
            elif self.path == "/api/chats":
                body, mime = json.dumps(snapshot()).encode(), "application/json"
            elif self.path == "/health":
                body, mime = b"codex-monitor-v1", "text/plain"
            else:
                self.send_error(404)
                return
        except (OSError, sqlite3.Error, ValueError):
            self.send_error(503, "Codex activity data unavailable")
            return
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

def main():
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        with urlopen(URL + "/health", timeout=2) as response:
            if response.read(32) != b"codex-monitor-v1":
                raise RuntimeError(f"Port {PORT} is in use")
        if "--background" not in sys.argv:
            webbrowser.open(URL)
        return
    with server:
        if "--background" not in sys.argv:
            webbrowser.open(URL)
        server.serve_forever()

if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        if "--background" in sys.argv:
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(error), "Codex Monitor", 16)

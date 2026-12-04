import json
import os
import shutil
import subprocess
from pathlib import Path
from threading import Timer


def archive_chat(thread_id):
    _codex_request("thread/archive", {"threadId": thread_id})


def mark_chat_read(thread_id, revision):
    result = _codex_request("thread/readState/update", {
        "threadId": thread_id, "operation": {"type": "read"}, "expectedRevision": revision
    }, desktop_protocol=True)
    if result["readState"]["firstUnread"] is not None:
        raise RuntimeError("Read state changed. Refresh and select the chat again.")


def _codex_request(method, params, desktop_protocol=False):
    exe = shutil.which("codex.exe")
    if desktop_protocol:
        package = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "(Get-AppxPackage -Name OpenAI.Codex).InstallLocation"],
            text=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW
        ).strip()
        bundled = Path(package) / "app/resources/codex.exe"
        if package and bundled.is_file():
            exe = str(bundled)
    if not exe:
        installed = Path(os.environ["LOCALAPPDATA"]) / "Programs/OpenAI/Codex/bin/codex.exe"
        if not installed.is_file():
            raise RuntimeError("Codex executable could not be found.")
        exe = str(installed)
    with subprocess.Popen(
        [exe, "app-server", "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW
    ) as server:
        timeout = Timer(25, server.kill)
        timeout.start()

        def send(message):
            server.stdin.write(json.dumps(message) + "\n")
            server.stdin.flush()

        def request(ident, method, params):
            send({"id": ident, "method": method, "params": params})
            for line in server.stdout:
                reply = json.loads(line)
                if reply.get("id") != ident or "method" in reply:
                    continue
                if "error" in reply:
                    raise RuntimeError(reply["error"]["message"])
                if "result" in reply:
                    return reply["result"]
            raise RuntimeError("Codex closed the connection before confirming the request.")

        try:
            request(1, "initialize", {"clientInfo": {"name": "codex_monitor", "version": "1"}, "capabilities": {"experimentalApi": desktop_protocol}})
            send({"method": "initialized"})
            return request(2, method, params)
        finally:
            timeout.cancel()
            server.stdin.close()
            try:
                server.wait(timeout=2)
            except subprocess.TimeoutExpired:
                server.kill()

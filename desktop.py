import argparse
import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from time import time
from urllib.parse import quote

from codex_archive import archive_chat, mark_chat_read
from monitor import snapshot

WINDOWS = {"Any time": 0, "Last 10 minutes": 600, "Last hour": 3600,
           "Last 24 hours": 86400, "Last 7 days": 604800}
STATES = {"busy": "Busy · tool call", "recent": "Running", "quiet": "Quiet", "stopped": "Interrupted",
          "waiting": "Awaiting feedback", "finished": "Finished", "unknown": "Unknown"}


def matching(rows, project, interval, search):
    cutoff = time() - WINDOWS[interval] if WINDOWS[interval] else 0
    term = search.strip().casefold()
    return [row for row in rows if (project is None or row["project"] == project)
            and row["updated"] >= cutoff and term in
            " ".join(row[key] for key in ("title", "project", "detail")).casefold()]


def columns(row):
    stamp = datetime.fromtimestamp(row["updated"]).strftime("%Y-%m-%d %H:%M")
    title = " ".join(row["title"].split())
    if row.get("unread"):
        title = "● " + title
    return stamp, STATES.get(row["phase"], "Unknown"), " ".join(row["project"].split()), title


def desktop():
    import tkinter as tk
    from tkinter import font, messagebox, ttk

    root = tk.Tk()
    root.title("Codex Monitor")
    for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont"):
        face = font.nametofont(name)
        size = face.cget("size")
        face.configure(size=size + (2 if size >= 0 else -2))
    style = ttk.Style(root)
    style.configure("Treeview", font="TkDefaultFont",
                    rowheight=font.nametofont("TkDefaultFont").metrics("linespace") + 10)
    style.configure("Treeview.Heading", font="TkHeadingFont")
    settings_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "CodexMonitor"
    settings_file = settings_dir / "window.json"
    try:
        sizes = json.loads(settings_file.read_text(encoding="utf8"))
    except (OSError, ValueError):
        sizes = {}
    if not isinstance(sizes, dict):
        sizes = {}

    def restore_size(mode, minimum, default):
        size = sizes.get(mode)
        if not (isinstance(size, list) and len(size) == 2 and
                all(type(value) is int and 0 < value < 32768 for value in size)):
            size = default
        width, height = (max(low, value) for low, value in zip(minimum, size))
        if mode == "compact":
            height = minimum[1]
        root.minsize(*minimum)
        root.geometry(f"{width}x{height}")

    root.resizable(True, True)
    restore_size("full", (680, 360), (1080, 590))
    toolbar = ttk.Frame(root, padding=(12, 6))
    toolbar.pack(fill="x")
    compact = tk.BooleanVar()
    # Store the pin separately so closing an older window cannot undo a later toggle.
    pin_file = settings_dir / "always-on-top.json"
    try:
        saved_pin = json.loads(pin_file.read_text(encoding="utf8")) is True
    except (OSError, ValueError):
        saved_pin = False
    pinned = tk.BooleanVar(value=saved_pin)
    root.attributes("-topmost", saved_pin)

    def change_pin():
        enabled = pinned.get()
        root.attributes("-topmost", enabled)
        try:
            settings_dir.mkdir(parents=True, exist_ok=True)
            tmp = settings_dir / f"always-on-top-{os.getpid()}.tmp"
            tmp.write_text(json.dumps(enabled), encoding="utf8")
            tmp.replace(pin_file)
        except OSError as error:
            messagebox.showwarning("Always on top", f"Could not save this setting for next time.\n{error}", parent=root)

    active_counter = None
    palette = {
        "busy": ("Busy", "#fff0dd", "#854800"),
        "recent": ("Running", "#def2e9", "#195d48"),
        "finished": ("Finished", "#e7eafb", "#404e83"),
        "waiting": ("Awaiting feedback", "#ffedbf", "#694710"),
        "unread": ("Unread", "#dfeefa", "#21597b"),
    }
    counter_buttons = {}

    def remember_size(mode):
        if root.state() == "normal":
            sizes[mode] = [root.winfo_width(), root.winfo_height()]

    def close_window():
        remember_size("compact" if compact.get() else "full")
        try:
            settings_dir.mkdir(parents=True, exist_ok=True)
            tmp = settings_dir / f"window-{os.getpid()}.tmp"
            tmp.write_text(json.dumps(sizes), encoding="utf8")
            tmp.replace(settings_file)
        except OSError:
            pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close_window)
    expanded_state = "normal"

    def toggle_compact():
        nonlocal expanded_state
        compact_button.configure(text="▾  Expand" if compact.get() else "▴  Compact")
        if compact.get():
            remember_size("full")
            expanded_state = root.state()
            root.state("normal")
            frame.pack_forget()
            toolbar.configure(padding=(8, 2))
            for button in counter_buttons.values():
                button.configure(pady=1)
            toolbar.update_idletasks()
            minimum = (controls.winfo_reqwidth() + counters.winfo_reqwidth() + exit_button.winfo_reqwidth() + 32,
                       max(controls.winfo_reqheight(), counters.winfo_reqheight(), exit_button.winfo_reqheight()) + 4)
            restore_size("compact", minimum, minimum)
        else:
            remember_size("compact")
            toolbar.configure(padding=(12, 6))
            for button in counter_buttons.values():
                button.configure(pady=4)
            root.state("normal")
            frame.pack(fill="both", expand=True)
            restore_size("full", (680, 360), (1080, 590))
            if expanded_state == "zoomed":
                root.state("zoomed")

    def change_mode():
        compact.set(not compact.get())
        toggle_compact()

    def select_counter(key):
        nonlocal active_counter
        active_counter = None if active_counter == key else key
        if compact.get():
            change_mode()
        draw()

    controls = ttk.Frame(toolbar)
    controls.grid(row=0, column=0, sticky="w")
    toolbar.columnconfigure(1, weight=1)
    grip = ttk.Label(controls, text="⠿", cursor="fleur", padding=(1, 2, 6, 2))
    grip.pack(side="left")
    from ctypes import windll, wintypes

    user32 = windll.user32

    def window_handle():
        # Tk draws in a child HWND. The surrounding top-level owns the caption.
        return wintypes.HWND(int(root.wm_frame(), 16))

    def hide_caption():
        handle = window_handle()
        style = user32.GetWindowLongW(handle, -16)
        caption = 0x00C00000  # WS_CAPTION
        if style & caption:
            user32.SetWindowLongW(handle, -16, style & ~caption)
            # Refresh the non-client frame, keeping position, size and z-order.
            user32.SetWindowPos(handle, None, 0, 0, 0, 0, 0x0037)

    def move_window(event):
        user32.ReleaseCapture()
        point = (event.x_root & 0xffff) | ((event.y_root & 0xffff) << 16)
        user32.PostMessageW(window_handle(), 0x00A1, 2, point)  # WM_NCLBUTTONDOWN, HTCAPTION

    grip.bind("<ButtonPress-1>", move_window)
    root.bind("<Map>", lambda event: root.after_idle(hide_caption) if event.widget is root else None)
    compact_button = ttk.Button(controls, text="▴  Compact", command=change_mode)
    compact_button.pack(side="left")
    for surface in (controls, toolbar):
        surface.bind("<Double-1>", lambda _: change_mode())
    ttk.Checkbutton(controls, text="Always on top", variable=pinned,
                    command=change_pin).pack(side="left", padx=12)
    counters = ttk.Frame(toolbar)
    counters.grid(row=0, column=1, sticky="ew")
    for key, (label, tint, ink) in palette.items():
        button = tk.Button(counters, text=label, fg=ink, bg=tint, activebackground=ink,
                           activeforeground="white", relief="flat", borderwidth=1,
                           padx=8, pady=4, cursor="hand2", command=lambda key=key: select_counter(key))
        button.pack(side="left", fill="x", expand=True, padx=(0, 3))
        counter_buttons[key] = button
    exit_button = tk.Button(toolbar, name="exit", text="×", command=close_window,
                            font="TkHeadingFont", width=2, relief="flat", borderwidth=0,
                            cursor="hand2", activebackground="#a83535", activeforeground="white")
    exit_button.grid(row=0, column=2, sticky="ne", padx=(4, 0))
    wrapped = False

    def fit_toolbar(event):
        nonlocal wrapped
        required = controls.winfo_reqwidth() + counters.winfo_reqwidth() + exit_button.winfo_reqwidth() + 30
        narrow = event.width < required
        if narrow != wrapped:
            wrapped = narrow
            counters.grid(row=int(narrow), column=0 if narrow else 1,
                          columnspan=3 if narrow else 1, sticky="ew", pady=(3 if narrow else 0, 0))

    toolbar.bind("<Configure>", fit_toolbar)
    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    frame.rowconfigure(3, weight=1)
    root.minsize(680, 360)
    search = tk.StringVar()
    ttk.Label(frame, text="Search chats").grid(row=0, column=0, sticky="w")
    entry = ttk.Entry(frame, textvariable=search)
    entry.grid(row=0, column=1, sticky="ew", ipady=3)
    times = ttk.Frame(frame)
    times.grid(row=1, column=0, columnspan=3, sticky="w", pady=10)
    interval = "Any time"
    project = None

    def filter_button(parent, label, action):
        return tk.Button(parent, text=label, command=action, anchor="w", padx=9,
                         pady=5, relief="flat", cursor="hand2", highlightthickness=1)

    def highlight(button, active):
        button.configure(bg="#216457" if active else "#e4ebe8",
                         fg="white" if active else "#243c35",
                         activebackground="#c5dfd7", activeforeground="#17372e")

    def choose_time(value):
        nonlocal interval
        interval = value
        draw()

    def choose_project(value):
        nonlocal project
        project = value
        draw()

    time_buttons = {}
    for name in WINDOWS:
        button = filter_button(times, name, lambda value=name: choose_time(value))
        button.pack(side="left", padx=(0, 4))
        time_buttons[name] = button
    ttk.Label(frame, text="Projects").grid(row=2, column=0, sticky="w", pady=(0, 5))
    sidebar = ttk.Frame(frame)
    sidebar.grid(row=3, column=0, sticky="ns", padx=(0, 10))
    canvas = tk.Canvas(sidebar, width=180, highlightthickness=0)
    project_scroll = ttk.Scrollbar(sidebar, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=project_scroll.set)
    project_scroll.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    projects = ttk.Frame(canvas)
    panel = canvas.create_window(0, 0, anchor="nw", window=projects)
    projects.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(panel, width=event.width))
    project_buttons = {}

    headings = ("Updated", "Activity", "Project", "Chat")
    tree = ttk.Treeview(frame, columns=headings, show="headings", selectmode="browse")
    for label, width in zip(headings, (156, 160, 165, 450)):
        tree.heading(label, text=label, anchor="w")
        tree.column(label, width=width, minwidth=60, stretch=(label == "Chat"))
    for key, (_, tint, ink) in palette.items():
        if key != "unread":
            tree.tag_configure(key, background=tint, foreground=ink)
    tree.grid(row=3, column=1, sticky="nsew")
    scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    scroll.grid(row=3, column=2, sticky="ns")
    tree.configure(yscrollcommand=scroll.set)
    status = tk.StringVar(value="Loading chats…")
    ttk.Label(frame, textvariable=status).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))
    ttk.Sizegrip(frame).grid(row=4, column=2, sticky="se")
    rows = []

    def draw(*_):
        nonlocal project, active_counter
        totals = Counter(row["phase"] for row in rows)
        totals["unread"] = sum(row.get("unread") is True for row in rows)
        receipt_available = not rows or any(row.get("unread") is not None for row in rows)
        if not receipt_available and active_counter == "unread":
            active_counter = None
        for key, (label, tint, ink) in palette.items():
            selected_filter = active_counter == key
            available = key != "unread" or receipt_available
            count = totals[key] if available else "—"
            counter_buttons[key].configure(text=f"{label}  {count}", bg=ink if selected_filter else tint,
                                           fg="white" if selected_filter else ink,
                                           relief="sunken" if selected_filter else "flat",
                                           state="normal" if available else "disabled")
        selected = tree.selection()
        offset = tree.yview()[0]
        matches = matching(rows, None, interval, search.get())
        if active_counter == "unread":
            matches = [row for row in matches if row.get("unread")]
        elif active_counter:
            matches = [row for row in matches if row["phase"] == active_counter]
        counts = Counter(row["project"] for row in matches)
        if project not in counts:
            project = None
        options = [None, *sorted(counts, key=str.casefold)]
        for value in project_buttons.keys() - set(options):
            project_buttons.pop(value).destroy()
        for position, value in enumerate(options):
            if value not in project_buttons:
                button = filter_button(projects, "", lambda key=value: choose_project(key))
                button.bind("<MouseWheel>", lambda event: canvas.yview_scroll(-int(event.delta / 120), "units"))
                button.configure(wraplength=155, justify="left")
                project_buttons[value] = button
            button = project_buttons[value]
            label = "All projects" if value is None else value
            count = len(matches) if value is None else counts[value]
            button.configure(text=f"{label}  ({count})")
            button.grid(row=position, column=0, sticky="ew", pady=(0, 3))
            highlight(button, value == project)
        projects.columnconfigure(0, weight=1)
        for name, button in time_buttons.items():
            highlight(button, name == interval)
        visible = [row for row in matches if project is None or row["project"] == project]
        tree.delete(*tree.get_children())
        for row in visible:
            tree.insert("", "end", iid=row["id"], values=columns(row), tags=(row["phase"],))
        if selected and tree.exists(selected[0]):
            tree.selection_set(selected[0])
            tree.focus(selected[0])
        tree.yview_moveto(offset)
        status.set(f"{len(visible)} of {len(rows)} chats · Double-click a chat or press Enter to open")

    def open_chat(ident):
        if ident:
            os.startfile("codex://threads/" + quote(ident, safe=""))
            if pinned.get() and not compact.get():
                compact_button.invoke()

    action_pending = False

    def update_action_buttons(*_):
        selection = tree.selection()
        row = next((item for item in rows if item["id"] in selection), {})
        enabled = bool(selection) and not action_pending
        read_button.state(["!disabled"] if enabled and row.get("unread") and row.get("read_revision") else ["disabled"])
        archive_button.state(["!disabled"] if enabled else ["disabled"])

    def act_on_selected(archive):
        nonlocal action_pending
        selection = tree.selection()
        if not selection or action_pending:
            return
        ident = selection[0]
        title = tree.set(ident, "Chat")
        if archive and not messagebox.askyesno("Archive chat", f"Archive “{title}” in Codex?", parent=root):
            return
        row = next((item for item in rows if item["id"] == ident), {})
        revision = row.get("read_revision")
        if not archive and not (row.get("unread") and revision):
            return
        action_pending = True
        update_action_buttons()
        future = pool.submit(archive_chat, ident) if archive else pool.submit(mark_chat_read, ident, revision)

        def finish():
            nonlocal action_pending
            if not future.done():
                root.after(100, finish)
                return
            action_pending = False
            try:
                future.result()
                if archive:
                    rows[:] = [item for item in rows if item["id"] != ident]
                else:
                    for item in rows:
                        if item["id"] == ident and item.get("read_revision") == revision:
                            item["unread"] = False
                draw()
            except Exception as error:
                messagebox.showerror("Archive chat" if archive else "Mark as read", str(error), parent=root)
            update_action_buttons()

        finish()

    actions = ttk.Frame(frame)
    actions.grid(row=2, column=1, sticky="e", pady=(0, 5))
    read_button = ttk.Button(actions, text="Mark as read", command=lambda: act_on_selected(False))
    read_button.pack(side="left", padx=(0, 6))
    archive_button = ttk.Button(actions, text="Archive selected chat", command=lambda: act_on_selected(True))
    archive_button.pack(side="left")
    tree.bind("<<TreeviewSelect>>", update_action_buttons)
    update_action_buttons()
    tree.bind("<Double-1>", lambda e: open_chat(tree.identify_row(e.y)) if tree.identify_region(e.x, e.y) == "cell" else None)
    tree.bind("<Return>", lambda _: open_chat(tree.focus()))
    draw()
    search.trace_add("write", draw)
    entry.focus_set()

    with ThreadPoolExecutor(max_workers=1) as pool:
        def refresh():
            future = pool.submit(snapshot)

            def receive():
                if not future.done():
                    root.after(100, receive)
                    return
                try:
                    rows[:] = future.result()
                    root.title("Codex Monitor")
                    draw()
                    update_action_buttons()
                except Exception as error:
                    root.title("Codex Monitor · Refresh failed")
                    status.set(f"Refresh failed · {error}")
                root.after(5000, refresh)

            receive()

        refresh()
        root.after_idle(hide_caption)
        root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Codex Monitor")
    parser.add_argument("--list", action="store_true", help="Print chats to the console and exit")
    args = parser.parse_args()
    if args.list:
        import sys
        sys.stdout.reconfigure(errors="replace")
        print("Updated           Activity         Project / Chat")
        for chat in snapshot():
            stamp, state, project, title = columns(chat)
            print(f"{stamp}  {state:15}  {project} / {title}")
    else:
        desktop()

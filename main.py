"""
To-Do Widget - a good-looking, transparent, always-on-top daily to-do list for Windows.
Single file, Python 3 only, no pip installs.

Run:    python todo_widget.py        (or pythonw todo_widget.py for no console window)
Hotkey: Ctrl+Alt+H  -> hide / show the widget from anywhere
        click the arrow (top-left) to fold it into a slim strip
        drag the corner or use the square button to resize
        mouse wheel over the list scrolls when you have many tasks
Data:   C:\\Users\\<you>\\todo_widget_data.json   (a new file - your old habit data is untouched)

How it works:
  - Press the + button and type a task, press Enter to add it. Keep typing to add more.
  - Click a task to tick it off. Click again to un-tick.
  - Tasks you did not finish carry over to the next day automatically.
  - Use the arrows (‹ ›) to look at other days. You can plan tomorrow, but only
    tick tasks off on today (or look back at past days).
  - Right click a task: edit, move to tomorrow, delete.
"""
import json
import os
import sys
import threading
import time
import tkinter as tk
import uuid
from datetime import date, timedelta
from tkinter import messagebox

DATA = os.path.join(os.path.expanduser("~"), "todo_widget_data.json")

KEY = "#010203"        # this colour is made fully see-through (gives us rounded corners)
PAD = 12               # space between the window edge and the card
ROW_W, ROW_H = 336, 54
MAX_ROWS = 7           # more tasks than this? the list scrolls with the mouse wheel

THEMES = {
    "Dark":     dict(card="#13161b", row="#1b1f26", hover="#252a33", fg="#f3f5f7", dim="#8b93a0",
                     track="#2c323c", border="#2a303a", btn="#0b0f14"),
    "Midnight": dict(card="#0b1020", row="#131a2e", hover="#1c2542", fg="#eaf0ff", dim="#7f8db3",
                     track="#25315a", border="#1f2a4d", btn="#060a16"),
    "Light":    dict(card="#f5f6f8", row="#ffffff", hover="#e9ecf1", fg="#1b1f24", dim="#6b7480",
                     track="#d9dde4", border="#d3d8df", btn="#ffffff"),
}
ACCENTS = {
    "Green": "#34d399", "Blue": "#60a5fa", "Purple": "#a78bfa",
    "Orange": "#fb923c", "Pink": "#f472b6", "Yellow": "#facc15",
}


# ============================================================ data
def load():
    try:
        with open(DATA, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    # each task: {"id", "name", "date": "2026-12-20" (planned day), "done_on": None or "2026-12-20"}
    d.setdefault("tasks", [])
    d.setdefault("alpha", 0.92)
    d.setdefault("theme", "Dark")
    d.setdefault("accent", "Green")
    d.setdefault("collapsed", False)
    d.setdefault("scale", 1.0)
    d.setdefault("x", None)
    d.setdefault("y", None)
    if d["theme"] not in THEMES:
        d["theme"] = "Dark"
    if d["accent"] not in ACCENTS:
        d["accent"] = "Green"
    return d


# ============================================================ drawing helpers
def round_rect(c, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


def draw_ring(c, cx, cy, r, frac, width, track, color, text, fg, font):
    c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=track, width=width)
    if frac > 0:
        c.create_arc(cx - r, cy - r, cx + r, cy + r, start=90, extent=-359.9 * min(frac, 1),
                     style="arc", outline=color, width=width)
    c.create_text(cx, cy, text=text, fill=fg, font=font)


def shorten(text, n):
    return text if len(text) <= n else text[: n - 1] + "…"


# ============================================================ app
class TodoWidget:
    def __init__(self):
        self.d = load()
        self.view = date.today()
        self.offset = 0                     # scroll position of the task list
        self.collapsed = bool(self.d["collapsed"])
        self.scale = min(2.4, max(0.7, float(self.d["scale"])))
        self.fitted = False                 # True while "fit to screen" is on
        self._restore = None
        self._resizing = False
        self.hotkey_pressed = False

        r = self.root = tk.Tk()
        r.title("To-Do Widget")
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-alpha", self.d["alpha"])
        r.configure(bg=KEY)
        try:
            r.attributes("-transparentcolor", KEY)   # Windows: makes the corners see-through
        except tk.TclError:
            pass

        self.shell = tk.Canvas(r, bg=KEY, highlightthickness=0)
        self.shell.pack()
        self.card = tk.Frame(self.shell, bg=self.T["card"])
        self.pad = self.px(PAD)
        self.win_id = self.shell.create_window(self.pad, self.pad, window=self.card, anchor="nw")
        self.card.bind("<Configure>", self._fit)
        self._moved = False
        self._pressed = False      # a click only counts if it STARTED on the folded strip
        self._last_toggle = 0.0
        self.shell.bind("<Button-1>", self._bubble_press)
        self.shell.bind("<B1-Motion>", self._bubble_move)
        self.shell.bind("<ButtonRelease-1>", self._bubble_release)
        self.shell.bind("<Button-3>", lambda e: self.main_menu(e) if self.collapsed else None)
        r.bind_all("<MouseWheel>", self._wheel)

        x = self.d["x"] if self.d["x"] is not None else r.winfo_screenwidth() - ROW_W - 80
        y = self.d["y"] if self.d["y"] is not None else 60
        r.geometry(f"+{x}+{y}")

    # ---------- size helpers ----------
    def px(self, n):
        return int(round(n * self.scale))

    def fnt(self, size, style="normal"):
        return ("Segoe UI", max(6, int(round(size * self.scale))), style)

    # ---------- properties ----------
    @property
    def T(self):
        return THEMES[self.d["theme"]]

    @property
    def acc(self):
        return ACCENTS[self.d["accent"]]

    def run(self):
        self.render()
        if sys.platform == "win32":
            threading.Thread(target=self._hotkey_thread, daemon=True).start()
        self._poll()
        self.root.mainloop()

    # ---------- storage ----------
    def save(self):
        with open(DATA, "w", encoding="utf-8") as f:
            json.dump(self.d, f, indent=2)

    # ---------- task logic ----------
    def tasks_on(self, day):
        """Tasks shown for a day.
        - done tasks show on the day they were completed
        - unfinished tasks show on their planned day
        - on TODAY, unfinished tasks from earlier days carry over and show too
        Unfinished ones come first, finished ones sink to the bottom."""
        iso, today_iso = day.isoformat(), date.today().isoformat()
        out = []
        for t in self.d["tasks"]:
            if t["done_on"] is not None:
                if t["done_on"] == iso:
                    out.append(t)
            elif t["date"] == iso or (iso == today_iso and t["date"] < today_iso):
                out.append(t)
        out.sort(key=lambda t: (t["done_on"] is not None, t["date"]))
        return out

    def is_done(self, t):
        return t["done_on"] is not None

    def done_count_on(self, day):
        iso = day.isoformat()
        return sum(1 for t in self.d["tasks"] if t["done_on"] == iso)

    # ---------- hotkey ----------
    def _hotkey_thread(self):
        import ctypes
        import ctypes.wintypes
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, 0x1 | 0x2, 0x48):   # Ctrl+Alt+H
            return
        msg = ctypes.wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:
                self.hotkey_pressed = True

    def _poll(self):
        if self.hotkey_pressed:
            self.hotkey_pressed = False
            if self.root.state() == "withdrawn":
                self.root.deiconify()
                self.root.attributes("-topmost", True)
            else:
                self.root.withdraw()
        self.root.after(150, self._poll)

    def _wheel(self, e):
        """Mouse wheel scrolls the task list (only when the main widget is under the mouse)."""
        if self.collapsed:
            return
        try:
            if e.widget.winfo_toplevel() is not self.root:
                return
        except Exception:
            return
        total = len(self.tasks_on(self.view))
        top = max(0, total - MAX_ROWS)
        new = min(top, max(0, self.offset + (-1 if e.delta > 0 else 1)))
        if new != self.offset:
            self.offset = new
            self.render()

    # ---------- window shape ----------
    def _fit(self, _e=None):
        """Resize the see-through shell and paint the rounded card behind the frame."""
        if self.collapsed:
            return
        w, h = self.card.winfo_reqwidth(), self.card.winfo_reqheight()
        W, H = w + 2 * self.pad, h + 2 * self.pad
        self.shell.config(width=W, height=H)
        self.shell.delete("bg")
        round_rect(self.shell, 2, 2, W - 2, H - 2, self.px(22), fill=self.T["card"],
                   outline=self.T["border"], tags="bg")
        self.shell.tag_lower("bg")
        # little triangle in the bottom-right corner: drag it to resize the widget
        self.shell.delete("grip")
        self.shell.create_text(W - self.px(17), H - self.px(15), text="◢", fill=self.T["dim"],
                               font=self.fnt(9), tags="grip")
        grip_cursor = "size_nw_se" if sys.platform == "win32" else "bottom_right_corner"
        self.shell.tag_bind("grip", "<Enter>", lambda e: self.shell.config(cursor=grip_cursor))
        self.shell.tag_bind("grip", "<Leave>", lambda e: self.shell.config(cursor=""))
        self.shell.tag_bind("grip", "<Button-1>", self._grip_press)

    # ---------- resizing ----------
    def _grip_press(self, e):
        if self.collapsed:
            return
        self._resizing = True
        self._rx0, self._rscale0 = e.x_root, self.scale
        self._rw0 = max(self.shell.winfo_width(), 1)

    def _grip_move(self, e):
        new = self._rscale0 * (self._rw0 + e.x_root - self._rx0) / self._rw0
        new = round(min(2.4, max(0.7, new)), 2)
        if abs(new - self.scale) >= 0.02:
            self.scale = new
            self.fitted = False
            self.render()

    def _grip_release(self):
        self._resizing = False
        self.d["scale"] = self.scale
        self.save()

    def set_scale(self, value):
        self.scale = value
        self.fitted = False
        self.d["scale"] = value
        self.save()
        self.render()

    def toggle_fit(self):
        """Maximise: scale the widget up so it fills the screen height. Click again to restore."""
        if self.fitted:
            self.scale, x, y = self._restore
            self.fitted = False
            self.render()
            self.root.geometry(f"+{x}+{y}")
            return
        self._restore = (self.scale, self.root.winfo_x(), self.root.winfo_y())
        self.fitted = True
        target = self.root.winfo_screenheight() - 110          # leave room for the taskbar
        for _ in range(3):
            self.render()
            self.root.update_idletasks()
            h = max(self.shell.winfo_reqheight(), 1)
            self.scale = round(min(2.2, max(0.7, self.scale * target / h)), 2)
        self.render()
        self.root.update_idletasks()
        w = self.shell.winfo_reqwidth()
        self.root.geometry(f"+{self.root.winfo_screenwidth() - w - 20}+10")

    # ---------- the slim strip (folded state) ----------
    def _bubble_press(self, e):
        if self.collapsed:
            self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()
            self._moved = False
            self._pressed = True

    def _bubble_move(self, e):
        if self._resizing:
            self._grip_move(e)
            return
        if self.collapsed:
            nx, ny = e.x_root - self._dx, e.y_root - self._dy
            if abs(nx - self.root.winfo_x()) + abs(ny - self.root.winfo_y()) > 3:
                self._moved = True
            self.root.geometry(f"+{nx}+{ny}")

    def _bubble_release(self, e):
        if self._resizing:
            self._grip_release()
            return
        if not self.collapsed or not self._pressed:
            return          # ignore the left-over release of the click that just folded the widget
        self._pressed = False
        if self._moved:
            self.d["x"], self.d["y"] = self.root.winfo_x(), self.root.winfo_y()
            self.save()
        else:
            self.toggle_collapse()      # a plain click opens the full widget

    def _day_title(self):
        today = date.today()
        if self.view == today:
            return "Today"
        if self.view == today - timedelta(days=1):
            return "Yesterday"
        if self.view == today + timedelta(days=1):
            return "Tomorrow"
        return self.view.strftime("%A")

    def _draw_strip(self, n, total):
        """Folded state: a slim horizontal dashboard (day, date, tasks done)."""
        T, acc, px = self.T, self.acc, self.px
        W, H = px(310), px(72)
        c = self.shell
        c.itemconfigure(self.win_id, state="hidden")
        c.delete("grip")
        c.config(width=W, height=H)
        c.delete("bg")
        bg = round_rect(c, 2, 2, W - 2, H - 2, px(18), fill=T["card"], outline=T["border"], tags="bg")

        c.create_text(px(20), px(24), text=self._day_title(), anchor="w", fill=T["fg"],
                      font=self.fnt(15, "bold"), tags="bg")
        c.create_text(px(20), px(47), text=f"{self.view.strftime('%a')}, {self.view.day} {self.view.strftime('%b')}",
                      anchor="w", fill=T["dim"], font=self.fnt(10), tags="bg")
        all_done = total > 0 and n == total
        c.create_text(W - px(20), px(24), text=f"{n}/{total}", anchor="e", fill=acc if all_done else T["fg"],
                      font=self.fnt(19, "bold"), tags="bg")
        c.create_text(W - px(20), px(47), text="tasks done", anchor="e", fill=T["dim"], font=self.fnt(10), tags="bg")

        x0, x1, y = px(20), W - px(20), H - px(11)
        c.create_rectangle(x0, y, x1, y + px(4), fill=T["track"], outline="", tags="bg")
        if total and n:
            c.create_rectangle(x0, y, x0 + (x1 - x0) * n / total, y + px(4), fill=acc, outline="", tags="bg")

        c.bind("<Enter>", lambda e: c.itemconfig(bg, fill=T["hover"]) if self.collapsed else None)
        c.bind("<Leave>", lambda e: c.itemconfig(bg, fill=T["card"]) if self.collapsed else None)

    def _drag(self, *widgets):
        def start(e):
            self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

        def move(e):
            self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

        def stop(e):
            self.d["x"], self.d["y"] = self.root.winfo_x(), self.root.winfo_y()
            self.save()

        for w in widgets:
            w.bind("<Button-1>", start)
            w.bind("<B1-Motion>", move)
            w.bind("<ButtonRelease-1>", stop)

    def _icon_btn(self, parent, text, cmd, size=14):
        T = self.T
        b = tk.Label(parent, text=text, bg=T["card"], fg=T["dim"], font=self.fnt(size),
                     padx=self.px(7), cursor="hand2")
        b.bind("<Button-1>", lambda e: cmd(e))
        b.bind("<Enter>", lambda e: b.config(fg=T["fg"]))
        b.bind("<Leave>", lambda e: b.config(fg=T["dim"]))
        return b

    # ---------- actions ----------
    def click_task(self, t):
        if t["done_on"] is None:
            if self.view > date.today():
                return          # future tasks can only be planned, not ticked off
            t["done_on"] = min(self.view, date.today()).isoformat()
        else:
            t["done_on"] = None
        self.save()
        self.render()

    def add_task(self, name, day):
        self.d["tasks"].append({"id": uuid.uuid4().hex[:8], "name": name,
                                "date": day.isoformat(), "done_on": None})
        self.save()
        self.offset = max(0, len(self.tasks_on(self.view)) - MAX_ROWS)   # scroll to the new task
        self.render()

    def delete_task(self, t):
        if messagebox.askyesno("Delete", f"Delete '{t['name']}'?", parent=self.root):
            self.d["tasks"].remove(t)
            self.save()
            self.render()

    def move_task(self, t, days):
        base = max(date.fromisoformat(t["date"]), date.today())
        t["date"] = (base + timedelta(days=days)).isoformat()
        t["done_on"] = None
        self.save()
        self.render()

    def clear_done(self):
        iso = self.view.isoformat()
        before = len(self.d["tasks"])
        self.d["tasks"] = [t for t in self.d["tasks"] if t["done_on"] != iso]
        if len(self.d["tasks"]) != before:
            self.save()
            self.render()

    def shift_day(self, n):
        self.view = self.view + timedelta(days=n)
        self.offset = 0
        self.render()

    def go_today(self):
        self.view = date.today()
        self.offset = 0
        self.render()

    def set_theme(self, name):
        self.d["theme"] = name
        self.save()
        self.render()

    def set_accent(self, name):
        self.d["accent"] = name
        self.save()
        self.render()

    def toggle_collapse(self):
        if time.time() - self._last_toggle < 0.4:     # ignore accidental double triggers
            return
        self._last_toggle = time.time()
        self._pressed = False
        self.collapsed = not self.collapsed
        self.d["collapsed"] = self.collapsed
        self.save()
        self.render()

    def set_alpha(self, value):
        self.d["alpha"] = value
        self.root.attributes("-alpha", max(value, 0.95) if self.collapsed else value)
        self.save()

    # ---------- menus ----------
    def row_menu(self, e, t):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Edit task", command=lambda: self.edit_dialog(t))
        if not self.is_done(t):
            m.add_command(label="Move to tomorrow", command=lambda: self.move_task(t, 1))
            if self.view == date.today() and t["date"] < date.today().isoformat():
                m.add_command(label="Move to today", command=lambda: self.move_task(t, 0))
        m.add_command(label="Delete", command=lambda: self.delete_task(t))
        m.tk_popup(e.x_root, e.y_root)

    def main_menu(self, e):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Go to today", command=self.go_today)
        m.add_command(label="History (last 14 days)", command=self.show_history)
        m.add_command(label="Clear this day's completed tasks", command=self.clear_done)
        m.add_separator()
        tm = tk.Menu(m, tearoff=0)
        for name in THEMES:
            tm.add_command(label=("✓  " if name == self.d["theme"] else "     ") + name,
                           command=lambda n=name: self.set_theme(n))
        m.add_cascade(label="Theme", menu=tm)
        am = tk.Menu(m, tearoff=0)
        for name in ACCENTS:
            am.add_command(label=("✓  " if name == self.d["accent"] else "     ") + name,
                           command=lambda n=name: self.set_accent(n))
        m.add_cascade(label="Accent colour", menu=am)
        sm = tk.Menu(m, tearoff=0)
        for label, val in (("Small", 0.85), ("Medium", 1.0), ("Large", 1.25), ("Extra large", 1.5)):
            sm.add_command(label=("✓  " if abs(self.scale - val) < 0.03 and not self.fitted else "     ") + label,
                           command=lambda v=val: self.set_scale(v))
        sm.add_separator()
        sm.add_command(label=("Restore size" if self.fitted else "Fit to screen"), command=self.toggle_fit)
        sm.add_command(label="(or drag the ◢ corner)", state="disabled")
        m.add_cascade(label="Size", menu=sm)
        om = tk.Menu(m, tearoff=0)
        for pct in (100, 90, 80, 70, 60, 50):
            om.add_command(label=("✓  " if abs(self.d["alpha"] - pct / 100) < 0.05 else "     ") + f"{pct}%",
                           command=lambda p=pct: self.set_alpha(p / 100))
        m.add_cascade(label="Opacity", menu=om)
        m.add_separator()
        m.add_command(label="Hide  (Ctrl+Alt+H to show)", command=self.root.withdraw)
        m.add_command(label="Quit", command=self.root.destroy)
        m.tk_popup(e.x_root, e.y_root)

    # ---------- themed pop-ups ----------
    def popup(self, title):
        T = self.T
        t = tk.Toplevel(self.root)
        t.title(title)
        t.configure(bg=T["card"])
        t.attributes("-topmost", True)
        t.geometry(f"+{max(self.root.winfo_x() - 120, 0)}+{self.root.winfo_y() + 60}")
        return t

    def _lbl(self, parent, text, dim=False, bold=False, size=10):
        T = self.T
        return tk.Label(parent, text=text, bg=T["card"], fg=T["dim"] if dim else T["fg"],
                        font=("Segoe UI", size, "bold" if bold else "normal"))

    def _entry(self, parent, width=28):
        T = self.T
        return tk.Entry(parent, width=width, font=("Segoe UI", 11), bg=T["row"], fg=T["fg"],
                        insertbackground=T["fg"], relief="flat", highlightthickness=1,
                        highlightbackground=T["border"], highlightcolor=self.acc)

    def _primary_btn(self, parent, text, cmd):
        return tk.Button(parent, text=text, command=cmd, bg=self.acc, fg="#0b0f14",
                         activebackground=self.acc, relief="flat", cursor="hand2",
                         font=("Segoe UI", 10, "bold"), padx=22, pady=6, bd=0)

    def _plain_btn(self, parent, text, cmd):
        T = self.T
        return tk.Button(parent, text=text, command=cmd, bg=T["row"], fg=T["fg"],
                         activebackground=T["hover"], activeforeground=T["fg"], relief="flat",
                         cursor="hand2", font=("Segoe UI", 10), padx=18, pady=6, bd=0)

    def add_dialog(self):
        """Type a task, press Enter to add it, keep typing to add more."""
        target_day = max(self.view, date.today())
        if target_day == date.today():
            where = "today"
        elif target_day == date.today() + timedelta(days=1):
            where = "tomorrow"
        else:
            where = target_day.strftime("%A, %d %b")

        t = self.popup("Add tasks")
        self._lbl(t, f"Add tasks for {where}", bold=True, size=13).pack(anchor="w", padx=18, pady=(16, 2))
        self._lbl(t, "Press Enter after each task - add as many as you like", dim=True, size=9).pack(anchor="w", padx=18)
        e = self._entry(t, 34)
        e.pack(padx=18, pady=(10, 4), ipady=6)
        info = self._lbl(t, " ", dim=True, size=9)
        info.pack(anchor="w", padx=18)

        count = [0]

        def add(_=None):
            nm = e.get().strip()
            if not nm:
                return
            self.add_task(nm, target_day)
            count[0] += 1
            info.config(text=f"✓ Added: {shorten(nm, 36)}   ({count[0]} added)", fg=self.acc)
            e.delete(0, "end")

        e.bind("<Return>", add)
        e.bind("<Escape>", lambda _: t.destroy())
        row = tk.Frame(t, bg=self.T["card"])
        row.pack(pady=14)
        self._primary_btn(row, "Add", add).pack(side="left", padx=4)
        self._plain_btn(row, "Close", t.destroy).pack(side="left", padx=4)
        t.after(60, lambda: (t.focus_force(), e.focus_force()))

    def edit_dialog(self, task):
        t = self.popup("Edit task")
        self._lbl(t, "Edit task", bold=True, size=13).pack(anchor="w", padx=18, pady=(16, 6))
        e = self._entry(t, 34)
        e.pack(padx=18, ipady=6)
        e.insert(0, task["name"])

        def ok(_=None):
            nm = e.get().strip()
            if not nm:
                return
            task["name"] = nm
            self.save()
            t.destroy()
            self.render()

        e.bind("<Return>", ok)
        e.bind("<Escape>", lambda _: t.destroy())
        self._primary_btn(t, "Save", ok).pack(pady=16)
        t.after(60, lambda: (t.focus_force(), e.focus_force(), e.select_range(0, "end")))

    def show_history(self):
        T = self.T
        t = self.popup("History")
        self._lbl(t, "Last 14 days", bold=True, size=13).grid(row=0, column=0, columnspan=2, sticky="w",
                                                              padx=16, pady=(14, 6))
        r = 1
        for i in range(14):
            day = date.today() - timedelta(days=i)
            done = [x for x in self.d["tasks"] if x["done_on"] == day.isoformat()]
            label = "Today" if i == 0 else day.strftime("%a, %d %b")
            self._lbl(t, label).grid(row=r, column=0, sticky="w", padx=(16, 14), pady=2)
            tk.Label(t, text=f"{len(done)} done", bg=T["card"], fg=self.acc if done else T["dim"],
                     font=("Segoe UI", 10, "bold")).grid(row=r, column=1, sticky="w", padx=(0, 16))
            r += 1
        tk.Label(t, text="", bg=T["card"]).grid(row=r)

    # ============================================================ main drawing
    def render(self):
        T, acc, px = self.T, self.acc, self.px
        self.card.config(bg=T["card"])
        for child in self.card.winfo_children():
            child.destroy()

        tasks = self.tasks_on(self.view)
        total = len(tasks)
        n = sum(1 for t in tasks if self.is_done(t))
        frac = n / total if total else 0
        self.offset = min(self.offset, max(0, total - MAX_ROWS))

        # ---- folded: slim horizontal strip ----
        if self.collapsed:
            self.root.attributes("-alpha", max(self.d["alpha"], 0.95))   # keep the strip easy to read
            self._draw_strip(n, total)
            self.root.update_idletasks()
            return
        self.root.attributes("-alpha", self.d["alpha"])
        self.pad = px(PAD)
        self.shell.coords(self.win_id, self.pad, self.pad)
        self.shell.itemconfigure(self.win_id, state="normal")
        self.shell.unbind("<Enter>")
        self.shell.unbind("<Leave>")

        # ---- toolbar ----
        tools = tk.Frame(self.card, bg=T["card"])
        tools.pack(fill="x", padx=px(6), pady=(px(6), 0))
        self._icon_btn(tools, "▾", lambda e: self.toggle_collapse(), 12).pack(side="left")
        self._icon_btn(tools, "‹", lambda e: self.shift_day(-1), 16).pack(side="left")
        self._icon_btn(tools, "›", lambda e: self.shift_day(1), 16).pack(side="left")
        self._icon_btn(tools, "⋯", self.main_menu, 14).pack(side="right")
        self._icon_btn(tools, "❐" if self.fitted else "□", lambda e: self.toggle_fit(), 13).pack(side="right")
        self._icon_btn(tools, "＋", lambda e: self.add_dialog(), 14).pack(side="right")
        grip = tk.Label(tools, text="", bg=T["card"], cursor="fleur")
        grip.pack(side="left", fill="x", expand=True)

        # ---- title + progress ring ----
        head = tk.Frame(self.card, bg=T["card"], cursor="fleur")
        head.pack(fill="x", padx=px(16), pady=(0, px(8)))
        left = tk.Frame(head, bg=T["card"])
        left.pack(side="left")
        t1 = tk.Label(left, text=self._day_title(), bg=T["card"], fg=T["fg"], font=self.fnt(22, "bold"),
                      cursor="fleur", anchor="w")
        t1.pack(anchor="w")
        t1.bind("<Double-Button-1>", lambda e: self.go_today())
        sub = f"{self.view.strftime('%A')}, {self.view.day} {self.view.strftime('%B')}"
        if not total:
            msg = "Nothing planned yet" if self.view > date.today() else "No tasks yet"
        elif n == total:
            msg = "All done — great job!"
        else:
            msg = f"{total - n} left to do"
        t2 = tk.Label(left, text=sub, bg=T["card"], fg=T["dim"], font=self.fnt(10), anchor="w", cursor="fleur")
        t2.pack(anchor="w")
        t3 = tk.Label(left, text=msg, bg=T["card"], fg=acc, font=self.fnt(10, "bold"), anchor="w", cursor="fleur")
        t3.pack(anchor="w", pady=(px(2), 0))
        R = px(70)
        ring = tk.Canvas(head, width=R, height=R, bg=T["card"], highlightthickness=0, cursor="fleur")
        ring.pack(side="right")
        draw_ring(ring, R // 2, R // 2, px(29), frac, px(7), T["track"], acc,
                  f"{n}/{total}", T["fg"], self.fnt(12, "bold"))
        self._drag(grip, head, left, t1, t2, t3, ring)

        # ---- task rows ----
        body = tk.Frame(self.card, bg=T["card"])
        body.pack(padx=px(8), pady=(0, px(10)))
        RW = px(ROW_W)
        if not tasks:
            eh = px(90)
            empty = tk.Canvas(body, width=RW, height=eh, bg=T["card"], highlightthickness=0)
            empty.pack(pady=px(4))
            round_rect(empty, 1, 1, RW - 1, eh - 1, px(16), fill=T["row"], outline="")
            empty.create_text(RW // 2, px(34), text="Nothing to do", fill=T["fg"], font=self.fnt(11, "bold"))
            empty.create_text(RW // 2, px(58), text="Tap ＋ to add your first task", fill=T["dim"], font=self.fnt(9))
        if self.offset > 0:
            tk.Label(body, text=f"▲ {self.offset} more above", bg=T["card"], fg=T["dim"],
                     font=self.fnt(9)).pack()
        for t in tasks[self.offset:self.offset + MAX_ROWS]:
            self._draw_row(body, t)
        below = total - (self.offset + MAX_ROWS)
        if below > 0:
            tk.Label(body, text=f"▼ {below} more below  (scroll)", bg=T["card"], fg=T["dim"],
                     font=self.fnt(9)).pack()
        self.card.update_idletasks()
        self._fit()

    def _draw_row(self, parent, t):
        T, acc, px = self.T, self.acc, self.px
        W, H = px(ROW_W), px(ROW_H)
        done = self.is_done(t)

        c = tk.Canvas(parent, width=W, height=H, bg=T["card"], highlightthickness=0, cursor="hand2")
        c.pack(pady=px(3))
        bg = round_rect(c, 1, 1, W - 1, H - 1, px(16), fill=T["row"], outline="")

        # circular checkbox
        cx, cy, r = px(28), H // 2, px(12)
        if done:
            c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=acc, outline=acc)
            c.create_text(cx, cy, text="✓", fill="#0b0f14", font=self.fnt(12, "bold"))
        else:
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=T["dim"], width=max(2, px(2)))

        # name + sub line
        planned = date.fromisoformat(t["date"])
        if done:
            sub = "Completed"
            sub_color = T["dim"]
        elif planned < self.view:
            sub = f"Carried over from {planned.strftime('%a')}, {planned.day} {planned.strftime('%b')}"
            sub_color = acc
        elif self.view > date.today():
            sub = "Planned"
            sub_color = T["dim"]
        else:
            sub = "Tap to complete"
            sub_color = T["dim"]
        name_font = self.fnt(12, "bold overstrike") if done else self.fnt(12, "bold")
        c.create_text(px(54), cy - px(9), text=shorten(t["name"], 28), anchor="w",
                      fill=T["dim"] if done else T["fg"], font=name_font)
        c.create_text(px(54), cy + px(11), text=sub, anchor="w", fill=sub_color, font=self.fnt(9))

        # hover + clicks
        c.bind("<Enter>", lambda e: c.itemconfig(bg, fill=T["hover"]))
        c.bind("<Leave>", lambda e: c.itemconfig(bg, fill=T["row"]))
        c.bind("<Button-1>", lambda e: self.click_task(t))
        c.bind("<Button-3>", lambda e: self.row_menu(e, t))


if __name__ == "__main__":
    TodoWidget().run()
    
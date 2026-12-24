"""Chop a Tree & Grow an Egg macro (Windows + macOS).
F6 start/stop | F7 scan box corners | F8 finish recording"""
import ctypes, difflib, json, os, queue, sys, threading, time, traceback
import tkinter as tk
from tkinter import ttk

MAC, WIN = sys.platform == "darwin", sys.platform == "win32"
if WIN:
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: pass

import mss
import numpy as np
from PIL import Image, ImageChops, ImageStat
from pynput import keyboard, mouse
if MAC:
    import Quartz
    from AppKit import NSWorkspace

MUTATIONS = ["Divine", "Astral", "Void", "Frozen", "Dark Matter", "Volcanic",
             "Rainbow", "Diamond", "Toxic", "Gold", "Chocolate", "Electric",
             "Wet", "Shiny", "Giant"]  # best first = priority
FRUITS = ["Apple", "Strawberry", "Mango", "Pepper", "Pear", "Ember Fig",
          "Golden Apple", "Starfruit"]
ROUTES = {"to_tree": "Spawn → tree", "sweep": "Walk around fallen fruit",
          "to_base": "Tree → egg pedestal"}
del ROUTES["sweep"]  # searching is automatic now
CFG = os.path.join(os.path.expanduser("~"), "chop_macro.json")
# raw key codes: (mac, windows scan code)
CODES = {"w": (13, 0x11), "a": (0, 0x1E), "s": (1, 0x1F), "d": (2, 0x20),
         "e": (14, 0x12), "r": (15, 0x13), "space": (49, 0x39), "esc": (53, 0x01),
         "enter": (36, 0x1C), "left": (123, 0x4B), "right": (124, 0x4D)}
OPPOSITE = {"w": "s", "s": "w", "a": "d", "d": "a", "left": "right", "right": "left"}
BG, CARD, FG, GREEN = "#10131a", "#1b2030", "#eef1f8", "#5ee89a"

ms = mouse.Controller()
stop = threading.Event()
ocr = None

def send(name, down):
    mac, win = CODES[name]
    if MAC:
        event = Quartz.CGEventCreateKeyboardEvent(None, mac, down)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
    elif WIN:
        flags = 0x0008 | (0 if down else 0x0002) | (0x0001 if name in ("left", "right") else 0)
        ctypes.windll.user32.keybd_event(0, win, flags, 0)

def wait(sec):
    if stop.wait(sec): raise InterruptedError

def tap(name, hold=0.1):
    send(name, True)
    try: wait(hold)
    finally: send(name, False)
    wait(0.15)

def grab(sct, box):
    s = sct.grab(box)
    return Image.frombytes("RGB", s.size, s.rgb)

def thumb(sct):
    return grab(sct, sct.monitors[1]).resize((64, 36)).convert("L")

def change(a, b):
    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]

def read_text(sct, box):
    global ocr
    if ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        ocr = RapidOCR()
    img = grab(sct, box)
    result, _ = ocr(np.array(img.resize((img.width * 2, img.height * 2))))
    return " ".join(line[1] for line in result or []).lower()

def found(text, names):
    words = text.split()
    for n in names:
        size = len(n.split())
        chunks = [" ".join(words[i:i + size]) for i in range(len(words) - size + 1)]
        if difflib.get_close_matches(n.lower(), chunks, 1, 0.8):
            return n

def permissions():
    """Mac only: [(name, allowed)]"""
    if not MAC: return []
    lib = "/System/Library/Frameworks/{0}.framework/{0}".format
    app = ctypes.CDLL(lib("ApplicationServices"))
    app.AXIsProcessTrusted.restype = ctypes.c_bool
    io = ctypes.CDLL(lib("IOKit"))
    return [("Accessibility (needed to move)", app.AXIsProcessTrusted()),
            ("Input Monitoring (needed to record)", io.IOHIDCheckAccess(1) == 0),
            ("Screen Recording (needed to see fruit)",
             bool(Quartz.CGPreflightScreenCaptureAccess()))]

def front_window():
    if MAC:
        return NSWorkspace.sharedWorkspace().frontmostApplication().localizedName() or ""
    if WIN:
        buf = ctypes.create_unicode_buffer(200)
        ctypes.windll.user32.GetWindowTextW(ctypes.windll.user32.GetForegroundWindow(), buf, 200)
        return buf.value
    return ""

class App:
    def __init__(self, root):
        self.root, self.keys, self.logs = root, queue.Queue(), queue.Queue()
        self.data = {"routes": {}, "box": None, "mut": [], "fruit": [],
                     "extra": "", "size": 4, "chop": 8, "reset": True}
        try:
            with open(CFG) as f: self.data.update(json.load(f))
        except (OSError, ValueError): pass
        self.rec = self.corner = self.worker = None
        self.hidden = False
        self.build()
        keyboard.Listener(on_press=lambda k: self.keys.put((k, True, time.time())),
                          on_release=lambda k: self.keys.put((k, False, time.time()))).start()
        self.check()
        self.poll()

    def log(self, text):
        self.logs.put(text)

    def busy(self):
        return self.worker and self.worker.is_alive()

    def build(self):
        r = self.root
        r.title("Chop & Grow"); r.configure(bg=BG); r.attributes("-topmost", True)
        st = ttk.Style(); st.theme_use("clam")
        st.configure(".", background=BG, foreground=FG, fieldbackground=CARD,
                     bordercolor=CARD, lightcolor=CARD, darkcolor=CARD)
        st.configure("TButton", background=CARD, padding=8)
        st.map("TButton", background=[("active", "#2b344d")])
        st.configure("Go.TButton", background="#1f8f55")
        st.configure("TNotebook.Tab", background=CARD, padding=(18, 8))
        st.map("TNotebook.Tab", background=[("selected", "#1f8f55")])
        st.map("TCheckbutton", background=[("active", BG)])
        ttk.Label(r, text="🌳 Chop & Grow", font=("Helvetica", 20, "bold")).pack(pady=(10, 0))
        self.status = ttk.Label(r, foreground=GREEN, wraplength=420, justify="center")
        self.status.pack(pady=6)
        tabs = ttk.Notebook(r); tabs.pack(padx=10)
        pick, setup, tests = (ttk.Frame(tabs, padding=10) for _ in range(3))
        for frame, name in ((pick, "Pick"), (setup, "Setup"), (tests, "Fix problems")):
            tabs.add(frame, text=name)
        self.vars = {}
        for col, (kind, names) in enumerate((("mut", MUTATIONS), ("fruit", FRUITS))):
            f = ttk.LabelFrame(pick, padding=8,
                               text="Mutations (best first)" if kind == "mut" else "Fruits")
            f.grid(row=0, column=col, padx=6, sticky="n")
            for i, n in enumerate(names):
                v = tk.BooleanVar(value=n in self.data[kind])
                box = ttk.Checkbutton(f, text=n, variable=v)
                if kind == "mut": box.grid(row=i % 8, column=i // 8, sticky="w", padx=3)
                else: box.grid(row=i, sticky="w")
                self.vars[kind, n] = v
        ttk.Label(pick, text="Other fruits (commas)").grid(row=1, column=0, columnspan=2)
        self.extra = tk.StringVar(value=self.data["extra"])
        ttk.Entry(pick, textvariable=self.extra, width=36).grid(row=2, column=0, columnspan=2)
        ttk.Label(setup, text="F7 at top-left, then F7 at bottom-right of the fruit name").pack()
        for i, (name, label) in enumerate(ROUTES.items(), 1):
            ttk.Button(setup, text=f"● Record: {label}", width=36,
                       command=lambda n=name: self.record(n)).pack(pady=3)
        self.chop = tk.StringVar(value=str(self.data["chop"]))
        ttk.Label(setup, text="Seconds to chop a tree").pack()
        ttk.Spinbox(setup, from_=1, to=300, textvariable=self.chop, width=6).pack()
        self.size = tk.IntVar(value=self.data["size"])
        ttk.Label(setup, text="How far to search (1 small, 8 huge)").pack()
        tk.Scale(setup, from_=1, to=8, orient="horizontal", variable=self.size, length=220,
                 bg=BG, fg=FG, highlightthickness=0).pack()
        self.reset = tk.BooleanVar(value=self.data["reset"])
        ttk.Checkbutton(setup, text="Reset character each loop", variable=self.reset).pack(pady=4)
        for text, cmd in (("Check everything", self.check),
                          ("Test movement", lambda: self.start(self.test_move)),
                          ("Test fruit reading", lambda: self.start(self.test_scan))):
            ttk.Button(tests, text=text, width=36, command=cmd).pack(pady=3)
        ttk.Button(r, text="▶ RUN / ■ STOP  (F6)", style="Go.TButton",
                   command=self.toggle).pack(fill="x", padx=10, pady=8)
        self.box = tk.Text(r, height=9, width=56, bg=CARD, fg=FG, bd=0, wrap="word",
                           highlightthickness=0, state="disabled")
        self.box.pack(padx=10, pady=(0, 10))

    def save(self):
        d = self.data
        d["mut"] = [n for n in MUTATIONS if self.vars["mut", n].get()]
        d["fruit"] = [n for n in FRUITS if self.vars["fruit", n].get()]
        d["size"] = self.size.get()
        d["extra"], d["reset"] = self.extra.get(), self.reset.get()
        d["chop"] = int(self.chop.get()) if self.chop.get().isdigit() else 8
        with open(CFG, "w") as f: json.dump(d, f)

    def problems(self):
        self.save()
        d, out = self.data, []
        for name, ok in permissions():
            if not ok:
                out.append(f"Mac permission off: {name}. System Settings → Privacy & "
                           "Security. Remove ChopMacro with −, add it again, reopen the app.")
        for n, label in ROUTES.items():
            steps = d["routes"].get(n)
            if steps is not None and not any(keys for keys, _ in steps):
                out.append(f"Route '{label}' has no key presses. Record it again.")
        return out

    def check(self):
        found_problems = self.problems()
        for p in found_problems: self.log("✗ " + p)
        if not found_problems: self.log("✓ Everything is set up.")

    def record(self, name):
        if self.busy(): return
        self.log("Click into Roblox. Recording starts in 3 seconds.")
        def begin():
            self.rec = {"name": name, "held": set(), "last": time.time(), "steps": []}
            self.log(f"RECORDING {ROUTES[name]}. Walk with WASD, then press F8.")
        self.root.after(3000, begin)

    def on_key(self, k, down, t):
        if down and k == keyboard.Key.f6: return self.toggle()
        if down and k == keyboard.Key.f7:
            x, y = map(int, ms.position)
            if not self.corner:
                self.corner = (x, y); self.log("First corner saved. Now the bottom-right.")
                return
            (a, b), self.corner = self.corner, None
            self.data["box"] = {"left": min(a, x), "top": min(b, y),
                                "width": max(abs(x - a), 20), "height": max(abs(y - b), 20)}
            self.save(); self.log("✓ Scan box saved.")
            return
        r = self.rec
        if not r: return
        finish = down and k == keyboard.Key.f8
        vk = getattr(k, "vk", None)
        if vk is None: vk = getattr(getattr(k, "value", None), "vk", None)
        code = {v[0]: n for n, v in CODES.items()}.get(vk) if MAC else None
        if WIN:
            code = {87: "w", 65: "a", 83: "s", 68: "d", 32: "space",
                    37: "left", 39: "right"}.get(vk)
        if not finish and code not in ("w", "a", "s", "d", "space", "left", "right"): return
        held = set(r["held"])
        if not finish: (held.add if down else held.discard)(code)
        if held == r["held"] and not finish: return
        if r["steps"] or r["held"]: r["steps"].append([sorted(r["held"]), max(t - r["last"], 0)])
        r["held"], r["last"] = held, t
        if finish:
            self.rec = None
            if not any(keys for keys, _ in r["steps"]):
                self.log("✗ Nothing recorded: the app saw no WASD. Check Input Monitoring.")
                return
            self.data["routes"][r["name"]] = r["steps"]; self.save()
            self.log(f"✓ Saved {sum(d for _, d in r['steps']):.1f}s of walking.")

    def poll(self):
        while not self.keys.empty():
            try: self.on_key(*self.keys.get())
            except Exception as e: self.log(f"✗ Key error: {e!r}")
        while not self.logs.empty():
            text = self.logs.get()
            self.status.config(text=text)
            self.box.config(state="normal")
            self.box.insert("end", time.strftime("%H:%M:%S ") + text + "\n")
            self.box.see("end"); self.box.config(state="disabled")
        if self.hidden and not self.busy():
            self.hidden = False
            self.root.deiconify()
        self.root.after(30, self.poll)

    def toggle(self):
        if self.busy(): stop.set(); return
        issues = self.problems()
        if issues:
            for p in issues: self.log("✗ " + p)
            return
        self.start(self.run)

    def start(self, job):
        if self.busy(): return
        self.save(); stop.clear()
        def safe():
            try:
                self.log("Click into Roblox now (3 seconds)…"); wait(3)
                with mss.mss() as sct: job(sct)
            except InterruptedError: self.log("Stopped.")
            except Exception as e:
                where = traceback.extract_tb(e.__traceback__)[-1]
                self.log(f"✗ Crashed: {type(e).__name__}: {e} (line {where.lineno})")
        self.worker = threading.Thread(target=safe, daemon=True)
        self.worker.start()
        self.hidden = True
        self.root.iconify()
        self.root.after(2800, self.check_focus)

    def check_focus(self):
        name = front_window()
        if "roblox" not in name.lower():
            self.log(f"⚠ Roblox is not the active window (it's '{name}'). Click the game.")

    def test_move(self, sct):
        before = thumb(sct)
        self.log("Walking forward for 2 seconds…")
        tap("w", 2)
        if change(before, thumb(sct)) < 2:
            self.log("✗ The screen barely changed. Check Accessibility, that Roblox is "
                     "clicked, and that your character isn't facing a wall.")
        else:
            self.log("✓ The screen changed. If your character walked, movement works.")

    def test_scan(self, sct):
        if not self.data["box"]:
            self.log("✗ No scan box. Press F7 at two corners."); return
        text = read_text(sct, self.data["box"])
        self.log(f"I can read: '{text}'" if text else
                 "✗ No text read. Redo the scan box and check Screen Recording.")

    def play(self, sct, steps, check=None):
        """Walk a route. When searching, stop to read the screen between short moves."""
        done = []
        for keys, dur in steps:
            walked, hit, before = 0, None, None
            while walked < dur and not hit:
                part = min(0.3 if check else 1.0, dur - walked)
                start_view = thumb(sct) if check else None
                try:
                    for k in keys: send(k, True)
                    wait(part)
                finally:
                    for k in keys: send(k, False)
                if check and part >= 0.25 and change(thumb(sct), start_view) < 1.5:
                    self.log("Wall ahead, turning.")
                    break  # don't count this bit, try the next direction
                walked += part
                if check:
                    hit = check()
                elif "w" in keys and part == 1.0:
                    now = thumb(sct)
                    if before and change(now, before) < 2:
                        self.log("⚠ Looks stuck (wall?). Backing up.")
                        tap("s", 0.4); tap("d", 0.5); tap("space")
                    before = now
            done.append([keys, walked])
            if hit: return hit, done
        return None, done

    def backtrack(self, sct, done):
        self.play(sct, [[[OPPOSITE[k] for k in keys if k != "space"], d]
                        for keys, d in reversed(done)])

    def chop_tree(self, seconds, spot):
        self.log("Chopping")
        end = time.time() + seconds
        while time.time() < end:
            ms.position = spot
            ms.press(mouse.Button.left); wait(0.08)
            ms.release(mouse.Button.left); wait(0.25)

    def run(self, sct):
        d, routes = self.data, self.data["routes"]
        extra = [s.strip() for s in d["extra"].split(",") if s.strip()]
        fruits = d["fruit"] + extra
        if not d["mut"] and not fruits: fruits = FRUITS
        m = sct.monitors[1]
        middle = {"left": m["left"] + m["width"] // 4, "top": m["top"] + m["height"] // 4,
                  "width": m["width"] // 2, "height": m["height"] // 2}
        box = d["box"] or middle
        # no recorded search path: walk a growing square around the tree
        square = [[["wdsa"[i % 4]], 0.4 * (i // 2 + 1)] for i in range(4 * d["size"])]
        search = square  # always roam by itself
        at_tree, first = "to_tree" not in routes, True
        spot = ms.position
        if not (m["left"] <= spot[0] < m["left"] + m["width"]):
            spot = (m["left"] + m["width"] // 2, m["top"] + m["height"] // 2)
        while True:
            if not at_tree:
                if d["reset"] and not first:
                    self.log("Resetting to spawn")
                    tap("esc"); wait(0.5); tap("r"); wait(0.5); tap("enter"); wait(7)
                self.log("Walking to tree")
                self.play(sct, routes["to_tree"])
                at_tree = True
            first = False
            self.chop_tree(d["chop"], spot)
            wait(1)  # let the fruit land
            got = None
            for kind, names in (("mutation", d["mut"]), ("fruit", fruits)):
                if not names: continue
                self.log(f"Searching for your {kind}")
                look = lambda: found(read_text(sct, box), names)
                got = look()
                done = []
                if not got: got, done = self.play(sct, search, look)
                if got: break
                self.backtrack(sct, done)
            if not got:
                self.log("Nothing you ticked dropped. Chopping again."); continue
            self.log(f"Picking up {got}")
            tap("e", 0.8); wait(0.5)
            self.backtrack(sct, done)
            if "to_base" not in routes:
                self.log(f"✓ Got {got}. Feed it to your egg. Record Tree → egg pedestal to do this automatically.")
                return
            self.log(f"Taking {got} to the egg")
            self.play(sct, routes["to_base"])
            tap("e", 0.8); wait(1)
            if d["reset"] and "to_tree" in routes: at_tree = False
            else: self.backtrack(sct, routes["to_base"])

root = tk.Tk()
App(root)
root.mainloop()

"""Chop a Tree & Grow an Egg macro (Windows + macOS).
F6 start/stop | F7 set scan box corner | F8 finish recording"""
import json, os, sys, threading, time, difflib, queue
import tkinter as tk
from tkinter import ttk

if sys.platform == "win32":  # keep coordinates correct with display scaling
    import ctypes
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: pass

import mss
import numpy as np
from rapidocr_onnxruntime import RapidOCR
from PIL import Image, ImageChops, ImageStat
from pynput import keyboard, mouse

ocr = RapidOCR()  # text reader, bundled inside the app

# listed best first: this order is the priority
MUTATIONS = ["Divine", "Astral", "Void", "Frozen", "Dark Matter", "Volcanic",
             "Rainbow", "Diamond", "Toxic", "Gold", "Chocolate", "Electric",
             "Wet", "Shiny", "Giant"]
FRUITS = ["Apple", "Strawberry", "Mango", "Pepper", "Pear", "Ember Fig",
          "Golden Apple", "Starfruit"]
CFG = os.path.join(os.path.expanduser("~"), "chop_macro.json")
ROUTES = {"to_tree": "1. Spawn → tree", "sweep": "2. Walk around fallen fruit",
          "to_base": "3. Tree → egg pedestal"}
SPECIAL = {"space": keyboard.Key.space, "left": keyboard.Key.left,
           "right": keyboard.Key.right}
OPPOSITE = {"w": "s", "s": "w", "a": "d", "d": "a", "left": "right", "right": "left"}

kb, ms = keyboard.Controller(), mouse.Controller()
stop = threading.Event()

def key(name): return SPECIAL.get(name, name)

def wait(sec):
    if stop.wait(sec): raise InterruptedError

def tap(k, hold=0.08):
    kb.press(k)
    try: wait(hold)
    finally: kb.release(k)
    wait(0.1)

def grab(sct, box):
    s = sct.grab(box)
    return Image.frombytes("RGB", s.size, s.rgb)

def read_text(sct, box):
    img = grab(sct, box)
    img = img.resize((img.width * 2, img.height * 2))
    result, _ = ocr(np.array(img))
    return " ".join(line[1] for line in result or []).lower()

def found(text, names):
    words = text.split()
    for n in names:  # names are already in priority order
        size = len(n.split())
        chunks = [" ".join(words[i:i + size]) for i in range(len(words) - size + 1)]
        if difflib.get_close_matches(n.lower(), chunks, 1, 0.8):
            return n

class App:
    def __init__(self, root):
        self.root, self.q = root, queue.Queue()
        self.data = {"routes": {}, "box": None, "mut": [], "fruit": [],
                     "extra": "", "chop": 8, "reset": True}
        try:
            with open(CFG) as f: self.data.update(json.load(f))
        except (OSError, ValueError): pass
        self.rec, self.corner, self.worker = None, None, None
        self.status = "Ready"
        self.build()
        keyboard.Listener(on_press=lambda k: self.q.put((k, True, time.time())),
                          on_release=lambda k: self.q.put((k, False, time.time()))).start()
        self.poll()

    def build(self):
        r, bg, fg = self.root, "#14171f", "#e8ecf4"
        r.title("Chop & Grow Macro"); r.configure(bg=bg)
        r.attributes("-topmost", True)
        st = ttk.Style(); st.theme_use("clam")
        st.configure(".", background=bg, foreground=fg, fieldbackground="#232838")
        st.configure("TButton", background="#2e7d4f", padding=6)
        st.map("TButton", background=[("active", "#3a9d64")])
        st.map("TCheckbutton", background=[("active", bg)])
        self.vars = {}
        for col, (title, kind, names) in enumerate(
                [("Mutations (priority)", "mut", MUTATIONS), ("Fruits", "fruit", FRUITS)]):
            f = ttk.LabelFrame(r, text=title, padding=8)
            f.grid(row=0, column=col, padx=8, pady=8, sticky="n")
            for n in names:
                v = tk.BooleanVar(value=n in self.data[kind])
                ttk.Checkbutton(f, text=n, variable=v).pack(anchor="w")
                self.vars[kind, n] = v
            if kind == "fruit":
                ttk.Label(f, text="Other fruits (commas):").pack(anchor="w")
                self.extra = tk.StringVar(value=self.data["extra"])
                ttk.Entry(f, textvariable=self.extra).pack()
        f = ttk.Frame(r, padding=8); f.grid(row=1, column=0, columnspan=2)
        for name, label in ROUTES.items():
            ttk.Button(f, text="Record " + label, width=34,
                       command=lambda n=name: self.record(n)).pack(pady=2)
        ttk.Label(f, text="Seconds to chop each tree").pack()
        self.chop = tk.IntVar(value=self.data["chop"])
        ttk.Spinbox(f, from_=1, to=300, textvariable=self.chop, width=6).pack()
        self.reset = tk.BooleanVar(value=self.data["reset"])
        ttk.Checkbutton(f, text="Reset character each loop (stops drift)",
                        variable=self.reset).pack(pady=4)
        self.label = ttk.Label(f, wraplength=330, foreground="#7ee2a0")
        self.label.pack(pady=6)

    def save(self):
        d = self.data
        d["mut"] = [n for n in MUTATIONS if self.vars["mut", n].get()]
        d["fruit"] = [n for n in FRUITS if self.vars["fruit", n].get()]
        d["extra"], d["chop"] = self.extra.get(), self.chop.get()
        d["reset"] = self.reset.get()
        with open(CFG, "w") as f: json.dump(d, f)

    def record(self, name):
        if self.worker and self.worker.is_alive(): return
        self.status = "Click Roblox now. Recording starts in 3s. F8 to finish."
        def begin():
            self.rec = {"name": name, "held": set(), "last": time.time(), "steps": []}
            self.status = "RECORDING " + ROUTES[name]
        self.root.after(3000, begin)

    def on_key(self, k, down, t):
        if down and k == keyboard.Key.f6: return self.toggle()
        if down and k == keyboard.Key.f7:
            x, y = map(int, ms.position)
            if not self.corner:
                self.corner = (x, y); self.status = "Now hover bottom-right, press F7"
            else:
                a, b = self.corner; self.corner = None
                self.data["box"] = {"left": min(a, x), "top": min(b, y),
                                    "width": max(abs(x - a), 20), "height": max(abs(y - b), 20)}
                self.save(); self.status = "Scan box saved"
            return
        if not self.rec: return
        r = self.rec
        name = next((n for n, v in SPECIAL.items() if k == v), None)
        name = name or (getattr(k, "char", None) or "").lower()
        finish = down and k == keyboard.Key.f8
        if not finish and name not in ("w", "a", "s", "d", *SPECIAL): return
        held = set(r["held"])
        if not finish: (held.add if down else held.discard)(name)
        if held == r["held"] and not finish: return  # key auto-repeat
        dur = max(t - r["last"], 0)
        if r["steps"] or r["held"]: r["steps"].append([sorted(r["held"]), dur])
        r["held"], r["last"] = held, t
        if finish:
            self.data["routes"][r["name"]] = r["steps"]
            self.rec = None; self.save(); self.status = "Route saved"

    def poll(self):
        while not self.q.empty(): self.on_key(*self.q.get())
        self.label.config(text=self.status)
        self.root.after(30, self.poll)

    def toggle(self):
        if self.worker and self.worker.is_alive():
            stop.set(); return
        self.save()
        d = self.data
        extra = [s.strip() for s in d["extra"].split(",") if s.strip()]
        fruits = d["fruit"] + extra
        if not d["box"] or any(n not in d["routes"] for n in ROUTES):
            self.status = "Set the scan box (F7) and record all 3 routes first"; return
        if not d["mut"] and not fruits:
            self.status = "Pick at least one mutation or fruit"; return
        stop.clear()
        self.worker = threading.Thread(target=self.run, args=(dict(d), fruits), daemon=True)
        self.worker.start()

    def play(self, sct, steps, check=None):
        """Replay a route. Returns (match, steps actually walked)."""
        done = []
        for keys, dur in steps:
            began, before, checked, hit = time.time(), None, time.time(), None
            try:
                for k in keys: kb.press(key(k))
                while time.time() - began < dur and not hit:
                    wait(min(0.05, max(dur - (time.time() - began), 0)))
                    if check: hit = check()
                    if "w" in keys and time.time() - checked > 1:
                        mon = sct.monitors[1]
                        now = grab(sct, mon).resize((64, 36)).convert("L")
                        if before and ImageStat.Stat(ImageChops.difference(now, before)).mean[0] < 2:
                            for k in keys: kb.release(key(k))  # stuck on a wall
                            tap("s", 0.4); tap("d", 0.5); tap(keyboard.Key.space)
                            for k in keys: kb.press(key(k))
                        before, checked = now, time.time()
            finally:
                for k in keys: kb.release(key(k))
            done.append([keys, min(dur, time.time() - began)])
            if hit: return hit, done
        return None, done

    def backtrack(self, sct, done):
        self.play(sct, [[[OPPOSITE.get(k, k) for k in keys if k != "space"], d]
                        for keys, d in reversed(done)])

    def run(self, d, fruits):
        routes, box = d["routes"], d["box"]
        try:
            with mss.mss() as sct:
                spot = ms.position  # where the mouse was when F6 was pressed
                while True:
                    if d["reset"]:
                        self.status = "Resetting to spawn"
                        tap(keyboard.Key.esc); wait(0.5); tap("r"); wait(0.5)
                        tap(keyboard.Key.enter); wait(7)
                    self.status = "Walking to tree"
                    self.play(sct, routes["to_tree"])
                    self.status = "Chopping"
                    end = time.time() + d["chop"]
                    while time.time() < end:
                        ms.position = spot
                        ms.press(mouse.Button.left); wait(0.08)
                        ms.release(mouse.Button.left); wait(0.25)
                    got = None
                    for label, names in (("mutation", d["mut"]), ("fruit", fruits)):
                        if not names: continue
                        self.status = "Searching for " + label
                        got, done = self.play(sct, routes["sweep"],
                                              lambda: found(read_text(sct, box), names))
                        if got: break
                        self.backtrack(sct, done)
                    if not got: continue  # nothing wanted: chop again
                    self.status = "Picking up " + got
                    tap("e", 0.6)
                    self.backtrack(sct, done)
                    self.status = "Feeding egg: " + got
                    self.play(sct, routes["to_base"])
                    tap("e", 0.6); wait(1)
        except InterruptedError:
            self.status = "Stopped"
        except Exception as e:
            self.status = f"Error: {e}"

root = tk.Tk()
App(root)
root.mainloop()

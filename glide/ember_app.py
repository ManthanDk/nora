"""Ember: a small always-on-top orb at the top-middle edge of the screen.

Click the orb for the panel (type or speak a task, pick a model, mute, stop).
Run with the Freefall venv:  python ember_app.py  [--selftest]

Privacy: nothing is saved or sent anywhere. Models run on this computer; the brain
keeps its task list in a temporary folder that is deleted on exit. No telemetry.
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import ttk

FROZEN = bool(getattr(sys, "frozen", False))  # true in the installed app (built with PyInstaller)
if FROZEN:  # installed: everything ships next to the app; downloaded models live in the user's own app-data folder
    ROOT = FREEFALL = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    CLIENT = ROOT / "freefall-windows.exe"
    KOKORO_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Ember" / "kokoro-model"
    CONFIG = ROOT / "glide.toml"
else:
    ROOT = Path(__file__).resolve().parent.parent  # ...\SKYDIVE
    FREEFALL = ROOT / "freefall"
    CLIENT = FREEFALL / "clients" / "target" / "release" / "freefall-windows.exe"
    if not CLIENT.exists():
        CLIENT = FREEFALL / "clients" / "target" / "debug" / "freefall-windows.exe"
    KOKORO_DIR = ROOT / "kokoro-model"
    CONFIG = ROOT / "glide.toml"
PORT = 8765
BRAIN_URL = f"ws://127.0.0.1:{PORT}/v1/session"
OLLAMA = "http://127.0.0.1:11434"
SPEECH = "parakeet:v3"  # ~1 s per clip on this CPU; whisper:small took ~6 s
KEY = "#010203"  # drawn as see-through

os.environ["FREEFALL_KOKORO_DIR"] = str(KOKORO_DIR)
os.environ["FREEFALL_TYPE_SPACES_OK"] = "1"
os.environ["FREEFALL_EMBER_RETURN_OK"] = "1"
if not FROZEN:
    sys.path.insert(0, str(FREEFALL / "src"))

from freefall.audio import ember_voice  # noqa: E402
from freefall.audio.refine import readback, refine  # noqa: E402


def ollama_models() -> list[str]:
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=3) as r:
            return [m["name"] for m in json.loads(r.read())["models"]]
    except Exception:
        return []


def port_open() -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


class Brain:
    """The Freefall brain server, started and stopped by this app only."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.data = Path(tempfile.mkdtemp(prefix="ember-"))
        self.lock = threading.RLock()
        self.closed = False

    def start(self, provider: str) -> None:
        with self.lock:
            if self.closed:
                return
            self._stop()
            env = {**os.environ, "FREEFALL_DATA_DIR": str(self.data)}
            self.proc = subprocess.Popen(
                ([sys.executable, "--freefall"] if FROZEN else [sys.executable, "-m", "freefall"]) + ["serve", "--provider", provider, "--decider", "local", "--port", str(PORT), "--config", str(CONFIG)],
                cwd=FREEFALL, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000,
            )
        for _ in range(60):
            if port_open():
                return
            time.sleep(0.25)

    def _stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                pass
        self.proc = None

    def stop(self) -> None:
        with self.lock:
            self._stop()

    def cleanup(self) -> None:
        with self.lock:
            self.closed = True
            self._stop()
        shutil.rmtree(self.data, ignore_errors=True)


class Ember:
    def __init__(self) -> None:
        self.q: queue.Queue = queue.Queue()
        self.brain = Brain()
        self.provider = "ollama:glide-qwen"
        self.live = True
        self.speak = True
        self.state = "idle"  # idle | listening | working | error
        self.job: subprocess.Popen | None = None
        self.stop_flag = threading.Event()
        self.listening = threading.Event()
        self.pending_confirm: threading.Event | None = None
        self.confirm_answer = "n"
        self.busy = threading.Lock()
        self.mic_busy = threading.Lock()
        self.job_lock = threading.Lock()
        atexit.register(self.brain.cleanup)
        self.phase = 0.0
        self.status_text = "Ember"

        r = self.root = tk.Tk()
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-transparentcolor", KEY)
        r.configure(bg=KEY)
        w, h = 160, 76
        sw = self.sw = r.winfo_screenwidth()
        r.geometry(f"{w}x{h}+{(sw - w) // 2}+0")
        self.cv = tk.Canvas(r, width=w, height=h, bg=KEY, highlightthickness=0)
        self.cv.pack()
        self.cv.bind("<Button-1>", lambda e: self.toggle_bar())
        self.cv.bind("<Shift-Button-3>", lambda e: self.quit())  # Shift + right-click quits; a plain right-click does nothing
        self.bar: tk.Toplevel | None = None
        self.settings: tk.Toplevel | None = None
        self.confirm_text = ""
        self.status_at = 0.0
        self.log_lines: list[str] = []
        self.draw()
        r.after(50, self.poll)
        threading.Thread(target=self.hotkey, daemon=True).start()
        threading.Thread(target=lambda: self.brain.start(self.provider), daemon=True).start()
        r.protocol("WM_DELETE_WINDOW", self.quit)

    # ---------------------------------------------------------------- orb
    def draw(self) -> None:
        import math

        c, p = self.cv, self.phase
        c.delete("all")
        cx, cy, R = 80, 26, 15
        core = {"idle": "#d97a24", "listening": "#ffb347", "working": "#ff8a2b", "error": "#e04b4b"}[self.state]
        pulse = 0.5 + 0.5 * math.sin(p * (4 if self.state != "idle" else 1.5))
        g = R + 5 + 2 * pulse  # a faint glow, nothing more
        c.create_oval(cx - g, cy - g, cx + g, cy + g, fill="#140c06", outline="")
        c.create_oval(cx - R, cy - R, cx + R, cy + R, fill="#100e0c", outline="#241d18")  # dark glass bead
        c.create_arc(cx - R + 3, cy - R + 3, cx + R - 3, cy + R - 3, start=110, extent=55, style="arc", outline="#3a322b")  # soft highlight
        r = 3.2 + 1.6 * pulse
        c.create_oval(cx - r - 2, cy - r - 2, cx + r + 2, cy + r + 2, fill="#3a1d0a", outline="")
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=core, outline="")  # glowing core
        if self.state == "working":
            a = (p * 220) % 360
            c.create_arc(cx - R - 2, cy - R - 2, cx + R + 2, cy + R + 2, start=a, extent=60, style="arc", outline="#ff8a2b", width=2)
        if self.state == "idle" and self.status_text and time.time() - self.status_at > 3:
            self.status_text = ""
        txt = self.status_text[:34]
        if txt:
            tw = int(6.2 * len(txt)) + 22
            self.rrect(c, cx - tw // 2, 50, cx + tw // 2, 68, 9, fill="#100e0c", outline="#241d18")
            c.create_text(cx, 59, text=txt, fill="#d9cdc0", font=("Segoe UI", 8))

    @staticmethod
    def rrect(c, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return c.create_polygon(pts, smooth=True, **kw)

    def tick(self) -> None:
        self.phase += 0.05
        self.draw()

    # ---------------------------------------------------------------- command bar
    W = 440

    def toggle_bar(self) -> None:
        if self.bar and self.bar.winfo_exists():
            self.bar.destroy()
            self.bar = None
            return
        b = self.bar = tk.Toplevel(self.root)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.attributes("-transparentcolor", KEY)
        b.configure(bg=KEY)
        self.bcv = tk.Canvas(b, width=self.W, height=60, bg=KEY, highlightthickness=0)
        self.bcv.pack()
        self.entry = tk.Entry(self.bcv, bg="#14110e", fg="#f3e9dc", insertbackground="#f3e9dc", relief="flat", font=("Segoe UI", 11))
        self.hint = "Ask Ember to do anything"
        self.entry.insert(0, self.hint)
        self.entry.configure(fg="#7d7165")
        self.entry.bind("<FocusIn>", self.hint_off)
        self.entry.bind("<Return>", lambda e: self.submit_entry())
        self.entry.bind("<Escape>", lambda e: self.toggle_bar())
        self.layout_bar()
        b.after(80, lambda: (b.lift(), self.entry.focus_force(), self.hint_off(None)))

    def hint_off(self, _e) -> None:
        if self.entry.get() == self.hint:
            self.entry.delete(0, "end")
        self.entry.configure(fg="#f3e9dc")

    def layout_bar(self) -> None:
        if not (self.bar and self.bar.winfo_exists()):
            return
        c = self.bcv
        lines = [l for l in self.log_lines[-2:]] if self.log_lines else []
        extra = (14 * len(lines) + 8) if lines else 0
        if self.confirm_text:
            extra += 46
        H = 56 + extra
        c.configure(height=H)
        c.delete("all")
        for w in c.place_slaves():
            if w is not self.entry:
                w.destroy()
        self.rrect(c, 1, 1, self.W - 1, H - 1, 18, fill="#100e0c", outline="#241d18")
        c.create_window(20, 28, window=self.entry, anchor="w", width=self.W - 130, height=30)
        icon = ("Segoe Fluent Icons", 13)
        mic_col = "#ffb347" if self.listening.is_set() else "#a89a8c"
        mic = c.create_text(self.W - 84, 28, text="", font=icon, fill=mic_col)
        stop = c.create_text(self.W - 52, 28, text="", font=icon, fill="#a89a8c")
        gear = c.create_text(self.W - 22, 28, text="", font=icon, fill="#a89a8c")
        c.tag_bind(mic, "<Button-1>", lambda e: self.toggle_listen())
        c.tag_bind(stop, "<Button-1>", lambda e: self.stop_all())
        c.tag_bind(gear, "<Button-1>", lambda e: self.toggle_settings())
        y = 56
        for l in lines:
            c.create_text(22, y, text=l[:64], fill="#8f8174", font=("Segoe UI", 8), anchor="w")
            y += 14
        if self.confirm_text:
            y += 8
            c.create_text(22, y + 4, text=("Ember wants to: " + self.confirm_text)[:60], fill="#e8dccf", font=("Segoe UI", 9), anchor="w")
            for i, (label, fill, yes) in enumerate((("Allow", "#c46a1d", True), ("Don't allow", "#2b231d", False))):
                x = 22 + i * 98
                t = f"btn{i}"
                self.rrect(c, x, y + 16, x + 88, y + 38, 10, fill=fill, outline="", tags=t)
                c.create_text(x + 44, y + 27, text=label, fill="white", font=("Segoe UI", 9), tags=t)
                c.tag_bind(t, "<Button-1>", lambda e, yes=yes: self.answer(yes))
        sw = self.sw
        self.bar.geometry(f"{self.W}x{H}+{(sw - self.W) // 2}+74")

    # ---------------------------------------------------------------- settings
    def toggle_settings(self) -> None:
        if self.settings and self.settings.winfo_exists():
            self.settings.destroy()
            self.settings = None
            return
        p = self.settings = tk.Toplevel(self.root)
        p.title("Ember settings")
        p.attributes("-topmost", True)
        p.configure(bg="#100e0c")
        p.geometry(f"300x190+{(self.sw + self.W) // 2 - 300}+150")
        st = ttk.Style(p)
        st.theme_use("clam")
        st.configure("TLabel", background="#100e0c", foreground="#d9cdc0")
        st.configure("TCheckbutton", background="#100e0c", foreground="#d9cdc0")
        st.configure("TCombobox", fieldbackground="#1b1713", background="#1b1713", foreground="#f3e9dc", arrowcolor="#a89a8c")
        pad = {"padx": 14, "pady": 5}
        ttk.Label(p, text="Model (runs on this computer)").pack(anchor="w", **pad)
        models = ["ollama:" + m.split(":latest")[0] for m in ollama_models()] or [self.provider]
        self.model_var = tk.StringVar(value=self.provider)
        cb = ttk.Combobox(p, textvariable=self.model_var, values=models, state="readonly")
        cb.pack(fill="x", **pad)
        cb.bind("<<ComboboxSelected>>", lambda e: self.set_model(self.model_var.get()))
        self.live_var = tk.BooleanVar(value=self.live)
        ttk.Checkbutton(p, text="Live (off = practice only)", variable=self.live_var,
                        command=lambda: setattr(self, "live", self.live_var.get())).pack(anchor="w", **pad)
        self.speak_var = tk.BooleanVar(value=self.speak)
        ttk.Checkbutton(p, text="Ember speaks", variable=self.speak_var, command=self.set_speak).pack(anchor="w", **pad)
        ttk.Label(p, text="Nothing is saved. All on this computer.", foreground="#7d7165").pack(anchor="w", **pad)

    def say_log(self, line: str) -> None:
        self.log_lines.append(line)
        self.log_lines = self.log_lines[-200:]
        self.layout_bar()

    def set_speak(self) -> None:
        self.speak = self.speak_var.get()
        os.environ["FREEFALL_EMBER_MUTE"] = "0" if self.speak else "1"

    def set_model(self, provider: str) -> None:
        self.provider = provider
        self.status("Switching model...")
        threading.Thread(target=lambda: (self.brain.start(provider), self.q.put(("status", "Ember"))), daemon=True).start()

    def status(self, text: str, state: str | None = None) -> None:
        self.status_text = text
        if state:
            self.state = state

    # ---------------------------------------------------------------- tasks
    def submit_entry(self) -> None:
        t = self.entry.get().strip()
        if t:
            self.entry.delete(0, "end")
            self.submit(t)

    def submit(self, raw: str) -> None:
        from freefall.audio.utterance import is_stop

        if is_stop(raw):
            self.stop_all()
            return
        if not self.busy.acquire(blocking=False):  # one task list at a time; a second request waits for Stop or the end
            self.say_log("Ember is busy. Say stop Ember first.")
            return
        self.stop_flag.clear()
        threading.Thread(target=self.guarded_pipeline, args=(raw,), daemon=True).start()

    def guarded_pipeline(self, raw: str) -> None:
        try:
            self.pipeline(raw)
        finally:
            self.busy.release()

    def say(self, text: str) -> None:
        self.q.put(("log", "Ember: " + text))
        if self.speak:
            ember_voice.speak(text)

    def pipeline(self, raw: str) -> None:
        self.q.put(("state", "working", "Understanding..."))
        self.q.put(("log", "You: " + raw))
        tasks = refine(raw)
        line = readback(tasks)
        self.say(line)
        for _ in range(8):  # 2 seconds to say "stop Ember" or press Stop; the readback is the only confirmation
            if self.stop_flag.is_set():
                self.q.put(("state", "idle", "Stopped"))
                return
            time.sleep(0.25)
        for i, task in enumerate(tasks, 1):
            if self.stop_flag.is_set():
                break
            label = f"Task {i} of {len(tasks)}: {task}" if len(tasks) > 1 else task
            self.q.put(("state", "working", label))
            self.q.put(("log", f"-> {label}"))
            ok = self.run_client(task)
            if not ok:
                self.q.put(("state", "error", "That did not finish"))
                self.say("That did not finish.")
                return
        if self.stop_flag.is_set():
            self.q.put(("state", "idle", "Stopped"))
        else:
            self.q.put(("state", "idle", "Done"))
            self.say("Done.")

    def run_client(self, task: str) -> bool:
        if not port_open():
            self.brain.start(self.provider)
        mode = "drive" if self.live else "dry-run"
        cmd = [str(CLIENT), "--brain", BRAIN_URL, "--text", task, "--mode", mode, "--yes", "--ask", "--seconds", "170"]
        if self.live:
            cmd.append("--allow-drive")
        with self.job_lock:
            if self.stop_flag.is_set():
                return False
            self.job = job = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                              bufsize=1, creationflags=0x08000000)
        failed = False
        wants = None  # an Allow? line counts only right after a "wants to" line
        for line in job.stdout:
            line = line.strip()
            if line.startswith("Freefall wants to:"):
                wants = line[len("Freefall wants to:"):].strip()
            elif line.startswith("Allow?") and wants is not None:
                ev = self.pending_confirm = threading.Event()
                self.confirm_answer = "n"  # never carry an old answer into a new question
                self.q.put(("confirm", wants))
                got = ev.wait(60)
                answer = self.confirm_answer if got and not self.stop_flag.is_set() else "n"
                wants = None
                self.pending_confirm = None
                try:
                    job.stdin.write(answer + "\n")
                    job.stdin.flush()
                except OSError:
                    break
            elif "ok=false" in line or line.startswith("error:") or "brain error" in line:
                failed = True
                self.q.put(("log", line[:140]))
            elif line.startswith("c_"):
                self.q.put(("log", line[:140]))
        job.wait()
        return job.returncode == 0 and not failed and not self.stop_flag.is_set()

    def answer(self, yes: bool) -> None:
        self.confirm_answer = "y" if yes else "n"
        if self.pending_confirm:
            self.pending_confirm.set()
        self.confirm_text = ""
        self.layout_bar()

    def stop_all(self) -> None:
        self.stop_flag.set()
        ember_voice.stop()
        self.listening.clear()
        if self.pending_confirm:
            self.confirm_answer = "n"
            self.pending_confirm.set()
        with self.job_lock:
            job = self.job
        if job and job.poll() is None:
            job.kill()  # shortcut: kill, not a graceful stop; the client's own exit releases held keys (Drop), upgrade if that proves flaky
        self.status("Stopped", "idle")
        self.status_at = time.time()
        self.say_log("Stopped.")

    # ---------------------------------------------------------------- voice in
    def toggle_listen(self) -> None:
        if self.listening.is_set():
            self.listening.clear()
        elif not self.mic_busy.acquire(blocking=False):
            return  # the last recording is still finishing
        else:
            self.listening.set()
            threading.Thread(target=self.listen_guarded, daemon=True).start()
        self.layout_bar()

    def listen_guarded(self) -> None:
        try:
            self.listen()
        finally:
            self.mic_busy.release()

    def listen(self) -> None:
        try:
            import numpy as np
            import sounddevice as sd
            from freefall.audio import local_speech as ls

            if ls.problem(SPEECH):
                self.q.put(("log", "Voice input is not installed yet. Type for now."))
                self.listening.clear()
                return
            self.q.put(("state", "listening", "Listening..."))
            rate, chunks, quiet, heard = 16000, [], 0, False
            with sd.InputStream(samplerate=rate, channels=1, dtype="int16") as s:
                t0 = time.time()
                while self.listening.is_set() and time.time() - t0 < 30:
                    data, _ = s.read(1600)
                    chunks.append(data.copy())
                    loud = float(np.abs(data).mean()) > 300
                    heard, quiet = heard or loud, 0 if loud else quiet + 1
                    if heard and quiet > 12:  # about 1.2 s of silence after speech
                        break
            self.listening.clear()
            if not heard:
                self.q.put(("state", "idle", "I did not hear anything"))
                return
            self.q.put(("state", "working", "Transcribing..."))
            text = ls._run(SPEECH, np.concatenate(chunks).tobytes(), rate)
            if text:
                self.q.put(("submit", text))
            else:
                self.q.put(("state", "idle", "I did not catch that"))
        except Exception as exc:
            self.listening.clear()
            self.q.put(("state", "error", "Mic problem"))
            self.q.put(("log", f"Mic problem: {exc}"))

    def hotkey(self) -> None:
        """Ctrl+Alt+E starts or stops listening, from anywhere."""
        try:
            import ctypes
            from ctypes import wintypes

            u = ctypes.windll.user32
            if not u.RegisterHotKey(None, 1, 0x0002 | 0x0001, ord("E")):
                return
            msg = wintypes.MSG()
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                if msg.message == 0x0312:
                    self.q.put(("listen",))
        except Exception:
            pass

    # ---------------------------------------------------------------- loop
    def poll(self) -> None:
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "state":
                    self.status(m[2], m[1])
                elif m[0] == "status":
                    self.status(m[1], "idle")
                elif m[0] == "log":
                    self.say_log(m[1])
                elif m[0] == "submit":
                    self.submit(m[1])
                elif m[0] == "listen":
                    self.toggle_listen()
                elif m[0] == "confirm":
                    self.status("Waiting for your OK", "listening")
                    self.confirm_text = m[1]
                    if not (self.bar and self.bar.winfo_exists()):
                        self.toggle_bar()
                    self.layout_bar()
        except queue.Empty:
            pass
        try:
            self.tick()
        except tk.TclError:
            return
        self.root.after(50, self.poll)

    def quit(self) -> None:
        self.stop_all()
        self.brain.cleanup()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def selftest() -> int:
    """Headless checks: no window, nothing spoken, nothing sent anywhere but this computer."""
    ok = True

    def check(name: str, cond: bool, extra: str = "") -> None:
        nonlocal ok
        ok &= bool(cond)
        print(("PASS " if cond else "FAIL ") + name, extra)

    check("client built", CLIENT.exists())
    check("kokoro model", (KOKORO_DIR / "kokoro-v1.0.int8.onnx").exists())
    check("ollama reachable", bool(ollama_models()), str(ollama_models()))
    t = refine("Ember, um open notepad then type hello")
    check("refine splits and drops the wake word", len(t) == 2 and "ember" not in t[0].lower(), str(t))
    b = Brain()
    b.start("ollama:glide-qwen")
    check("brain starts", port_open())
    b.cleanup()
    time.sleep(0.5)
    check("brain stopped and data folder removed", not port_open() and not b.data.exists())
    return 0 if ok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    Ember().run()

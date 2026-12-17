"""The Ember ball: a glossy amber crystal drawn with real per-pixel transparency (no box, smooth edges, faint outer glow).

A sheen sweeps across it every SHEEN_EVERY seconds. Windows only; pure ctypes + numpy, nothing leaves the computer.
"""

from __future__ import annotations

import ctypes
import math
import threading
import time
from ctypes import wintypes

import numpy as np

SHEEN_EVERY = 18.0  # seconds between glossy sweeps (changeable in settings)
SHEEN_LEN = 1.2
SHEEN_N = 36  # frames in one shine sweep
CYCLES = {  # state: (seconds per cycle, frames, outer glow strength)
    "idle": (6.0, 60, 0.30), "listening": (1.8, 54, 0.45), "working": (1.2, 36, 0.40), "error": (0.8, 24, 0.40),
}
K = 3  # supersampling for smooth edges
# each state has its own colour: the ball is rose at rest, and its hue turns for every state (degrees round the colour wheel)
HUES = {"idle": 0, "listening": -147, "thinking": 53, "doing": 148, "speaking": -72, "error": 13, "waking": 90}
BASE = {"thinking": "working", "doing": "working", "waking": "working", "speaking": "idle"}  # which animation each state plays
CHAT_USER, CHAT_EMBER = (150, 205, 255), (255, 170, 190)  # the bubble: your words blue, Ember's words rose
STEP_COL = {"done": (120, 150, 125), "doing": (255, 236, 190), "todo": (190, 175, 165), "failed": (255, 120, 120)}

u, g = ctypes.windll.user32, ctypes.windll.gdi32
u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u.DefWindowProcW.restype = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


V = ctypes.c_void_p  # 64-bit handles must not be truncated to int
u.GetDC.restype, u.GetDC.argtypes = V, [V]
g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = V, [V]
g.SelectObject.restype, g.SelectObject.argtypes = V, [V, V]
g.CreateDIBSection.restype = V
g.CreateDIBSection.argtypes = [V, V, wintypes.UINT, V, V, wintypes.DWORD]
u.CreateWindowExW.restype = V
u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, V, V, V, V]
u.ShowWindow.argtypes = [V, ctypes.c_int]
u.DestroyWindow.argtypes = [V]
u.UpdateLayeredWindow.argtypes = [V, V, V, V, V, V, wintypes.DWORD, V, wintypes.DWORD]
u.LoadCursorW.restype, u.LoadCursorW.argtypes = V, [V, V]
u.RegisterClassExW.argtypes = [V]
u.SetCapture.argtypes = [V]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HANDLE)]


class BLEND(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_ubyte)]


class BMI(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG), ("planes", wintypes.WORD),
                ("bpp", wintypes.WORD), ("comp", wintypes.DWORD), ("img", wintypes.DWORD), ("xp", wintypes.LONG),
                ("yp", wintypes.LONG), ("used", wintypes.DWORD), ("imp", wintypes.DWORD)]


def _stops(d, stops):
    xs = [s[0] for s in stops]
    return np.stack([np.interp(d, xs, [s[1][c] for s in stops]) for c in range(3)], axis=-1)


GLOW_RGB = np.array([1.0, 0.30, 0.42])  # the soft light around the ball: pink-red


class Renderer:
    """A glowing plasma sphere: deep crimson body, bright pink-white veins, a white-hot ragged rim that slowly boils.
    Every moving part is a sum of sine waves with whole-number time frequencies, so a cycle loops with no jump."""

    def __init__(self, scale: float) -> None:
        self.D = int(round(44 * scale))  # ball diameter in real pixels
        self.m = int(round(19 * scale))  # room for the glow
        self.S = self.D + 2 * self.m
        n = self.S * K
        ax = (np.arange(n) + 0.5 - n / 2) / (self.D * K / 2)
        self.px, self.py = np.meshgrid(ax, ax)
        self.r = np.hypot(self.px, self.py)
        self.th = np.arctan2(self.py, self.px)
        self.scale = scale
        rng = np.random.default_rng(7)  # fixed, so the ball always looks the same
        ang = rng.uniform(0, 2 * np.pi, 14)
        self.kx, self.ky = np.cos(ang), np.sin(ang)
        self.kk = np.concatenate([rng.uniform(5.0, 8.0, 7), rng.uniform(10.0, 16.0, 7)])  # coarse and fine vein waves
        self.kt = rng.integers(1, 3, 14)  # whole cycles per loop
        self.kp = rng.uniform(0, 2 * np.pi, 14)
        self.ek = np.array([3, 5, 8, 11, 17, 23])  # edge wobble: waves around the circle
        self.ea = np.array([0.008, 0.008, 0.014, 0.018, 0.016, 0.013])
        self.et = rng.integers(1, 3, 6)
        self.ep = rng.uniform(0, 2 * np.pi, 6)
        self.edge_r = None

    def frame(self, pulse: float, glow: float, sheen: float | None, ring: float | None = None, phase: float = 0.0) -> bytes:
        w = 2 * math.pi * phase
        px, py, r = self.px, self.py, self.r
        # the ragged edge of the sphere
        wob = sum(a * np.sin(k * self.th + 2 * math.pi * t * phase + p) for k, a, t, p in zip(self.ek, self.ea, self.et, self.ep))
        R = 0.93 + wob
        d = r / R
        inside = d <= 1.0
        # veins: ridged noise (bright thin lines where the waves cross zero), a coarse and a fine layer
        coarse = sum(np.sin(self.kk[i] * (px * self.kx[i] + py * self.ky[i]) + w * self.kt[i] + self.kp[i]) for i in range(7)) / 3.2
        fine = sum(np.sin(self.kk[i] * (px * self.kx[i] + py * self.ky[i]) + w * self.kt[i] + self.kp[i]) for i in range(7, 14)) / 3.2
        v1 = (1 - np.abs(np.clip(coarse, -1, 1))) ** 7
        v2 = (1 - np.abs(np.clip(fine, -1, 1))) ** 9
        body = np.array([0.22, 0.015, 0.06]) + np.clip(d, 0, 1)[..., None] ** 1.6 * np.array([0.50, 0.06, 0.14])
        veins = ((v1 * 0.95 + v2 * 0.7) * (0.30 + 0.9 * np.clip(d, 0, 1) ** 1.3))[..., None] * np.array([1.0, 0.50, 0.62])
        rim = (np.clip((d - 0.62) / 0.38, 0, 1) ** 1.5 * (0.7 + 0.5 * (v1 + v2)))[..., None] * np.array([1.0, 0.86, 0.90])
        col = body + (veins + rim) * (0.88 + 0.24 * pulse)
        if sheen is not None:  # the periodic shine: a soft light sweep across the sphere
            q = px * 0.82 - py * 0.57
            col = col + (np.exp(-((q - (-1.7 + 3.4 * sheen)) / 0.2) ** 2) * 0.42)[..., None] * np.array([1.0, 0.8, 0.85])
        col = np.clip(col, 0, 1)
        # light around the ball, following the ragged edge
        dist = np.clip(r - R, 0, None) * (self.D / 2)
        ga = np.exp(-dist / (3.4 * self.scale)) * (r > R) * glow  # only a small light hugging the edge
        if ring is not None:  # listening: a soft glow breathes out and in around the ball (breathing swell)
            s = 0.5 - 0.5 * math.cos(2 * math.pi * ring)
            fade = np.clip((1.78 - r) / 0.55, 0, 1) ** 2  # reaches zero before the window edge, so no square shows
            wide = np.exp(-np.clip(r - R, 0, None) / (0.22 + 0.2 * s)) * (r > R) * (0.4 + 0.5 * s) * fade
            ga = np.clip(np.maximum(ga, wide), 0, 1)
        edge = 1.0 + self.m / (self.D / 2)  # the glow must be fully gone by the window's edge, in a circle, so no box shows
        ga = ga * np.clip((edge - r) / (0.55 * (edge - 1.0)), 0, 1) ** 2
        ga = np.where(ga < 0.012, 0.0, ga)
        alpha = np.where(inside, 1.0, ga)
        rgb = np.where(inside[..., None], col, GLOW_RGB)
        pre = rgb * alpha[..., None]
        n = self.S
        pre = pre.reshape(n, K, n, K, 3).mean(axis=(1, 3))
        al = alpha.reshape(n, K, n, K).mean(axis=(1, 3))
        out = np.empty((n, n, 4), np.uint8)
        out[..., 0] = pre[..., 2] * 255  # BGRA, premultiplied
        out[..., 1] = pre[..., 1] * 255
        out[..., 2] = pre[..., 0] * 255
        out[..., 3] = al * 255
        return out.tobytes()


class Ball:
    """get_state() -> 'idle' | 'listening' | 'working' | 'error'; on_click() runs on the ball's own thread."""

    def __init__(self, on_click, get_state, on_quit=None) -> None:
        self.on_click, self.get_state, self.on_quit = on_click, get_state, on_quit
        try:
            dpi = u.GetDpiForSystem()
        except Exception:
            dpi = 96
        self.scale = dpi / 96
        self.rd = Renderer(self.scale)
        S = self.rd.S
        sc = self.scale
        self.W = max(S, int(360 * sc))  # wide enough for the chat bubble as well as the little pill under the ball
        self.pill_h, self.pill_y = int(22 * sc), self.rd.m + self.rd.D + int(5 * sc)
        self.H0 = self.pill_y + self.pill_h + int(3 * sc)  # the ball and its word
        self.line_h, self.pad = int(16 * sc), int(10 * sc)
        self.bub_y = self.pill_y + self.pill_h + int(4 * sc)
        self.bub_h = 6 * self.line_h + 2 * self.pad  # the most the bubble ever grows
        self.H = self.bub_y + self.bub_h + int(3 * sc)  # the window also holds the bubble; its empty part lets clicks through
        self.x = (u.GetSystemMetrics(0) - self.W) // 2
        self.y = -int(self.rd.m * 0.6)
        self.panel_y = self.y + self.H0 + int(6 * sc)
        self.get_bubble = lambda: None  # {"mode": "chat", "items": [(who, text)]} or {"mode": "task", "title", "steps": [(text, state)]}
        self._bw = self._bh = 0.0
        self._bspec = None
        self.get_label = lambda: ""
        self.on_move = None
        self.on_stop = None  # called when the little stop button beside the ball is clicked
        self.keep_stop = None  # returns True while the stop button must stay visible (the text bar is open)
        self._stop_down = False
        self._sa, self._la, self._label = 0.0, 0.0, ""  # fade levels of the stop button and the label
        self._drag = None
        self._pills: dict = {}
        self.running = True
        self.sheen_every = SHEEN_EVERY
        self.flash_until = 0.0
        self._cache: dict = {}
        threading.Thread(target=self._prepare, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()

    def close(self) -> None:
        self.running = False
        self._untray()

    def _clamp(self, x: int, y: int):
        """Keep the ball on the screen; the ball itself may touch any edge."""
        r = wintypes.RECT()
        u.SystemParametersInfoW(48, 0, ctypes.byref(r), 0)  # the work area (excludes the taskbar)
        off = (self.W - self.rd.D) // 2
        return (max(r.left - off, min(x, r.right - off - self.rd.D)),
                max(r.top - self.rd.m + 2, min(y, r.bottom - self.H0)))

    def _prepare(self) -> None:
        """Draw every animation frame once, ahead of time, so playback is a smooth 30 fps instead of live drawing."""
        for st, (period, n, glow) in CYCLES.items():
            for i in range(n):
                p = i / n
                pulse = 0.5 + 0.5 * math.sin(2 * math.pi * p)
                self._cache[(st, i)] = self.rd.frame(pulse, glow, None, p if st == "listening" else None, phase=p)
        S, D = self.rd.S, self.rd.D  # the shine is a light band added on top of the playing frame, so the boiling never skips
        ax = (np.arange(S) + 0.5 - S / 2) / (D / 2)
        q = ax[None, :] * 0.82 - ax[:, None] * 0.57
        self._bands = [np.exp(-((q - (-1.7 + 3.4 * i / SHEEN_N)) / 0.2) ** 2) * 0.5 for i in range(SHEEN_N)]

    def _shine(self, base: bytes, band) -> bytes:
        a = np.frombuffer(base, np.uint8).reshape(self.rd.S, self.rd.S, 4).astype(np.float32)
        a[..., :3] += (band * a[..., 3] / 255.0)[..., None] * np.array([0.85, 0.8, 1.0], np.float32) * 255
        return np.clip(a, 0, 255).astype(np.uint8).tobytes()

    def _tint(self, data: bytes, deg: float) -> bytes:
        """Turn the ball's colour round the colour wheel (the frames are premultiplied BGRA, so the turn is a plain matrix)."""
        m = self._mats.get(deg) if hasattr(self, "_mats") else None
        if m is None:
            self._mats = getattr(self, "_mats", {})
            c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
            m = self._mats[deg] = np.array([
                [.213 + .787 * c - .213 * s, .715 - .715 * c - .715 * s, .072 - .072 * c + .928 * s],
                [.213 - .213 * c + .143 * s, .715 + .285 * c + .140 * s, .072 - .072 * c - .283 * s],
                [.213 - .213 * c - .787 * s, .715 - .715 * c + .715 * s, .072 + .928 * c + .072 * s]], np.float32)
        a = np.frombuffer(data, np.uint8).reshape(-1, 4).astype(np.float32)
        rgb = a[:, [2, 1, 0]] @ m.T
        al = a[:, 3:4]
        out = np.empty_like(a)
        out[:, 0:3] = np.clip(rgb[:, ::-1], 0, al)  # never brighter than its own opacity, or the premultiplied pixel would be invalid
        out[:, 3:4] = al
        return out.astype(np.uint8).tobytes()

    def _font(self):
        if not hasattr(self, "_f"):
            from PIL import ImageFont
            self._f = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", int(12 * self.scale * 3))
        return self._f

    def _wrap(self, text, width):
        """Cut text into lines no wider than `width` real pixels."""
        f, out, cur = self._font(), [], ""
        for w in text.split():
            trial = (cur + " " + w).strip()
            if f.getlength(trial) / 3 <= width or not cur:
                cur = trial
            else:
                out.append(cur)
                cur = w
        return out + ([cur] if cur else [])

    def _layout(self, spec):
        """-> (lines [(kind, text, colour)], target width, target height). The newest lines stay; older ones scroll off the top."""
        inner = self.W - int(8 * self.scale) - 2 * self.pad - int(14 * self.scale)
        f, lines = self._font(), []
        if spec["mode"] == "task":
            lines.append(("title", spec["title"] if len(spec["title"]) <= 44 else spec["title"][:43] + "\u2026", (255, 215, 224)))
            steps = spec["steps"]
            # the step to light up: a failed one, else the first one not done yet
            cur = next((i for i, s in enumerate(steps) if s[1] == "failed"), None)
            if cur is None:
                cur = next((i for i, s in enumerate(steps) if s[1] != "done"), len(steps) - 1)
            room = 4 if any(s[2] for s in steps) or spec.get("final") else 5
            lo = max(0, min(cur - 1, len(steps) - room))
            for tx, st, why in steps[lo:lo + room]:
                shown = "doing" if (st == "todo" and steps.index((tx, st, why)) == cur and spec.get("lit", True) and not spec.get("final")) else st
                lines.append((shown, tx[:44], STEP_COL[shown]))
                if why:
                    lines.append(("why", why[:46], (255, 150, 150)))
            if spec.get("final"):
                lines.append(("title", "Done", (150, 230, 160)))
        else:
            for who, text in spec["items"][-3:]:
                lines += [(who, ln, CHAT_USER if who == "you" else CHAT_EMBER) for ln in self._wrap(text, inner)]
            lines = lines[-5:]
        widest = max((f.getlength(ln[1]) / 3 for ln in lines), default=0)
        w = min(self.W - int(8 * self.scale), int(widest + 2 * self.pad + int(16 * self.scale)))
        return lines, max(w, int(70 * self.scale)), len(lines) * self.line_h + 2 * self.pad

    def _bubble(self, spec, w, h):
        """The bubble as premultiplied BGRA, w x h, smooth edges."""
        from PIL import Image, ImageDraw

        k, sc = 3, self.scale
        lines, _, _ = self._layout(spec)
        im = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=min(h, int(16 * sc)) * k, fill=(11, 8, 10, 238), outline=(255, 90, 120, 150), width=k)
        y = self.pad
        for kind, text, col in lines:
            cy = (y + self.line_h // 2) * k
            x = self.pad * k
            if kind in ("done", "doing", "todo", "failed"):
                r = int(4 * sc * k)
                cx = x + r
                if kind == "done":
                    d.line((cx - r, cy, cx - r // 3, cy + r * 2 // 3, cx + r, cy - r // 2), fill=col + (255,), width=int(1.6 * k))
                elif kind == "doing":
                    d.polygon([(cx - r // 2, cy - r), (cx - r // 2, cy + r), (cx + r, cy)], fill=col + (255,))
                elif kind == "failed":
                    d.line((cx - r, cy - r, cx + r, cy + r), fill=col + (255,), width=int(1.6 * k))
                    d.line((cx - r, cy + r, cx + r, cy - r), fill=col + (255,), width=int(1.6 * k))
                else:
                    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=col + (255,), width=int(1.4 * k))
                x += 2 * r + int(7 * sc * k)
            elif kind == "why":
                x += int(16 * sc * k)
            elif kind in ("you", "ember"):
                r = int(2.5 * sc * k)
                d.ellipse((x, cy - r, x + 2 * r, cy + r), fill=col + (255,))
                x += 2 * r + int(6 * sc * k)
            d.text((x, cy), text, font=self._font(), fill=col + (255,), anchor="lm")
            if kind == "done":  # finished steps are crossed out
                d.line((x, cy, x + self._font().getlength(text), cy), fill=col + (230,), width=int(1.3 * k))
            y += self.line_h
        im = im.resize((w, h), Image.LANCZOS)
        a = np.asarray(im).astype(np.float32)
        al = a[..., 3:4] / 255.0
        return np.concatenate([a[..., 2:3] * al, a[..., 1:2] * al, a[..., 0:1] * al, a[..., 3:4]], axis=-1).astype(np.uint8)

    def _pill(self, text: str):
        """A small dark rounded label as premultiplied BGRA, smooth edges (drawn 3x then shrunk)."""
        if text in self._pills:
            return self._pills[text]
        from PIL import Image, ImageDraw, ImageFont

        sc, k = self.scale, 3
        font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", int(12 * sc * k))
        tw = int(font.getlength(text))
        w, h = tw + int(24 * sc * k), self.pill_h * k
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=(11, 8, 10, 238), outline=(255, 90, 120, 150), width=k)
        d.text((w // 2, h // 2), text, font=font, fill=(239, 230, 218, 255), anchor="mm")
        im = im.resize((w // k, h // k), Image.LANCZOS)
        a = np.asarray(im).astype(np.float32)
        al = a[..., 3:4] / 255.0
        out = np.concatenate([a[..., 2:3] * al, a[..., 1:2] * al, a[..., 0:1] * al, a[..., 3:4]], axis=-1).astype(np.uint8)
        return self._pills.setdefault(text, out)

    def _stop_geom(self):
        """(centre x, centre y, radius, sprite half-size) of the stop button, in the ball window's pixels."""
        r = int(14 * self.scale)
        return self.W // 2 + self.rd.D // 2 + int(9 * self.scale) + r, self.rd.m + self.rd.D // 2, r, r + int(10 * self.scale)

    def _stop_sprite(self):
        """A small glossy red-amber button with a soft glow and a rounded-square stop mark; premultiplied BGRA."""
        if hasattr(self, "_stop_img"):
            return self._stop_img
        from PIL import Image, ImageDraw, ImageFilter

        _, _, r, hs = self._stop_geom()
        k = 4
        n = 2 * hs * k
        yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
        d = np.hypot(xx - n / 2, yy - n / 2) / (r * k)  # 1.0 at the button's edge
        glow = np.clip(1 - np.clip(d - 1, 0, None) / ((hs - r) / r), 0, 1) ** 2.2 * 0.55  # soft outer glow, zero at the sprite edge
        body = np.clip(1 - d, 0, 1)
        inside = (d <= 1.0).astype(np.float32)
        light = np.clip(1 - np.hypot(xx - n / 2 + 0.3 * r * k, yy - n / 2 + 0.45 * r * k) / (r * k * 1.1), 0, 1)
        rgb = np.zeros((n, n, 3), np.float32)
        rgb[..., 0] = np.clip(205 + 50 * light, 0, 255)
        rgb[..., 1] = np.clip(48 + 120 * light ** 1.6, 0, 255)
        rgb[..., 2] = np.clip(32 + 70 * light ** 2, 0, 255)
        rgb = rgb * (0.78 + 0.22 * body[..., None]) * inside[..., None] + np.array([255, 90, 55], np.float32) * (1 - inside[..., None])
        edge = np.clip((1.0 - d) * r * k / 2.5, 0, 1)  # anti-aliased rim
        alpha = np.maximum(edge * inside, glow * (1 - inside))
        im = Image.fromarray(np.dstack([rgb, alpha * 255]).astype(np.uint8), "RGBA")
        g = ImageDraw.Draw(im)
        s = int(r * k * 0.42)
        g.rounded_rectangle((n // 2 - s, n // 2 - s, n // 2 + s, n // 2 + s), radius=int(s * 0.3), fill=(110, 18, 10, 150))  # a deep-red inset, no white
        im = im.resize((2 * hs, 2 * hs), Image.LANCZOS)
        a = np.asarray(im).astype(np.float32)
        al = a[..., 3:4] / 255.0
        self._stop_img = np.concatenate([a[..., 2:3] * al, a[..., 1:2] * al, a[..., 0:1] * al, a[..., 3:4]], axis=-1).astype(np.uint8)
        return self._stop_img

    def _on_stop_button(self, lp) -> bool:
        x, y = lp & 0xFFFF, (lp >> 16) & 0xFFFF
        cx, cy, r, _ = self._stop_geom()
        return (x - cx) ** 2 + (y - cy) ** 2 <= (r + int(3 * self.scale)) ** 2

    def stop_shown(self) -> bool:
        return False  # shortcut: the red button beside the ball was dropped (the stop button lives in the text bar); delete _stop_* code if it stays off

    def _compose(self, ball_bytes: bytes, label: str) -> bytes:
        S, W, H = self.rd.S, self.W, self.H
        canvas = np.zeros((H, W, 4), np.uint8)
        x0 = (W - S) // 2
        canvas[0:S, x0:x0 + S] = np.frombuffer(ball_bytes, np.uint8).reshape(S, S, 4)[: min(S, H)]
        # the stop button and the label ease in and out (about a fifth of a second) instead of popping
        self._sa += ((1.0 if self.stop_shown() else 0.0) - self._sa) * 0.3
        if label:
            self._label = label
        self._la += ((1.0 if label else 0.0) - self._la) * 0.3
        if self._sa > 0.03:
            cx, cy, _, hs = self._stop_geom()
            sp = self._stop_sprite().astype(np.float32) * self._sa  # premultiplied, so scaling everything fades it
            region = canvas[cy - hs:cy + hs, cx - hs:cx + hs].astype(np.float32)
            sa = sp[..., 3:4] / 255.0
            canvas[cy - hs:cy + hs, cx - hs:cx + hs] = np.clip(sp + region * (1 - sa), 0, 255).astype(np.uint8)
        spec = None
        try:
            spec = self.get_bubble()
        except Exception:
            pass
        if spec:
            self._bspec = spec
            tl, tw, th = self._layout(spec)
        # grows wider first, then taller; goes away shorter first, then narrower
        if spec:
            self._bw += (tw - self._bw) * 0.4
            if self._bw > tw * 0.8 or th < self._bh:
                self._bh += (th - self._bh) * 0.4
        else:
            self._bh += (0 - self._bh) * 0.45
            if self._bh < 6 * self.scale:
                self._bw += (0 - self._bw) * 0.5
        bw, bh = int(round(self._bw)), int(round(self._bh))
        if self._bspec and bw > 16 * self.scale and bh > 8 * self.scale:
            sp = self._bubble(self._bspec, bw, min(bh, self.bub_h)).astype(np.float32)
            bx, by = (W - bw) // 2, self.bub_y
            region = canvas[by:by + sp.shape[0], bx:bx + bw].astype(np.float32)
            sa = sp[..., 3:4] / 255.0
            canvas[by:by + sp.shape[0], bx:bx + bw] = np.clip(sp + region * (1 - sa), 0, 255).astype(np.uint8)
        if self._la > 0.03 and self._label:
            p = self._pill(self._label)
            ph, pw = p.shape[:2]
            px = (W - pw) // 2
            pf = p.astype(np.float32) * self._la
            region = canvas[self.pill_y:self.pill_y + ph, px:px + pw].astype(np.float32)
            pa = pf[..., 3:4] / 255.0
            canvas[self.pill_y:self.pill_y + ph, px:px + pw] = np.clip(pf + region * (1 - pa), 0, 255).astype(np.uint8)
        return canvas.tobytes()

    def _tray(self, hwnd) -> None:
        """A tray icon, so Ember can be quit from the taskbar even when the ball is hidden. Right-click: Quit Ember."""
        try:
            class NID(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                            ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HANDLE), ("szTip", wintypes.WCHAR * 128),
                            ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD), ("szInfo", wintypes.WCHAR * 256),
                            ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                            ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HANDLE)]
            import os, sys
            icon = None
            for cand in (os.path.join(os.path.dirname(sys.executable), "ember.ico"),
                         os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build-tools", "ember.ico")):
                if os.path.exists(cand):
                    icon = u.LoadImageW(None, cand, 1, 16, 16, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
                    break
            if not icon:
                icon = ctypes.windll.shell32.ExtractIconW(None, sys.executable, 0) or u.LoadIconW(None, 32512)
            nid = NID(); nid.cbSize = ctypes.sizeof(NID); nid.hWnd = hwnd; nid.uID = 1; nid.uFlags = 0x7  # MESSAGE | ICON | TIP
            nid.uCallbackMessage = 0x8001; nid.hIcon = icon; nid.szTip = "Ember (right-click to quit)"
            self._nid = nid
            self.tray_ok = bool(ctypes.windll.shell32.Shell_NotifyIconW(0, ctypes.byref(nid)))  # NIM_ADD
        except Exception:
            self.tray_ok = False

    def _untray(self) -> None:
        try:
            if getattr(self, "_nid", None):
                ctypes.windll.shell32.Shell_NotifyIconW(2, ctypes.byref(self._nid))  # NIM_DELETE
        except Exception:
            pass

    def _loop(self) -> None:
        S, W, H = self.rd.S, self.W, self.H

        def proc(hwnd, msg, wp, lp):
            if msg == 0x0201:  # WM_LBUTTONDOWN: maybe a click, maybe the start of a drag
                if self.stop_shown() and self._on_stop_button(lp):
                    self._stop_down = True
                    return 0
                pt = wintypes.POINT()
                u.GetCursorPos(ctypes.byref(pt))
                self._drag = (pt.x, pt.y, self.x, self.y, False)
                u.SetCapture(hwnd)
                return 0
            if msg == 0x0200 and self._drag:  # WM_MOUSEMOVE while the button is held
                pt = wintypes.POINT()
                u.GetCursorPos(ctypes.byref(pt))
                sx, sy, ox, oy, moved = self._drag
                if moved or abs(pt.x - sx) > 5 or abs(pt.y - sy) > 5:
                    self.x, self.y = self._clamp(ox + pt.x - sx, oy + pt.y - sy)
                    self._drag = (sx, sy, ox, oy, True)
                    if self.on_move:
                        self.on_move()
                return 0
            if msg == 0x0202 and self._stop_down:  # released on the stop button
                self._stop_down = False
                if self._on_stop_button(lp) and self.on_stop:
                    threading.Thread(target=self.on_stop, daemon=True).start()
                return 0
            if msg == 0x0202:  # WM_LBUTTONUP
                u.ReleaseCapture()
                moved = bool(self._drag and self._drag[4])
                self._drag = None
                if not moved:
                    threading.Thread(target=self.on_click, daemon=True).start()
                return 0
            if (msg == 0x0205 or (msg == 0x8001 and lp == 0x0205)) and self.on_quit:  # right-click on the ball or on the tray icon: a one-item menu
                menu = u.CreatePopupMenu()
                u.AppendMenuW(menu, 0, 1, "Quit Ember")
                pt = wintypes.POINT()
                u.GetCursorPos(ctypes.byref(pt))
                u.SetForegroundWindow(hwnd)  # a popup menu only closes when you click away if its owner was in front
                cmd = u.TrackPopupMenu(menu, 0x0100 | 0x0080, pt.x, pt.y, 0, hwnd, None)  # RETURNCMD | NONOTIFY
                u.DestroyMenu(menu)
                if cmd == 1:
                    threading.Thread(target=self.on_quit, daemon=True).start()
                return 0
            if msg == 0x8001 and lp == 0x0202:  # left-click on the tray icon: the same as clicking the ball
                threading.Thread(target=self.on_click, daemon=True).start()
                return 0
            if msg == 0x0021:  # WM_MOUSEACTIVATE: never take focus from the app being driven
                return 3
            return u.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = WNDPROC(proc)
        hinst = ctypes.windll.kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW(ctypes.sizeof(WNDCLASSEXW), 0, self._proc, 0, 0, hinst, None, u.LoadCursorW(None, 32649), None, None, "EmberBall", None)
        u.RegisterClassExW(ctypes.byref(wc))
        ex = 0x00080000 | 0x00000008 | 0x00000080 | 0x08000000  # LAYERED | TOPMOST | TOOLWINDOW | NOACTIVATE
        hwnd =u.CreateWindowExW(ex, "EmberBall", "EmberBall", 0x80000000, self.x, self.y, W, H, None, None, hinst, None)
        u.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        self._tray(hwnd)
        sdc = u.GetDC(None)
        mdc = g.CreateCompatibleDC(sdc)
        bmi = BMI(ctypes.sizeof(BMI), W, -H, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        hbm = g.CreateDIBSection(sdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        g.SelectObject(mdc, hbm)
        pos, size, src = wintypes.POINT(self.x, self.y), wintypes.SIZE(W, H), wintypes.POINT(0, 0)
        blend = BLEND(0, 0, 255, 1)
        msg = wintypes.MSG()
        t0 = time.time()
        while self.running:
            while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
            tick = time.time()
            t = tick - t0
            st = self.get_state()
            hue = HUES.get(st, 0)
            st = BASE.get(st, st)
            if st not in CYCLES:
                st = "idle"
            period, n, glow = CYCLES[st]
            ph = t % self.sheen_every if self.sheen_every > 0 else SHEEN_LEN + 1
            cyc = (t % period) / period
            key = (st, int(cyc * n) % n)
            if time.time() < self.flash_until:  # just woken: a bright flash, drawn live
                data = self.rd.frame(0.8, 0.7, None, cyc if st == "listening" else None, phase=cyc)
            elif key not in self._cache:  # frames are still being prepared: draw one live
                data = self.rd.frame(0.5, glow, None, cyc if st == "listening" else None, phase=cyc)
            elif ph < SHEEN_LEN and st == "idle" and getattr(self, "_bands", None):
                data = self._shine(self._cache[key], self._bands[min(SHEEN_N - 1, int(ph / SHEEN_LEN * SHEEN_N))])
            else:
                data = self._cache[key]
            if hue:
                data = self._tint(data, hue)
            data = self._compose(data, self.get_label())
            ctypes.memmove(bits, data, len(data))
            pos.x, pos.y = self.x, self.y  # follows the drag
            u.UpdateLayeredWindow(hwnd, sdc, ctypes.byref(pos), ctypes.byref(size), mdc, ctypes.byref(src), 0, ctypes.byref(blend), 2)
            time.sleep(max(0.0, 1 / 30 - (time.time() - tick)))  # steady 30 frames a second
        u.DestroyWindow(hwnd)


if __name__ == "__main__":  # quick look: shows the ball for 12 s
    b = Ball(lambda: print("clicked"), lambda: "idle")
    time.sleep(12)

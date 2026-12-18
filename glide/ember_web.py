"""Nora, web-style UI (pywebview + HTML/CSS). Run with the Freefall venv: pythonw ember_web.py"""

from __future__ import annotations

import atexit
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import ctypes

try:  # one DPI mode for every window (the ball is drawn in real pixels); must run before the UI starts
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import webview

import ember_uia as _uia
import ember_app as core  # Brain, paths, ollama_models, port_open, refine, ember_voice
from ember_app import ember_voice, readback, refine
from freefall.audio.refine import polish

HERE = Path(__file__).resolve().parent


_FILLER = re.compile(r"\b(?:um+|uh+|erm|you know|hey|please|ok(?:ay)?|ember|amber|nora|norah|can you|could you|would you|will you|for me|go ahead and|i want you to|i want to|i need you to|just)\b[,.]?\s*", re.I)
_MULTI = re.compile(r"\b(?:then|after that|afterwards|also|next|first)\b|;", re.I)
_SEARCH = re.compile(r"(?:(?:open|launch|start)\s+(?:google\s+)?(?:chrome|browser|edge|firefox)?\s*(?:and|then)?\s*)?"
                     r"(?:search(?:\s+for)?|google|look\s+up)\s+(.+)", re.I)


_BROWSER_OPEN = re.compile(r"open\s+(?:the\s+)?(?:google\s+)?(?:chrome|browser|web browser|edge|firefox|google)(?:\s+browser)?", re.I)
_SITES = {"github": "https://github.com", "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com",
          "google": "https://www.google.com", "chatgpt": "https://chatgpt.com", "reddit": "https://www.reddit.com",
          "linkedin": "https://www.linkedin.com", "instagram": "https://www.instagram.com", "twitter": "https://x.com",
          "whatsapp": "https://web.whatsapp.com", "netflix": "https://www.netflix.com", "amazon": "https://www.amazon.in"}
_SITE = re.compile(r"(?:open|go to|launch|show|take me to)\s+(?:the\s+|my\s+)?(" + "|".join(_SITES) + r")(?:\s+(?:on the\s+|in the\s+)?(?:\.com|dot com|web version|web|(profile|page|website|site|account|home(?:page)?)))?", re.I)


# Pages inside GitHub that need no username (the signed-in account is used), and search boxes of big sites.
_GH_PAGES = {"repositories": "settings/repositories", "repos": "settings/repositories", "settings": "settings/profile",
             "stars": "stars", "starred": "stars", "notifications": "notifications", "issues": "issues",
             "pull requests": "pulls", "pulls": "pulls", "new repository": "new", "explore": "explore"}
_GH = re.compile(r"(?:open|go to|show|take me to)\s+(?:the\s+|my\s+)?github\s+(?:my\s+)?(" + "|".join(_GH_PAGES) + r")", re.I)
_GH2 = re.compile(r"(?:open|go to|show|take me to)\s+(?:the\s+|my\s+)(" + "|".join(_GH_PAGES) + r")\s+(?:on|in)\s+github", re.I)
_SEARCH_URLS = {"youtube": "https://www.youtube.com/results?search_query=", "github": "https://github.com/search?q=",
                "amazon": "https://www.amazon.in/s?k=", "reddit": "https://www.reddit.com/search/?q=",
                "linkedin": "https://www.linkedin.com/search/results/all/?keywords=", "google": "https://www.google.com/search?q=",
                "netflix": "https://www.netflix.com/search?q=", "twitter": "https://x.com/search?q=", "x": "https://x.com/search?q="}
_SITE_SEARCH = re.compile(r"(?:search|look up|find)\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+(" + "|".join(_SEARCH_URLS) + r")", re.I)


def _site(part):
    from urllib.parse import quote_plus

    part = part.strip()
    if (m := _GH.fullmatch(part) or _GH2.fullmatch(part)):
        return "https://github.com/" + _GH_PAGES[m[1].lower()]
    if (m := _SITE_SEARCH.fullmatch(part)):
        return _SEARCH_URLS[m[2].lower()] + quote_plus(m[1].strip())
    m = _SITE.fullmatch(part)
    if not m:
        return None
    # "my GitHub profile" has no username-free address, so it opens the profile page of whoever is signed in
    return "https://github.com/settings/profile" if m[1].lower() == "github" and (m[2] or "").lower() == "profile" else _SITES[m[1].lower()]


# Harmless key chords done at once with no helper program (~0.05 s instead of ~1 s). Anything that sends, deletes or closes (Enter, Delete, Alt+F4) still
# goes through the safety-checked client.
_VK = {"control": 0x11, "shift": 0x10, "alt": 0x12, "cmd": 0x5B, "tab": 0x09, "left": 0x25, "right": 0x27, "up": 0x26, "down": 0x28, "f5": 0x74, "f11": 0x7A,
       "=": 0xBB, "-": 0xBD, "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF, "next": 0xB0, "prev": 0xB1, "play_pause": 0xB3}
_SAFE_CHORDS = {("control", "tab"), ("control", "shift", "tab"), ("control", "t"), ("control", "r"), ("control", "f"), ("control", "l"), ("alt", "left"),
                ("alt", "right"), ("control", "z"), ("control", "c"), ("control", "v"), ("control", "a"), ("cmd", "d"), ("control", "="), ("control", "-"),
                ("f5",), ("mute",), ("cmd", "up"), ("cmd", "down"), ("f11",)}
_MEDIA = [(r"(?:turn\s+)?(?:the\s+)?volume\s+up|(?:make\s+it\s+)?louder|turn\s+(?:it|the\s+(?:volume|sound))\s+up|increase\s+(?:the\s+)?volume", ("volume_up",), 5),
          (r"(?:turn\s+)?(?:the\s+)?volume\s+down|(?:make\s+it\s+)?quieter|turn\s+(?:it|the\s+(?:volume|sound))\s+down|lower\s+(?:the\s+)?volume|decrease\s+(?:the\s+)?volume", ("volume_down",), 5),
          (r"(?:play|resume)(?:\s+(?:the\s+)?(?:music|video|song|it))?|pause\s+(?:the\s+)?(?:music|video|song)|play\s*/\s*pause", ("play_pause",), 1),  # bare "pause" stays a stop word
          (r"(?:next|skip)(?:\s+(?:song|track))?|skip\s+(?:this\s+)?(?:song|track)", ("next",), 1),
          (r"(?:previous|last)\s+(?:song|track)|go\s+back\s+a\s+(?:song|track)", ("prev",), 1),
          (r"minimi[sz]e(?:\s+(?:this|the)(?:\s+window)?)?", ("cmd", "down"), 1),
          (r"maximi[sz]e(?:\s+(?:this|the)(?:\s+window)?)?", ("cmd", "up"), 1),
          (r"(?:go\s+)?full\s*screen(?:\s+(?:on|off))?", ("f11",), 1)]


def _press(keys, times=1):
    """Send a chord with the real keyboard (no helper program). Keys: names from _VK, or single letters."""
    import ctypes
    vks = [_VK.get(k) or ord(k.upper()) for k in keys]
    u = ctypes.windll.user32
    for _ in range(times):
        for v in vks:
            u.keybd_event(v, 0, 0x1 if v in (0x25, 0x26, 0x27, 0x28, 0xAF) else 0, 0)
        for v in reversed(vks):
            u.keybd_event(v, 0, 0x2, 0)


_TYPE_BAR = re.compile(r"(?:type|write|enter|put)\s+(.+?)\s+(?:in|into|on)\s+(?:the\s+)?(?:google\s+|browser\s+|chrome\s+)?(?:search|address|url)\s*(?:bar|box|field)\b\s*(.*)", re.I)


_ACTION = re.compile(r"(?:open|launch|start|type|write|search|google|go|click|scroll|press|play|close|send|message|text|find|look|take|turn|set|create|make|"
                     r"download|install|show|switch|copy|paste|save|delete|run|enter|select|drag|zoom|minimi[sz]e|maximi[sz]e|compare|fill|book|order|buy|post|"
                     r"reply|draw|paint|pay|stop|cancel|undo|refresh|reload|log|sign|upload)\b", re.I)
_SEE = re.compile(r"\b(?:on (?:my|the) screen|this screen|what am i (?:looking at|seeing)|what do you see|read (?:this|the screen|it)|describe (?:this|the screen)|look at (?:this|my screen))\b", re.I)


def _screen_b64():
    """A 1024-pixel-wide JPEG of the main screen as base64, or None. Stays in memory; goes only to the local model."""
    try:
        import base64, io
        from PIL import ImageGrab

        im = ImageGrab.grab().convert("RGB")
        im.thumbnail((1024, 1024))
        b = io.BytesIO(); im.save(b, "JPEG", quality=70)
        return base64.b64encode(b.getvalue()).decode()
    except Exception:
        return None


_CHAT_SYS = ("You are Nora, a warm, quick voice assistant on the user's Windows PC. Talk like a friendly chatbot: answer questions, chat, explain, give opinions. "
             "Reply in one to three short spoken sentences, plain words, no lists, no markdown, no emojis. If they want you to do something on the computer, "
             "say you can do it and ask them to say the task. What you can really do on this PC: open apps and websites, type text, press keys, scroll, search, draw simple shapes in Paint, "
             "and message an existing chat on WhatsApp or Instagram. You cannot set timers, alarms or reminders, make calls, or remember things between days. Never claim anything else. "
             "If you are not sure you did something, say so.")


def _pretty(task):
    """A step as a short sentence for the task page."""
    if m := re.fullmatch(r'open "https?://(?:www\.)?([^/"]+)[^"]*"', task):
        return "Open " + m[1]
    if task.startswith("@key"):
        return {"volume_up": "Turn the volume up", "volume_down": "Turn the volume down", "play_pause": "Play or pause", "next": "Next track",
                "prev": "Previous track", "cmd+down": "Minimise the window", "cmd+up": "Maximise the window", "f11": "Full screen"}.get(task.split()[1], "Press keys")
    if task.startswith("@draw "):
        return "Draw a " + task[6:]
    if m := re.fullmatch(r'type "(.*)"', task):
        return "Type " + m[1][:30]
    return task[:60].rstrip(".")[:1].upper() + task[:60].rstrip(".")[1:]


def _top_windows():
    """{handle: title} of the visible, titled top-level windows now. Used to see which windows a task opened (never to close anything by itself)."""
    import ctypes
    from ctypes import wintypes

    u, found = ctypes.windll.user32, {}
    cb = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(h, _):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                found[int(h)] = b.value
        return True
    u.EnumWindows(cb(each), 0)
    return {h: s for h, s in found.items() if s not in ("Program Manager", "Nora")}


def _close_windows(handles):
    """Ask windows to close the way the X button does (apps still ask about unsaved work). Returns how many were asked."""
    import ctypes

    u, n = ctypes.windll.user32, 0
    for h in handles:
        if u.IsWindow(h):
            u.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
            n += 1
    return n


def _media(part):
    """'@key volume_up 5' style internal task for volume, media, minimise, maximise; None for anything else."""
    p = part.strip(" .,!")
    for pat, keys, n in _MEDIA:
        if re.fullmatch(pat, p, re.I):
            return "@key " + "+".join(keys) + (f" x{n}" if n > 1 else "")
    return None


_DRAW = re.compile(r"(?:please\s+)?(?:draw|sketch|paint)\s+(?:me\s+)?(?:a|an|the|some)?\s*(circle|ball|sun|moon|tree|cloud|car|square|box|rectangle|triangle|star|house|home|line|heart|smiley|smile|face|spiral|flower)s?(?:\s+(?:in|on|with)\s+.*)?", re.I)
_SHAPE = {"ball": "circle", "box": "square", "home": "house", "smile": "smiley", "face": "smiley"}


def _shape_points(shape, cx, cy, r):
    """One or more strokes (lists of (x, y) screen points) for a shape centred at (cx, cy), about 2r wide."""
    import math

    def poly(pts, close=True):
        return [(int(x), int(y)) for x, y in (pts + ([pts[0]] if close else []))]

    def circle(x, y, rr, n=60):
        return poly([(x + rr * math.cos(2 * math.pi * i / n), y + rr * math.sin(2 * math.pi * i / n)) for i in range(n)])

    def seg(a, b, n=14):  # a straight line is walked in steps, so the app sees a drag
        return [(int(a[0] + (b[0] - a[0]) * i / n), int(a[1] + (b[1] - a[1]) * i / n)) for i in range(n + 1)]

    if shape == "circle":
        return [circle(cx, cy, r)]
    if shape == "square":
        return [poly([(cx - r, cy - r), (cx + r, cy - r), (cx + r, cy + r), (cx - r, cy + r)])]
    if shape == "rectangle":
        return [poly([(cx - r * 1.5, cy - r), (cx + r * 1.5, cy - r), (cx + r * 1.5, cy + r), (cx - r * 1.5, cy + r)])]
    if shape == "triangle":
        return [poly([(cx, cy - r), (cx + r, cy + r), (cx - r, cy + r)])]
    if shape == "star":
        return [poly([(cx + (r if i % 2 == 0 else r * 0.4) * math.sin(math.pi * i / 5), cy - (r if i % 2 == 0 else r * 0.4) * math.cos(math.pi * i / 5)) for i in range(10)])]
    if shape == "heart":
        return [poly([(cx + r * 0.9 * math.sin(a) ** 3, cy - r * 0.07 * (13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a))) for a in [2 * math.pi * i / 80 for i in range(80)]])]
    if shape == "line":
        return [seg((cx - r, cy), (cx + r, cy))]
    if shape == "spiral":
        return [poly([(cx + r * (i / 90) * math.cos(i / 90 * 6 * math.pi), cy + r * (i / 90) * math.sin(i / 90 * 6 * math.pi)) for i in range(91)], close=False)]
    if shape == "house":
        return [poly([(cx - r, cy + r), (cx + r, cy + r), (cx + r, cy - r * 0.2), (cx, cy - r), (cx - r, cy - r * 0.2)]),
                poly([(cx - r * 0.25, cy + r), (cx - r * 0.25, cy + r * 0.3), (cx + r * 0.25, cy + r * 0.3), (cx + r * 0.25, cy + r)], close=False)]
    if shape == "smiley":
        arc = poly([(cx + r * 0.5 * math.cos(math.radians(a)), cy + r * 0.05 + r * 0.5 * math.sin(math.radians(a))) for a in range(20, 161, 6)], close=False)
        return [circle(cx, cy, r), circle(cx - r * 0.35, cy - r * 0.3, r * 0.08, 12), circle(cx + r * 0.35, cy - r * 0.3, r * 0.08, 12), arc]
    if shape == "sun":
        rays = [seg((cx + r * 0.62 * math.cos(a), cy + r * 0.62 * math.sin(a)), (cx + r * math.cos(a), cy + r * math.sin(a)), 4) for a in [2 * math.pi * i / 12 for i in range(12)]]
        return [circle(cx, cy, r * 0.45)] + rays
    if shape == "moon":
        out = [(cx + r * 0.8 * math.cos(math.radians(a)), cy + r * 0.8 * math.sin(math.radians(a))) for a in range(40, 321, 5)]
        inner = [(cx + r * 0.35 + r * 0.65 * math.cos(math.radians(a)), cy + r * 0.65 * math.sin(math.radians(a))) for a in range(300, 59, -5)]
        return [poly(out + inner)]
    if shape == "tree":
        return [poly([(cx - r * 0.12, cy + r), (cx - r * 0.12, cy + r * 0.2), (cx + r * 0.12, cy + r * 0.2), (cx + r * 0.12, cy + r)], close=False),
                circle(cx, cy - r * 0.3, r * 0.6, 48)]
    if shape == "cloud":
        return [circle(cx - r * 0.5, cy + r * 0.1, r * 0.4, 32), circle(cx, cy - r * 0.15, r * 0.5, 36), circle(cx + r * 0.55, cy + r * 0.1, r * 0.4, 32),
                seg((cx - r * 0.5, cy + r * 0.5), (cx + r * 0.55, cy + r * 0.5))]
    if shape == "car":
        return [poly([(cx - r * 1.1, cy + r * 0.3), (cx - r * 1.1, cy - r * 0.1), (cx - r * 0.5, cy - r * 0.15), (cx - r * 0.25, cy - r * 0.6), (cx + r * 0.5, cy - r * 0.6),
                      (cx + r * 0.75, cy - r * 0.15), (cx + r * 1.1, cy - r * 0.1), (cx + r * 1.1, cy + r * 0.3)]),
                circle(cx - r * 0.55, cy + r * 0.3, r * 0.22, 24), circle(cx + r * 0.55, cy + r * 0.3, r * 0.22, 24)]
    if shape == "flower":
        return [circle(cx, cy - r * 0.3, r * 0.15, 16)] + [circle(cx + r * 0.45 * math.cos(a), cy - r * 0.3 + r * 0.45 * math.sin(a), r * 0.28, 24) for a in [2 * math.pi * i / 6 for i in range(6)]] + [seg((cx, cy + r * 0.2), (cx, cy + r))]
    return []


def fast_tasks(raw):
    """No model needed for the common cases. 'open chrome and search X' becomes one instant task that opens the
    results page directly (no clicking and typing); other single requests are only cleaned of filler words.
    A request with several steps returns None and goes to the model to be split."""
    from urllib.parse import quote_plus

    from freefall.instant import match as instant

    text = re.sub(r"\bgoogle chrome\b", "chrome", " ".join(_FILLER.sub("", raw).split()).strip(" .,!"), flags=re.I)  # "Google Chrome" is the browser, not a search
    if re.fullmatch(r"(?:next|previous|last)\s+tab", text, re.I):
        return [text]  # the grammar knows this one; the "next" guard below is for multi-step requests
    if (mk := _media(text)):  # "next song" / "volume up": one key press, checked before the multi-step guard below
        return [mk]
    if not text or re.search(r"\b(?:also|next|first)\b|;", text, re.I):
        return None
    tasks = []
    if (dm := _DRAW.fullmatch(text)):
        return [f"@draw {_SHAPE.get(dm[1].lower(), dm[1].lower())}"]
    if "github" in text.lower():  # "my profile" / "my repositories" in a GitHub request mean the GitHub pages
        text = re.sub(r"\b(?:search|open|go to|show)\s+(?:for\s+)?(?:my\s+)?(profile|repositories|repos|settings)\b", r"open github \1", text, flags=re.I)
    m = _TYPE_BAR.match(text)
    if m:  # "type X in the search bar [and search]": focus the address/search box, type, optionally Enter. No model needed
        tasks += ["press ctrl+l", "type " + '"' + m[1].strip().replace('"', "'") + '"']
        text = m[2].strip(" .,!")
        if (m2 := re.match(r"(?:and\s+|then\s+)?(?:search|press enter|hit enter|go)\b\s*(?:it)?\s*(.*)", text, re.I)):
            tasks.append("press enter")
            text = re.sub(r"^(?:and\s+|then\s+)", "", m2[1].strip(" .,!"), flags=re.I)
        else:
            text = re.sub(r"^(?:and\s+|then\s+)", "", text, flags=re.I)
    while text:
        if _SITE_SEARCH.fullmatch(text):  # "search X on YouTube" uses that site's own search box
            if tasks and _BROWSER_OPEN.fullmatch(tasks[-1]):
                tasks.pop()
            tasks.append(f'open "{_site(text)}"')
            break
        m = _SEARCH.fullmatch(text)  # a search takes everything that is left as its words
        if m and m[1].strip(" .,!"):
            q = m[1].strip(" .,!")
            if tasks and _BROWSER_OPEN.fullmatch(tasks[-1]):
                tasks.pop()  # the results page opens in the browser by itself
            tasks.append('open "https://www.google.com/search?q=' + quote_plus(q) + '"')
            break
        bits = re.split(r"\s*(?:,?\s*and then|,?\s*then|,|\band)\s+", text, maxsplit=1)
        part, text = bits[0].strip(" .,!"), (bits[1] if len(bits) > 1 else "")
        if (url := _site(part)):  # a well-known website opens straight away, no model and no clicking
            if tasks and _BROWSER_OPEN.fullmatch(tasks[-1]):
                tasks.pop()
            tasks.append(f'open "{url}"')
            continue
        if (mk := _media(part)):
            tasks.append(mk)
            continue
        if (dm := _DRAW.fullmatch(part)):
            tasks.append(f"@draw {_SHAPE.get(dm[1].lower(), dm[1].lower())}")
            continue
        if part and instant(part) is None and not re.match(r"(?:type|write)\s", part, re.I):
            return None  # needs the model to look at the screen
        if part:
            tasks.append(part)
    return tasks or None


_WA = re.compile(r"(?:(?:send\s+)?(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|text)\s+(?:to\s+)?|whatsapp\s+)"
                 r"([A-Za-z][\w.' -]{0,30}?)\s*(?::|,|\bsaying\b|\bthat says\b|\bthat\b)\s*(.+)", re.I)


_CHAT_APPS = r"instagram|telegram|discord|messenger|snapchat|linkedin|slack|signal|teams|twitter"


def _other_chat_app(raw):
    """The name of an app other than WhatsApp / Instagram when the request is to message someone there; else None."""
    m = re.search(rf"\b({_CHAT_APPS})\b", raw, re.I)
    return m[1].lower() if m and re.search(r"\b(message|text|dm|send|tell|write)\b", raw, re.I) and m[1].lower() != "instagram" else None


_SELF = r"(?:myself|my\s*self|me)"
_SEP = r"\s*(?::|,|\bsaying\b|\bthat says\b|\bthat\b)\s*"


_ROUTE_SYS = """You are Nora, a voice assistant on a Windows PC. Decide whether the user wants a conversation or wants something done on the computer.
Output ONLY JSON.
Conversation, a question, advice, a joke, facts, maths, anything you can simply answer in words: {"kind": "chat"} (only use "do" when something must happen on the screen)
Something to do: {"kind": "do", "say": "...", "steps": ["..."], "done": "..."}
- say: one short friendly sentence in the first person, present tense, about what you are about to do ("Sure, I'll draw a sun in Paint.").
- done: one short sentence in the past tense saying what you did ("I drew a sun in Paint.").
- steps: in order, only these forms:
  open <app or website>
  draw <circle|square|rectangle|triangle|star|heart|house|smiley|sun|moon|tree|cloud|car|flower|spiral|line>
  type "<exact text>"
  search <words> on <youtube|google|github|amazon|reddit|linkedin>
  scroll down | scroll up
  press <key>
  message <person or myself> on <whatsapp|instagram>: <text>
  open <app>, then draw <shape> when no drawing app is open yet
  or, for anything else that needs the screen, one short imperative sentence.
Use the open windows: if the app the user needs is already open, do not open it again. Never add steps the user did not ask for. Never invent a person or a text to send. Keep the user's own words for text."""


def route(raw, timeout=25.0):
    """Ask the local model what the user wants: {"kind": "chat"} or {"kind": "do", "say", "steps", "done"}. None when it cannot tell (the old rules then decide)."""
    import json
    import urllib.request

    body = {"model": "glide-qwen", "stream": False, "format": "json", "keep_alive": -1,
            "messages": [{"role": "system", "content": _ROUTE_SYS}, {"role": "user", "content": raw + "\n\n(Windows open now: " + "; ".join(t[:40] for t in list(_top_windows().values())[:12]) + ")"}],
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 260}}
    for _ in range(2):  # one retry: the model sometimes returns broken JSON
        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(json.loads(r.read())["message"]["content"])
            if d.get("kind") == "chat":
                return {"kind": "chat"}
            steps = [" ".join(s.split()) for s in d.get("steps", []) if isinstance(s, str) and s.strip()][:8]
            if d.get("kind") == "do" and steps:
                return {"kind": "do", "steps": steps, "say": str(d.get("say", ""))[:160], "done": str(d.get("done", ""))[:160]}
        except Exception:
            pass
    return None


_OPEN_FIRST = re.compile(r"^(?:please\s+)?(?:open|launch|start|go to)\s+(?:the\s+)?(?:google\s+)?(chrome|browser|instagram|insta|whatsapp)\s*(?:browser|web(?: version)?|on the web|dot com|\.com)?(?:\s*(?:,|\.|and then|and|then))*\s*", re.I)


def chat_plan(raw):
    """Like _chat_plan, but 'open Chrome, then open Instagram and send message to Rahul hi' also counts: the opening parts only say where."""
    hint, rest = None, " ".join(raw.split())
    rest = re.sub(r"[.,!]\s+(?=(?:hi+|hello+|hey+)\b)", " ", rest).strip(" .!")
    rest = re.sub(r"([A-Za-z])\.\s+(?=(?:hi+|hello+|hey+)\b)", r"\1 ", rest)  # speech puts full stops everywhere: "Rahul Sharma. Hi."
    while (m := _OPEN_FIRST.match(rest)):
        hint = m[1].lower() if m[1].lower() in ("instagram", "insta", "whatsapp") else hint
        rest = rest[m.end():]
    if hint and not re.search(r"\b(whatsapp|instagram|insta)\b", rest, re.I):
        rest += f" on {hint}"
    return _chat_plan(rest) if rest != " ".join(raw.split()) or hint else _chat_plan(raw)


def _chat_plan(raw):
    """('whatsapp', 'Rahul' or None for yourself, 'I will be late') for 'message Rahul on WhatsApp: I will be late',
    'message myself hi on instagram' and 'send hi to Rahul'; None for anything else. Only WhatsApp and Instagram are supported."""
    text = " ".join(_FILLER.sub("", raw).split()).strip()
    if (other := _other_chat_app(text)):
        return ("unsupported", other, "")
    app = "whatsapp"
    m = re.search(r"\b(?:on|in|via|using|through)\s+(whatsapp|instagram|insta)\b", text, re.I) or re.search(r"\b(whatsapp|instagram|insta)\b", text, re.I)
    if m:
        app = "instagram" if m[1].lower().startswith("insta") else "whatsapp"
        text = (text[:m.start()] + " " + text[m.end():]).strip(" ,.")
    verb = r"(?:send\s+)?(?:a\s+)?(?:message|msg|text|dm)\s+(?:to\s+)?"
    me = re.fullmatch(verb + rf"({_SELF})\b(?:{_SEP})?\s*(.+)", text, re.I) or re.fullmatch(rf"send\s+(?:a\s+)?(?:message\s+)?(.+?)\s+to\s+({_SELF})", text, re.I)
    if me:
        a, b = me.groups()
        body = (b if re.fullmatch(_SELF, a, re.I) else a).strip(" ,.")
        return (app, None, body.replace('"', "'")) if body and len(body) <= 400 else None
    named = re.fullmatch(verb + r"([A-Za-z][\w.' -]{0,30}?)" + _SEP + r"(.+)", text, re.I) or re.fullmatch(r"whatsapp\s+([A-Za-z][\w.' -]{0,30}?)" + _SEP + "(.+)", text, re.I)
    if not named:  # no colon: "send message to Rahul Sharma hi" - only a plain greeting at the end is safe to split off
        g = re.fullmatch(verb + r"([A-Za-z][\w.' -]{0,30}?)\s+(hi+|hello+|hey+|yo|namaste|good morning|good night|good evening|thanks|thank you|ok|okay)", text, re.I)
        if g:
            return (app, g[1].strip(" .,"), g[2].strip(" .,"))
    if not named:
        named = re.fullmatch(r"send\s+(?:a\s+)?(?:message\s+)?(.+?)\s+to\s+([A-Za-z][\w.' -]{0,30})", text, re.I)
        if named:
            named = type("M", (), {"groups": lambda self, n=named: (n[2], n[1])})()
    if not named:
        return None
    name, body = (g.strip(" ,.") for g in named.groups())
    if body.lower() in ("message", "msg", "text", "dm") or name.lower() in ("message", "msg", "text", "dm"):
        return None
    return (app, name, body.replace('"', "'")) if name and body and len(name.split()) <= 3 and len(body) <= 400 else None


_BROWSERS = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe", "firefox": "firefox.exe",
             "brave": "brave.exe", "opera": "opera.exe"}


def _default_browser():
    """The name of the browser Windows opens links with ('chrome', 'edge', 'firefox'...), or ''."""
    try:
        import winreg

        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice")
        prog = winreg.QueryValueEx(k, "ProgId")[0].lower()
        return next((n for n, key in (("chrome", "chrome"), ("edge", "msedge"), ("firefox", "firefox"), ("brave", "brave"), ("opera", "opera")) if key in prog), "")
    except Exception:
        return ""


def _open_in_browser(url, browser=None):
    """The default browser, or the one the user named. Only the exact exe of an installed browser is started."""
    if not browser:
        return os.startfile(url)
    import subprocess as sp
    import winreg

    exe = _BROWSERS.get(browser.lower())
    if not exe:
        return os.startfile(url)
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            path = winreg.QueryValue(winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"), None)
            sp.Popen([path, url])
            return
        except OSError:
            continue
    raise FileNotFoundError(exe)


def _chrome_titles():
    import subprocess as sp

    out = sp.run(["powershell", "-NoProfile", "-Command", "(Get-Process chrome -ErrorAction SilentlyContinue | Where-Object MainWindowTitle).MainWindowTitle"],
                 capture_output=True, text=True, creationflags=0x08000000).stdout
    return out


_STATUS = re.compile(r"what(?:'s| is| are you| you)? (?:are )?(?:you )?(?:doing|working on)|any progress|how far|are you (?:done|finished)|status", re.I)
_QUIT = re.compile(r"(?:please\s+)?(?:quit|exit|shut\s*down|turn\s*off|goodbye|bye(?:\s+bye)?)(?:\s+(?:now|please|yourself|completely|for\s+now))*", re.I)
_YES = re.compile(r"(?:yes|yeah|yep|yup|sure|ok|okay|send|send it|close|close it|close the tab|go ahead|please)[ .!,]*", re.I)
# "Hey Nora" (the speech model also writes it as Amber / Emma); a bare "Nora, ..." works too
# Speech recognition spells her name many ways (Nora, Amber, Imbo, Emba, Umber, Em-ber ...). Her name anywhere in what you say wakes her,
# with or without "hey": the words around it become the order. Only words of the right shape count, so "email", "member" or "number" do not.
_NAME_TOK = re.compile(r"^(?=.{4,}$)(?:[aeiou]m+[bp][aeiouy]{0,2}[rl]?h?s?|emm(?:a|er|ar)|mber)$", re.I)
_GREET_WORDS = {"hey", "hay", "hi", "hello", "okay", "ok", "yo", "ay", "oh"}


WAKE = {"name": "nora"}  # her wake word; changeable in Settings (saved in %LOCALAPPDATA%\Ember\wake.txt)
_COMMAND_START = {"open", "close", "play", "stop", "pause", "scroll", "type", "search", "go", "message", "send", "click", "show", "take", "turn", "launch",
                  "start", "write", "find", "help", "minimize", "maximize", "volume", "mute", "next", "previous", "listen", "wake", "quit", "exit"}


def _member_rule(i, core, toks):
    """'member' / 'remember' are how the speech model sometimes writes her name, but they are also ordinary words. They count only when she
    is being addressed: after a greeting ('hey member ...'), with a comma or full stop after them ('Remember, open Chrome'), or as the
    first word of a command ('Remember open Chrome'). 'Remember to buy milk' and 'a member of the team' never wake her."""
    c = core[i]
    if c not in ("member", "remember"):
        return False
    if i + 1 < len(core) and core[i + 1] in ("of", "since", "states", "countries", "for"):  # "a member of ..." is the ordinary word
        return False
    if i > 0 and core[i - 1] in _GREET_WORDS:
        return True
    if toks[i].rstrip()[-1:] in ",.!?:" and i == 0:
        return True
    nxt = core[i + 1] if i + 1 < len(core) else ""
    if i == 0 and (not nxt or nxt in _COMMAND_START or nxt in ("can", "could", "would", "will", "are", "do", "did")):
        return True
    if c == "member" and i == len(core) - 1 and i >= 1 and core[0] in _COMMAND_START:  # a command with her name last: "Open Notepad, member."
        return True
    return False


def _name_like(c):
    """Does this one word sound like her wake word? Her own name: the phonetic shapes below. Any other name: spelling similarity."""
    if WAKE["name"] == "ember":
        return bool(_NAME_TOK.match(c))
    import difflib
    if WAKE["name"] == "nora" and c in ("norah", "noora", "nara", "nor", "nora's"):  # how the speech model sometimes writes it
        return True
    return len(c) >= 3 and difflib.SequenceMatcher(None, c, WAKE["name"]).ratio() >= 0.78


def wake_split(text):
    """None when her name is not in `text`; else a one-item tuple holding the words without her name (and the greeting before it)."""
    toks = text.split()
    core = [re.sub(r"[^\w']", "", w).lower() for w in toks]
    for i, c in enumerate(core):
        span = 0
        if _name_like(c) or (WAKE["name"] == "ember" and _member_rule(i, core, toks)):
            span = 1
        elif i + 1 < len(core) and len(c) <= 3 and _name_like(c + core[i + 1]):  # "Em ber", "Am-bar"
            span = 2
        if span:
            start = i - 1 if i > 0 and core[i - 1] in _GREET_WORDS else i
            return (" ".join(toks[:start] + toks[i + span:]).strip(" ,.!?"),)
    return None
_GREET = ["Hey, how can I help you today?", "Hi! What can I do for you?", "Hello! How can I help?", "Yes? I'm listening.", "Hey! What can I do?", "Hi there. What's up?",
          "I'm here. What do you need?", "Hi! Go ahead."]
_STOCK = _GREET + ["Done.", "On it.", "Sent.", "Stopped.", "Done. Close the tab?", "Typed. Should I send it?", "You are not logged in.",
          "That did not work.", "Hi, I'm Nora.", "That did not finish. Tell me what to do next.", "I could not find that app. Say its name again.", "Okay, I'll do that next.", "Nothing right now.", "One moment.", "Goodbye."]


def _spoken(text):
    """What Nora says aloud for a line shown on screen. Speech takes ~4 s to make on this CPU, so she says short stock
    lines that were made ahead of time and play instantly; the full wording stays in the log."""
    if text in _STOCK:
        return text
    for start, line in (("Searching", "On it."), ("Messaging", "On it."), ("Working on", "On it."), ("I typed it", "Typed. Should I send it?"),
                        ("Done. Want me", "Done. Close the tab?"), ("You are not logged in", "You are not logged in."),
                        ("I could not", "That did not work."), ("That did not", "That did not work."), ("WhatsApp did not", "You are not logged in.")):
        if text.startswith(start):
            return line
    return "On it." if len(text.split()) <= 6 and not text.startswith("Voice") else None


_CUES: dict = {}


def _cue(kind):
    """Soft voice-call style ticks: two quick ticks when listening starts, one lower tick when it ends. Made in memory, nothing saved."""
    import io
    import wave
    import winsound

    import numpy as np

    def tone(freq, ms):
        t = np.arange(int(44100 * ms / 1000)) / 44100
        return np.sin(2 * np.pi * freq * t) * np.exp(-t * 70) * (1 - np.exp(-t * 900)) * 0.32

    if not _CUES:  # built once at startup, so playing one later is instant
        d = os.path.join(os.environ.get("TEMP", "."), "ember-cues")
        os.makedirs(d, exist_ok=True)
        gap = np.zeros(int(44100 * 0.06))
        for name, sig in (("start", np.concatenate([tone(1320, 50), gap, tone(1760, 60)])), ("end", tone(990, 70))):
            path = os.path.join(d, name + ".wav")
            with wave.open(path, "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(44100)
                w.writeframes((sig * 32767).astype(np.int16).tobytes())
            _CUES[name] = path
    if kind:
        winsound.PlaySound(_CUES[kind], winsound.SND_FILENAME | winsound.SND_ASYNC)  # returns at once


def _setpos(hwnd, x, y):
    """Move a window to real pixel (x, y), keep it on top and keep focus where it is."""
    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    u.SetWindowPos(hwnd, ctypes.c_void_p(-1), x, y, 0, 0, 0x0011)


class Core:
    def __init__(self) -> None:
        self.brain = core.Brain()
        atexit.register(self.brain.cleanup)
        self.provider, self.live, self.speak_on = "ollama:glide-qwen", True, True
        self._load_claude()  # only if you turned Claude on earlier
        self.state, self.status, self.ask, self.listening = "idle", "", "", False
        self.status_at = 0.0
        self.log: list[str] = []
        self.busy, self.job_lock, self.mic_busy = threading.Lock(), threading.Lock(), threading.Lock()
        self.apps_ready = threading.Event()
        self.queue: list[str] = []  # tasks you gave her while she was busy: done one after another, only "stop" clears them
        self.current = ""
        self.stopped_at = 0.0  # when you last said stop: a greeting that was cut off must not go on to open the mic
        threading.Thread(target=self._hotkeys, daemon=True).start()
        self.steps, self.plan_title, self._noretry = [], "", False
        self.type_refused = ""
        self.model_say = self.model_done = ""  # what the model wrote to say before / after a task
        self.opened_at = 0.0  # when she last opened an app by name
        self.chat_retry = None  # (app, person, body, time) of a message that is waiting for you to name the browser
        self.bubble_items, self.bubble_until, self.waking = [], 0.0, False
        self.barge_on, self.barge, self.cut_chat, self.interrupted, self.preroll = False, None, False, "", []
        self.page_until, self.plan_done = 0.0, False  # the task page is only on screen between steps, never while one is working
        try:  # the wake word she was given last time (one word in her own settings folder)
            n = (_ember_dir() / "wake.txt").read_text(encoding="utf-8").strip().lower()
            if n.isalpha() and 3 <= len(n) <= 14:
                WAKE["name"] = n
        except Exception:
            pass
        self.stay_on = True  # "Stay with me": after every answer or task she keeps listening, until you are quiet for a while
        self.follow_mode, self._following = False, False
        self.before = None  # the windows that were open before a task started, to know what it opened
        self.close_open, self.close_hwnds = False, []  # she asked "want me to close ...?" and waits for your yes
        self.last_active = time.time()  # last time you spoke or gave a task: 5 minutes of nothing unloads the model from the GPU
        self.idle_unload = 300.0
        self.draft_open = False  # a WhatsApp draft is waiting for your 'send'
        self.tab_open = False  # a page Nora opened is waiting for 'close it'
        self.discard = False  # the listening that a double-click started is thrown away
        self.change = ""  # a changed request heard while a task was running
        self.task_done = threading.Event()
        self.stop_flag, self.pending, self.answer_yes = threading.Event(), None, False
        self.job = None
        self.window = None
        self.panel_open = False
        self.ball = None
        self.click_lock, self.click_timer = threading.Lock(), None
        threading.Thread(target=lambda: self.brain.start(self.provider), daemon=True).start()
        threading.Thread(target=self.watch_ask, daemon=True).start()
        threading.Thread(target=self.keep_warm, daemon=True).start()
        threading.Thread(target=self.load_apps, daemon=True).start()
        threading.Thread(target=self.watch_escape, daemon=True).start()
        self.wake_on, self.quiet_until, self.asked_at = True, 0.0, 0.0
        threading.Thread(target=self.hotword, daemon=True).start()
        threading.Thread(target=self.setup_models, daemon=True).start()  # first run only: fetches the models that are missing
        ember_voice.prewarm(_STOCK)  # speech is slow to make, so the usual lines are made while Nora starts
        threading.Thread(target=_cue, args=(None,), daemon=True).start()  # makes the two listening sounds ahead of time
        try:  # load the speech model now (5 s), not on your first sentence
            from freefall.audio import local_speech as _ls

            _ls.preload(core.SPEECH)
        except Exception:
            pass

    def watch_escape(self):
        """Esc pressed twice within 0.6 s stops everything, anywhere on screen. Only the Esc key's up/down state is
        read; nothing else you type is seen. (The task client has its own Esc-twice too; this also covers listening.)"""
        u = ctypes.windll.user32
        was, last = False, 0.0
        while True:
            time.sleep(0.03)
            down = bool(u.GetAsyncKeyState(0x1B) & 0x8000)
            if down and not was:
                now = time.time()
                if now - last < 0.6:
                    last = 0.0
                    self.stop()
                else:
                    last = now
            was = down

    def load_apps(self):
        """Read the Start-menu app list once (it takes ~10 s, so never while you wait). Kept in memory only."""
        import json
        import subprocess as sp

        self.apps = {}
        for _ in range(3):  # a busy PC can make one try time out; every open depends on this list
            try:
                out = sp.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
                             capture_output=True, text=True, timeout=60, creationflags=0x08000000).stdout
                data = json.loads(out)
                self.apps = {a["Name"].lower(): a["AppID"] for a in (data if isinstance(data, list) else [data])}
                break
            except Exception:
                time.sleep(2)
        self.apps_ready.set()

    def load_desktop(self):
        """The shortcuts on your desktop, by name, in memory only. Starting one is the same as double-clicking its icon."""
        home = Path(os.environ.get("USERPROFILE", str(Path.home())))
        out = {}
        for folder in (Path("C:/Users/Public/Desktop"), home / "OneDrive" / "Desktop", home / "Desktop"):  # yours last, so yours win
            try:
                for f in folder.iterdir():
                    if f.suffix.lower() in (".lnk", ".url", ".exe", ".appref-ms"):
                        out[f.stem.lower()] = str(f)
            except OSError:
                pass
        # the icons Windows draws itself have no file
        out.update({"this pc": "shell:MyComputerFolder", "my computer": "shell:MyComputerFolder", "recycle bin": "shell:RecycleBinFolder",
                    "control panel": "control.exe"})
        return out

    def launch_app(self, name):
        """Start an installed app straight from the list. True if one matched and was started."""
        self.apps_ready.wait(25)  # right after start-up the list may still be loading
        n = re.sub(r"^(?:the|my)\s+|\s+(?:app|application)$", "", name.strip().lower())
        words = [w for w in n.split() if w not in ("browser", "web", "app", "application")]
        n = " ".join(words) or n
        if len(n) < 3:
            return False
        desk = self.load_desktop()  # read every time (a few files), so a shortcut you just made counts
        dhit = desk.get(n) or next((v for k, v in desk.items() if k.startswith(n)), None) \
            or next((v for k, v in desk.items() if n in k), None) or next((v for k, v in desk.items() if all(w in k for w in words)), None)
        if dhit:
            try:
                os.startfile(dhit)
                return True
            except OSError:
                pass
        apps = getattr(self, "apps", None) or {}
        hit = apps.get(n) or next((v for k, v in apps.items() if k.startswith(n)), None) \
            or next((v for k, v in apps.items() if n in k), None) \
            or next((v for k, v in apps.items() if words and all(w in k for w in words)), None)
        if not hit:
            # nothing matched exactly: the closest-sounding name wins ("voice mode" is "Voicemod V3"), desktop icons and installed apps together
            from difflib import SequenceMatcher

            def squash(s): return re.sub(r"[^a-z0-9]", "", s.lower())
            want, best, pick = squash(n), 0.0, None
            for src, kind in ((desk, "file"), (apps, "app")):
                for k, v in src.items():
                    sc = SequenceMatcher(None, want, squash(k)).ratio()
                    if sc > best:
                        best, pick = sc, (kind, v)
            if pick and best >= 0.7:
                if pick[0] == "file":
                    try:
                        os.startfile(pick[1])
                        return True
                    except OSError:
                        return False
                hit = pick[1]
        if not hit:
            return False
        try:
            os.startfile("shell:AppsFolder\\" + hit)
            return True
        except OSError:
            return False

    def open_by_name(self, name):
        """'open X': desktop icons, installed apps (closest name wins), your common folders, then programs Windows knows by name.
        False when nothing is found, so she says so instead of showing a Windows error box."""
        if self.launch_app(name):
            return True
        n = re.sub(r"^(?:the|my)\s+", "", name.strip().lower())
        home = Path(os.environ.get("USERPROFILE", str(Path.home())))
        for folder in ("downloads", "documents", "desktop", "pictures", "videos", "music"):
            if n == folder or n == folder + " folder":
                os.startfile(str(home / folder.capitalize()))
                return True
        exe = shutil.which(n) or shutil.which(n.replace(" ", ""))
        if exe:
            os.startfile(exe)
            return True
        return False

    def _ollama(self, path, body=None, timeout=60):
        import json
        import urllib.request

        req = urllib.request.Request("http://127.0.0.1:11434" + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req, timeout=timeout))

    def _loaded(self):
        """Names of the models Ollama holds in memory right now."""
        try:
            return [m["name"] for m in self._ollama("/api/ps", timeout=5).get("models", [])]
        except Exception:
            return []

    def ensure_model(self):
        """Load the planner into the GPU if it was unloaded for being idle. Starts the moment you speak, so it is ready by the time a task needs it."""
        def go():
            try:
                if not any(n.startswith(("glide-qwen", "qwen3-vl")) for n in self._loaded()):
                    self.waking = True  # the ball shows "Waking up" while the model loads back into the GPU
                    self._ollama("/api/generate", {"model": "glide-qwen", "keep_alive": -1}, timeout=120)
            except Exception:
                pass
            finally:
                self.waking = False
        threading.Thread(target=go, daemon=True).start()

    def warm_tick(self):
        """One decision: after `idle_unload` seconds of nothing, free the GPU; otherwise keep the model warm (Ollama's own timer would unload it at 5 min anyway)."""
        idle = time.time() - self.last_active
        try:
            if idle >= self.idle_unload and not self.busy.locked():
                for n in self._loaded():
                    if n.startswith(("glide-qwen", "qwen3-vl")):
                        self._ollama("/api/generate", {"model": n, "keep_alive": 0}, timeout=30)
            elif any(n.startswith("glide-qwen") for n in self._loaded()) or idle < 20:
                self._ollama("/api/generate", {"model": "glide-qwen", "keep_alive": -1}, timeout=60)
        except Exception:
            pass

    def keep_warm(self):
        while True:
            self.warm_tick()
            time.sleep(20)

    # ---- called from the page
    def poll(self):
        if self.state == "idle" and self.status and time.time() - self.status_at > 3:
            self.status = ""
        models = ["ollama:" + m.split(":latest")[0] for m in core.ollama_models()] or [self.provider]
        return {"state": "listening" if self.listening else self.state, "status": self.label(), "log": self.log[-2:],
                "ask": self.ask, "listening": self.listening, "models": models, "model": self.provider, "claude": self.provider.startswith("anthropic:"),
                "cmodel": self.provider.split(":", 1)[1] if self.provider.startswith("anthropic:") else "",
                "steps": [(s["text"], s["state"]) for s in self.steps], "title": self.plan_title, "done": self.plan_done,
                "wakeword": WAKE["name"], "voice": ember_voice.VOICE, "sheen": int(self.ball.sheen_every) if self.ball else 18}

    def toggle_panel(self):
        """The panel window is never hidden (that made opening slow): it is parked off-screen and slid back in."""
        if self.panel_open:
            self.panel_open = False
            self.place()
        else:
            try:
                self.window.evaluate_js("view(false)")  # always opens as the small text box
            except Exception:
                pass
            self.panel_open = True
            self.place()
            try:
                self.window.evaluate_js("document.getElementById('q').focus()")
            except Exception:
                pass

    def label(self):
        """The little word under the ball."""
        if self.listening:
            return "Listening"
        if self.waking:
            return "Waking up"
        s = self.status
        if self.state == "working":
            if s in ("Understanding", "Transcribing", "Switching model"):
                return "Thinking"
            low = re.sub(r"^\d+/\d+\s+", "", s).lower()  # a "2/3 " step counter is not part of the action
            if low.startswith(("type", "typing")):
                return "Typing"
            # opening, searching, finding, key presses, scrolling and clicking show no word; anything the model is working out is "Thinking"
            quiet = ("open", "search", "finding", "press", "scroll", "click", "double", "right")
            return "Doing" if low.startswith(quiet) else "Thinking"
        return s[:28] if s else ""

    def _target(self, pw, ph):
        """Where the panel goes: away from the nearest screen edge, so it never runs off the screen.
        Ball on the left side -> panel to its right; right side -> to its left; middle -> below (top half) or above (bottom half)."""
        import ctypes
        from ctypes import wintypes

        u, b = ctypes.windll.user32, self.ball
        wa = wintypes.RECT()
        u.SystemParametersInfoW(48, 0, ctypes.byref(wa), 0)
        sw = wa.right - wa.left
        cx, cy = b.x + b.W // 2, b.y + b.rd.m + b.rd.D // 2
        half, gap = b.rd.D // 2, int(8 * b.scale)
        if sw * 0.3 <= cx - wa.left <= sw * 0.7:
            x = cx - pw // 2
            y = cy + half + gap if cy < (wa.top + wa.bottom) // 2 else cy - half - gap - ph  # same gap as the sides
        elif cx - wa.left < sw * 0.3:
            x, y = cx + half + gap, cy - ph // 2
        else:
            x, y = cx - half - gap - pw, cy - ph // 2
        return max(wa.left, min(x, wa.right - pw)), max(wa.top, min(y, wa.bottom - ph))

    def place(self):
        try:
            import ctypes
            from ctypes import wintypes

            u = ctypes.windll.user32
            hwnd = u.FindWindowW(None, "Nora")
            if self.panel_open:
                _setpos(hwnd, *self._target(*self._psize()))
                u.keybd_event(0x12, 0, 0, 0), u.keybd_event(0x12, 0, 2, 0)  # a tap of Alt lets Windows hand us the focus
                u.SetForegroundWindow(ctypes.c_void_p(hwnd))  # so you can type straight away
            else:
                _setpos(hwnd, -6000, 0)
        except Exception:
            import traceback

            open(os.path.join(os.environ.get("TEMP", "."), "ember-place.err"), "a").write(traceback.format_exc())

    def follow_ball(self):  # called while the ball is dragged: the open panel moves with it
        if self.panel_open:
            self.place()

    def on_ball_click(self):
        """One click listens, a quick second click opens the text box."""
        with self.click_lock:
            if self.click_timer:  # a quick second click: it was a double-click, so drop the listening the first one began
                self.click_timer.cancel()
                self.click_timer = None
                if self.listening:
                    self.discard, self.listening = True, False
                threading.Thread(target=self.toggle_panel, daemon=True).start()
                return
            self.click_timer = threading.Timer(0.32, self._clear_click)
            self.click_timer.start()
        self.single_click()  # listening starts on the very first click, without waiting to see if a second one comes

    def _clear_click(self):
        with self.click_lock:
            self.click_timer = None

    def single_click(self):
        self.ball.flash_until = time.time() + 0.6  # wake-up flash, then the listening rings take over
        self.mic()

    def set_voice(self, v):  # one voice only: Nora's own (Kokoro "Heart"); the setting was removed from the page
        pass

    def set_sheen(self, secs):
        self.ball.sheen_every = float(secs)

    def quit_app(self):
        self.quit()

    def _hotkeys(self):
        """Ctrl+Alt+Q quits Nora from anywhere."""
        try:
            import ctypes
            from ctypes import wintypes

            u = ctypes.windll.user32
            if not u.RegisterHotKey(None, 2, 0x0002 | 0x0001, ord("Q")):  # CONTROL | ALT
                return
            msg = wintypes.MSG()
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
                if msg.message == 0x0312 and msg.wParam == 2:
                    self.say_log("Nora: Goodbye.")
                    self.quit()
        except Exception:
            pass

    def watch_ask(self):  # a question for you opens the panel by itself
        while True:
            time.sleep(0.3)
            if self.ask and not self.panel_open and self.ball:
                self.toggle_panel()

    def quit(self):
        self.stop()
        self.ball.close()
        self.brain.cleanup()
        os._exit(0)

    def ball_state(self):
        """Which colour the ball shows: listening, thinking, doing, speaking, waking, error, or idle."""
        if self.listening:
            return "listening"
        if self.waking:
            return "waking"
        if self.state == "working":
            return "doing" if self.label() in ("Doing", "Typing") else "thinking"
        if self.state == "idle" and time.time() < self.quiet_until and self.speak_on:
            return "speaking"
        return self.state

    def resize(self, w, h, rects, dpr):
        """The window stays one fixed size; only the cut-out around the panel changes, so growing is instant and clean."""
        self.rects, self.dpr = rects, dpr
        self.shape()

    def _psize(self):
        x1, y1, x2, y2 = (getattr(self, "rects", None) or [[0, 0, 470, 80, 0]])[0][:4]
        d = getattr(self, "dpr", 1)
        return int((x2 - x1) * d), int((y2 - y1) * d)

    def shape(self):
        rects, dpr = getattr(self, "rects", None), getattr(self, "dpr", 1)
        if not rects:
            return
        try:  # centre with real pixels, then cut the window to the panel's rounded shape so no box shows around it
            import ctypes
            from ctypes import wintypes

            u, g = ctypes.windll.user32, ctypes.windll.gdi32
            hwnd = u.FindWindowW(None, "Nora")
            if self.panel_open:
                _setpos(hwnd, *self._target(*self._psize()))
            else:
                _setpos(hwnd, -6000, 0)
            # no Windows drop shadow / frame: it is drawn around the whole window rectangle and shows as a grey box
            dw = ctypes.windll.dwmapi.DwmSetWindowAttribute
            for attr, val in ((2, 1), (33, 1), (34, 0xFFFFFFFE), (38, 1)):  # no frame policy, no rounded frame, no border, no backdrop
                dw(ctypes.c_void_p(hwnd), attr, ctypes.byref(ctypes.c_uint(val)), 4)
            ex = u.GetWindowLongW(hwnd, -20)  # a tool window: no taskbar button and not in Alt-Tab, so it never looks like a stray app
            if not ex & 0x80 or ex & 0x40000:
                u.ShowWindow(hwnd, 0)  # the style only takes effect on a hidden window
                u.SetWindowLongW(hwnd, -20, (ex | 0x80) & ~0x40000)
                u.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
            rgn = None
            for x1, y1, x2, y2, ball in rects:
                x1, y1, x2, y2 = (int(v * dpr) for v in (x1, y1, x2, y2))
                rad = int(44 * dpr)  # matches the page's 22px corner radius
                part = g.CreateRoundRectRgn(x1, y1, x2 + 1, y2 + 1, rad, rad)
                if rgn is None:
                    rgn = part
                else:
                    g.CombineRgn(rgn, rgn, part, 2)  # RGN_OR
                    g.DeleteObject(part)
            if rgn:  # the page itself is transparent now; keep the region only as a click boundary
                u.SetWindowRgn(hwnd, rgn, True)
        except Exception as exc:
            open(os.path.join(os.environ.get("TEMP", "."), "ember-shape.err"), "a").write(repr(exc) + "\n")

    # ---- optional Claude (off unless you turn it on and paste your own Anthropic key)
    def _load_claude(self):
        """If you turned Claude on earlier, bring it back. The key is only ever on disk encrypted for your Windows user."""
        try:
            d = _ember_dir()
            model = (d / "claude.on").read_text().strip()
            key = _dpapi((d / "claude.key").read_bytes(), False).decode()
            if model in _CLAUDE_MODELS and key:
                os.environ["ANTHROPIC_API_KEY"] = key
                self.provider = "anthropic:" + model
        except Exception:
            pass

    def set_claude(self, on, model, key):
        import ctypes

        d = _ember_dir()
        if not on:
            os.environ.pop("ANTHROPIC_API_KEY", None)
            (d / "claude.on").unlink(missing_ok=True)
            self.set_model("ollama:glide-qwen")
            return {"ok": True, "msg": "Disconnected. Nothing is sent to Anthropic."}
        if model not in _CLAUDE_MODELS:
            return {"ok": False, "msg": "Pick a Claude model."}
        key = (key or "").strip()
        again = not key and (d / "claude.on").exists()  # already connected: only the model changes, so no second warning
        if not key:
            try:
                key = _dpapi((d / "claude.key").read_bytes(), False).decode()
            except Exception:
                key = ""
        if not key.startswith("sk-ant-"):
            return {"ok": False, "msg": "Paste your Anthropic API key first (it starts with sk-ant-)."}
        warn = ("Turn on Claude for hard tasks?\n\n"
                "While it is on, what you ask Nora and screenshots of your screen are sent to Anthropic (the company behind "
                "Claude) so a bigger model can do the task. They are not sent when it is off.\n\n"
                "Your key stays on this PC, encrypted. Using it costs money on your Anthropic account. "
                "A Claude chat subscription is not an API key.")
        if not again and ctypes.windll.user32.MessageBoxW(0, warn, "Nora", 0x04 | 0x30 | 0x100 | 0x40000) != 6:  # Yes/No, warning, default No
            return {"ok": False, "msg": "Not turned on."}
        d.mkdir(parents=True, exist_ok=True)
        (d / "claude.key").write_bytes(_dpapi(key.encode(), True))
        (d / "claude.on").write_text(model)
        os.environ["ANTHROPIC_API_KEY"] = key
        self.set_model("anthropic:" + model)
        return {"ok": True, "msg": "Connected. Hard tasks now use Claude (" + model + ")."}

    def set_model(self, p):
        self.provider = p
        self.set("working", "Switching model")
        threading.Thread(target=lambda: (self.brain.start(p), self.set("idle", "Ready")), daemon=True).start()

    def set_live(self, v): self.live = bool(v)

    def set_speak(self, v):
        self.speak_on = bool(v)
        os.environ["FREEFALL_EMBER_MUTE"] = "0" if v else "1"

    def submit(self, raw):
        from freefall.audio.utterance import is_stop

        if is_stop(raw):
            return self.stop()
        if not _YES.fullmatch(raw.strip()):
            self.add_bubble("you", raw)  # your words show on the ball
        if not self.busy.acquire(blocking=False):
            self.queue.append(raw)  # busy: it waits its turn instead of being refused
            self.say_log(f"Queued ({len(self.queue)}): {raw}")
            return self.say("Okay, I'll do that next.")
        self.stop_flag.clear()
        self.cut_chat = False
        if self.steps and not self.plan_done:  # a new request: the old failed list goes away
            self.steps, self.page_until = [], 0.0
        yes = _YES.fullmatch(raw.strip())
        if self.draft_open and yes:
            raw = "@send"
        elif self.close_open and yes:
            raw = "@closeapps"
        elif self.tab_open and yes:
            raw = "@close"
        self.draft_open = self.tab_open = self.close_open = False
        self.last_active = time.time()
        self.ensure_model()
        threading.Thread(target=self.guarded, args=(raw,), daemon=True).start()

    def answer(self, yes):
        self.answer_yes = bool(yes)
        self.ask = ""
        if self.pending:
            self.pending.set()

    def stop(self):
        self.stopped_at = time.time()
        self.queue.clear()  # "stop" is the only thing that drops the waiting tasks too
        self.stop_flag.set()
        ember_voice.stop()
        if self.listening:
            self.discard = True  # stopping mid-listen throws the recording away quietly
        self.listening = False
        if self.pending:
            self.answer_yes = False
            self.pending.set()
        with self.job_lock:
            job = self.job
        if job and job.poll() is None:
            job.kill()  # shortcut: hard kill; upgrade to a graceful stop if held keys ever stick
        self.ask = ""
        self.set("idle", "Stopped")
        self.say_log("Stopped.")

    def mic(self):
        self.last_active = time.time()
        self.ensure_model()
        if self.listening:
            self.listening = False
        elif self.mic_busy.acquire(blocking=False):
            self.listening = True
            if self.speak_on and _CUES:
                _cue("start")  # first thing, before the microphone opens
            threading.Thread(target=self.listen_guarded, daemon=True).start()

    # ---- internals
    def set(self, state, status):
        self.state, self.status, self.status_at = state, status, time.time()

    def say_log(self, t):
        self.log = (self.log + [t])[-50:]
        if (path := os.environ.get("EMBER_DEBUG_LOG")):  # off unless you set it: a plain-text copy of this log, for finding bugs
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%H:%M:%S')} {t}\n")
            except OSError:
                pass

    def say(self, t, real=False):
        """`real`: say the words as written (what the model wrote). Otherwise only the ready-made short lines are spoken, for speed."""
        self.say_log("Nora: " + t)
        if real:
            self.add_bubble("ember", t)
        if self.speak_on and (line := t if real else _spoken(t)):
            # the wake-word ear ignores her own voice: about 0.4 s a word, added up for a long reply
            self.quiet_until = max(self.quiet_until, time.time()) + (len(line.split()) * 0.4 + 1.5 if real else 2.8)
            ember_voice.speak(line)

    def add_bubble(self, who, text):
        """Words on the ball: yours and hers. They show while someone is talking and a moment after."""
        self.bubble_items = (self.bubble_items + [(who, text.strip())])[-6:]
        self.bubble_until = max(self.quiet_until, time.time()) + max(2.5, min(6.0, len(text) * 0.05))

    def bubble(self):
        if self.panel_open:  # the text bar already shows it all
            return None
        if len(self.steps) >= 2:  # a task with steps: the task page shows between steps only, so it never covers the app being used
            if time.time() < self.page_until:
                return {"mode": "task", "title": self.plan_title, "final": self.plan_done,
                        "steps": [(s["text"], s["state"], s.get("why", "")) for s in self.steps]}
            return None
        if time.time() < self.bubble_until and self.bubble_items:
            return {"mode": "chat", "items": list(self.bubble_items)}
        return None

    def set_barge(self, on):
        """Let you talk over her: while she speaks the mic listens, her own voice is cancelled out, and your voice cuts her off."""
        self.barge_on = bool(on)
        ember_voice.hook = self._barge_start if self.barge_on else None

    def _barge_start(self, text, wav):
        threading.Thread(target=self._barge_watch, args=(text, wav), daemon=True).start()

    def _barge_watch(self, text, wav):
        import io, wave

        import numpy as np
        import sounddevice as sd

        import ember_barge as eb

        try:
            w = wave.open(io.BytesIO(wav))
            rate, x = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16)
            dur = len(x) / rate
            ref = eb.resample(x.astype(np.float32), rate)
            if self.barge is None:
                self.barge = eb.Barge(ref)
            else:
                self.barge.next_line(ref)  # same room: what it learned about her echo carries over
            b, t0, last = self.barge, time.time(), []
            with sd.InputStream(samplerate=16000, channels=1, dtype="int16") as s:
                while time.time() - t0 < dur + 0.1 and self.barge_on and not self.stop_flag.is_set() and not self.listening:
                    data, _ = s.read(1600)
                    last = (last + [data.copy()])[-3:]
                    if b.feed(data):
                        words = text.split()
                        self.interrupted = " ".join(words[:int(len(words) * min(1.0, (time.time() - t0) / dur)) + 1])
                        self.preroll, self.cut_chat = last, True  # her voice stops at once; your first words are kept
                        ember_voice.stop()
                        self.quiet_until = 0.0
                        self.set("idle", "")
                        self.mic()
                        return
        except Exception:
            pass

    def set_wake_word(self, name):
        """Change what she answers to. Letters only, 3 to 14 of them; saved as one word in her settings folder."""
        n = re.sub(r"[^a-z]", "", (name or "").lower())
        if not 3 <= len(n) <= 14:
            return {"ok": False, "name": WAKE["name"], "msg": "Use 3 to 14 letters."}
        WAKE["name"] = n
        try:
            (_ember_dir() / "wake.txt").write_text(n, encoding="utf-8")
        except Exception:
            pass
        return {"ok": True, "name": n, "msg": f"She now answers to {n.title()}."}

    def set_wake(self, v): self.wake_on = bool(v)
    def set_stay(self, v): self.stay_on = bool(v)

    # --- an AI assistant may talk to her, only while you allow it: this PC only, needs a secret code, her safety checks still apply ---
    _agent = None

    def set_agent(self, on):
        import ctypes, hmac, http.server, json, secrets

        if not on:
            if self._agent:
                self._agent.shutdown(); self._agent.server_close(); self._agent = None
            (_ember_dir() / "agent.token").unlink(missing_ok=True)
            return {"ok": True, "msg": "AI link is off."}
        if self._agent:
            return {"ok": True, "msg": "AI link is already on."}
        ask = ("Let an AI assistant on this computer send Nora tasks and read her answers?\n\n"
               "It can only act through Nora, so her safety checks and the Stop command still apply. It needs a secret code that stays on this PC, "
               "and the link works only from this computer. You can turn it off here at any time.")
        if ctypes.windll.user32.MessageBoxW(0, ask, "Nora", 0x04 | 0x20 | 0x100 | 0x40000) != 6:  # Yes/No, default No
            return {"ok": False, "msg": "AI link stays off."}
        token = secrets.token_urlsafe(24)
        d = _ember_dir(); (d / "agent.token").write_text(token)
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _ok(self):
                host = (self.headers.get("Host") or "").split(":")[0]
                return host in ("127.0.0.1", "localhost") and hmac.compare_digest(self.headers.get("X-Nora-Token", ""), token)

            def _send(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                if not self._ok() or self.path != "/status":
                    return self._send(403, {"error": "no"})
                self._send(200, {"state": me.state, "status": me.label(), "doing": me.current, "waiting": list(me.queue), "log": me.log[-10:]})

            def do_POST(self):
                if not self._ok():
                    return self._send(403, {"error": "no"})
                n = min(int(self.headers.get("Content-Length") or 0), 2000)
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self._send(400, {"error": "bad json"})
                if self.path == "/stop":
                    me.stop(); return self._send(200, {"ok": True})
                if self.path == "/say" and isinstance(body.get("text"), str) and 0 < len(body["text"].strip()) <= 400:
                    me.say_log("AI: " + body["text"].strip()); me.submit(body["text"].strip()); return self._send(200, {"ok": True})
                self._send(400, {"error": "send {\"text\": ...} to /say"})

        self._agent = http.server.ThreadingHTTPServer(("127.0.0.1", 8766), H)
        threading.Thread(target=self._agent.serve_forever, daemon=True).start()
        return {"ok": True, "msg": "AI link is on (this PC only). Secret code is in " + str(d / "agent.token")}

    def make_planner(self):
        """The installer puts the base thinking model (qwen3-vl 4B) into Ollama's folder. This turns it into Nora's own
        'glide-qwen' once, offline, from the recipe shipped next to the program."""
        have = core.ollama_models()
        # only ever builds from a base model that is already on this PC: it never starts a download by itself
        if "glide-qwen:latest" in have or "qwen3-vl:4b-instruct" not in have:
            return
        exe = shutil.which("ollama") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
        recipe = (Path(sys.executable).parent if core.FROZEN else Path(__file__).resolve().parent.parent) / "Modelfile.glide"
        if os.path.exists(exe) and recipe.exists():
            self.set("working", "Preparing thinking model")
            r = subprocess.run([exe, "create", "glide-qwen", "-f", str(recipe)], capture_output=True, timeout=600, creationflags=0x08000000)
            if r.returncode:
                self.say_log("Thinking model: start Ollama, then restart Nora.")

    def can_think(self):
        """True when a model is ready for open-ended tasks: Claude (your key) or the offline model."""
        return self.provider.startswith("anthropic:") or "glide-qwen:latest" in core.ollama_models()

    def get_offline_model(self):
        """Settings button. Downloads Ollama (official installer, signature checked) and the 3 GB model, only after a yes."""
        import ctypes

        if "glide-qwen:latest" in core.ollama_models():
            return {"ok": False, "msg": "The offline model is already here."}
        if self.busy.locked():
            return {"ok": False, "msg": "Wait for the current task to finish."}
        ask = ("Download the offline thinking model?\n\n"
               "Nora will download (from ollama.com):\n"
               "  - Ollama, the program that runs the model (about 2 GB) - skipped if you already have it\n"
               "  - the model itself (about 3.3 GB)\n\n"
               "It needs about 6 GB of free space and a few minutes. Afterwards hard tasks can run on this PC with no key and nothing sent anywhere.")
        if ctypes.windll.user32.MessageBoxW(0, ask, "Nora", 0x04 | 0x20 | 0x100 | 0x40000) != 6:
            return {"ok": False, "msg": "Not downloaded."}
        self.busy.acquire()
        threading.Thread(target=self._offline_model, daemon=True).start()
        return {"ok": True, "msg": "Downloading in the background. You can keep using the quick commands."}

    def _offline_model(self):
        import tempfile
        import urllib.request

        try:
            exe = shutil.which("ollama") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
            if not os.path.exists(exe):
                self.set("working", "Downloading Ollama")
                tmp = Path(tempfile.mkdtemp(prefix="ember-")) / "OllamaSetup.exe"
                with urllib.request.urlopen("https://ollama.com/download/OllamaSetup.exe", timeout=60) as r, open(tmp, "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                sig = subprocess.run(["powershell", "-NoProfile", "-Command", f"$s = Get-AuthenticodeSignature '{tmp}'; $s.Status; $s.SignerCertificate.Subject"],
                                     capture_output=True, text=True, creationflags=0x08000000).stdout
                if "Valid" not in sig or "Ollama Inc." not in sig:  # an installer that is not signed by Ollama never runs
                    tmp.unlink(missing_ok=True)
                    raise OSError("the Ollama installer failed its signature check")
                self.set("working", "Installing Ollama")
                subprocess.run([str(tmp), "/SILENT"], timeout=900)
                shutil.rmtree(tmp.parent, ignore_errors=True)
                exe = shutil.which("ollama") or exe
            if not self._ollama_up():
                subprocess.Popen([exe, "serve"], creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for _ in range(40):
                    if self._ollama_up():
                        break
                    time.sleep(0.5)
            self.set("working", "Downloading model")
            r = subprocess.run([exe, "pull", "qwen3-vl:4b-instruct"], capture_output=True, timeout=3600, creationflags=0x08000000)
            if r.returncode:
                raise OSError("the model download did not finish")
            self.make_planner()
            self.set("idle", "Offline model ready")
            self.say_log("The offline model is ready.")
        except Exception as exc:
            self.set("error", "Download did not finish")
            self.say_log(f"Offline model: {exc}")
        finally:
            self.busy.release()

    def _ollama_up(self):
        import socket

        try:
            socket.create_connection(("127.0.0.1", 11434), 1).close()
            return True
        except OSError:
            return False

    def setup_models(self):
        """First run after install: fetch the voice and the listening model once. Both are open-source files; each download
        is checked (exact size, and Parakeet's sha256 inside Freefall) and appears under its real name only when complete."""
        import urllib.request

        from freefall.audio import local_speech as ls

        base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
        files = {"kokoro-v1.0.onnx": 325532387, "voices-v1.0.bin": 28214398}
        try:
            core.KOKORO_DIR.mkdir(parents=True, exist_ok=True)
            todo = [n for n, size in files.items() if not (core.KOKORO_DIR / n).is_file() or (core.KOKORO_DIR / n).stat().st_size != size]
            for n in todo:
                self.set("working", f"Getting voice ({n})")
                part = core.KOKORO_DIR / (n + ".part")
                with urllib.request.urlopen(base + n, timeout=60) as r, open(part, "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                if part.stat().st_size != files[n]:
                    part.unlink()
                    raise OSError(f"{n} came down incomplete")
                part.replace(core.KOKORO_DIR / n)
            if todo:
                ember_voice._failed, ember_voice._kokoro = False, None  # the voice can load now
                ember_voice.prewarm(_STOCK)
            if ls.problem(core.SPEECH):
                self.set("working", "Getting listening model")
                ls.install(core.SPEECH)
                ls.preload(core.SPEECH)
            self.make_planner()
            if todo:
                self.set("idle", "")
        except Exception as exc:
            self.set("error", "Setup needs internet")
            self.say_log(f"Setup problem: {exc}")

    def greet_then_listen(self):
        """She answers "Hey Nora" with a short greeting (made ahead of time, so it plays at once), then starts listening.
        She waits for the greeting to finish so the microphone does not record her own voice."""
        t0 = time.time()
        if self.speak_on and not self.listening:
            self.last_greet = random.choice([g for g in _GREET if g != getattr(self, "last_greet", "")])
            try:
                wav = ember_voice._make(self.last_greet)
                if wav:
                    self.quiet_until = time.time() + 3
                    ember_voice._play(wav)  # plays to its end before the microphone opens
            except Exception:
                pass
            self.quiet_until = 0.0
        if self.stopped_at > t0:  # "Hey Nora ... stop": she was stopped while greeting, so she does not start listening
            return self.set("idle", "Stopped")
        self.mic()

    def hotword(self):
        """'Hey Nora' ear: the microphone stays open and every phrase is transcribed here on this PC (Parakeet, ~1 s).
        Nothing is saved or shown unless it starts with the wake word; everything else is dropped on the spot.
        shortcut: 'stop' is heard only while a slow task runs (watch_voice) and Esc twice; upgrade if quick tasks ever need it."""
        import numpy as np
        import sounddevice as sd
        from freefall.audio import local_speech as ls

        rate = 16000
        while True:
            try:
                if not self.wake_on or ls.problem(core.SPEECH) or self.listening:
                    time.sleep(0.25)
                    continue
                with sd.InputStream(samplerate=rate, channels=1, dtype="int16") as s:  # open during tasks and speech too, so Stop always works
                    floor, seg, quiet = None, [], 0
                    while self.wake_on and not self.listening:
                        data, _ = s.read(1600)
                        level = float(np.abs(data).mean())
                        floor = level if floor is None else min(floor * 1.002 + 0.05, level) if level < floor * 2 else floor
                        loud = level > max(110.0, floor * 3.0)  # a little more sensitive: short, quiet "Hey Nora" counts
                        if loud or seg:
                            seg.append(data.copy())
                            quiet = 0 if loud else quiet + 1
                        if seg and (quiet > 4 or len(seg) > 120):  # half a second of quiet ends the phrase
                            pcm, seg, quiet = np.concatenate(seg).tobytes(), [], 0
                            if not 0.3 * rate * 2 < len(pcm) < 12 * rate * 2:
                                continue
                            self.on_phrase(ls._run(core.SPEECH, pcm, rate).strip())
            except Exception as exc:
                self.say_log(f"Mic problem: {exc}")
                time.sleep(2)

    def on_phrase(self, text):
        if not text:
            return
        from freefall.audio.utterance import is_stop

        m = wake_split(text)
        rest = m[0] if m else ""
        if m:  # her name was said: you are about to give an order, so wake the model now
            self.last_active = time.time()
            self.ensure_model()
        working = self.busy.locked() or time.time() < self.quiet_until or self.state == "working"  # a task is running, she speaks or thinks
        if m and _QUIT.fullmatch(rest.strip(" ,.!?")):  # "Nora, quit" / "quit Nora" / "goodbye Nora": only with her name, so nothing else can quit her
            self.say("Goodbye.", real=True)
            threading.Timer(1.3, self.quit).start()
            return
        if is_stop(text) or (m and is_stop(rest)):
            return self.stop() if working else None  # "Nora stop" / "stop" ends what she is doing right now
        if working:
            if m and rest:  # calling her while she works never interrupts: the new task joins the list
                self.say_log("You: " + rest)
                if self.busy.locked():
                    if _STATUS.search(rest):
                        return self.say_status()
                    self.queue.append(rest)
                    self.say_log(f"Queued ({len(self.queue)}): {rest}")
                    return self.say("Okay, I'll do that next.")
                ember_voice.stop()  # she was only talking: cut her off and take the new order
                return self.submit(rest)
            return  # chatter without her name is dropped; "no, instead ..." is handled by the mid-task listener
        if m:
            self.ball.flash_until = time.time() + 0.6
            if rest:
                return self.submit(rest)  # "Hey Nora, open Chrome" goes straight in
            threading.Thread(target=self.greet_then_listen, daemon=True).start()  # "Hey Nora" alone: greet, then listen
        if (self.draft_open or self.tab_open or self.close_open) and time.time() - self.asked_at < 20 and _YES.fullmatch(text):
            self.submit(text)  # a plain "yes" to her question, but only for 20 s so a stray word never sends anything later

    def follow_up(self):
        """She keeps listening for your next words once her own line has finished (the conversation goes on without her name).
        Quiet for 12 seconds and she goes back to waiting for 'Hey Nora'."""
        if not self.stay_on or self._following:
            return
        self._following = True

        def go():
            try:
                for _ in range(80):  # up to 8 s for her own sentence to end
                    if time.time() >= self.quiet_until:
                        break
                    time.sleep(0.1)
                time.sleep(0.4)
                if not self.listening and not self.busy.locked() and not self.stop_flag.is_set() and not self.queue:
                    self.follow_mode = True
                    self.mic()
            finally:
                self._following = False
        threading.Thread(target=go, daemon=True).start()

    def say_status(self):
        n = len(self.queue)
        if self.current:
            return self.say(f"I'm working on: {self.current}." + (f" {n} more waiting." if n else ""))
        return self.say("Nothing right now.")

    def guarded(self, raw):
        self.current = raw
        self.task_done = threading.Event()
        try:
            self.pipeline(raw)
        except Exception:  # a crash must never leave her stuck on "Thinking"
            import traceback
            open(os.path.join(os.environ.get("TEMP", "."), "ember-task.err"), "a").write(traceback.format_exc())
            self.set("error", "That did not finish")
            self.say("That did not finish. Tell me what to do next.")
            self.follow_up()
        finally:
            self.task_done.set()
            self.busy.release()
        self.current = ""
        if not self.change and not self.queue and not self.stop_flag.is_set():
            self.follow_up()  # "Stay with me": ready for your next words
        if self.change:  # you changed your mind while it worked: run the new request now
            raw, self.change = self.change, ""
            self.submit(raw)
        elif self.queue and not self.stop_flag.is_set():  # the next waiting task starts by itself
            self.submit(self.queue.pop(0))

    def watch_voice(self, done):
        """While a task runs, listen for 'Nora stop' or a change of mind ('no, don't open WhatsApp, open Instagram').
        The microphone is open only while a slow task runs; audio is transcribed here on this PC and never saved."""
        try:
            import numpy as np
            import sounddevice as sd
            from freefall.audio import local_speech as ls
            from freefall.audio.utterance import is_stop

            if ls.problem(core.SPEECH):
                return
            rate = 16000
            with sd.InputStream(samplerate=rate, channels=1, dtype="int16") as s:
                floor, seg, quiet = None, [], 0
                while not done.is_set() and not self.stop_flag.is_set():
                    data, _ = s.read(1600)
                    level = float(np.abs(data).mean())
                    floor = level if floor is None else min(floor * 1.002 + 0.05, level) if level < floor * 2 else floor
                    loud = level > max(150.0, floor * 3.5)
                    if loud or seg:
                        seg.append(data.copy())
                        quiet = 0 if loud else quiet + 1
                    if seg and (quiet > 5 or len(seg) > 80):  # half a second of quiet ends what you said
                        pcm = np.concatenate(seg).tobytes()
                        seg, quiet = [], 0
                        if len(pcm) < rate * 2 * 0.3:
                            continue
                        text = ls._run(core.SPEECH, pcm, rate).strip()
                        if not text or done.is_set():
                            continue
                        if is_stop(text):
                            self.say_log("You: " + text)
                            return self.stop()
                        named = wake_split(text)  # sound from the page (a video, a call) must never steer a task: a correction needs her name
                        if not named:
                            continue
                        m = re.match(r"(?:(?:no|nope|wait|hold on|actually|cancel|don'?t|do not|instead|change)\b[ ,.!-]*)+(.*)", named[0].strip(" ,.!"), re.I)
                        if m:  # a correction: drop the current task and do the new request
                            self.say_log("You: " + text)
                            self.change = m[1].strip(" ,.!") if m[1].strip(" ,.!") else ""
                            return self.stop()
        except Exception as exc:
            self.say_log(f"Mic problem: {exc}")

    def chat(self, raw):
        """Plain conversation (no action asked): the offline model, or Claude when connected, answers in a few spoken words.
        The first sentence is spoken while the rest is still being written, then the mic opens again for your next words."""
        import urllib.request

        self.set("working", "Thinking")
        if not self.provider.startswith("anthropic:") and not any(n.startswith("glide-qwen") for n in self._loaded()):
            self.say("One moment.")  # the model was unloaded for being idle and is loading again: no silent wait
        self.history = (getattr(self, "history", []) + [{"role": "user", "content": raw}])[-12:]
        reply, said = "", 0

        def speak_ready(final=False):
            nonlocal said
            seg = reply[said:]
            m = re.search(r"^(.+?[.!?])(?:\s|$)", seg, re.S)
            while m or (final and seg.strip()):
                s = (m[1] if m else seg).strip()
                said += len(m[0]) if m else len(seg)
                if s:
                    self.say(s, real=True)
                seg = reply[said:]
                m = re.search(r"^(.+?[.!?])(?:\s|$)", seg, re.S)
        try:
            if self.provider.startswith("anthropic:"):
                req = urllib.request.Request("https://api.anthropic.com/v1/messages", json.dumps({
                    "model": self.provider.split(":", 1)[1], "max_tokens": 200, "system": _CHAT_SYS, "messages": self.history}).encode(),
                    {"x-api-key": os.environ.get("ANTHROPIC_API_KEY", ""), "anthropic-version": "2023-06-01", "content-type": "application/json"})
                reply = json.load(urllib.request.urlopen(req, timeout=30))["content"][0]["text"]
                speak_ready(True)
            else:
                have = core.ollama_models()
                model = "glide-qwen" if "glide-qwen:latest" in have else "qwen3-vl:4b-instruct"  # the model kept warm, so no 50 s cold load
                msgs = [{"role": "system", "content": _CHAT_SYS}] + self.history[:-1] + [dict(self.history[-1])]
                if _SEE.search(raw):  # "what's on my screen": the model is a vision model, so it gets a small picture of the screen (never saved)
                    img = _screen_b64()
                    if img:
                        msgs[-1]["images"] = [img]
                req = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps({
                    "model": model, "stream": True, "keep_alive": -1, "options": {"num_predict": 220, "temperature": 0.7, "num_ctx": 8192},  # 8192 like the model file and the warm-up: another size makes Ollama reload the model (11 s)
                    "messages": msgs}).encode(), {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    for line in r:
                        if self.stop_flag.is_set():
                            return
                        if self.cut_chat:  # you talked over her: she stops, and the model is told what she had got to
                            self.cut_chat = False
                            self.history.append({"role": "assistant", "content": (self.interrupted or reply[:said]).strip() + " [interrupted by the user]"})
                            self.interrupted = ""
                            return
                        reply += json.loads(line).get("message", {}).get("content", "")
                        speak_ready()
                speak_ready(True)
        except Exception as exc:
            self.say_log(f"Chat problem: {exc}")
            self.history = self.history[:-1]  # the unanswered question must not leak into the next answer
            self.set("error", "No answer")
            return self.say("Sorry, I could not think of an answer. Try again.", real=True)
        self.history.append({"role": "assistant", "content": reply.strip()})
        self.set("idle", "Done")
        self.follow_up()  # the conversation goes on: the mic opens again by itself

    def show_page(self, hold):
        """Open the task page and hold it `hold` seconds (stop cuts it short); then it hides again by itself."""
        if not hold:
            return
        self.page_until = time.time() + hold
        end = time.time() + hold
        while time.time() < end and not self.stop_flag.is_set():
            time.sleep(0.05)
        self.page_until = 0.0 if self.stop_flag.is_set() else self.page_until

    def finish_steps(self, label, keep=False):
        """After the last step the list is cleared a moment later. A failed plan stays on screen until you speak again."""
        if label:
            self.set("idle", label)
            self.page_until = 0.0
        if keep:
            return
        threading.Timer(2.5, lambda: setattr(self, "steps", []) if not self.busy.locked() else None).start()

    def run_step(self, task, quick, again=False):
        """Do ONE step, then check it really happened. Returns (ok, why-not). Nothing is marked done without a result."""
        before_fg, _ = _uia.foreground()
        before_win = _top_windows()
        self.type_refused = ""
        if self.live and (m := re.fullmatch(r"open\s+([\w .&'+-]{2,40})", task, re.I)):
            if again:  # the first try started it: do not start a second copy, just look again for its window
                return self.verify_open(m[1], before_fg, before_win)
            site = _SITES.get(m[1].strip().lower())  # a website (Instagram, YouTube...) is opened as a page, not looked for as an app
            if site:
                self.native(f'open "{site}"')
                return self.verify_open(m[1], before_fg, before_win)
            if not self.open_by_name(m[1]):
                self._noretry = True  # a name that is not there will not appear on a second try
                return False, f"I could not find an app called {m[1].strip()}. Say its name again."
            self.opened_at = time.time()
            return self.verify_open(m[1], before_fg, before_win)
        if task.startswith("@draw "):
            return self.draw(task[6:].strip()) if self.live else (True, "")
        if task.startswith("@key"):
            if self.live:
                self.native(task)
            return True, ""
        if quick and self.live and task.startswith("type ") and time.time() - self.opened_at < 45:
            # Notepad brings back your last document, so typing right after "open Notepad" would land inside your own file: new blank tab first
            fg, _ = _uia.foreground()
            if fg and "notepad" in fg.lower():
                _press(["control", "n"])
                time.sleep(0.9)
            got = _uia.focused_text()
            if got is not None and got.strip():
                self._noretry = True
                return False, "The page that is open already has text in it, so I did not type into it."
        if quick and self.live:
            done = self.native(task)  # called once: typing is not repeatable
            if done:
                if (u := re.fullmatch(r'open "https://([^"/\s]+)[^"]*"', task)):
                    return self.verify_open(u[1].replace("www.", "").split(".")[0], before_fg, before_win)
                return True, ""
            if self.type_refused:
                self._noretry = True  # typing was refused on purpose: no second try, no fallback to the slow client
                return False, self.type_refused
        if self.live and _uia.available() and (cm := re.fullmatch(r"click(?: on)?(?: the)? (.{2,50}?)(?: (?:chat|button|link|tab|icon|option|item|conversation|box|field|bar))?(?: in the [\w ]+)?", task, re.I)):
            got = _uia.click(cm[1])  # by name through Windows, instead of guessing from a picture: exact, and about a second
            if got == "clicked":
                time.sleep(0.4)
                return True, ""
            if got == "many" and not again:
                self._noretry = True
                return False, f"More than one thing is called {cm[1]}."
        if not self.run_client(task, instant=quick):
            return (False, "") if self.stop_flag.is_set() else (False, "The screen client reported a failure.")
        if (ty := re.fullmatch(r'type "(.*)"', task)) and _uia.available():  # typed text: it should now sit in the box that has focus
            got = _uia.focused_text()
            if got is not None and ty[1][:20].lower() not in got.lower():
                return False, "The text did not appear in the box."
        return True, ""

    def _canvas_used(self, r):
        """True when the middle of the window already has drawn lines (dark pixels on the white canvas). Looked at in memory, nothing is saved."""
        try:
            import numpy as np
            from PIL import ImageGrab

            a = np.asarray(ImageGrab.grab((r.left, r.top, r.right, r.bottom)).convert("L"))
            H, W = a.shape
            return float((a[int(H * 0.25):int(H * 0.88), int(W * 0.25):int(W * 0.75)] < 90).mean()) > 0.003
        except Exception:
            return False

    def draw(self, shape):
        """Draw a shape with the mouse, only in a drawing app that is in front (Paint, Whiteboard, Sketchpad). Esc twice / stop cuts it short."""
        import ctypes
        from ctypes import wintypes

        _DRAWWIN = r"paint|whiteboard|sketch|draw|canvas|krita|gimp|photopea|excalidraw|tldraw"
        fg0, _ = _uia.foreground()
        if not re.search(_DRAWWIN, fg0 or "", re.I):  # one is open but behind: bring it forward
            for h, title in _top_windows().items():
                if re.search(_DRAWWIN, title, re.I) and not re.search(r"claude|nora|chrome|code", title, re.I):
                    ctypes.windll.user32.SetForegroundWindow(h)
                    break
        for _ in range(20):  # a drawing app just opened may need a moment to come to the front
            fg, _ = _uia.foreground()
            if re.search(r"paint|whiteboard|sketch|draw|canvas|krita|gimp|photopea|excalidraw|tldraw", fg or "", re.I):
                break
            time.sleep(0.15)
        if not re.search(r"paint|whiteboard|sketch|draw|canvas|krita|gimp|photopea|excalidraw|tldraw", (fg or ""), re.I):
            self._noretry = True
            return False, "Open Paint or a drawing app first, so I know where to draw."
        user = ctypes.windll.user32
        hwnd = user.GetForegroundWindow()
        r = wintypes.RECT()
        user.GetWindowRect(hwnd, ctypes.byref(r))
        if self._canvas_used(r):  # she looks at the canvas first: never draw over a picture that is already there
            if not re.search(r"paint", fg or "", re.I):
                self._noretry = True
                return False, "There is already a drawing on this canvas, so I did not draw over it. Clear it or open a new page and ask again."
            before = set(_top_windows())
            os.startfile("mspaint")  # another Paint window, blank; the first one is left as it is
            for _ in range(40):
                time.sleep(0.25)
                new = [x for x, tt in _top_windows().items() if x not in before and "paint" in tt.lower()]
                if new:
                    user.SetForegroundWindow(new[0])
                    time.sleep(0.8)
                    hwnd = user.GetForegroundWindow()
                    user.GetWindowRect(hwnd, ctypes.byref(r))
                    break
            else:
                self._noretry = True
                return False, "There is already a drawing here and I could not open a new Paint window, so I did not draw over it."
        w, h = r.right - r.left, r.bottom - r.top
        cx, cy, rad = r.left + w // 2, r.top + int(h * 0.58), int(min(w * 0.45, h * 0.35) / 1.6)
        strokes = _shape_points(shape, cx, cy, rad)
        if not strokes:
            return False, f"I do not know how to draw a {shape} yet."
        sw, sh = user.GetSystemMetrics(0), user.GetSystemMetrics(1)

        def move(x, y):  # an absolute mouse-move event, so the app sees a real drag (SetCursorPos alone sends none while a button is held)
            user.mouse_event(0x8001, int(x * 65535 / (sw - 1)), int(y * 65535 / (sh - 1)), 0, 0)

        for pts in strokes:
            if self.stop_flag.is_set():
                break
            move(*pts[0])
            time.sleep(0.08)
            user.mouse_event(0x0002, 0, 0, 0, 0)  # left button down
            time.sleep(0.04)
            for x, y in pts[1:]:
                if self.stop_flag.is_set():
                    break
                move(x, y)
                time.sleep(0.012)
            user.mouse_event(0x0004, 0, 0, 0, 0)  # left button up
            time.sleep(0.08)
        return True, ""

    def verify_open(self, name, before_fg, before_win):
        """Something opened if a new window appeared, or the window in front changed or names what was asked (waits up to 4 s)."""
        words = [w for w in re.split(r"\W+", name.lower()) if len(w) >= 3]
        end = time.time() + 4.0
        while time.time() < end and not self.stop_flag.is_set():
            fg, _ = _uia.foreground()
            now = _top_windows()
            if any(h not in before_win for h in now):
                return True, ""
            if fg and (fg != before_fg or any(w in fg.lower() for w in words)):
                return True, ""
            time.sleep(0.15)
        return False, f"I could not see {name} open."

    def pipeline(self, raw):
        self.set("working", "Understanding")
        if raw == "@closeapps":  # you said yes to "Want me to close <what I opened>?"
            n = _close_windows(self.close_hwnds)
            self.close_hwnds = []
            self.set("idle", "Closed" if n else "Nothing to close")
            return self.say("Closed." if n else "They were already closed.")
        if self.before is None:
            self.before = _top_windows()  # what is open now, so at the end she knows what this task opened
        if raw == "@close":  # you said yes to "Want me to close the tab?"
            ok = self.run_client("press ctrl+w", True)
            self.set("idle", "Closed" if ok else "Did not close")
            return
        if raw == "@send":  # you said yes to "Do you want me to send it?"
            self.say_log("You: send it")
            ok = self.run_client("press enter", True)
            self.set("idle", "Sent" if ok else "Did not send")
            return self.say("Sent." if ok else "I could not send it.")
        self.say_log("You: " + raw)
        br = re.fullmatch(r"(?:in |use |on |try )?(?:the )?(google chrome|chrome|microsoft edge|edge|firefox|brave|opera)(?: browser)?[ .!]*", raw.strip(), re.I)
        if br and self.chat_retry and time.time() - self.chat_retry[3] < 180:  # the answer to "which browser?"
            app, person, body, _ = self.chat_retry
            self.chat_retry = None
            return self.message_chat(app, person, body, br[1].lower())
        wa = None if re.fullmatch(r'type\s+".+"', raw.strip(), re.S) else chat_plan(raw)
        exact = re.fullmatch(r'type\s+"(.+)"', raw.strip(), re.S)  # exact words in quotes are typed as they are: never rewritten or drafted for you
        tasks = [f'type "{exact[1]}"'] if exact else (None if wa else fast_tasks(raw))  # most requests skip the slow model call entirely
        quick = tasks is not None
        if not wa and re.match(r"(?:please\s+)?(?:send\s+(?:a\s+)?(?:message|msg|text|dm)\b|(?:message|msg|dm|text)\s+\S)", " ".join(_FILLER.sub("", raw).split()), re.I):
            # a message request that could not be read as who + what: never hand it to the screen-reading model, which could type into the wrong place
            self.set("idle", "Not sent")
            self.follow_up()
            return self.say("Tell me who and what, like: message Rahul on Instagram, colon, I will be late. For yourself: message myself hi.", real=True)
        self.model_say = self.model_done = ""
        self._bg = {}
        if quick and not exact and "glide-qwen:latest" in core.ollama_models():  # the fast path starts at once; the model writes her closing line meanwhile
            threading.Thread(target=lambda: self._bg.update(r=route(raw)), daemon=True).start()
        if not wa and not quick and "glide-qwen:latest" in core.ollama_models():
            self.set("working", "Understanding")
            rt = route(raw)  # any wording: the model decides between talking and doing, then writes what she says
            if rt and rt["kind"] == "chat":
                return self.chat(raw)
            if rt:
                steps = []
                for s in rt["steps"]:
                    steps += fast_tasks(s) or [s]
                for s in rt["steps"]:  # a message step goes to the exact-chat flow, which opens the app itself
                    if re.match(r"message\b", s, re.I) and (mp := chat_plan(s if re.search(r"\bon (?:whatsapp|instagram)", s, re.I) else s + " on whatsapp")):
                        wa = mp
                if not wa:
                    tasks, self.model_say, self.model_done = steps, rt["say"], rt["done"]
                else:
                    self.model_done = rt["done"]
        if not wa and not tasks and not quick and not _ACTION.match(" ".join(_FILLER.sub("", raw).split())) and (self.can_think() or core.ollama_models()):
            return self.chat(raw)  # not a task: just talk, like any chatbot
        if not wa and not quick and not self.can_think():  # nothing to think with yet: say how to fix it instead of failing
            self.set("idle", "Needs a model")
            return self.say("I need a thinking model for that. Open settings, then add your Claude key or download the offline model.")
        if not quick:  # a task that takes a while also listens for 'Nora stop' and for changes
            threading.Thread(target=self.watch_voice, args=(self.task_done,), daemon=True).start()
        if wa:
            if wa[0] == "unsupported":
                self.set("idle", "Not supported")
                return self.say(f"I can message on WhatsApp and Instagram for now, not {wa[1].title()}.", real=True)
            return self.message_chat(*wa)
        svc = None
        tasks = tasks or (refine(raw) if "glide-qwen:latest" in core.ollama_models() else [raw])
        if self.model_say:
            self.say(self.model_say, real=True)  # her own words, as the model wrote them
        elif not quick:  # no spoken readback and no waiting: she starts at once and speaks when it is done (speaking costs the CPU the model needs)
            self.say_log("Nora: " + readback(tasks))
        self.steps = [{"text": _pretty(x), "state": "todo", "task": x} for x in tasks]  # the step list the task page shows
        self.plan_title, self.plan_done = raw, False
        multi = len(self.steps) > 1
        if multi:
            self.show_page(1.5)  # the whole list for a moment, then it gets out of the way while the first step runs
        for i, st in enumerate(self.steps):
            if self.stop_flag.is_set():
                return self.finish_steps("Stopped")
            st["state"] = "doing"
            self.set("working", f"{i + 1}/{len(self.steps)} {st['text']}" if multi else st["task"])
            self._noretry = False
            ok, why = self.run_step(st["task"], quick)
            if not ok and not self.stop_flag.is_set() and not self._noretry:  # one more try before giving up
                self.say_log(f"Nora: step {i + 1} did not work ({why}); trying once more")
                ok, why = self.run_step(st["task"], quick, again=True)
            if self.stop_flag.is_set():
                return self.finish_steps("Stopped")
            if not ok:
                st["state"], st["why"] = "failed", (why or "It did not work.")[:60]
                self.page_until = time.time() + 3600  # a failure keeps the page open, with the reason in red
                self.set("error", "That did not finish")
                self.say(f"I stopped at step {i + 1}, {st['text']}. {why}", real=True)
                self.follow_up()  # the mic opens again: say what to change, no need to wake her
                return self.finish_steps(None, keep=True)
            st["state"] = "done"
            if multi:
                self.show_page(1.5 if i < len(self.steps) - 1 else 0)  # struck through, the next one lit; held 1.5 s, then hidden
        self.plan_done = True
        if multi:
            self.show_page(2.0)  # last look: every step struck through and "Done", then it shrinks back into the ball
        self.finish_steps(None)
        self.set("idle", "Done")
        bg = self._bg.get("r")
        if not self.model_done and bg and bg.get("kind") == "do" and bg.get("done"):
            self.model_done = bg["done"]  # her own words for the end, if the model had them ready
        done = self.model_done or "Done."
        if self.queue:  # more tasks are waiting: ask once, after the last one
            return self.say(done, real=bool(self.model_done))
        if any(x.startswith("open") for x in tasks):
            time.sleep(0.4)  # slow apps need a moment to show their window
        opened = {h: s for h, s in _top_windows().items() if h not in (self.before or {})}
        self.before = None
        if opened:  # she never closes anything by herself: she asks, and closes only what she opened
            self.close_hwnds, self.close_open, self.asked_at = list(opened), True, time.time()
            names = [s.split(" - ")[-1][:30] for s in opened.values()]
            what = names[0] if len(names) == 1 else f"those {len(names)} windows"
            return self.say(f"{done} Want me to close {what}?", real=bool(self.model_done))
        if quick and any(t.startswith('open "https://') for t in tasks):
            self.tab_open, self.asked_at = True, time.time()
            return self.say(f"{done} Want me to close the tab?", real=bool(self.model_done))
        self.say(done, real=bool(self.model_done))

    def _wait(self, secs):
        """Sleep, but wake at once on Stop. True when it was stopped."""
        end = time.time() + secs
        while time.time() < end:
            if self.stop_flag.is_set():
                return True
            time.sleep(0.05)
        return self.stop_flag.is_set()

    def message_chat(self, app, person, body, browser=None):
        """Message someone on WhatsApp Web or Instagram, in the browser, by their EXISTING chat only:
        open the app, read the chats list (never a search box), find the one chat with exactly that name, open it, check its header,
        type the message and press the app's Send button. No chat or a similar name: nothing is typed, and she asks you.
        `person` None means yourself. No screenshot is taken at any point; the screen is read as text."""
        import uiautomation as auto

        import ember_chat as ec

        App, label = ec.TITLE[app], (person or "yourself")
        self.set("working", f"open {App}")
        self.steps = [{"text": t, "state": "todo"} for t in (f"Open {App}", "Find the chat in your chats", "Check the chat's name", "Type and send")]
        self.plan_title, self.plan_done = f"Message {label} on {App}", False

        def fail(i, why, ask=False):
            self.steps[i]["state"], self.steps[i]["why"] = "failed", why[:60]
            self.page_until = time.time() + 3600
            self.set("error", "Not sent")
            self.say(why + (" Tell me which one." if ask else ""), real=True)
            self.follow_up()
            return self.finish_steps(None, keep=True)

        def step(i):
            if self.stop_flag.is_set():
                return False
            for j, s in enumerate(self.steps):
                s["state"] = "done" if j < i else ("doing" if j == i else "todo")
            self.set("working", self.steps[i]["text"][:28])
            return True

        with auto.UIAutomationInitializerInThread():
            step(0)
            win = ec.window(app)
            if not win or browser or app not in (_uia.foreground()[0] or "").lower():
                try:
                    _open_in_browser("https://web.whatsapp.com" if app == "whatsapp" else "https://www.instagram.com/direct/inbox/", browser)
                except Exception:
                    return fail(0, f"I could not start {browser}. Which browser are you logged in to {App} in, or do you use the {App} app?")
            end = time.time() + 20
            while time.time() < end and not self.stop_flag.is_set():
                win = ec.window(app)
                if win and ec.rows(app, win):
                    break
                self._wait(0.6)
            if self.stop_flag.is_set():
                return self.finish_steps("Stopped")
            if not win or not ec.rows(app, win):
                # most likely the link opened in a browser where you are not logged in: ask which one, never guess or log in
                self.chat_retry = (app, person, body, time.time())
                used = browser or _default_browser() or "your default browser"
                return fail(0, f"I could not see your {App} chats in {used.title() if used != 'your default browser' else used}. Which browser are you logged in to {App} in, or do you use the {App} app? Say the browser name.")
            ctypes_u = __import__("ctypes").windll.user32
            ctypes_u.SetForegroundWindow(win.NativeWindowHandle)
            if not step(1):
                return self.finish_steps("Stopped")
            titles = ec.scan(app, win, self.stop_flag.is_set, want=person or "")
            own = ec.own_name(app, win)
            verdict, found = ec.classify(app, person or "", person is None, titles, own)
            if self.stop_flag.is_set():
                return self.finish_steps("Stopped")
            if verdict == "none":
                return fail(1, f"I could not find a chat named exactly {label} in your {App} chats. Who do you mean?" if person else f"I could not find your own chat in {App}. Which chat is yours?")
            if verdict in ("similar", "many"):
                names = ", ".join(found[:3])
                if person is None:
                    return fail(1, f"I could not find your own chat, but I see {names}. Is that one yours?", True)
                return fail(1, (f"There is no chat named exactly {label}, but I see {names}." if verdict == "similar" else f"Two chats are named {label}: {names}."), True)
            title = found
            if not ec.open_exact(app, win, title, self.stop_flag.is_set):
                return fail(1, f"I found {label} but could not open the chat.")
            if not step(2):
                return self.finish_steps("Stopped")
            self._wait(1.5)
            if not ec.header_matches(win, title, min_left=300 if app == "instagram" else 0):
                return fail(2, f"The chat that opened is not named exactly {label}, so I did not type.")
            if not step(3):
                return self.finish_steps("Stopped")
            box = ec.compose(win)
            if box is None:
                return fail(3, "I could not find the message box.")
            before = ec.count_text(win, body)
            try:
                ctypes_u.SetForegroundWindow(win.NativeWindowHandle)  # the chat's own window, checked just above, goes in front first
                self._wait(0.3)
                box.Click(simulateMove=False)
            except Exception:
                return fail(3, "I could not click the message box.")
            _uia.last_click_hwnd = win.NativeWindowHandle
            self._wait(0.3)
            if ec.header_matches(win, title, min_left=300 if app == "instagram" else 0) is False or not self._type_text(body):
                return fail(3, self.type_refused or "I could not type into the message box.")
            self._wait(0.4)
            if ec.norm(ec.box_text(ec.compose(win) or box)) != ec.norm(body):
                return fail(3, "What is in the message box is not what I typed, so I did not send it.")
            send = ec.send_button(win)
            if send is None:
                return fail(3, "I could not find the Send button, so I did not send it.")
            send.Click(simulateMove=False)
            self._wait(1.5)
            if ec.norm(ec.box_text(ec.compose(win) or box)) or ec.count_text(win, body) <= before:
                return fail(3, "I could not confirm the message was sent. Check the chat.")
            self.steps[3]["state"] = "done"
            self.plan_done = True
            self.show_page(2.0)
            self.set("idle", "Sent")
            self.say(self.model_done or (f"Sent to {label}." if person else "Sent."), real=True)
            self.finish_steps(None)

    _OWN_HOSTS = None

    def _type_text(self, text):
        """Type into the box that has the keyboard focus, as real keystrokes, about 30 characters a second.
        Refuses when Windows cannot say where the text would go, or when it is a password box. It never presses Enter."""
        import ctypes
        from ctypes import wintypes

        if not _uia.available():
            return False
        u32 = ctypes.windll.user32
        want = _uia.last_click_hwnd
        if want and u32.GetForegroundWindow() != want:  # the window she clicked in must be the one that gets the keys
            u32.SetForegroundWindow(want)
            time.sleep(0.4)
            if u32.GetForegroundWindow() != want:
                self._noretry = True
                self.type_refused = "The window I clicked in is not in front, so I did not type."
                return False
        title = _uia.foreground()[0] or ""
        if any(x in title for x in ("Claude", "Nora")):  # never type into the assistant apps themselves
            self.type_refused = "That is not the app you asked me to type in."
            return False
        if _uia.focus_kind() != "ok":
            return False  # the safety-checked client decides instead

        class KI(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

        class IN(ctypes.Structure):
            class _U(ctypes.Union):
                _fields_ = [("ki", KI), ("pad", ctypes.c_byte * 32)]
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        for ch in " ".join(text.split()):
            if self.stop_flag.is_set():
                return True
            ins = (IN * 2)(IN(1, IN._U(KI(0, ord(ch), 0x0004, 0, 0))), IN(1, IN._U(KI(0, ord(ch), 0x0004 | 0x0002, 0, 0))))
            ctypes.windll.user32.SendInput(2, ins, ctypes.sizeof(IN))
            time.sleep(0.03)
        return True

    def native(self, task):
        """Safe actions done at once, with no helper program to start (that start-up was most of the second):
        scrolling, and the website / search links this app builds itself. Everything else still goes through the safety-checked client."""
        import ctypes
        from urllib.parse import urlparse

        if Core._OWN_HOSTS is None:
            Core._OWN_HOSTS = {urlparse(u).hostname for u in list(_SITES.values()) + list(_SEARCH_URLS.values())} | {"github.com"}
        if (m := re.fullmatch(r"@key (\S+?)(?: x(\d+))?", task)):
            _press(m[1].split("+"), int(m[2] or 1))
            return True
        m = re.fullmatch(r'open "(https://[^"\s]+)"', task)
        if m:
            u = urlparse(m[1])
            if u.hostname in Core._OWN_HOSTS and not u.username:
                os.startfile(m[1])  # the default browser, the same as a double-click on a link
                return True
            return False
        if (m := re.fullmatch(r'type "(.{1,800})"', task, re.S)):
            return self._type_text(m[1])
        from freefall.instant import match as instant

        it = instant(task)
        if it is not None and it.kind == "press" and tuple(it.keys) in _SAFE_CHORDS:
            _press(it.keys)
            return True
        if it is not None and it.kind == "scroll" and not it.pages:
            if it.dy:
                ctypes.windll.user32.mouse_event(0x0800, 0, 0, ctypes.c_ulong((-int(it.dy)) & 0xFFFFFFFF), 0)  # wheel, at the pointer
            if it.dx:
                ctypes.windll.user32.mouse_event(0x1000, 0, 0, ctypes.c_ulong(int(it.dx) & 0xFFFFFFFF), 0)
            return True
        return False

    def run_client(self, task, instant=False):
        """Run one task. `instant` tasks (open, press, type, scroll) are finished the moment the action reports ok, so
        Nora does not wait for the client to wind down (apps it opened can keep it running for a long time)."""
        if not core.port_open():
            self.brain.start(self.provider)
        cmd = [str(core.CLIENT), "--brain", core.BRAIN_URL, "--text", task, "--mode", "drive" if self.live else "dry-run",
               "--yes", "--ask", "--seconds", "170"] + (["--allow-drive"] if self.live else [])
        with self.job_lock:
            if self.stop_flag.is_set():
                return False
            self.job = job = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                              text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=0x08000000,
                                              env=dict(os.environ, FREEFALL_MAX_EDGE="1024"))  # a smaller screenshot: the model reads it ~3x faster
        failed, wants = False, None
        for line in job.stdout:
            line = line.strip()
            if line.startswith("Freefall wants to:"):
                wants = line[len("Freefall wants to:"):].strip()[:90]
            elif line.startswith("Allow?") and wants is not None:
                ev = self.pending = threading.Event()
                self.answer_yes = False
                self.ask = wants
                got = ev.wait(60)
                ans = "y" if got and self.answer_yes and not self.stop_flag.is_set() else "n"
                self.ask, self.pending, wants = "", None, None
                try:
                    job.stdin.write(ans + "\n")
                    job.stdin.flush()
                except OSError:
                    break
            elif "ok=false" in line or line.startswith("error:") or "brain error" in line:
                failed = True
            elif instant and "ok=true" in line:
                time.sleep(0.1)
                job.kill()
                job.wait()
                return not self.stop_flag.is_set()
        job.wait()
        return job.returncode == 0 and not failed and not self.stop_flag.is_set()

    def listen_guarded(self):
        try:
            self.listen()
        finally:
            self.listening = False
            self.mic_busy.release()
            if self.speak_on and _CUES:
                _cue("end")

    def listen(self):
        try:
            import numpy as np
            import sounddevice as sd
            from freefall.audio import local_speech as ls

            if ls.problem(core.SPEECH):
                return self.say_log("Voice input is not installed yet. Type for now.")
            fm, self.follow_mode = self.follow_mode, False  # a follow-up listens patiently, then goes quiet without a fuss
            rate, chunks, quiet, heard = 16000, list(self.preroll), 0, bool(self.preroll)  # after a barge-in the first words are already recorded
            self.preroll = []
            with sd.InputStream(samplerate=rate, channels=1, dtype="int16") as s:
                t0 = time.time()
                floor = None  # the room's own noise, measured in the first 0.2 s, so quiet voices still count
                while self.listening and time.time() - t0 < (30 if heard or not fm else 12):
                    data, _ = s.read(1600)
                    chunks.append(data.copy())
                    level = float(np.abs(data).mean())
                    floor = level if floor is None else floor
                    if time.time() - t0 < 0.2:
                        floor = min(floor, level)
                    loud = level > max(120.0, floor * 3.5)
                    heard, quiet = heard or loud, 0 if loud else quiet + 1
                    if heard and quiet > 5:  # half a second of silence ends your sentence
                        break
            self.listening = False
            if self.discard:  # it was a double-click, not a request
                self.discard = False
                return self.set("idle", "")
            if not heard:
                return self.set("idle", "" if fm else "I did not hear anything")
            self.set("working", "Transcribing")
            text = ls._run(core.SPEECH, np.concatenate(chunks).tobytes(), rate)
            self.submit(text) if text else self.set("idle", "I did not catch that")
        except Exception as exc:
            self.set("error", "Mic problem")
            self.say_log(f"Mic problem: {exc}")


class Api:
    """Only these methods are visible to the page."""

    def __init__(self, core):
        self._c = core

    def poll(self): return self._c.poll()
    def resize(self, w, h, rects, dpr): return self._c.resize(w, h, rects, dpr)
    def set_model(self, p): return self._c.set_model(p)
    def set_claude(self, on, model, key): return self._c.set_claude(bool(on), model, key)
    def get_offline_model(self): return self._c.get_offline_model()
    def set_live(self, v): return self._c.set_live(v)
    def set_speak(self, v): return self._c.set_speak(v)
    def set_wake(self, v): return self._c.set_wake(v)
    def set_wake_word(self, n): return self._c.set_wake_word(n)
    def set_barge(self, v): return self._c.set_barge(bool(v))
    def set_stay(self, v): return self._c.set_stay(v)
    def set_agent(self, on): return self._c.set_agent(bool(on))
    def submit(self, t): return self._c.submit(t)
    def answer(self, y): return self._c.answer(y)
    def stop(self): return self._c.stop()
    def toggle_panel(self): return self._c.toggle_panel()
    def set_voice(self, v): return self._c.set_voice(v)
    def set_sheen(self, s): return self._c.set_sheen(s)
    def quit_app(self): return self._c.quit_app()
    def mic(self): return self._c.mic()


_CLAUDE_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5")


def _ember_dir():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Ember"


def _dpapi(data, protect):
    """Windows' own per-user encryption (DPAPI): only this Windows account on this PC can read what it wrote."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("could not " + ("protect" if protect else "unprotect"))
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def ask_permission():
    """First start only: say plainly what Nora does and get a yes. Nothing runs (no microphone, no clicking) before it.
    The answer is remembered as an empty marker file; no personal data is stored."""
    import ctypes

    mark = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Ember" / "allowed"
    if mark.exists():
        return True
    text = ("Nora needs your OK before she starts.\n\n"
            "If you allow it, Nora will:\n"
            "  - listen through your microphone for \"Hey Ember\" (she only reacts to her name; nothing is saved or sent)\n"
            "  - look at your screen when you ask her to do something\n"
            "  - use your mouse and keyboard to open apps, search and type for you\n\n"
            "Everything runs on this PC. Say \"Nora stop\" or press Esc twice to stop her at any time.\n\n"
            "Allow Nora?")
    if ctypes.windll.user32.MessageBoxW(0, text, "Nora", 0x04 | 0x20 | 0x40000) != 6:  # Yes/No, question icon, always on top
        return False
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text("allowed")
    return True


def main():
    if not ask_permission():
        return
    core_ = Core()
    w = webview.create_window("Nora", str(HERE / "ember_ui.html"), js_api=Api(core_), width=470, height=520, x=533, y=0, hidden=True,
                              frameless=True, on_top=True, transparent=True, easy_drag=False, resizable=False, shadow=False, min_size=(100, 30))
    core_.window = w
    from ember_ball import Ball

    core_.ball = Ball(core_.on_ball_click, core_.ball_state, core_.quit)
    core_.ball.get_label = core_.label
    core_.ball.get_bubble = core_.bubble
    core_.ball.on_move = core_.follow_ball
    core_.ball.on_stop = core_.stop
    core_.ball.keep_stop = lambda: core_.panel_open
    w.events.closed += lambda: (core_.stop(), core_.brain.cleanup())
    def boot():  # the panel starts closed (after it has sized itself); click the ball to open it
        time.sleep(4)
        w.show()
        core_.place()  # parks it off-screen until the ball is double-clicked

    webview.start(boot)


if __name__ == "__main__":
    main()

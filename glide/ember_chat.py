"""Find a person in the user's EXISTING chats (WhatsApp Web / Instagram Direct in the browser) and check that the right chat is open.

Rules (the user's):
  * never use a search box (the one that searches everyone): the chats list is read and scrolled instead;
  * exactly one chat must have exactly the asked-for name; no chat, or two similar names, means stop and ask;
  * after opening, the chat's own header must show that exact name before anything is typed.
Everything is read through Windows UI Automation as text; no screenshot is taken or saved."""

from __future__ import annotations

import ctypes
import difflib
import re
import time

try:
    import uiautomation as auto
except Exception:
    auto = None

TITLE = {"whatsapp": "WhatsApp", "instagram": "Instagram"}
_TIME = re.compile(r"^(?:\d{1,2}[:.]\d{2}(?:\s?[ap]m)?|\d{1,2}/\d{1,2}/\d{2,4}|yesterday|today|mon|tue|wed|thu|fri|sat|sun)\w*$", re.I)


def _retry(default):
    """Pages redraw while they are read; a stale element raises a COM error. Try again a few times, then give `default`."""
    def deco(fn):
        def run(*a, **k):
            for i in range(4):
                try:
                    return fn(*a, **k)
                except Exception:
                    time.sleep(0.25)
            return default() if callable(default) else default
        run.__name__ = fn.__name__
        return run
    return deco


def norm(s: str) -> str:
    return " ".join((s or "").replace("\xa0", " ").lower().split())


def window(app: str):
    w = auto.WindowControl(searchDepth=1, SubName=TITLE[app])
    return w if w.Exists(0, 0) else None


def _walk(c, fn, d=0):
    fn(c, d)
    if d < 45:
        for ch in c.GetChildren():
            _walk(ch, fn, d + 1)


@_retry(str)
def own_name(app: str, win) -> str:
    """The user's own name as the app shows it. Instagram: the heading at the top of the Messages page."""
    if app != "instagram":
        return ""
    r0, found = win.BoundingRectangle, []

    def f(c, d):
        r = c.BoundingRectangle
        if c.ControlTypeName == "TextControl" and 135 <= r.top - r0.top <= 175 and r.left - r0.left < 400 and (c.Name or "").strip():
            found.append(c.Name.strip())

    _walk(win, f)
    return found[0] if found else ""


@_retry(list)
def rows(app: str, win):
    """The chats visible in the list right now: [(title, control)], top to bottom."""
    r0, out = win.BoundingRectangle, []
    if app == "instagram":
        def f(c, d):
            r = c.BoundingRectangle
            if c.ControlTypeName == "ButtonControl" and r.width() >= 300 and 60 <= r.height() <= 120 and r.left - r0.left < 520 and r.top - r0.top > 330:
                t = next((x for x in c.GetChildren() if x.ControlTypeName == "TextControl"), None)
                if t is None:  # the title is a little deeper
                    ts = []
                    _walk(c, lambda x, dd: ts.append(x) if x.ControlTypeName == "TextControl" and (x.Name or "").strip() else None)
                    t = ts[0] if ts else None
                if t is not None and norm(c.Name).startswith(norm(t.Name)):
                    out.append((t.Name.strip(), c))
        _walk(win, f)
    else:  # WhatsApp: a title is the left-column text that has a time or date in the right column at the same height
        texts, tops = [], 330

        def f(c, d):
            nonlocal tops
            r = c.BoundingRectangle
            if c.ControlTypeName == "ButtonControl" and (c.Name or "") in ("All", "Unread", "Favourites", "Favorites", "Groups"):
                tops = max(tops if tops != 330 else 0, r.bottom - r0.top)
            if c.ControlTypeName == "TextControl" and (c.Name or "").strip():
                texts.append((r.top - r0.top, r.left - r0.left, c))

        _walk(win, f)
        area = [t for t in texts if t[0] > tops + 20 and 60 <= t[1] <= 620]
        dates = [t for t in area if t[1] > 300 and _TIME.match(norm(t[2].Name))]
        pairs = [(t, d) for d in dates for t in area if abs(t[0] - d[0]) <= 10 and t[1] < d[1] - 100 and t is not d]
        if pairs:  # the title column is where most of those left-hand texts start (the date column is on the right)
            cols = {}
            for t, _d in pairs:
                cols[round(t[1] / 6)] = cols.get(round(t[1] / 6), 0) + 1
            x0 = max(cols, key=cols.get) * 6
            for T, L, c in sorted((t for t, _d in pairs), key=lambda t: t[0]):
                if abs(L - x0) <= 8:
                    out.append((c.Name.strip(), c))
    return out


def classify(app: str, person: str, me: bool, titles, own: str):
    """-> ("found", title) | ("none", []) | ("similar", [titles]) | ("many", [titles]). Exact names only."""
    want = norm(own) if (me and app == "instagram") else norm(person)
    exact = [t for t in titles if (norm(t).endswith("(you)") if (me and app == "whatsapp") else norm(t) == want)]
    exact = list(dict.fromkeys(exact))
    if len(exact) == 1:
        base = want if not (me and app == "whatsapp") else norm(exact[0])
        sim = [t for t in dict.fromkeys(titles) if norm(t) != norm(exact[0]) and _alike(base, norm(t))]
        return ("similar", sim) if sim else ("found", exact[0])
    if len(exact) > 1:
        return "many", exact
    sim = [t for t in dict.fromkeys(titles) if _alike(want, norm(t))]
    return ("similar", sim) if sim else ("none", [])


def _alike(a: str, b: str) -> bool:
    if not a or not b:
        return False
    fa, fb = a.split()[0], b.split()[0]
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.75 or (len(fa) >= 3 and fa == fb)


def _wheel(win, clicks: int):
    """Scroll the chats list (the pointer goes over its left part). One notch = 120; big moves are sent as bigger steps."""
    r = win.BoundingRectangle
    ctypes.windll.user32.SetCursorPos(r.left + 230, r.top + int((r.bottom - r.top) * 0.62))
    left, sign = abs(clicks), (1 if clicks > 0 else -1)
    while left > 0:
        n = min(left, 10)
        ctypes.windll.user32.mouse_event(0x0800, 0, 0, ctypes.c_ulong((sign * 120 * n) & 0xFFFFFFFF), 0)
        left -= n
        time.sleep(0.04)


STEP = 6  # wheel notches per page: about one screenful of rows
page_of: dict[str, int] = {}  # title -> the page it was seen on, so opening it later jumps straight there


def scan(app: str, win, stop=lambda: False, pages: int = 16, want: str = ""):
    """Chat titles, scrolling the list from the top. With `want`, it stops on the page where that exact name appears (no need to go to the bottom)."""
    _wheel(win, 300)  # to the top (the list may be long)
    time.sleep(0.3)
    seen, order = set(), []
    page_of.clear()
    for pg in range(pages):
        if stop():
            break
        new = 0
        for t, _c in rows(app, win):
            if t not in seen:
                seen.add(t)
                order.append(t)
                page_of.setdefault(norm(t), pg)
                new += 1
        if not new or (want and any(norm(t) == norm(want) for t in order)):
            break
        _wheel(win, -STEP)
        time.sleep(0.3)
    return order


def open_exact(app: str, win, title: str, stop=lambda: False, pages: int = 16) -> bool:
    """Jump to the page where the title was seen (or scroll from the top), then click the row with exactly this title."""
    _wheel(win, 300)
    time.sleep(0.3)
    start = page_of.get(norm(title), 0)
    if start:
        _wheel(win, -STEP * start)
        time.sleep(0.4)
    for _ in range(pages):
        if stop():
            return False
        for t, c in rows(app, win):
            if norm(t) == norm(title):
                global last_hwnd
                last_hwnd = win.NativeWindowHandle
                try:
                    c.GetInvokePattern().Invoke()
                except Exception:
                    c.Click(simulateMove=False)
                return True
        _wheel(win, -STEP)
        time.sleep(0.3)
    return False


last_hwnd = 0


@_retry(False)
def header_matches(win, title: str, min_left: int = 0) -> bool:
    """The open chat's header text is exactly `title` (a text near the top, not a row of the chats list)."""
    r0, ok = win.BoundingRectangle, []
    want = norm(title)

    def f(c, d):
        r = c.BoundingRectangle
        if c.ControlTypeName == "TextControl" and norm(c.Name) == want and 100 <= r.top - r0.top <= 230 and r.left - r0.left >= min_left and r.width() > 20:
            ok.append(c)

    _walk(win, f)
    return bool(ok)


@_retry(None)
def compose(win):
    """The message box: the text box lowest on the page (the address bar and the search box are higher)."""
    r0, edits = win.BoundingRectangle, []

    def f(c, d):
        r = c.BoundingRectangle
        if c.ControlTypeName == "EditControl" and r.width() > 150 and r.top - r0.top > 250 and not c.IsOffscreen:
            edits.append((r.top, c))

    _walk(win, f)
    return max(edits, key=lambda e: e[0])[1] if edits else None


@_retry(str)
def box_text(ctrl) -> str:
    try:
        return ctrl.GetValuePattern().Value or ""
    except Exception:
        try:
            return ctrl.GetTextPattern().DocumentRange.GetText(2000) or ""
        except Exception:
            return ""


@_retry(0)
def count_text(win, text: str) -> int:
    """How many places in the open chat show exactly this message (used to see that a new one appeared)."""
    r0, n = win.BoundingRectangle, [0]
    want = norm(text)

    def f(c, d):
        r = c.BoundingRectangle
        if r.top - r0.top > 230 and c.ControlTypeName in ("TextControl", "GroupControl", "ButtonControl", "ListItemControl") and want and norm(c.Name).endswith(want):
            n[0] += 1

    _walk(win, f)
    return n[0]


@_retry(None)
def send_button(win):
    found = []

    def f(c, d):
        if c.ControlTypeName == "ButtonControl" and norm(c.Name) in ("send", "send message") and not c.IsOffscreen:
            found.append(c)

    _walk(win, f)
    return found[0] if len(found) == 1 else None

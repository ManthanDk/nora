"""Windows UI Automation helpers: what window is in front, is a control there, what text sits in the focused box.
Used to CHECK that a step really happened (a window opened, text was typed), never to bypass Ember's safety checks.
Every call is safe to make from any thread and returns None / False when UI Automation cannot answer."""

from __future__ import annotations

import time

try:
    import uiautomation as auto
except Exception:  # not installed: every helper below answers "unknown"
    auto = None


def available() -> bool:
    return auto is not None


def foreground():
    """(window title, process name) of the window in front, or (None, None)."""
    if not auto:
        return None, None
    try:
        with auto.UIAutomationInitializerInThread():
            w = auto.GetForegroundControl()
            top = w.GetTopLevelControl() if w else None
            return (top.Name if top else None), (top.ProcessId if top else None)
    except Exception:
        return None, None


def focused_text():
    """The text inside the box that has the keyboard focus (an address bar, a search box, a message box), or None."""
    if not auto:
        return None
    try:
        with auto.UIAutomationInitializerInThread():
            c = auto.GetFocusedControl()
            if not c:
                return None
            vp = c.GetValuePattern()
            if vp:
                return vp.Value
            tp = c.GetTextPattern()
            return tp.DocumentRange.GetText(2000) if tp else None
    except Exception:
        return None


def find(window_title_part: str, name_part: str, timeout: float = 2.0):
    """True when a window whose title contains `window_title_part` holds a control whose name contains `name_part`."""
    if not auto:
        return None
    try:
        with auto.UIAutomationInitializerInThread():
            end = time.time() + timeout
            while time.time() < end:
                win = auto.WindowControl(searchDepth=1, SubName=window_title_part)
                if win.Exists(0, 0):
                    if auto.Control(searchFromControl=win, SubName=name_part).Exists(0, 0):
                        return True
                time.sleep(0.1)
            return False
    except Exception:
        return None


last_click_hwnd = 0
_CLICKABLE = ("ButtonControl", "ListItemControl", "HyperlinkControl", "TabItemControl", "MenuItemControl", "CheckBoxControl",
              "RadioButtonControl", "TreeItemControl", "SplitButtonControl", "EditControl")


def click(name: str, limit: int = 6000):
    """Click the one clickable control in the front window whose name contains `name`.
    Returns "clicked", "none" (nothing matches) or "many" (more than one: the caller must not guess)."""
    if not auto or not name.strip():
        return "none"
    want = name.strip().lower()
    try:
        with auto.UIAutomationInitializerInThread():
            top = auto.GetForegroundControl().GetTopLevelControl()
            hits, seen = [], [0]

            def walk(c, d=0):
                seen[0] += 1
                if seen[0] > limit or d > 45:
                    return
                try:
                    n = (c.Name or "").lower()
                    if want in n and c.ControlTypeName in _CLICKABLE and not c.IsOffscreen:
                        hits.append(c)
                except Exception:
                    pass
                for ch in c.GetChildren():
                    walk(ch, d + 1)

            walk(top)
            if not hits:
                return "none"
            rects = {str(h.BoundingRectangle) for h in hits}
            if len(rects) > 1:
                return "many"
            c = hits[0]
            global last_click_hwnd
            last_click_hwnd = top.NativeWindowHandle  # the window the click happened in: typing that follows must go to this one
            try:
                c.GetInvokePattern().Invoke()
            except Exception:
                c.Click(simulateMove=False)
            return "clicked"
    except Exception:
        return "none"


def focus_kind():
    """"ok" when a text box has the keyboard focus and it is not a password box; "password"; or "unknown"."""
    if not auto:
        return "unknown"
    try:
        with auto.UIAutomationInitializerInThread():
            c = auto.GetFocusedControl()
            if not c:
                return "unknown"
            if c.IsPassword:
                return "password"
            return "ok" if c.ControlTypeName in ("EditControl", "DocumentControl", "TextControl", "ComboBoxControl") else "unknown"
    except Exception:
        return "unknown"

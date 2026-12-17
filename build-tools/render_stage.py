"""Renders the installer's welcome screen as frames (pre-rendered, so it plays with no flicker).
Run from the glide folder with the Freefall venv:  python ..\\build-tools\\render_stage.py [preview]
Frames: s000.. (the intro, 20 per second) and l00..l39 (the loop that plays while she waits for the click)."""

import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + r"\..\glide")
import ember_ball  # noqa: E402

ember_ball.K = 2
W, H, SS = 862, 563, 2
CW, CH = W * SS, H * SS
OUT = os.path.dirname(os.path.abspath(__file__)) + r"\stage"
FONTS = r"C:\Windows\Fonts"
INTRO_FPS, INTRO_S, LOOP_N = 20, 6.6, 40
INTRO_N = int(INTRO_FPS * INTRO_S)
PINK, VIOLET = (255, 63, 126), (139, 92, 246)


def font(name, px):
    return ImageFont.truetype(os.path.join(FONTS, name), int(px * SS))


def clamp(x):
    return max(0.0, min(1.0, x))


def seg(t, a, d):  # progress of a step that starts at a and lasts d seconds
    return clamp((t - a) / d)


def ease_out(t): return 1 - (1 - t) ** 3
def ease_io(t): return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2
def ease_back(t): return 1 + 2.70158 * (t - 1) ** 3 + 1.70158 * (t - 1) ** 2


# ---------------------------------------------------------------- background (made once)
def make_bg():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    bg = np.zeros((H, W, 3), np.float32) + np.array([7, 5, 15], np.float32)
    for cx, cy, r, col, s in [(-30, -30, 420, (48, 38, 175), 0.85), (60, 560, 330, (92, 44, 205), 0.7),
                              (880, 585, 360, (235, 40, 135), 0.9), (700, -20, 260, (40, 30, 120), 0.55),
                              (470, 575, 240, (120, 40, 190), 0.55)]:
        d = np.hypot(xx - cx, yy - cy) / r
        bg += np.exp(-d * d * 1.6)[..., None] * np.array(col, np.float32) * s
    layer = Image.new("RGB", (W, H), (0, 0, 0))
    dr = ImageDraw.Draw(layer)
    for i, (y0, col) in enumerate([(470, (110, 60, 235)), (498, (200, 50, 160)), (526, (255, 70, 140))]):
        pts = [(x, y0 + 26 * math.sin(x / 150 + i * 1.3) + 14 * math.sin(x / 63 + i)) for x in range(-10, W + 12, 6)]
        dr.line(pts, fill=col, width=3)
    glow = np.asarray(layer.filter(ImageFilter.GaussianBlur(7)), np.float32)
    bg += glow * 0.8
    vig = np.clip(1 - (np.hypot(xx - W / 2, yy - H / 2) / 620) ** 2.2, 0.35, 1)
    bg *= vig[..., None]
    bg = np.clip(bg, 0, 255)
    return np.asarray(Image.fromarray(bg.astype(np.uint8)).resize((CW, CH), Image.LANCZOS), np.float32)


# ---------------------------------------------------------------- orb frames
def make_orbs():
    rd = ember_ball.Renderer(4.77)
    S = rd.S
    out = []
    for i in range(1):
        p = 0.3
        a = np.frombuffer(rd.frame(0.5 + 0.5 * math.sin(2 * math.pi * p), 0.55, None, None, phase=p), np.uint8).reshape(S, S, 4).astype(np.float32) / 255
        rgb = Image.fromarray((a[..., [2, 1, 0]] * 255).astype(np.uint8)).resize((S * SS, S * SS), Image.LANCZOS)
        al = Image.fromarray((a[..., 3] * 255).astype(np.uint8)).resize((S * SS, S * SS), Image.LANCZOS)
        out.append((rgb, al))
    return out


# ---------------------------------------------------------------- helpers
def over(canvas, layer, alpha=1.0, dx=0, dy=0):
    """Composite a PIL RGBA layer (same size as the canvas) with straight alpha."""
    arr = np.asarray(layer, np.float32) / 255
    a = arr[..., 3:4] * alpha
    if dx or dy:
        a = np.roll(a, (dy, dx), (0, 1))
        arr = np.roll(arr, (dy, dx), (0, 1))
    canvas *= 1 - a
    canvas += arr[..., :3] * 255 * a


def blit_premult(canvas, rgb_img, a_img, cx, cy, scale, alpha):
    if scale <= 0.01 or alpha <= 0:
        return
    w = int(rgb_img.width * scale)
    if w < 4:
        return
    rgb = np.asarray(rgb_img.resize((w, w), Image.LANCZOS), np.float32)
    al = np.asarray(a_img.resize((w, w), Image.LANCZOS), np.float32)[..., None] / 255
    x0, y0 = int(cx * SS - w / 2), int(cy * SS - w / 2)
    sx0, sy0 = max(0, -x0), max(0, -y0)
    x1, y1 = min(CW, x0 + w), min(CH, y0 + w)
    if x1 <= x0 or y1 <= y0:
        return
    cx0, cy0 = max(0, x0), max(0, y0)
    r = rgb[sy0:sy0 + (y1 - cy0), sx0:sx0 + (x1 - cx0)] * alpha
    a = al[sy0:sy0 + (y1 - cy0), sx0:sx0 + (x1 - cx0)] * alpha
    canvas[cy0:y1, cx0:x1] = canvas[cy0:y1, cx0:x1] * (1 - a) + r


def new_layer():
    return Image.new("RGBA", (CW, CH), (0, 0, 0, 0))


def tracked(draw, xy, text, fnt, fill, spacing):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += draw.textlength(ch, font=fnt) + spacing * SS
    return x


def tracked_width(draw, text, fnt, spacing):
    return sum(draw.textlength(ch, font=fnt) + spacing * SS for ch in text) - spacing * SS


def gradient_text_layer(text, fnt, x, y, grad_a, white_col=(246, 242, 255)):
    """Text with the white-to-pink gradient of the reference ('Em' pale, 'ber' pink). grad_a 0 = all white."""
    mask = Image.new("L", (CW, CH), 0)
    ImageDraw.Draw(mask).text((x, y), text, font=fnt, fill=255)
    full = ImageDraw.Draw(mask).textlength("Ember", font=fnt)
    xs = (np.arange(CW, dtype=np.float32) - x) / full
    stops = [(0, (246, 242, 255)), (0.44, (232, 226, 250)), (0.56, (255, 96, 160)), (1.0, (226, 42, 128))]
    col = np.zeros((CH, CW, 3), np.float32)
    for c in range(3):
        g = np.interp(xs, [s[0] for s in stops], [s[1][c] for s in stops])
        col[..., c] = white_col[c] * (1 - grad_a) + g[None, :] * grad_a
    rgba = np.dstack([col, np.asarray(mask, np.float32)]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def icon(draw, kind, cx, cy):
    s = SS
    if kind == "bolt":
        pts = [(2, -17), (-9, 3), (-1, 3), (-4, 17), (9, -4), (1, -4), (6, -17)]
        draw.polygon([(cx + (px - 1) * s, cy + py * s) for px, py in pts], fill=(150, 110, 255, 255))
    elif kind == "stars":
        def star(x, y, r, col):
            pts = []
            for k in range(8):
                rr = r if k % 2 == 0 else r * 0.28
                ang = math.pi / 4 * k - math.pi / 2
                pts.append((x + rr * math.cos(ang), y + rr * math.sin(ang)))
            draw.polygon(pts, fill=col)
        star(cx - 3 * s, cy + 3 * s, 13 * s, (220, 150, 255, 255))
        star(cx + 9 * s, cy - 9 * s, 6 * s, (220, 150, 255, 255))
        star(cx + 10 * s, cy + 11 * s, 5 * s, (180, 130, 255, 255))
    else:
        pts = []
        for k in range(60):
            t = math.pi * 2 * k / 60
            pts.append((cx + 16 * math.sin(t) ** 3 * s * 0.95, cy - (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) * s * 0.95 + 2 * s))
        draw.line(pts + [pts[0]], fill=(240, 120, 230, 255), width=3 * s)


# ---------------------------------------------------------------- one frame
F_TITLE = "GOTHICB.TTF"
ROWS = [("bolt", "Does it at the speed of your voice", "Say it once. She opens, types and searches in seconds."),
        ("stars", "Always listening for \"Hey Ember\"", "Her ears work on this PC. Nothing is saved or sent."),
        ("heart", "Bring your own Claude", "Hard tasks use your own Claude key, or an optional offline model.")]


def frame(bg, orbs, t, idx, loop=False):
    c = bg.copy()
    if not loop:
        c *= ease_out(seg(t, 0, 0.5))
    T = 99.0 if loop else t
    # ---- title: typed in white at the middle, warms to the gradient, then lifts and shrinks into its place
    word = "Ember"
    typed = 5 if loop else min(5, int(max(0.0, (T - 0.5)) / 0.28) + (1 if T >= 0.5 else 0))
    move = ease_io(seg(T, 3.3, 1.0))
    size = 150 + (100 - 150) * move
    cx, cy = 431 + (620 - 431) * move, 281 + (104 - 281) * move
    fnt = font(F_TITLE, size)
    dr0 = ImageDraw.Draw(new_layer())
    fullw = dr0.textlength(word, font=fnt)
    asc, desc = fnt.getmetrics()
    x0, y0 = cx * SS - fullw / 2, cy * SS - (asc + desc) / 2
    if typed > 0:
        grad_a = ease_out(seg(T, 2.4, 0.8))
        txt = word[:typed]
        lay = gradient_text_layer(word, fnt, x0, y0, grad_a)
        if typed < 5:  # only the letters typed so far
            m = np.asarray(lay, np.uint8).copy()
            cut = int(x0 + dr0.textlength(txt, font=fnt))
            m[:, cut:, 3] = 0
            lay = Image.fromarray(m, "RGBA")
        over(c, lay.filter(ImageFilter.GaussianBlur(14 * SS)), 0.35 * grad_a)
        over(c, lay)
        blink = (int(T * 3.6) % 2 == 0)
        if not loop and T < 2.7 and blink:  # the cursor
            cl = new_layer()
            cxp = x0 + dr0.textlength(txt, font=fnt) + 6 * SS
            ImageDraw.Draw(cl).rectangle([cxp, y0 + asc * 0.16, cxp + 5 * SS, y0 + asc * 1.02], fill=(255, 255, 255, 255))
            over(c, cl)
    # ---- the orb scene
    g_in = 1.0 if loop else seg(T, 4.1, 1.2)
    e = ease_back(g_in) if not loop else 1.0
    ga = ease_out(clamp(g_in * 2))
    oi = 0
    bob = 0
    ox, oy = 250, 208 + bob
    if ga > 0:
        lay = new_layer()
        d = ImageDraw.Draw(lay)
        px, py = 250 * SS, 402 * SS
        d.ellipse([px - 150 * SS, py - 12 * SS + 16 * SS, px + 150 * SS, py + 28 * SS + 16 * SS], fill=(20, 12, 44, 255))
        d.rectangle([px - 150 * SS, py + 2 * SS, px + 150 * SS, py + 30 * SS], fill=(20, 12, 44, 255))
        d.ellipse([px - 150 * SS, py - 24 * SS, px + 150 * SS, py + 28 * SS], fill=(38, 22, 78, 255), outline=(170, 90, 255, 255), width=2 * SS)
        d.ellipse([px - 100 * SS, py - 14 * SS, px + 100 * SS, py + 14 * SS], fill=(26, 14, 56, 255), outline=(120, 70, 220, 200), width=1 * SS)
        glow = new_layer()
        pulse = 0.5
        ImageDraw.Draw(glow).ellipse([px - 120 * SS, py - 22 * SS, px + 120 * SS, py + 10 * SS], fill=(255, 60, 160, int(150 + 70 * pulse)))
        over(c, glow.filter(ImageFilter.GaussianBlur(22 * SS)), ga * 0.9)
        over(c, lay, ga)
        # ring behind the orb (upper half)
        ring_b, ring_f = new_layer(), new_layer()
        rcx, rcy, rx, ry, rot = 250, 222, 215, 62, math.radians(-14)
        pts = []
        for k in range(0, 362, 2):
            tt = math.radians(k)
            x, y = rx * math.cos(tt), ry * math.sin(tt)
            pts.append((math.sin(tt) > 0, ((rcx + x * math.cos(rot) - y * math.sin(rot)) * SS, (rcy + x * math.sin(rot) + y * math.cos(rot)) * SS)))
        for (f0, p0), (f1, p1) in zip(pts, pts[1:]):
            ImageDraw.Draw(ring_f if f0 and f1 else ring_b).line([p0, p1], fill=(255, 140, 220, 255), width=int(2.4 * SS))
        rgb, al = orbs[oi]
        blit_premult(c, rgb, al, ox, oy, e, ga)
    # ---- subtitle, divider, rows
    def fade(start, dur=0.4):
        return 1.0 if loop else ease_out(seg(T, start, dur))

    a = fade(4.9)
    if a > 0:
        lay = new_layer()
        d = ImageDraw.Draw(lay)
        fs = font("segoeuil.ttf", 13)
        left, right = "Your AI Companion, Right on Your ", "Desktop."
        total = tracked_width(d, left + right, fs, 1.4)
        x = 620 * SS - total / 2
        y = 172 * SS + (1 - a) * 6 * SS
        x = tracked(d, (x, y), left, fs, (206, 200, 232, 255), 1.4)
        tracked(d, (x, y), right, fs, (150, 140, 255, 255), 1.4)
        over(c, lay, a)
    a = fade(5.1)
    if a > 0:
        lay = new_layer()
        d = ImageDraw.Draw(lay)
        for xx in range(int(520 * SS), int(720 * SS)):
            u = (xx / SS - 520) / 200
            al_ = int(255 * math.sin(math.pi * u) ** 1.5)
            d.line([(xx, 212 * SS), (xx, 213 * SS)], fill=(255, 70, 140, al_))
        over(c, lay, a)
    for i, (kind, head, sub) in enumerate(ROWS):
        a = fade(5.2 + 0.26 * i, 0.45)
        if a <= 0:
            continue
        lay = new_layer()
        d = ImageDraw.Draw(lay)
        y = (238 + 70 * i + (1 - a) * 10) * SS
        d.rounded_rectangle([452 * SS, y, 502 * SS, y + 50 * SS], radius=11 * SS, fill=(26, 20, 52, 255), outline=(54, 44, 96, 255), width=1 * SS)
        icon(d, kind, 477 * SS, y + 25 * SS)
        d.text((520 * SS, y + 1 * SS), head, font=font("seguisb.ttf", 16), fill=(246, 244, 255, 255))
        d.text((520 * SS, y + 26 * SS), sub, font=font("segoeui.ttf", 12), fill=(166, 160, 196, 255))
        over(c, lay, a)
    # ---- bottom row: the shortcut note, the credit, the Install button
    a = fade(5.9, 0.6)
    if a > 0:
        lay = new_layer()
        d = ImageDraw.Draw(lay)
        yb = (470 + (1 - a) * 8) * SS
        d.rounded_rectangle([58 * SS, yb, 82 * SS, yb + 24 * SS], radius=6 * SS, fill=PINK + (255,))
        d.line([(63 * SS, yb + 12 * SS), (68 * SS, yb + 17 * SS), (77 * SS, yb + 7 * SS)], fill=(255, 255, 255, 255), width=2 * SS)
        d.text((96 * SS, yb + 2 * SS), "A desktop shortcut will be added", font=font("segoeui.ttf", 15), fill=(232, 228, 248, 255))
        d.text((58 * SS, yb + 42 * SS), "Presented by ", font=font("segoeui.ttf", 12), fill=(150, 144, 178, 255))
        wlen = d.textlength("Presented by ", font=font("segoeui.ttf", 12))
        d.text((58 * SS + wlen, yb + 42 * SS), "Manthan DK", font=font("seguisb.ttf", 12), fill=(236, 232, 250, 255))
        over(c, lay, a)
        bx0, by0, bx1, by1 = 470, 452, 800, 506
        sh = new_layer()
        ImageDraw.Draw(sh).rounded_rectangle([bx0 * SS, (by0 + 10) * SS, bx1 * SS, (by1 + 10) * SS], radius=27 * SS, fill=(255, 63, 140, 150))
        over(c, sh.filter(ImageFilter.GaussianBlur(14 * SS)), a * 0.9)
        grad = np.zeros((CH, CW, 4), np.uint8)
        gx = np.clip((np.arange(CW) / SS - bx0) / (bx1 - bx0), 0, 1)
        for ch in range(3):
            grad[..., ch] = (PINK[ch] + (VIOLET[ch] - PINK[ch]) * gx)[None, :]
        pm = Image.new("L", (CW, CH), 0)
        ImageDraw.Draw(pm).rounded_rectangle([bx0 * SS, by0 * SS, bx1 * SS, by1 * SS], radius=27 * SS, fill=255)
        grad[..., 3] = np.asarray(pm)
        gl = Image.fromarray(grad, "RGBA")
        over(c, gl, a)
        lay = new_layer()
        d = ImageDraw.Draw(lay)
        tf = font("seguisb.ttf", 19)
        label = "Install Ember"
        tw = d.textlength(label, font=tf)
        tx = (bx0 + bx1) / 2 * SS - (tw + 34 * SS) / 2
        ty = (by0 + by1) / 2 * SS - 14 * SS
        d.text((tx, ty), label, font=tf, fill=(255, 255, 255, 255))
        ax = tx + tw + 14 * SS
        ay = (by0 + by1) / 2 * SS
        d.line([(ax, ay), (ax + 18 * SS, ay)], fill=(255, 255, 255, 255), width=2 * SS)
        d.line([(ax + 11 * SS, ay - 7 * SS), (ax + 18 * SS, ay), (ax + 11 * SS, ay + 7 * SS)], fill=(255, 255, 255, 255), width=2 * SS)
        over(c, lay, a)
    img = Image.fromarray(np.clip(c, 0, 255).astype(np.uint8)).resize((W, H), Image.LANCZOS)
    return img


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    bg = make_bg()
    orbs = make_orbs()
    if len(sys.argv) > 1 and sys.argv[1] == "preview":
        shots = [(0.9, 1), (1.9, 2), (2.9, 3), (3.8, 4), (4.7, 5), (5.5, 6), (6.5, 7)]
        tiles = [frame(bg, orbs, t, i) for t, i in shots] + [frame(bg, orbs, 99, 9, loop=True)]
        sheet = Image.new("RGB", (W * 2, H * 4))
        for k, im in enumerate(tiles):
            sheet.paste(im, ((k % 2) * W, (k // 2) * H))
        sheet.resize((W, H * 2), Image.LANCZOS).save(os.path.join(OUT, "preview.png"))
        print("preview saved")
    else:
        for n in range(INTRO_N):
            frame(bg, orbs, n / INTRO_FPS, n).save(os.path.join(OUT, f"s{n:03d}.bmp"))
        for k in range(1):
            frame(bg, orbs, 99, INTRO_N + k, loop=True).save(os.path.join(OUT, f"l{k:02d}.bmp"))
        print("frames", INTRO_N, LOOP_N)

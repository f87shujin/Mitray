"""Generate the static image assets used by Mitray.

Run from the repo root:
    python tools/make_assets.py

Produces:
    assets/clean_sweep.gif   - sweep/sparkle animation for `mit clean`
    assets/meeting.gif       - replacement for the dead Meeting.gif CDN link
    assets/kiss_heart.png    - default overlay for `mit kiss`

Only needs Pillow. Fonts: uses a local TTF when available, falls back to the
bundled default font.
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)

FONT_CANDIDATES = [
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def vertical_gradient(width: int, height: int, top: tuple, bottom: tuple) -> Image.Image:
    """Cheap vertical gradient without numpy."""
    strip = Image.new("RGB", (1, height))
    px = strip.load()
    for y in range(height):
        t = y / max(1, height - 1)
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return strip.resize((width, height))


def draw_heart(draw: ImageDraw.ImageDraw, cx: float, cy: float, size: float,
               fill, outline=None, width: int = 0) -> None:
    """Draw a heart centred at (cx, cy) fitting roughly `size` pixels wide."""
    r = size / 4.0
    # two lobes
    draw.ellipse([cx - 2 * r, cy - 2 * r, cx, cy], fill=fill, outline=outline, width=width)
    draw.ellipse([cx, cy - 2 * r, cx + 2 * r, cy], fill=fill, outline=outline, width=width)
    # bottom point
    draw.polygon([(cx - 2 * r, cy - r * 0.4), (cx + 2 * r, cy - r * 0.4), (cx, cy + 2.1 * r)],
                 fill=fill)


def heart_sprite(size: int, fill, outline=None, highlight=True) -> Image.Image:
    """Render an RGBA heart sprite with supersampling for smooth edges."""
    ss = 4
    img = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_heart(d, size * ss / 2, size * ss / 2 - size * ss * 0.08,
               size * ss * 0.82, fill=fill, outline=outline, width=size * ss // 24)
    if highlight:
        hr = size * ss * 0.10
        hx, hy = size * ss * 0.38, size * ss * 0.30
        d.ellipse([hx - hr, hy - hr * 0.7, hx + hr, hy + hr * 0.7],
                  fill=(255, 255, 255, 150))
    return img.resize((size, size), Image.LANCZOS)


def sparkle(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color, alpha_scale=1.0):
    """Four-point star sparkle."""
    a = int(255 * alpha_scale)
    color = (*color[:3], a)
    pts = [
        (cx, cy - r), (cx + r * 0.28, cy - r * 0.28), (cx + r, cy),
        (cx + r * 0.28, cy + r * 0.28), (cx, cy + r), (cx - r * 0.28, cy + r * 0.28),
        (cx - r, cy), (cx - r * 0.28, cy - r * 0.28),
    ]
    draw.polygon(pts, fill=color)


def ease_in_cubic(t: float) -> float:
    return t * t * t


def ease_out_cubic(t: float) -> float:
    return 1 - (1 - t) ** 3


# ---------------------------------------------------------------------------
# assets/clean_sweep.gif
# ---------------------------------------------------------------------------

def make_clean_sweep() -> Path:
    w, h = 480, 270
    frames = []
    n_frames = 16
    font_big = load_font(44)
    rng = random.Random(42)
    sparkles = [(rng.uniform(40, w - 40), rng.uniform(30, h - 90), rng.uniform(4, 10),
                 rng.uniform(0, math.tau)) for _ in range(14)]

    for i in range(n_frames):
        t = i / (n_frames - 1)
        img = vertical_gradient(w, h, (16, 24, 54), (40, 62, 120)).convert("RGBA")
        d = ImageDraw.Draw(img)

        # broom sweeps left -> right across the lower third
        bx = -60 + (w + 120) * ease_in_cubic(t) if t < 1 else w + 60
        by = h - 70
        # handle
        d.line([(bx + 10, by - 90), (bx - 6, by - 10)], fill=(210, 180, 140), width=8)
        # bristles
        d.polygon([(bx - 26, by - 12), (bx + 22, by - 12), (bx + 30, by + 26), (bx - 34, by + 26)],
                  fill=(240, 200, 90))
        d.line([(bx - 26, by - 12), (bx + 22, by - 12)], fill=(160, 120, 40), width=4)
        # motion streaks behind the broom
        for k in range(3):
            sx = bx - 40 - k * 26
            if sx > 0:
                d.line([(sx, by - 4), (sx - 16, by - 4)], fill=(255, 255, 255, 90 - k * 25), width=3)

        # ambient sparkles twinkle
        for (sx, sy, sr, phase) in sparkles:
            tw = 0.5 + 0.5 * math.sin(t * math.tau * 2 + phase)
            if tw > 0.55:
                sparkle(d, sx, sy, sr * tw, (255, 240, 170), alpha_scale=tw)

        # text pops in on the last few frames
        if t > 0.7:
            txt = "swept!"
            tw_ = d.textlength(txt, font=font_big)
            d.text(((w - tw_) / 2, 40), txt, font=font_big, fill=(255, 255, 255, 235))

        frames.append(img.convert('RGB').quantize(colors=128, dither=Image.Dither.NONE))

    out = ASSETS / "clean_sweep.gif"
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=70, loop=0, disposal=2)
    return out


# ---------------------------------------------------------------------------
# assets/meeting.gif
# ---------------------------------------------------------------------------

def make_meeting() -> Path:
    w, h = 480, 270
    frames = []
    n_frames = 20
    font_title = load_font(64)
    font_small = load_font(20)

    for i in range(n_frames):
        t = i / n_frames
        img = Image.new("RGBA", (w, h), (18, 14, 28, 255))
        d = ImageDraw.Draw(img)

        # rotating spotlight beam from top
        angle = math.sin(t * math.tau) * 0.6
        cx, cy = w / 2 + math.sin(t * math.tau) * 120, 20
        beam = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        bd = ImageDraw.Draw(beam)
        spread = 90
        pts = [(cx, cy),
               (cx - spread + angle * 160, h + 40),
               (cx + spread + angle * 160, h + 40)]
        bd.polygon(pts, fill=(255, 240, 170, 26))
        beam = beam.filter(ImageFilter.GaussianBlur(8))
        img.alpha_composite(beam)

        # title zoom-pulse
        pulse = 1.0 + 0.16 * math.sin(t * math.tau * 2)
        size = int(64 * pulse)
        title_font = load_font(max(24, size))
        title = "MEETING"
        tw_ = d.textlength(title, font=title_font)
        # aggressive shake on the beat
        shake_x = math.sin(t * math.tau * 3) * 5
        shake_y = math.cos(t * math.tau * 2) * 3
        d.text(((w - tw_) / 2 + shake_x, h / 2 - size / 2 + shake_y), title,
               font=title_font, fill=(255, 235, 130, 255),
               stroke_width=3, stroke_fill=(120, 60, 0, 255))

        # small caption
        cap = "show this guy the meeting"
        cw = d.textlength(cap, font=font_small)
        d.text(((w - cw) / 2, h - 40), cap, font=font_small, fill=(200, 200, 220, 230))

        frames.append(img.convert('RGB').quantize(colors=128, dither=Image.Dither.NONE))

    out = ASSETS / "meeting.gif"
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=80, loop=0, disposal=2)
    return out


# ---------------------------------------------------------------------------
# assets/kiss_heart.png
# ---------------------------------------------------------------------------

def make_kiss_heart() -> Path:
    sprite = heart_sprite(256, fill=(255, 77, 109, 255), outline=(201, 24, 74, 255))
    out = ASSETS / "kiss_heart.png"
    sprite.save(out)
    return out


if __name__ == "__main__":
    for fn in (make_clean_sweep, make_meeting, make_kiss_heart):
        path = fn()
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
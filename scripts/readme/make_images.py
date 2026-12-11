"""Builds the README pictures: blurs private details in the pilot photos (On_ground/, git-ignored) and frames the
screenshots (desktop: dist/ui-selftest from `AutoPrint.exe --selftest-ui`; web: scripts/readme/capture_web.mjs).
Usage (Windows, for the Segoe UI font): python scripts/readme/make_images.py <repo> <shots dir>"""
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

repo, shots = Path(sys.argv[1]), Path(sys.argv[2])
out = repo / "docs" / "readme"
out.mkdir(parents=True, exist_ok=True)
F = "C:/Windows/Fonts/"


def redact(img, boxes):
    """Pixelate then blur each box (nothing in it can be read back), blended in with a feathered edge."""
    for (x0, y0, x1, y1) in boxes:
        region = img.crop((x0, y0, x1, y1))
        w, h = region.size
        region = region.resize((max(1, w // 18), max(1, h // 18)), Image.BILINEAR).resize((w, h), Image.BILINEAR)
        region = region.filter(ImageFilter.GaussianBlur(8))
        f = max(4, min(w, h) // 8)
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((f, f, w - 1 - f, h - 1 - f), f, fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(f / 2))
        img.paste(region, (x0, y0), mask)
    return img


# ---- field photos: (file, output name, boxes to redact, crop) ----
G = repo / "On_ground"
photos = [
    ("pilot.jpeg", "field-handshake-counter.jpg", [
        (745, 640, 860, 765),    # shop code + QR on the dashboard
        (640, 455, 1100, 515),   # browser tabs and address bar
        (972, 595, 1070, 700),   # recent prints: customer file names
        (1508, 0, 1600, 345),    # phone number on the sign at the right
        (1150, 655, 1230, 710),  # email text on the glass
        (745, 765, 975, 815),    # pending job file name
    ], None),
    ("WhatsApp Image 2026-12-11 at 6.45.50 PM.jpeg", "field-storefront.jpg", [], None),
    ("WhatsApp Image 2026-12-11 at 6.45.50 PM (1).jpeg", "field-walkthrough.jpg", [
        (1090, 150, 1280, 300),  # shop email, phone and QR on the wall sign
    ], None),
    ("pilot img.jpeg", "field-handshake-printroom.jpg", [], None),
    ("WhatsApp Image 2026-12-11 at 6.45.49 PM.jpeg", "field-dashboard.jpg", [
        (295, 205, 1095, 300),   # tabs (an inbox address) and the dashboard address
        (385, 555, 485, 725),    # shop code and QR
        (775, 560, 965, 735),    # recent prints: customer file names
    ], None),
]
for src, name, boxes, crop in photos:
    im = Image.open(G / src).convert("RGB")
    im = redact(im, boxes)
    if crop:
        im = im.crop(crop)
    if im.width > 1400:
        im = im.resize((1400, round(im.height * 1400 / im.width)), Image.LANCZOS)
    im.save(out / name, "JPEG", quality=84, optimize=True, progressive=True)
    print(name, im.size)


# ---- shared: rounded card with soft shadow on transparent ----
def rounded(im, r):
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height - 1), r, fill=255)
    im = im.convert("RGBA")
    im.putalpha(m)
    return im


def card(canvas, im, x, y, r, border):
    w, h = im.size
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x, y + 18, x + w, y + h + 18), r, fill=(15, 23, 42, 46))
    sh = sh.filter(ImageFilter.GaussianBlur(26))
    canvas.alpha_composite(sh)
    canvas.alpha_composite(rounded(im, r), (x, y))
    ImageDraw.Draw(canvas).rounded_rectangle((x, y, x + w - 1, y + h - 1), r, outline=border, width=2)


def label(d, x, y, num, text, fg, sub):
    d.text((x, y), num, font=ImageFont.truetype(F + "consola.ttf", 26), fill=sub)
    d.text((x + 52, y - 4), text, font=ImageFont.truetype(F + "seguisb.ttf", 32), fill=fg)


# ---- customer phone screens ----
steps = [("web-shop-light.png", "01", "Scan the counter QR"),
         ("web-options-light.png", "02", "Settings, exact price"),
         ("web-order-light.png", "03", "Watch it reach the printer")]
PW, PH, GAP, PAD = 560, 1212, 90, 70
for theme, fg, sub, border in [("light", (17, 20, 24, 255), (100, 110, 125, 255), (208, 215, 222, 255)),
                               ("dark", (230, 237, 243, 255), (139, 148, 158, 255), (48, 54, 61, 255))]:
    W = PAD * 2 + PW * 3 + GAP * 2
    H = PAD + PH + 150
    c = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    for i, (f, n, t) in enumerate(steps):
        s = Image.open(shots / f).convert("RGB")
        s = s.resize((PW, PH), Image.LANCZOS)
        x = PAD + i * (PW + GAP)
        card(c, s, x, PAD // 2, 48, border)
        label(d, x + 6, PAD // 2 + PH + 52, n, t, fg, sub)
    c.save(out / f"customer-{theme}.png", optimize=True)
    print("customer", theme, c.size)

# ---- shop app: two screens, side by side ----
UI = repo / "dist" / "ui-selftest"
pair = [("04-queue-waiting-and-printing-150.png", "Requests arrive by themselves; one click approves and prints"),
        ("05-needs-attention-150.png", "Unsure if it printed? A person decides. Never a silent reprint")]
DW, DH, GAP = 1020, 747, 80
for theme, fg, sub, border in [("light", (17, 20, 24, 255), (100, 110, 125, 255), (208, 215, 222, 255)),
                               ("dark", (230, 237, 243, 255), (139, 148, 158, 255), (48, 54, 61, 255))]:
    W = PAD * 2 + DW * 2 + GAP
    H = PAD + DH + 140
    c = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    for i, (f, t) in enumerate(pair):
        s = Image.open(UI / f).convert("RGB").resize((DW, DH), Image.LANCZOS)
        x = PAD + i * (DW + GAP)
        card(c, s, x, PAD // 2, 22, border)
        d.text((x + 6, PAD // 2 + DH + 46), t, font=ImageFont.truetype(F + "segoeui.ttf", 30), fill=fg)
    c.save(out / f"shop-app-{theme}.png", optimize=True)
    print("shop", theme, c.size)

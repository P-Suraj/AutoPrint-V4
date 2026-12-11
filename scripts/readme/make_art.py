"""Draws the README artwork (docs/readme/*.svg), each in a light and a dark version.

Hand-written SVG, no dependencies: python scripts/readme/make_art.py
The look is borrowed from the print trade itself: crop marks, registration targets, a CMYK control strip.
Motion is CSS only, slow and looping, and stops under prefers-reduced-motion (the still frame is the finished state).
Figures in the art are the ones recorded in docs/IMPLEMENTATION_STATUS.md; update both together.
"""
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "docs" / "readme"

THEMES = {
    "light": dict(bg="#fbfaf7", panel="#ffffff", ink="#14171c", muted="#5b6472", faint="#9aa1ab", line="#dcd8cf",
                  accent="#1d4ed8", accent_soft="#e8eefc", ok="#047857", paper="#ffffff", paper_ink="#14171c", dot="#14171c"),
    "dark": dict(bg="#0d1117", panel="#161b22", ink="#e6edf3", muted="#8b949e", faint="#6e7681", line="#30363d",
                 accent="#6d9eff", accent_soft="#1a2540", ok="#3fb950", paper="#f4f1ea", paper_ink="#14171c", dot="#e6edf3"),
}
SANS = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"
CMYK = ["#00aeef", "#ec008c", "#ffe600", "#1a1a1a"]


def crop_marks(w, h, c, inset=44, size=18, gap=8):
    """Printer's crop marks just outside each corner of the trim box."""
    s = []
    for (x, dx) in ((inset, -1), (w - inset, 1)):
        for (y, dy) in ((inset, -1), (h - inset, 1)):
            s.append(f'<line x1="{x + dx * gap}" y1="{y}" x2="{x + dx * (gap + size)}" y2="{y}"/>')
            s.append(f'<line x1="{x}" y1="{y + dy * gap}" x2="{x}" y2="{y + dy * (gap + size)}"/>')
    return f'<g stroke="{c["faint"]}" stroke-width="1">{"".join(s)}</g>'


def reg_target(x, y, c, r=7):
    return (f'<g stroke="{c["faint"]}" stroke-width="1" fill="none"><circle cx="{x}" cy="{y}" r="{r}"/>'
            f'<circle cx="{x}" cy="{y}" r="{r / 2.4:.1f}" fill="{c["faint"]}" stroke="none"/>'
            f'<line x1="{x - r - 6}" y1="{y}" x2="{x + r + 6}" y2="{y}"/><line x1="{x}" y1="{y - r - 6}" x2="{x}" y2="{y + r + 6}"/></g>')


def control_strip(x, y, c, label=True):
    """The colour bar printers check at the edge of a sheet: C M Y K, then black tints."""
    parts, cx = [], x
    for col in CMYK:
        parts.append(f'<rect x="{cx}" y="{y}" width="14" height="14" fill="{col}"/>')
        cx += 16
    cx += 6
    for op in (0.75, 0.5, 0.25, 0.1):
        parts.append(f'<rect x="{cx}" y="{y}" width="14" height="14" fill="{c["ink"]}" fill-opacity="{op}"/>')
        cx += 16
    if label:
        parts.append(f'<text x="{cx + 10}" y="{y + 11}" font-family="{MONO}" font-size="11" fill="{c["faint"]}" letter-spacing="1.5">C M Y K · 75 50 25 10</text>')
    return "".join(parts)


def svg(w, h, body, c, title, extra_css=""):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{title}">
<title>{title}</title>
<style>
text {{ font-family: {SANS}; }}
.mono {{ font-family: {MONO}; }}
{extra_css}
</style>
<rect width="{w}" height="{h}" fill="{c["bg"]}"/>
{body}
</svg>
'''


# --------------------------------------------------------------------------------------------- hero
def hero(c):
    W, H = 1280, 520
    # the journey of one sheet: phone -> (the shop approves) -> printer, 9 s loop
    path = "M 890 236 C 940 108, 1050 96, 1104 252"
    css = f"""
.ease {{ animation-timing-function: cubic-bezier(.45,0,.2,1); }}
.packet {{ offset-path: path('{path}'); offset-rotate: 0deg; animation: packet 9s infinite; }}
@keyframes packet {{ 0%,6% {{ offset-distance: 0%; opacity: 0; }} 10% {{ opacity: 1; }}
  34% {{ offset-distance: 100%; opacity: 1; }} 37%,100% {{ offset-distance: 100%; opacity: 0; }} }}
.trail {{ stroke-dasharray: 4 7; animation: march 1.6s linear infinite; }}
@keyframes march {{ to {{ stroke-dashoffset: -22; }} }}
.badge {{ animation: badge 9s infinite; }}
@keyframes badge {{ 0%,17% {{ opacity: 0; transform: translateY(6px); }} 22%,84% {{ opacity: 1; transform: translateY(0); }} 92%,100% {{ opacity: 0; transform: translateY(0); }} }}
.sheet {{ animation: sheet 9s infinite; }}
@keyframes sheet {{ 0%,37% {{ transform: translateY(-176px); opacity: 1; }} 64% {{ transform: translateY(0); opacity: 1; }}
  88% {{ transform: translateY(0); opacity: 1; }} 96% {{ transform: translateY(0); opacity: 0; }} 100% {{ transform: translateY(-176px); opacity: 0; }} }}
.led {{ animation: led 9s infinite; }}
@keyframes led {{ 0%,36% {{ fill: {c["faint"]}; }} 38%,62% {{ fill: {c["ok"]}; }} 50% {{ fill: {c["ok"]}; fill-opacity: .45; }} 64%,100% {{ fill: {c["ok"]}; }} }}
.tap {{ animation: tap 9s infinite; transform-origin: 818px 356px; }}
@keyframes tap {{ 0%,2% {{ transform: scale(1); }} 4% {{ transform: scale(.94); }} 7%,100% {{ transform: scale(1); }} }}
.status {{ animation: status 9s infinite; }}
@keyframes status {{ 0%,62% {{ opacity: 0; }} 66%,88% {{ opacity: 1; }} 94%,100% {{ opacity: 0; }} }}
@media (prefers-reduced-motion: reduce) {{
  .packet, .trail, .badge, .sheet, .led, .tap, .status {{ animation: none; }}
  .packet {{ opacity: 0; }} .badge, .status {{ opacity: 1; }} .led {{ fill: {c["ok"]}; }}
}}"""
    sheet_lines = "".join(
        f'<rect x="{1098}" y="{384 + i * 11}" width="{w}" height="3.5" rx="1.75" fill="{c["paper_ink"]}" fill-opacity=".16"/>'
        for i, w in enumerate([76, 84, 64, 80, 52]))
    body = f'''
<defs>
  <pattern id="dots" width="11" height="11" patternUnits="userSpaceOnUse"><circle cx="5.5" cy="5.5" r="1.05" fill="{c["dot"]}"/></pattern>
  <linearGradient id="fade" x1="0" x2="1" y1="0" y2="0"><stop offset=".38" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#fff" stop-opacity=".09"/></linearGradient>
  <mask id="halftone"><rect width="{W}" height="{H}" fill="url(#fade)"/></mask>
  <clipPath id="tray"><rect x="1060" y="333" width="160" height="200"/></clipPath>
</defs>
<rect width="{W}" height="{H}" fill="url(#dots)" mask="url(#halftone)"/>
{crop_marks(W, H, c)}
{reg_target(W / 2, 22, c)}{reg_target(W / 2, H - 22, c)}
<text class="mono" x="64" y="27" font-size="11.5" letter-spacing="2" fill="{c["faint"]}">AUTOPRINT · V4</text>
<text class="mono" x="{W - 64}" y="27" font-size="11.5" letter-spacing="2" fill="{c["faint"]}" text-anchor="end">PHONE → COUNTER → PAPER</text>

<text x="84" y="206" font-size="104" font-weight="700" letter-spacing="-4.5" fill="{c["ink"]}">AutoPrint</text>
<text x="88" y="266" font-size="29" font-weight="500" letter-spacing="-.4" fill="{c["ink"]}">Send a PDF from your phone.</text>
<text x="88" y="304" font-size="29" font-weight="500" letter-spacing="-.4" fill="{c["muted"]}">Collect it at the counter.</text>
<text x="88" y="360" font-size="16.5" fill="{c["muted"]}">Cloud-to-counter printing for India's campus print shops. No app, no account,</text>
<text x="88" y="385" font-size="16.5" fill="{c["muted"]}">no WhatsApp scrolling, and one rule above all: a page is never printed twice</text>
<text x="88" y="410" font-size="16.5" fill="{c["muted"]}">unless a person asks for it.</text>
<g transform="translate(88 448)">{control_strip(0, 0, c)}</g>

<!-- phone -->
<g>
  <rect x="752" y="166" width="132" height="252" rx="24" fill="{c["panel"]}" stroke="{c["ink"]}" stroke-width="2"/>
  <rect x="796" y="176" width="44" height="7" rx="3.5" fill="{c["ink"]}" fill-opacity=".85"/>
  <text x="770" y="214" font-size="9" letter-spacing="1.2" fill="{c["muted"]}" class="mono">PRINT AT</text>
  <text x="770" y="231" font-size="13" font-weight="700" fill="{c["ink"]}">Campus Print</text>
  <rect x="768" y="246" width="100" height="62" rx="9" fill="{c["accent_soft"]}"/>
  <path d="M 784 260 h 14 l 6 6 v 20 h -20 z" fill="none" stroke="{c["accent"]}" stroke-width="1.6" stroke-linejoin="round"/>
  <rect x="812" y="263" width="44" height="4" rx="2" fill="{c["accent"]}" fill-opacity=".55"/>
  <rect x="812" y="273" width="30" height="4" rx="2" fill="{c["accent"]}" fill-opacity=".3"/>
  <text x="812" y="296" font-size="9.5" fill="{c["muted"]}">3 pp · B&amp;W</text>
  <text x="770" y="332" font-size="10" fill="{c["muted"]}">Exact price</text>
  <text x="866" y="332" font-size="12" font-weight="700" fill="{c["ink"]}" text-anchor="end">₹6</text>
  <g class="tap"><rect x="768" y="344" width="100" height="26" rx="13" fill="{c["accent"]}"/>
  <text x="818" y="361" font-size="11" font-weight="600" fill="#fff" text-anchor="middle">Send to shop</text></g>
  <rect x="800" y="402" width="36" height="4" rx="2" fill="{c["ink"]}" fill-opacity=".5"/>
</g>

<!-- the trip -->
<path d="{path}" fill="none" stroke="{c["faint"]}" stroke-width="1.6" class="trail" stroke-linecap="round"/>
<g class="packet"><rect x="-9" y="-11" width="18" height="22" rx="3" fill="{c["accent"]}"/><rect x="-5" y="-5" width="10" height="2" fill="#fff" fill-opacity=".8"/><rect x="-5" y="0" width="7" height="2" fill="#fff" fill-opacity=".6"/></g>
<g class="badge">
  <rect x="922" y="86" width="154" height="30" rx="15" fill="{c["panel"]}" stroke="{c["line"]}"/>
  <circle cx="940" cy="101" r="6.5" fill="{c["ok"]}"/><path d="M 937 101 l 2.2 2.2 l 4 -4.4" stroke="#fff" stroke-width="1.6" fill="none" stroke-linecap="round"/>
  <text x="953" y="105.5" font-size="12" font-weight="600" fill="{c["ink"]}">Approved by the shop</text>
</g>

<!-- printer -->
<g>
  <path d="M 1078 252 h 94 l -8 -34 h -78 z" fill="{c["panel"]}" stroke="{c["ink"]}" stroke-width="2" stroke-linejoin="round"/>
  <rect x="1040" y="252" width="170" height="84" rx="12" fill="{c["panel"]}" stroke="{c["ink"]}" stroke-width="2"/>
  <rect x="1072" y="328" width="106" height="5" rx="2.5" fill="{c["ink"]}"/>
  <circle class="led" cx="1188" cy="274" r="4.5" fill="{c["faint"]}"/>
  <rect x="1058" y="270" width="54" height="4" rx="2" fill="{c["ink"]}" fill-opacity=".25"/>
  <rect x="1058" y="280" width="34" height="4" rx="2" fill="{c["ink"]}" fill-opacity=".15"/>
</g>
<g clip-path="url(#tray)"><g class="sheet">
  <rect x="1086" y="334" width="110" height="146" rx="2" fill="{c["paper"]}" stroke="{c["line"]}"/>
  <text x="1098" y="362" font-size="15" font-weight="700" letter-spacing="2" fill="{c["paper_ink"]}" class="mono">B4HN</text>
  <text x="1098" y="375" font-size="7.5" fill="{c["paper_ink"]}" fill-opacity=".55" class="mono">LAB RECORD · EXP 7</text>
  {sheet_lines}
</g></g>
<g class="status"><text x="1125" y="506" font-size="11.5" fill="{c["muted"]}" text-anchor="middle" class="mono">sent to printer · 5.9 s</text></g>
'''
    return svg(W, H, body, c, "AutoPrint: send a PDF from your phone, collect it at the counter", css)


# --------------------------------------------------------------------------------------------- journey
def journey(c):
    W, H = 1280, 360
    x0, x1, y = 110, 1170, 182
    stops = [
        ("Scan", ["QR on the counter,", "or type the shop code"]),
        ("Check", ["PDF opened in the browser:", "pages counted, locks caught"]),
        ("Price", ["estimate at once, then the", "server's exact quote"]),
        ("Approve", ["one click in the shop's", "Windows app, or reject"]),
        ("Print", ["journal → SumatraPDF →", "Windows spooler, watched"]),
        ("Collect", ["say the 4-letter code,", "pay at the counter"]),
    ]
    n = len(stops)
    xs = [x0 + i * (x1 - x0) / (n - 1) for i in range(n)]
    css = f"""
.run {{ animation: run 10s cubic-bezier(.45,0,.2,1) infinite; }}
@keyframes run {{ 0% {{ transform: scaleX(0); }} 70%,90% {{ transform: scaleX(1); }} 97%,100% {{ transform: scaleX(1); opacity: 0; }} }}
.run {{ transform-origin: {x0}px {y}px; transform-box: view-box; }}
""" + "".join(
        f".s{i} {{ animation: s{i} 10s infinite; }} @keyframes s{i} {{ 0%,{max(0, i * 14 - 1)}% {{ fill: {c['bg']}; }} {i * 14 + 1}%,92% {{ fill: {c['accent']}; }} 98%,100% {{ fill: {c['bg']}; }} }}\n"
        for i in range(n)) + """
@media (prefers-reduced-motion: reduce) { .run { animation: none; } """ + " ".join(f".s{i} {{ animation: none; fill: {c['accent']}; }}" for i in range(n)) + " }"
    parts = [crop_marks(W, H, c, inset=28, size=12, gap=6)]
    parts.append(f'<text class="mono" x="{x0 - 20}" y="60" font-size="12" letter-spacing="2.2" fill="{c["faint"]}">THE LIFE OF ONE PAGE</text>')
    parts.append(f'<text class="mono" x="{x1 + 20}" y="60" font-size="12" letter-spacing="1" fill="{c["faint"]}" text-anchor="end">every step is a timestamped event in the database</text>')
    parts.append(f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{c["line"]}" stroke-width="2"/>')
    parts.append(f'<line class="run" x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{c["accent"]}" stroke-width="2"/>')
    # measured timings on the live site, between submit (Price) and the printer
    tx = [(xs[2], "t = 0 s", "submitted"), (xs[4], "2.4 s", "printing"), (xs[5], "5.9 s", "completed")]
    for (x, t, lbl) in tx:
        parts.append(f'<line x1="{x}" y1="{y - 46}" x2="{x}" y2="{y - 18}" stroke="{c["faint"]}" stroke-dasharray="2 3"/>')
        parts.append(f'<text class="mono" x="{x}" y="{y - 70}" font-size="15" font-weight="700" fill="{c["ink"]}" text-anchor="middle">{t}</text>')
        parts.append(f'<text class="mono" x="{x}" y="{y - 53}" font-size="10.5" fill="{c["muted"]}" text-anchor="middle" letter-spacing=".5">{lbl}</text>')
    for i, (x, (name, desc)) in enumerate(zip(xs, stops)):
        parts.append(f'<circle class="s{i}" cx="{x}" cy="{y}" r="8" fill="{c["bg"]}" stroke="{c["accent"]}" stroke-width="2"/>')
        parts.append(f'<text class="mono" x="{x}" y="{y + 40}" font-size="11" fill="{c["faint"]}" text-anchor="middle" letter-spacing="1.5">0{i + 1}</text>')
        parts.append(f'<text x="{x}" y="{y + 66}" font-size="20" font-weight="650" fill="{c["ink"]}" text-anchor="middle" letter-spacing="-.3">{name}</text>')
        for k, line in enumerate(desc):
            parts.append(f'<text x="{x}" y="{y + 92 + k * 19}" font-size="13.5" fill="{c["muted"]}" text-anchor="middle">{line}</text>')
    parts.append(f'<text class="mono" x="{W / 2}" y="{H - 22}" font-size="10.5" fill="{c["faint"]}" text-anchor="middle">timings: live site, real Windows app and spooler, virtual printer, approval by the test rig (run of 5 Oct 2026; a later run took 11.2 s)</text>')
    return svg(W, H, "".join(parts), c, "The life of one page: scan, check, price, approve, print, collect", css)


# --------------------------------------------------------------------------------------------- architecture
def box(x, y, w, h, title, lines, c, tag=None, dashed=False, accent=False):
    stroke = c["accent"] if accent else c["line"]
    dash = ' stroke-dasharray="5 5"' if dashed else ""
    s = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{c["panel"]}" stroke="{stroke}" stroke-width="{1.6 if accent else 1.2}"{dash}/>']
    s.append(f'<text x="{x + 18}" y="{y + 30}" font-size="15.5" font-weight="650" fill="{c["ink"]}">{title}</text>')
    if tag:
        s.append(f'<text class="mono" x="{x + w - 16}" y="{y + 29}" font-size="10" fill="{c["faint"]}" text-anchor="end" letter-spacing="1">{tag}</text>')
    for i, l in enumerate(lines):
        s.append(f'<text x="{x + 18}" y="{y + 54 + i * 19}" font-size="12.5" fill="{c["muted"]}">{l}</text>')
    return "".join(s)


def arrow(d, c, label=None, lx=0, ly=0, dashed=False, anchor="middle", flow=True):
    dash = ' stroke-dasharray="5 5"' if dashed else ""
    s = [f'<path d="{d}" fill="none" stroke="{c["faint"]}" stroke-width="1.4"{dash} marker-end="url(#arr)"/>']
    if flow and not dashed:
        s.append(f'<path d="{d}" fill="none" stroke="{c["accent"]}" stroke-width="1.6" class="flow"/>')
    if label:
        s.append(f'<text class="mono" x="{lx}" y="{ly}" font-size="10.5" fill="{c["muted"]}" text-anchor="{anchor}">{label}</text>')
    return "".join(s)


def label(x, y, lines, c, anchor="middle", rotate=None):
    t = f' transform="rotate({rotate} {x} {y})"' if rotate is not None else ""
    return "".join(f'<text class="mono" x="{x}" y="{y + i * 13}" font-size="10.5" fill="{c["muted"]}" text-anchor="{anchor}"{t}>{l}</text>'
                   for i, l in enumerate(lines))


def architecture(c):
    W, H = 1280, 730
    css = """
.flow { stroke-dasharray: 3 14; animation: flow 2.4s linear infinite; opacity: .9; }
@keyframes flow { to { stroke-dashoffset: -34; } }
@media (prefers-reduced-motion: reduce) { .flow { animation: none; opacity: 0; } }"""
    p = [f'''<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M 0 1 L 9 5 L 0 9" fill="none" stroke="{c["faint"]}" stroke-width="1.4"/></marker></defs>''']
    p.append(crop_marks(W, H, c, inset=28, size=12, gap=6))
    p.append(f'<text class="mono" x="50" y="62" font-size="12" letter-spacing="2.2" fill="{c["faint"]}">SYSTEM · ONE DATABASE DECIDES EVERYTHING</text>')
    CX, AX, SX = 50, 480, 940          # column left edges: customer, cloud, shop
    CW, AW, SW = 300, 320, 290
    for x, t in ((CX, "CUSTOMER"), (AX, "CLOUD · MUMBAI"), (SX, "THE SHOP")):
        p.append(f'<text class="mono" x="{x}" y="100" font-size="10.5" letter-spacing="2" fill="{c["faint"]}">{t}</text>')
    # customer
    p.append(box(CX, 116, CW, 96, "Phone browser", ["React + Vite PWA · QR or shop code", "PDF checked and counted on the phone"], c, "WEB"))
    p.append(box(CX, 236, CW, 96, "Android app", ["Expo / React Native · same API", "saved shops, live order status"], c, "APP"))
    p.append(box(CX, 356, CW, 96, "WhatsApp", ["shop code, then the PDF;", "Confirm button → pickup code"], c, "META"))
    # cloud
    p.append(box(AX, 116, AW, 150, "API", ["FastAPI on Vercel (bom1), stateless", "validates, prices, signs URLs", "one transaction per call", "OpenAPI → generated TS client"], c, "PYTHON", accent=True))
    p.append(box(AX, 306, AW, 172, "PostgreSQL", ["Supabase · private schema ap", "every rule is a SQL function", "legal moves live in a table", "evidence decides 'completed'", "27 numbered migrations"], c, "SOURCE OF TRUTH", accent=True))
    p.append(box(AX, 518, AW, 96, "Storage", ["private bucket · signed URLs only", "PDF deleted once its job is done"], c, "FILES"))
    # shop
    p.append(box(SX, 116, SW, 96, "Shop dashboard", ["private link · pair a computer", "rates, colour, print mode, UPI"], c, "WEB"))
    p.append(box(SX, 256, SW, 192, "Windows shop app", ["C# .NET 8 · WPF · lives in the tray", "SQLite journal written before print", "SumatraPDF engine, hash-checked", "winspool queue observer", "leases: one job at a time", "uncertain → a human decides"], c, "DESKTOP", accent=True))
    p.append(box(SX, 488, SW, 80, "The shop's own printer", ["whatever is already on the counter"], c, "PAPER"))
    p.append(box(SX, 596, SW, 76, "Payments", ["Razorpay + UPI · signed webhooks"], c, "TEST MODE", dashed=True))
    cr, al, ar, sl = CX + CW, AX, AX + AW, SX
    # customers -> API
    p.append(arrow(f"M {cr} 160 C {cr + 60} 160, {al - 60} 166, {al - 2} 166", c))
    p.append(arrow(f"M {cr} 284 C {cr + 60} 284, {al - 60} 196, {al - 2} 196", c))
    p.append(arrow(f"M {cr} 404 C {cr + 60} 404, {al - 60} 226, {al - 2} 226", c))
    p.append(label(cr + 34, 446, ["signed", "webhooks"], c))
    # phone uploads straight to storage
    p.append(arrow(f"M {cr} 196 C {cr + 75} 196, {cr + 50} 566, {al - 2} 566", c))
    p.append(label(cr + 50, 600, ["PDF upload goes", "straight to storage"], c, anchor="start"))
    # API <-> DB
    p.append(arrow(f"M {AX + 160} 266 L {AX + 160} 304", c))
    p.append(f'<text class="mono" x="{AX + 172}" y="290" font-size="10.5" fill="{c["muted"]}">SQL function → {{"result": code}}</text>')
    # shop side <-> API
    p.append(arrow(f"M {sl} 164 L {ar + 2} 164", c))
    p.append(arrow(f"M {sl} 300 C {sl - 60} 300, {ar + 60} 236, {ar + 2} 236", c))
    p.append(label((ar + sl) / 2, 262, ["claim,", "report evidence"], c))
    p.append(arrow(f"M {ar} 400 C {ar + 60} 400, {sl - 60} 380, {sl - 2} 380", c, dashed=True))
    p.append(label((ar + sl) / 2, 418, ["wake signal", "(Realtime)"], c))
    # shop app fetches the file, prints
    p.append(arrow(f"M {sl} 430 C {sl - 70} 430, {ar + 70} 566, {ar + 2} 566", c))
    p.append(label((ar + sl) / 2, 530, ["fetch PDF", "(signed URL)"], c))
    p.append(arrow(f"M {SX + 145} 448 L {SX + 145} 486", c))
    p.append(f'<text class="mono" x="50" y="{H - 40}" font-size="10.5" fill="{c["faint"]}">No queue broker, no cache, no worker fleet, no second database. Free tiers only: Vercel Hobby, Supabase free.</text>')
    return svg(W, H, "".join(p), c, "AutoPrint system architecture", css)


# --------------------------------------------------------------------------------------------- one print attempt
def sequence(c):
    """One print attempt, drawn as a sequence diagram (GitHub's Mermaid failed to render this one)."""
    W, H = 1280, 800
    cols = [("Shopkeeper", 130), ("Windows app", 390), ("Local journal", 630), ("PostgreSQL", 880), ("Spooler, printer", 1140)]
    X = {n: x for n, x in cols}
    K, A, J, D, P = (x for _, x in cols)
    top, bottom = 96, H - 50
    q = [f'''<defs><marker id="sq" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M 0 1 L 9 5 L 0 9 z" fill="{c["muted"]}"/></marker></defs>''']
    q.append(crop_marks(W, H, c, inset=28, size=12, gap=6))
    q.append(f'<text class="mono" x="60" y="62" font-size="12" letter-spacing="2.2" fill="{c["faint"]}">ONE PRINT ATTEMPT · AT MOST ONCE</text>')
    subs = {"PostgreSQL": "via the API", "Local journal": "SQLite", "Windows app": "the shop PC", "Shopkeeper": "a person", "Spooler, printer": "Windows"}
    for name, x in cols:
        q.append(f'<line x1="{x}" y1="{top + 46}" x2="{x}" y2="{bottom}" stroke="{c["line"]}" stroke-width="1.4" stroke-dasharray="3 5"/>')
        q.append(f'<rect x="{x - 88}" y="{top}" width="176" height="46" rx="10" fill="{c["panel"]}" stroke="{c["accent"] if name in ("Windows app", "PostgreSQL") else c["line"]}" stroke-width="1.3"/>')
        q.append(f'<text x="{x}" y="{top + 21}" font-size="14" font-weight="650" fill="{c["ink"]}" text-anchor="middle">{name}</text>')
        q.append(f'<text class="mono" x="{x}" y="{top + 37}" font-size="10" fill="{c["faint"]}" text-anchor="middle">{subs[name]}</text>')
    n = [0]

    def msg(y, a, b, text, dashed=False, mono=True):
        n[0] += 1
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        x1, x2 = (a + 7, b - 9) if b > a else (a - 7, b + 9)
        q.append(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{c["muted"]}" stroke-width="1.4"{dash} marker-end="url(#sq)"/>')
        lx = (a + b) / 2
        cls = ' class="mono"' if mono else ""
        q.append(f'<text{cls} x="{lx}" y="{y - 9}" font-size="{11.5 if mono else 13}" fill="{c["ink"]}" text-anchor="middle" stroke="{c["bg"]}" stroke-width="5" paint-order="stroke" stroke-linejoin="round">{text}</text>')
        q.append(f'<circle cx="{a}" cy="{y}" r="9" fill="{c["accent"]}"/><text x="{a}" y="{y + 3.8}" font-size="10" font-weight="700" fill="#fff" text-anchor="middle">{n[0]}</text>')

    y = 188
    msg(y, K, A, "Approve and print", mono=False); y += 42
    msg(y, A, D, "ap.approve_job()"); y += 42
    msg(y, A, D, "ap.claim_next_job() → one attempt + a lease"); y += 42
    msg(y, A, J, "journal: “about to print”"); y += 42
    msg(y, A, P, "SumatraPDF → winspool, queue watched from the start"); y += 42
    msg(y, A, D, "ap.renew_lease() while it runs"); y += 42
    msg(y, P, A, "spooler events: spooling, printing, gone", dashed=True); y += 42
    msg(y, A, D, "ap.report_outcome(evidence)"); y += 34
    # the two endings
    bx, bw = K - 104, D + 104 - (K - 104)
    q.append(f'<rect x="{bx}" y="{y}" width="{bw}" height="230" rx="10" fill="none" stroke="{c["faint"]}" stroke-width="1.2"/>')
    q.append(f'<rect x="{bx}" y="{y}" width="44" height="22" rx="6" fill="{c["faint"]}"/><text class="mono" x="{bx + 22}" y="{y + 15}" font-size="11" font-weight="700" fill="{c["bg"]}" text-anchor="middle">alt</text>')
    q.append(f'<text class="mono" x="{bx + 58}" y="{y + 16}" font-size="11" fill="{c["muted"]}">evidence passes ap.evidence_supports_completion()</text>')
    y += 48
    msg(y, D, A, "completed", dashed=True); y += 26
    q.append(f'<line x1="{bx}" y1="{y}" x2="{bx + bw}" y2="{y}" stroke="{c["faint"]}" stroke-dasharray="4 4"/>')
    q.append(f'<text class="mono" x="{bx + 14}" y="{y + 17}" font-size="11" fill="{c["muted"]}">crash · lease lost · evidence unclear</text>')
    y += 46
    msg(y, D, A, "needs_attention", dashed=True); y += 42
    msg(y, A, K, "“Could not confirm. Look at the printer.”", mono=False); y += 42
    msg(y, K, A, "It printed · It did not print · Print again", mono=False)
    q.append(f'<text x="{P}" y="{bottom - 60}" font-size="13" fill="{c["muted"]}" text-anchor="middle">Nothing ever retries</text>')
    q.append(f'<text x="{P}" y="{bottom - 41}" font-size="13" fill="{c["muted"]}" text-anchor="middle">by itself.</text>')
    return svg(W, H, "".join(q), c, "One print attempt: approve, claim with a lease, journal, print, report evidence; unclear outcomes go to a person")


# --------------------------------------------------------------------------------------------- spec sheet
def spec(c):
    W, H = 1280, 190
    figures = [("1,193", "automated tests", "latest runs, dev branches included"),
               ("27", "SQL migrations", "24 live, 3 on a dev branch"),
               ("136", "decisions logged", "dated, in docs/DECISIONS.md"),
               ("4", "ways in", "web · Android · WhatsApp · Windows"),
               ("₹0", "hosting bill", "free tiers; CPU budget worked out")]
    n = len(figures)
    cw = (W - 120) / n
    p = [crop_marks(W, H, c, inset=22, size=10, gap=5)]
    for i, (big, label, sub) in enumerate(figures):
        x = 60 + i * cw
        if i:
            p.append(f'<line x1="{x}" y1="52" x2="{x}" y2="{H - 46}" stroke="{c["line"]}"/>')
        p.append(f'<text x="{x + 26}" y="98" font-size="46" font-weight="700" letter-spacing="-1.5" fill="{c["ink"]}">{big}</text>')
        p.append(f'<text x="{x + 28}" y="124" font-size="14.5" font-weight="600" fill="{c["ink"]}">{label}</text>')
        p.append(f'<text x="{x + 28}" y="144" font-size="11.5" fill="{c["muted"]}">{sub}</text>')
    return svg(W, H, "".join(p), c, "AutoPrint in numbers")


for name, fn in (("hero", hero), ("journey", journey), ("architecture", architecture), ("sequence", sequence), ("spec", spec)):
    for theme, c in THEMES.items():
        (OUT / f"{name}-{theme}.svg").write_text(fn(c), encoding="utf-8")
        print("wrote", f"docs/readme/{name}-{theme}.svg")

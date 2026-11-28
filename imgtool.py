#!/usr/bin/env python3
"""
imgtool — 纯本地程序化出图引擎（Pillow + numpy，不联网、不调用任何模型）。

用法:
  python3 imgtool.py spec.json --out pic.png
  cat spec.json | python3 imgtool.py - --out pic.png
  python3 imgtool.py --list          # 看类型与字段

spec 是一个 JSON 对象，type 取 card|chart|flow|cover|table|badge。
"""
import sys, json, math, argparse, os

from PIL import Image, ImageDraw, ImageFont, ImageFilter

FONT_CANDIDATES = [
    "/system/fonts/HONORSansVFCN.ttf",
    "/system/fonts/DroidSansChinese.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

THEMES = {
    "dark": {
        "bg": (15, 23, 32), "fg": (232, 240, 247), "muted": (125, 147, 168),
        "panel": (22, 34, 46), "line": (44, 62, 80),
        "accent": (61, 220, 132), "accent2": (86, 156, 214),
        "warn": (240, 173, 78), "bad": (232, 95, 95),
        "series": [(61, 220, 132), (86, 156, 214), (240, 173, 78),
                   (196, 124, 226), (232, 95, 95), (95, 206, 208)],
    },
    "light": {
        "bg": (250, 251, 252), "fg": (26, 34, 44), "muted": (110, 126, 142),
        "panel": (238, 242, 246), "line": (214, 222, 230),
        "accent": (22, 163, 96), "accent2": (36, 110, 190),
        "warn": (200, 130, 20), "bad": (198, 50, 50),
        "series": [(22, 163, 96), (36, 110, 190), (200, 130, 20),
                   (150, 80, 190), (198, 50, 50), (20, 150, 155)],
    },
}


def pick_font():
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    raise SystemExit("找不到可用字体")


FONT_PATH = pick_font()
_font_cache = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(FONT_PATH, size)
    return _font_cache[key]


def theme(name):
    return dict(THEMES.get(name, THEMES["dark"]))


def tw(draw, text, f):
    """文字宽度，兼容不同 Pillow 版本。"""
    try:
        return draw.textlength(text, font=f)
    except Exception:
        b = draw.textbbox((0, 0), text, font=f)
        return b[2] - b[0]


def rrect(draw, box, radius, fill=None, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def fit_text(draw, text, f, max_w):
    """超宽就截断加省略号。"""
    if tw(draw, text, f) <= max_w:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if tw(draw, text[:mid] + ell, f) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ell


def wrap_text(draw, text, f, max_w):
    """按宽度折行，中英文都按字符切。"""
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur); cur = ""; continue
        trial = cur + ch
        if tw(draw, trial, f) > max_w and cur:
            lines.append(cur); cur = ch
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines



def nice_step(raw):
    """把刻度间隔收敛到 1/2/5 x 10^n，让坐标轴读起来是整数。"""
    if raw <= 0:
        return 1.0
    exp = math.floor(math.log10(raw))
    base = raw / (10 ** exp)
    for cand in (1, 2, 2.5, 5, 10):
        if base <= cand:
            return cand * (10 ** exp)
    return 10 ** (exp + 1)


# ───────────────────────── card ─────────────────────────
def draw_card(spec, th):
    W = spec.get("w", 900)
    title = spec.get("title", "")
    subtitle = spec.get("subtitle", "")
    items = spec.get("items", [])
    footer = spec.get("footer", "")
    pad = 48
    row_h = spec.get("rowH", 76)
    gap = spec.get("gap", 12)

    head = pad + (56 if title else 0) + (40 if subtitle else 0) + 20
    H = spec.get("h") or head + len(items) * (row_h + gap) + (44 if footer else 0) + pad

    img = Image.new("RGB", (W, H), th["bg"])
    d = ImageDraw.Draw(img)

    y = pad
    if title:
        d.text((pad, y), fit_text(d, title, font(44), W - pad * 2), font=font(44), fill=th["fg"])
        y += 58
    if subtitle:
        d.text((pad, y), fit_text(d, subtitle, font(23), W - pad * 2), font=font(23), fill=th["muted"])
        y += 38
    y += 20

    for it in items:
        label = str(it.get("label", ""))
        value = str(it.get("value", ""))
        tone = it.get("tone", "accent")
        color = th.get(tone, th["accent"])
        rrect(d, (pad, y, W - pad, y + row_h), 14, fill=th["panel"])
        f_lab, f_val = font(27), font(27)
        d.text((pad + 26, y + (row_h - 27) // 2 - 3), fit_text(d, label, f_lab, W * 0.45), font=f_lab, fill=th["muted"])
        vw = tw(d, value, f_val)
        d.text((W - pad - 26 - vw, y + (row_h - 27) // 2 - 3), value, font=f_val, fill=color)
        y += row_h + gap

    if footer:
        d.text((pad, H - pad - 20), fit_text(d, footer, font(21), W - pad * 2), font=font(21), fill=th["muted"])
    return img


# ───────────────────────── chart ─────────────────────────
def draw_chart(spec, th):
    W = spec.get("w", 900)
    H = spec.get("h", 560)
    kind = spec.get("kind", "bar")          # bar | hbar | line | donut
    cats = spec.get("categories", [])
    series = spec.get("series", [])
    title = spec.get("title", "")
    unit = spec.get("unit", "")
    cap = spec.get("caption", "")

    img = Image.new("RGB", (W, H), th["bg"])
    d = ImageDraw.Draw(img)

    top = 40
    if title:
        d.text((48, 34), fit_text(d, title, font(34), W - 96), font=font(34), fill=th["fg"])
        top = 96

    grid = th["line"]
    muted = th["muted"]

    def axis_label(t):
        return t + unit if unit else t

    if kind == "donut":
        vals = (series[0].get("values", []) if series else [])
        total = sum(vals) or 1
        cx, cy = W // 2, top + (H - top - (60 if cap else 20)) // 2
        R = min(W, H - top) * 0.28
        r = R * 0.62
        start = -90.0
        for i, v in enumerate(vals):
            ang = 360.0 * v / total
            col = th["series"][i % len(th["series"])]
            d.arc((cx - R, cy - R, cx + R, cy + R), start, start + ang - 0.6, fill=col, width=int(R - r))
            start += ang
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=th["bg"])
        cs = font(30)
        first = f"{vals[0] / total * 100:.0f}%" if vals else ""
        d.text((cx - tw(d, first, cs) / 2, cy - 22), first, font=cs, fill=th["fg"])
        # 图例
        ly = cy + R + 24
        for i, c in enumerate(cats[:6]):
            col = th["series"][i % len(th["series"])]
            x = 80 + i * (W - 160) / max(1, min(len(cats), 6))
            d.ellipse((x, ly, x + 16, ly + 16), fill=col)
            d.text((x + 24, ly - 4), c, font=font(20), fill=muted)
    else:
        pad_l, pad_r, pad_b = 80, 48, 70
        plot = (pad_l, top + 10, W - pad_r, H - pad_b)
        pw, ph = plot[2] - plot[0], plot[3] - plot[1]
        allv = [v for s in series for v in s.get("values", [])] or [1]
        vmax = max(allv) if max(allv) > 0 else 1
        vmin = min(0, min(allv))
        span = (vmax - vmin) or 1

        # 网格 + y 轴：刻度取整到 nice number，避免出现 1/2/4/5 这种跳数
        step = nice_step(span / 4)
        gv = vmin
        while gv <= vmax + step * 0.001:
            yy = plot[3] - (gv - vmin) / span * ph
            if plot[1] - 1 <= yy <= plot[3] + 1:
                d.line((plot[0], yy, plot[2], yy), fill=grid)
                lab = f"{gv:g}"
                d.text((pad_l - 12 - tw(d, axis_label(lab), font(18)), yy - 11),
                       axis_label(lab), font=font(18), fill=muted)
            gv += step

        n = max(1, len(cats))
        if kind in ("bar",):
            gw = pw / n
            bw = gw * 0.62 / max(1, len(series))
            for si, s in enumerate(series):
                col = th["series"][si % len(th["series"])]
                for i, v in enumerate(s.get("values", [])[:n]):
                    x0 = plot[0] + gw * i + gw * 0.19 + si * bw
                    h = (v - vmin) / span * ph
                    rrect(d, (x0, plot[3] - h, x0 + bw * 0.9, plot[3]), 6, fill=col)
        elif kind == "hbar":
            gw = ph / n
            bh = gw * 0.6 / max(1, len(series))
            for si, s in enumerate(series):
                col = th["series"][si % len(th["series"])]
                for i, v in enumerate(s.get("values", [])[:n]):
                    y0 = plot[1] + gw * i + gw * 0.2 + si * bh
                    w = (v - vmin) / span * pw
                    rrect(d, (plot[0], y0, plot[0] + w, y0 + bh * 0.9), 6, fill=col)
            for i, c in enumerate(cats[:n]):
                d.text((8, plot[1] + gw * i + gw * 0.25), fit_text(d, c, font(18), pad_l - 16),
                       font=font(18), fill=muted)
        else:  # line
            for si, s in enumerate(series):
                col = th["series"][si % len(th["series"])]
                pts = []
                for i, v in enumerate(s.get("values", [])[:n]):
                    x = plot[0] + (pw * i / max(1, n - 1))
                    y = plot[3] - (v - vmin) / span * ph
                    pts.append((x, y))
                if len(pts) > 1:
                    d.line(pts, fill=col, width=4, joint="curve")
                for p in pts:
                    d.ellipse((p[0] - 6, p[1] - 6, p[0] + 6, p[1] + 6), fill=col)

        if kind != "hbar":
            for i, c in enumerate(cats[:n]):
                x = plot[0] + pw * (i + 0.5) / n
                lab = fit_text(d, c, font(19), pw / n * 0.95)
                d.text((x - tw(d, lab, font(19)) / 2, plot[3] + 14), lab, font=font(19), fill=muted)

        # 图例
        if len(series) > 1:
            lx = plot[0]
            for si, s in enumerate(series[:6]):
                col = th["series"][si % len(th["series"])]
                name = s.get("name", f"系列{si + 1}")
                d.rounded_rectangle((lx, H - 42, lx + 14, H - 28), 3, fill=col)
                d.text((lx + 22, H - 46), name, font=font(19), fill=muted)
                lx += 30 + tw(d, name, font(19))

    if cap:
        d.text((48, H - 32), fit_text(d, cap, font(19), W - 96), font=font(19), fill=muted)
    return img


# ───────────────────────── flow ─────────────────────────
def draw_flow(spec, th):
    nodes = spec.get("nodes", [])
    edges = spec.get("edges", [])
    title = spec.get("title", "")
    cols = max(1, spec.get("cols", 3))
    gx, gy = 60, 74
    margin = 48
    # 宽度自适应：没给 w 就按列数与 boxW 算，给了 w 就把 boxW 压到画布内，
    # 否则最后一列会被裁掉（实测 cols=4/boxW=190 时第 4 个节点出界）。
    bw = spec.get("boxW", 230)
    if spec.get("w"):
        W = spec["w"]
        avail = W - margin * 2 - (cols - 1) * gx
        bw = min(bw, avail / cols)
    else:
        W = margin * 2 + cols * bw + (cols - 1) * gx
    bh = spec.get("boxH", 84)
    rows = max(1, math.ceil(len(nodes) / cols))
    top = 110 if title else 50
    H = spec.get("h") or top + rows * (bh + gy) + 40

    img = Image.new("RGB", (W, H), th["bg"])
    d = ImageDraw.Draw(img)
    if title:
        d.text((48, 34), fit_text(d, title, font(32), W - 96), font=font(32), fill=th["fg"])

    pos = {}
    for i, nd in enumerate(nodes):
        r, c = divmod(i, cols)
        x = margin + c * (bw + gx)
        y = top + r * (bh + gy)
        pos[nd.get("id", i)] = (x, y)
        tone = nd.get("tone", "accent")
        col = th.get(tone, th["accent"])
        rrect(d, (x, y, x + bw, y + bh), 14, fill=th["panel"], outline=col, width=2)
        label = str(nd.get("label", ""))
        lines = wrap_text(d, label, font(21), bw - 28)
        ty = y + bh / 2 - len(lines) * 13
        for ln in lines[:3]:
            d.text((x + 14, ty), ln, font=font(21), fill=th["fg"])
            ty += 26

    for e in edges:
        a, b = e.get("from"), e.get("to")
        if a not in pos or b not in pos:
            continue
        x1, y1 = pos[a]; x2, y2 = pos[b]
        p1 = (x1 + bw, y1 + bh / 2)
        p2 = (x2, y2 + bh / 2)
        if abs(y2 - y1) > 10:
            p1 = (x1 + bw / 2, y1 + bh)
            p2 = (x2 + bw / 2, y2)
        col = th.get(e.get("tone", "accent2"), th["accent2"])
        d.line((p1, p2), fill=col, width=3)
        ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        for s in (-0.42, 0.42):
            d.line((p2, (p2[0] - 14 * math.cos(ang + s), p2[1] - 14 * math.sin(ang + s))), fill=col, width=3)
        if e.get("label"):
            mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
            lab = str(e["label"])
            d.text((mx - tw(d, lab, font(17)) / 2, my - 24), lab, font=font(17), fill=th["muted"])
    return img


# ───────────────────────── cover ─────────────────────────
def draw_cover(spec, th):
    """程序化抽象渐变图，纯数学生成。"""
    import numpy as np
    W = spec.get("w", 1080)
    H = spec.get("h", 1920)
    seed = int(spec.get("seed", 7))
    title = spec.get("title", "")
    sub = spec.get("subtitle", "")
    rng = np.random.default_rng(seed)

    base = np.array(spec.get("colors", [th["bg"], th["accent"], th["accent2"]]), dtype=float)
    yy, xx = np.mgrid[0:H, 0:W].astype(float)
    nx, ny = xx / W, yy / H
    field = np.zeros((H, W), dtype=float)
    for _ in range(5):
        cx, cy = rng.uniform(0, 1), rng.uniform(0, 1)
        s = rng.uniform(0.18, 0.55)
        a = rng.uniform(-1, 1)
        g = np.exp(-(((nx - cx) ** 2 + (ny - cy) ** 2) / (2 * s * s)))
        field += a * g
    field = (field - field.min()) / (field.max() - field.min() + 1e-9)

    c0, c1, c2 = base[0], base[1], base[2]
    out = np.zeros((H, W, 3), dtype=float)
    f = field[..., None]
    out += (1 - f) * c0 * 0.85
    out += f * (c1 * 0.75 + c2 * 0.25)
    # 斜向光带
    band = np.abs(np.sin((nx * rng.uniform(2, 5) + ny * rng.uniform(1, 3)) * math.pi)) ** 3
    out += band[..., None] * (c2 * 0.25)
    out = np.clip(out, 0, 255).astype(np.uint8)

    img = Image.fromarray(out).filter(ImageFilter.GaussianBlur(spec.get("blur", 1.2)))
    if spec.get("grain", True):
        g2 = rng.normal(0, 6, (H, W, 1))
        img = Image.fromarray(np.clip(np.array(img, dtype=float) + g2, 0, 255).astype(np.uint8))

    if title or sub:
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.rectangle((0, H * 0.62, W, H), fill=(0, 0, 0, 120))
        y = int(H * 0.66)
        if title:
            for ln in wrap_text(od, title, font(int(W * 0.075)), W * 0.86)[:3]:
                od.text((W * 0.07, y), ln, font=font(int(W * 0.075)), fill=(255, 255, 255))
                y += int(W * 0.095)
        if sub:
            od.text((W * 0.07, y + 8), fit_text(od, sub, font(int(W * 0.033)), W * 0.84),
                    font=font(int(W * 0.033)), fill=(220, 228, 236))
        img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    return img


# ───────────────────────── table ─────────────────────────
def draw_table(spec, th):
    W = spec.get("w", 960)
    cols = spec.get("columns", [])
    rows = spec.get("rows", [])
    title = spec.get("title", "")
    rh = spec.get("rowH", 52)
    pad = 40
    top = 100 if title else 50
    H = spec.get("h") or top + (len(rows) + 1) * rh + pad

    img = Image.new("RGB", (W, H), th["bg"])
    d = ImageDraw.Draw(img)
    if title:
        d.text((pad, 32), fit_text(d, title, font(32), W - pad * 2), font=font(32), fill=th["fg"])

    n = max(1, len(cols))
    cw = (W - pad * 2) / n
    y = top
    rrect(d, (pad - 8, y - 4, W - pad + 8, y + rh), 10, fill=th["panel"])
    for i, c in enumerate(cols):
        d.text((pad + cw * i + 10, y + 13), fit_text(d, str(c), font(21), cw - 20), font=font(21), fill=th["accent"])
    y += rh
    for ri, row in enumerate(rows):
        if ri % 2 == 0:
            rrect(d, (pad - 8, y - 2, W - pad + 8, y + rh - 2), 8, fill=th["panel"])
        for i, cell in enumerate(row[:n]):
            d.text((pad + cw * i + 10, y + 13), fit_text(d, str(cell), font(20), cw - 20), font=font(20), fill=th["fg"])
        d.line((pad, y + rh, W - pad, y + rh), fill=th["line"])
        y += rh
    return img


# ───────────────────────── badge ─────────────────────────
def draw_badge(spec, th):
    text = spec.get("text", "OK")
    bg = spec.get("bg")
    fg = spec.get("fg")
    fs = spec.get("size", 26)
    pad = spec.get("pad", 18)
    f = font(fs)
    tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    w = tw(tmp, text, f) + pad * 2
    h = fs + pad * 1.3
    img = Image.new("RGB", (int(w), int(h)), th["bg"])
    d = ImageDraw.Draw(img)
    col = tuple(bg) if bg else th["panel"]
    rrect(d, (0, 0, w - 1, h - 1), int(h / 2), fill=col)
    d.text(((w - tw(d, text, f)) / 2, (h - fs) / 2 - 3), text, font=f, fill=tuple(fg) if fg else th["accent"])
    return img


DISPATCH = {
    "card": draw_card, "chart": draw_chart, "flow": draw_flow,
    "cover": draw_cover, "table": draw_table, "badge": draw_badge,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?", help="spec json 路径，或 - 表示 stdin")
    ap.add_argument("--out", "-o", default=None)
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    if a.list:
        print("type: card | chart(kind=bar|hbar|line|donut) | flow | cover | table | badge")
        print("\ncard  : {title,subtitle,items:[{label,value,tone}],footer,theme,w,h}")
        print("chart : {kind,categories,series:[{name,values}],unit,title,caption,theme,w,h}")
        print("flow  : {title,nodes:[{id,label,tone}],edges:[{from,to,label}],cols,boxW,boxH,theme}")
        print("cover : {title,subtitle,w,h,seed,colors:[bg,c1,c2],blur,grain}")
        print("table : {title,columns,rows,rowH,theme}")
        print("badge : {text,size,pad,bg,fg}")
        print("\ntone: accent | accent2 | warn | bad | muted")
        return

    raw = sys.stdin.read() if a.spec in (None, "-") else open(a.spec, encoding="utf-8").read()
    spec = json.loads(raw)
    kind = spec.get("type", "card")
    if kind not in DISPATCH:
        raise SystemExit(f"未知 type: {kind}（可选 {', '.join(DISPATCH)}）")

    th = theme(spec.get("theme", "dark"))
    img = DISPATCH[kind](spec, th)
    if a.scale != 1.0:
        img = img.resize((int(img.width * a.scale), int(img.height * a.scale)), Image.LANCZOS)

    out = a.out or spec.get("out") or "out.png"
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    img.save(out)
    print(f"{out} {img.width}x{img.height}")


if __name__ == "__main__":
    main()

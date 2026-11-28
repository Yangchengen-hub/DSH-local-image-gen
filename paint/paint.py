#!/usr/bin/env python3
"""
paint v2 — 让任何语言模型都能画出插画的渲染引擎（六场景版）。

核心设计
--------
模型不会画画没关系，它只需要「做选择」：
    画什么场景、什么氛围、光从哪来、主体放哪、要不要水/建筑/星。

引擎负责全部专业执行：
    分层绘制 · 大气透视 · 体积光照 · 材质 · 倒影 · 颗粒 · 暗角 · 调色

六个场景共享同一套底层模块（天空/光晕/云/山脊/剪影/水面/树/颗粒），
所以任何模型只要记住「说清场景+情绪+光就行」。

用法
----
  python3 paint.py --list
  echo '{"scene":"seascape","mood":"dusk"}' | python3 paint.py - -o out.png
  python3 paint.py spec.json -o out.png
"""
import sys, os, json, math, argparse

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

FONT = next((p for p in ["/system/fonts/HONORSansVFCN.ttf",
                         "/system/fonts/DroidSansChinese.ttf",
                         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
             if os.path.exists(p)), "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")

# ══════════════════════════ 配色 ══════════════════════════
# 每套按视觉层次组织：天空三段、光源、三层景物（大气透视）、水面、点缀。
PALETTES = {
    "dusk":    {"sky_top": (30, 20, 50),  "sky_mid": (146, 70, 88),  "sky_bot": (255, 160, 84),
                "sun": (255, 232, 176), "halo": (255, 148, 78),
                "far": (142, 112, 140), "mid": (78, 56, 84), "near": (22, 14, 24),
                "water": (46, 32, 60), "water_lit": (255, 176, 124), "accent": (255, 208, 150)},
    "dawn":    {"sky_top": (52, 76, 118), "sky_mid": (152, 170, 200), "sky_bot": (252, 214, 198),
                "sun": (255, 250, 238), "halo": (255, 218, 192),
                "far": (170, 186, 204), "mid": (114, 132, 158), "near": (46, 56, 76),
                "water": (118, 140, 162), "water_lit": (255, 228, 210), "accent": (255, 242, 222)},
    "night":   {"sky_top": (6, 10, 26),   "sky_mid": (16, 26, 54),   "sky_bot": (50, 70, 104),
                "sun": (232, 240, 255), "halo": (128, 158, 212),
                "far": (40, 54, 84), "mid": (22, 32, 54), "near": (8, 12, 22),
                "water": (14, 22, 42), "water_lit": (170, 198, 238), "accent": (214, 232, 255)},
    "forest":  {"sky_top": (88, 116, 98), "sky_mid": (146, 172, 138), "sky_bot": (204, 218, 182),
                "sun": (246, 250, 220), "halo": (206, 226, 170),
                "far": (128, 154, 126), "mid": (72, 104, 76), "near": (20, 40, 28),
                "water": (76, 106, 88), "water_lit": (200, 222, 184), "accent": (212, 232, 170)},
    "ember":   {"sky_top": (20, 8, 10),   "sky_mid": (90, 26, 20),   "sky_bot": (232, 92, 36),
                "sun": (255, 228, 164), "halo": (255, 116, 34),
                "far": (108, 40, 34), "mid": (58, 20, 18), "near": (14, 6, 8),
                "water": (54, 18, 14), "water_lit": (255, 154, 70), "accent": (255, 184, 96)},
    "ice":     {"sky_top": (40, 72, 104), "sky_mid": (128, 170, 198), "sky_bot": (228, 242, 250),
                "sun": (255, 255, 255), "halo": (208, 236, 250),
                "far": (178, 204, 222), "mid": (122, 154, 180), "near": (48, 70, 94),
                "water": (154, 190, 210), "water_lit": (244, 254, 255), "accent": (236, 250, 255)},
    "sakura":  {"sky_top": (78, 56, 98),  "sky_mid": (200, 146, 172), "sky_bot": (252, 222, 228),
                "sun": (255, 248, 244), "halo": (255, 210, 220),
                "far": (192, 152, 178), "mid": (142, 102, 132), "near": (64, 42, 64),
                "water": (176, 144, 174), "water_lit": (252, 226, 236), "accent": (255, 220, 232)},
    "cosmos":  {"sky_top": (4, 4, 14),    "sky_mid": (14, 12, 40),   "sky_bot": (44, 30, 76),
                "sun": (255, 240, 210), "halo": (150, 120, 255),
                "far": (58, 46, 102), "mid": (34, 26, 66), "near": (10, 8, 22),
                "water": (18, 14, 40), "water_lit": (190, 170, 255), "accent": (210, 196, 255)},
}


def lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def vgrad(w, h, stops, power=1.0):
    if h <= 0:
        return Image.new("RGB", (max(1, w), 1))
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    stops = sorted(stops, key=lambda s: s[0])
    for y in range(h):
        t = (y / max(1, h - 1)) ** power
        lo, hi = stops[0], stops[-1]
        for i in range(len(stops) - 1):
            if stops[i][0] <= t <= stops[i + 1][0]:
                lo, hi = stops[i], stops[i + 1]
                break
        d.line([(0, y), (w, y)], fill=lerp(lo[1], hi[1], (t - lo[0]) / max(1e-6, hi[0] - lo[0])))
    return img


def radial_a(w, h, cx, cy, radius, power=2.2):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dd = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(1.0, radius)
    return np.clip(1.0 - dd, 0, 1) ** power


def value_noise(w, h, seed, scale=3.0, octaves=5):
    rng = np.random.default_rng(seed)
    out = np.zeros((h, w), dtype=np.float32)
    amp, freq, norm = 1.0, scale, 0.0
    for _ in range(octaves):
        gy = max(2, int(freq))
        gx = max(2, int(freq * w / max(1, h)))
        grid = rng.random((gy + 1, gx + 1)).astype(np.float32)
        out += np.array(Image.fromarray((grid * 255).astype(np.uint8))
                        .resize((w, h), Image.BICUBIC), dtype=np.float32) / 255.0 * amp
        norm += amp
        amp *= 0.5
        freq *= 2.0
    out /= norm
    return (out - out.min()) / (out.max() - out.min() + 1e-9)


def smooth1d(a, k):
    if k < 3:
        return a
    k = int(k) | 1
    out = np.convolve(a, np.ones(k) / k, mode="same")
    e = k // 2
    out[:e] = out[e]
    out[-e:] = out[-e - 1]
    return out


def ridge(w, seed, octaves=5, scale=3.0, smooth=0.02, peak=1.3, rough=0.0):
    hh = max(48, w // 3)
    prof = value_noise(w, hh, seed, scale=scale, octaves=octaves).mean(axis=0)
    prof = (prof - prof.min()) / (prof.max() - prof.min() + 1e-9)
    prof = prof ** peak
    if rough > 0:
        hi = value_noise(w, max(16, w // 8), seed + 303, scale=scale * 4, octaves=3).mean(axis=0)
        prof = prof + (hi - 0.5) * rough
    return np.clip(smooth1d(prof, max(3, int(w * smooth))), 0, 1)


def fill_below(img, ys, color, alpha=255, bottom=None):
    W, H = img.size
    bottom = H if bottom is None else bottom
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pts = [(float(x), float(y)) for x, y in enumerate(ys)] + [(float(W), float(bottom)), (0.0, float(bottom))]
    d.polygon(pts, fill=tuple(color) + (alpha,))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def shade_below(img, ys, seed, color_a, color_b, scale=6.0, strength=0.5, alpha=255):
    W, H = img.size
    nf = value_noise(W, H, seed, scale=scale, octaves=5)
    top = float(np.min(ys))
    yy = np.mgrid[0:H, 0:W][0].astype(np.float32)
    vert = np.clip(1.0 - (yy - top) / max(1.0, H - top), 0.25, 1.0)
    k = (nf * strength + (1 - strength) * 0.5) * vert
    ca, cb = np.array(color_a, dtype=np.float32), np.array(color_b, dtype=np.float32)
    rgb = ca[None, None, :] * (1 - k[..., None]) + cb[None, None, :] * k[..., None]
    # 必须在同一个 Image 上创建 Draw 并保留引用，
    # ImageDraw.Draw(Image.fromarray(mask)) 画的是临时对象，mask 永远全 0。
    mask_img = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask_img)
    md.polygon([(float(x), float(y)) for x, y in enumerate(ys)] + [(float(W), float(H)), (0.0, float(H))],
               fill=255)
    mask_img = mask_img.filter(ImageFilter.GaussianBlur(0.8))
    if alpha < 255:
        mask_img = mask_img.point(lambda v: int(v * alpha / 255))
    out = img.copy()
    out.paste(Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)), (0, 0), mask_img)
    return out


def tree_silhouette(img, x, base_y, height, color, seed, spread=1.0):
    W, H = img.size
    rng = np.random.default_rng(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = tuple(color) + (255,)
    tw = max(1.5, height * 0.035)
    d.polygon([(x - tw, base_y), (x + tw, base_y),
               (x + tw * 0.5, base_y - height * 0.45), (x - tw * 0.5, base_y - height * 0.45)], fill=c)
    for br in range(3):
        ang = (-0.9 + br * 0.9) * spread
        d.line([(x, base_y - height * 0.35),
                (x + math.sin(ang) * height * 0.18, base_y - height * (0.42 + br * 0.13))],
               fill=c, width=max(1, int(height * 0.022)))
    n = 9
    for i in range(n):
        t = i / (n - 1)
        cy = base_y - height * (0.48 + t * 0.52)
        cx = x + rng.uniform(-1, 1) * height * 0.11 * spread * (1 - t * 0.6)
        rx = height * (0.19 - t * 0.13) * rng.uniform(0.7, 1.2) * spread
        ry = rx * rng.uniform(0.8, 1.2)
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=c)
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def grain(img, seed, amount=3.6, size=1.5):
    rng = np.random.default_rng(seed)
    arr = np.array(img, dtype=np.float32)
    h, w = arr.shape[:2]
    if size != 1.0:
        sh, sw = max(2, int(h / size)), max(2, int(w / size))
        small = rng.normal(0, amount, (sh, sw)).astype(np.float32)
        g = np.array(Image.fromarray(np.clip((small + 64) * 2, 0, 255).astype(np.uint8))
                     .resize((w, h), Image.BILINEAR), dtype=np.float32) / 2.0 - 64
        g = g[..., None]
    else:
        g = rng.normal(0, amount, (h, w, 1)).astype(np.float32)
    return Image.fromarray(np.clip(arr + g, 0, 255).astype(np.uint8))


def vignette(img, strength=0.32):
    w, h = img.size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.sqrt(((xx / w - 0.5) * 2) ** 2 + ((yy / h - 0.5) * 2) ** 2) / 1.414
    return Image.fromarray(np.clip(np.array(img, dtype=np.float32)
                                   * (1.0 - np.clip(r, 0, 1) ** 2.0 * strength)[..., None],
                                   0, 255).astype(np.uint8))


def grade(img, lift=(0, 0, 0), gamma=1.0, sat=1.0, contrast=1.0):
    arr = np.array(img, dtype=np.float32) / 255.0
    arr = np.clip(arr + np.array(lift, dtype=np.float32) / 255.0, 0, 1)
    arr = np.power(arr, 1.0 / max(1e-6, gamma))
    lum = arr @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    arr = lum[..., None] + (arr - lum[..., None]) * sat
    arr = np.clip((arr - 0.5) * contrast + 0.5, 0, 1)
    return Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8))


def finish(img, seed, lift=(4, 1, 4), sat=1.10, contrast=1.08, vig=0.32, gr=3.6):
    img = grade(img, lift=lift, gamma=1.03, sat=sat, contrast=contrast)
    img = vignette(img, vig)
    return grain(img, seed + 5, amount=gr, size=1.5)


def sky_frame(W, H, P, horizon_frac, sun_x, sun_y, sun_r, cloud_amt=1.0, seed=7, t=0.0):
    """通用天空：三段渐变 + 三层光晕 + 可选云。返回 numpy 数组。"""
    hy = horizon_frac
    base = vgrad(W, H, [(0.0, P["sky_top"]), (hy * 0.52, P["sky_mid"]),
                        (hy * 0.85, lerp(P["sky_mid"], P["sky_bot"], 0.70)),
                        (hy, P["sky_bot"])], power=1.20)
    arr = np.array(base, dtype=np.float32)
    # 光晕随 t 轻微呼吸，视频里天空会「活」起来
    breathe = 1.0 + 0.06 * math.sin(t * math.tau)
    for rad, col, s, pw in ((sun_r * 15, P["halo"], 0.18 * breathe, 2.8),
                            (sun_r * 5.0, P["halo"], 0.32 * breathe, 2.0),
                            (sun_r * 2.0, P["sun"], 0.52 * breathe, 1.5)):
        arr = arr + radial_a(W, H, sun_x, sun_y, rad, pw)[..., None] * np.array(col, np.float32) * s
    arr = arr + radial_a(W, H, sun_x, sun_y, sun_r, 14.0)[..., None] * np.array(P["sun"], np.float32) * 1.2
    if cloud_amt > 0:
        gyy = np.mgrid[0:H, 0:W][0].astype(np.float32) / H
        for k, (sc, thr, amt, al) in enumerate(((1.9, 0.60, 2.0, 0.20), (3.6, 0.65, 2.8, 0.30))):
            # 云漂移不能用 np.roll —— 它把左边缘搬到右边，会留下一条竖直接缝
            # （视频里表现为一块矩形色差）。改成生成 2 倍宽的噪声再滑动取样。
            W2 = W * 2
            nf2 = value_noise(W2, H, seed + 13 + k * 17, scale=sc, octaves=6)
            shift = int(t * W2 * (0.10 + 0.06 * k)) % (W2 - W)
            nf = nf2[:, shift:shift + W]
            band = np.exp(-((gyy - hy * 0.50) ** 2) / (0.080 - k * 0.026))
            arr = arr + (np.clip((nf - thr) * amt, 0, 1) * band * al * cloud_amt)[..., None] \
                * np.array(lerp(P["accent"], P["sky_bot"], 0.30), np.float32)
    return arr

# ══════════════════════════ 场景 1：风景 ══════════════════════════
def scene_landscape(spec, t=0.0):
    P = PALETTES[spec.get("mood", "dusk")]
    W, H = int(spec.get("w", 1000)), int(spec.get("h", 1330))
    seed = int(spec.get("seed", 7))
    rng = np.random.default_rng(seed)
    horizon = float(spec.get("horizon", 0.60)) * H
    sun_x, sun_y = float(spec.get("sunX", 0.66)) * W, float(spec.get("sunY", 0.27)) * H
    sun_r = float(spec.get("sunR", 0.030)) * min(W, H)
    has_water = bool(spec.get("water", True))
    water_y = int(horizon + H * 0.03) if has_water else H

    arr = sky_frame(W, H, P, horizon / H, sun_x, sun_y, sun_r, 1.0, seed, t)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    layers = int(spec.get("mountainLayers", 3))
    mh = float(spec.get("mountainHeight", 1.0))
    for i in range(layers):
        f = i / max(1, layers - 1)
        by = horizon - H * 0.004 + f * (H * 0.030)
        hh = H * (0.230 - 0.050 * f) * mh
        yr = ridge(W, seed + 21 + i * 9, octaves=5, scale=2.4 + i * 0.9,
                   smooth=0.022 + 0.006 * i, peak=1.20, rough=0.035)
        ys = by - yr * hh
        cd = lerp(lerp(P["far"], P["mid"], f), P["sky_bot"], 0.14 * (1 - f))
        img = shade_below(img, ys, seed + 40 + i, cd, lerp(cd, P["sun"], 0.09),
                          scale=5.0 - i * 1.0, strength=0.38)

    if spec.get("trees", True):
        yr = ridge(W, seed + 91, octaves=4, scale=7.0, smooth=0.010, peak=1.7, rough=0.05)
        ys = (horizon + H * 0.008) - yr * H * 0.030
        img = shade_below(img, ys, seed + 77, lerp(P["near"], P["mid"], 0.30),
                          lerp(P["near"], P["mid"], 0.05), scale=12.0, strength=0.5)
        for k in range(int(spec.get("treeCount", 4))):
            img = tree_silhouette(img, rng.uniform(0.04, 0.96) * W, horizon + H * 0.012,
                                  rng.uniform(0.040, 0.085) * H,
                                  lerp(P["near"], (0, 0, 0), 0.18), seed + 200 + k)

    if has_water and water_y < H:
        img = add_water(img, P, water_y, sun_x, sun_r, seed, refl=True, t=t)

    if spec.get("foreground", True):
        yr = ridge(W, seed + 55, octaves=3, scale=2.0, smooth=0.050, peak=1.0)
        img = shade_below(img, (H * 1.03) - yr * H * 0.070, seed + 61,
                          lerp(P["near"], (0, 0, 0), 0.32), lerp(P["near"], (0, 0, 0), 0.05),
                          scale=9.0, strength=0.4)

    return finish(img, seed)


def add_water(img, P, water_y, sun_x, sun_r, seed, refl=True, calm=1.0, t=0.0):
    """通用水面：渐变 + 日影倒影 + 波纹。"""
    W, H = img.size
    Hw = H - water_y
    if Hw <= 2:
        return img
    wpart = vgrad(W, Hw, [(0.0, lerp(P["water"], P["sky_bot"], 0.40)),
                          (0.20, lerp(P["water"], P["sky_bot"], 0.16)),
                          (1.0, P["water"])], power=0.75)
    img.paste(wpart, (0, water_y))
    yy, xx = np.mgrid[0:Hw, 0:W].astype(np.float32)
    ty = yy / max(1.0, Hw - 1)
    cur = np.array(img.crop((0, water_y, W, H)), dtype=np.float32)
    if refl:
        width = sun_r * (0.45 + ty * 1.9)
        jit = np.sin(yy * 0.25 + xx * 0.012 + t * 6.0) * sun_r * 0.28 * ty
        ra = np.exp(-(((xx - sun_x - jit) / np.maximum(2.0, width)) ** 2) * 1.9) * (0.42 - ty * 0.26)
        # 倒影在水面会散射：沿 x 做一次移动平均，
        # 否则每一行的宽度差异会显出横向条纹（像扫描线）。
        k = max(3, W // 90) | 1
        ra = np.apply_along_axis(lambda r: np.convolve(r, np.ones(k) / k, mode="same"), 1, ra)
        ra *= (0.5 + 0.5 * value_noise(W, Hw, seed + 41, scale=30, octaves=3))
        cur = cur + ra[..., None] * np.array(P["water_lit"], dtype=np.float32) * 1.05
    hw4 = max(16, Hw // 4)
    nw2 = value_noise(W, hw4 * 2, seed + 37, scale=24 / max(0.3, calm), octaves=4)
    sh = int(t * hw4) % hw4 if t else 0
    nw = nw2[sh:sh + hw4]
    nw = np.array(Image.fromarray((nw * 255).astype(np.uint8)).resize((W, Hw), Image.BILINEAR),
                  dtype=np.float32) / 255.0
    cur = cur * (0.95 + 0.12 * nw[..., None] * calm)
    img.paste(Image.fromarray(np.clip(cur, 0, 255).astype(np.uint8)), (0, water_y))
    return img


# ══════════════════════════ 场景 2：海景 ══════════════════════════
def scene_seascape(spec, t=0.0):
    """海景：低地平线、大片海面、礁石、可选灯塔。"""
    P = PALETTES[spec.get("mood", "dusk")]
    W, H = int(spec.get("w", 1000)), int(spec.get("h", 1330))
    seed = int(spec.get("seed", 11))
    rng = np.random.default_rng(seed)
    horizon = float(spec.get("horizon", 0.46)) * H
    sun_x, sun_y = float(spec.get("sunX", 0.50)) * W, float(spec.get("sunY", 0.30)) * H
    sun_r = float(spec.get("sunR", 0.036)) * min(W, H)

    arr = sky_frame(W, H, P, horizon / H, sun_x, sun_y, sun_r, 1.2, seed, t)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    # 远处的低岛
    yr = ridge(W, seed + 71, octaves=3, scale=3.5, smooth=0.045, peak=1.0)
    ys = horizon - yr * H * 0.020
    img = shade_below(img, ys, seed + 72, lerp(P["far"], P["mid"], 0.35),
                      lerp(P["far"], P["sky_bot"], 0.12), scale=9.0, strength=0.3)

    # 海面
    img = add_water(img, P, int(horizon), sun_x, sun_r, seed, refl=True, calm=1.5, t=t)

    # 礁石剪影（前景偏下）
    if spec.get("rocks", True):
        for k in range(int(spec.get("rockCount", 3))):
            cx = rng.uniform(0.06, 0.94) * W
            cw = rng.uniform(0.028, 0.070) * W
            ch = rng.uniform(0.035, 0.085) * H
            base = H * rng.uniform(0.86, 0.98)
            n = 9
            pts = []
            for i in range(n + 1):
                a = math.pi * i / n
                rr = 1.0 + rng.uniform(-0.18, 0.18)
                pts.append((cx - math.cos(a) * cw * rr, base - math.sin(a) * ch * rr))
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(layer).polygon(pts + [(cx + cw, H), (cx - cw, H)],
                                          fill=tuple(lerp(P["near"], (0, 0, 0), 0.2)) + (255,))
            img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")

    # 灯塔
    if spec.get("lighthouse", True):
        lx = float(spec.get("lightX", 0.18)) * W
        lh = H * 0.15
        lbase = H * 0.965
        d = ImageDraw.Draw(img)
        col = lerp(P["near"], (0, 0, 0), 0.35)
        # 底座礁石：否则塔身会像浮在水面上
        d.polygon([(lx - W * 0.052, lbase), (lx + W * 0.052, lbase),
                   (lx + W * 0.030, lbase - H * 0.030), (lx - W * 0.030, lbase - H * 0.030)], fill=col)
        d.polygon([(lx - W * 0.016, lbase - H * 0.022), (lx + W * 0.016, lbase - H * 0.022),
                   (lx + W * 0.009, lbase - lh), (lx - W * 0.009, lbase - lh)], fill=col)
        d.rectangle([lx - W * 0.013, lbase - lh - H * 0.022,
                     lx + W * 0.013, lbase - lh], fill=col)
        # 灯与光柱
        arr2 = np.array(img, dtype=np.float32)
        arr2 = arr2 + radial_a(W, H, lx, lbase - lh - H * 0.011, W * 0.075, 2.4)[..., None] \
            * np.array(P["sun"], np.float32) * 0.9
        img = Image.fromarray(np.clip(arr2, 0, 255).astype(np.uint8))

    if spec.get("foreground", True):
        yr = ridge(W, seed + 55, octaves=3, scale=2.4, smooth=0.045, peak=1.0)
        img = shade_below(img, (H * 1.05) - yr * H * 0.060, seed + 62,
                          lerp(P["near"], (0, 0, 0), 0.40), lerp(P["near"], (0, 0, 0), 0.10),
                          scale=8.0, strength=0.35)

    return finish(img, seed, lift=(4, 2, 4), sat=1.12, contrast=1.10)


# ══════════════════════════ 场景 3：城市 ══════════════════════════
def scene_cityscape(spec, t=0.0):
    """城市天际线：建筑剪影 + 窗光 + 雾层。"""
    P = PALETTES[spec.get("mood", "night")]
    W, H = int(spec.get("w", 1000)), int(spec.get("h", 1330))
    seed = int(spec.get("seed", 5))
    rng = np.random.default_rng(seed)
    horizon = float(spec.get("horizon", 0.72)) * H
    sun_x, sun_y = float(spec.get("sunX", 0.72)) * W, float(spec.get("sunY", 0.22)) * H
    sun_r = float(spec.get("sunR", 0.028)) * min(W, H)

    arr = sky_frame(W, H, P, horizon / H, sun_x, sun_y, sun_r, 0.7, seed, t)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    # 三层建筑：远层矮而淡，近层高而深
    nlayer = int(spec.get("layers", 3))
    for li in range(nlayer):
        f = li / max(1, nlayer - 1)
        col = lerp(lerp(P["far"], P["mid"], f), P["near"], 0.5 * f)
        base = horizon + f * H * 0.02
        d = ImageDraw.Draw(img)
        x = -W * 0.05
        while x < W * 1.05:
            bw = rng.uniform(0.035, 0.095) * W * (1 - f * 0.25)
            bh = rng.uniform(0.05, 0.26) * H * (0.55 + f * 0.85)
            top = base - bh
            d.rectangle([x, top, x + bw, base], fill=col)
            # 顶上的小结构
            if rng.random() < 0.35:
                d.rectangle([x + bw * 0.35, top - bh * 0.10, x + bw * 0.65, top], fill=col)
            # 窗光
            if li >= nlayer - 2 and spec.get("windows", True):
                cols = max(2, int(bw / (W * 0.012)))
                rows = max(3, int(bh / (H * 0.022)))
                for cx_ in range(cols):
                    for ry in range(rows):
                        if rng.random() > 0.42:
                            continue
                        wx = x + bw * (cx_ + 0.5) / cols
                        wy = top + bh * (ry + 0.5) / rows
                        ww = max(1.0, bw / cols * 0.32)
                        wh = max(1.0, bh / rows * 0.34)
                        lit = lerp(P["accent"], P["sun"], rng.uniform(0, 0.5))
                        d.rectangle([wx - ww, wy - wh, wx + ww, wy + wh], fill=lit)
            x += bw + rng.uniform(0.002, 0.012) * W

    # 城市雾：地平线附近的横向雾带
    fog = np.exp(-((np.mgrid[0:H, 0:W][0] / H - horizon / H) ** 2) / 0.0026)
    arr2 = np.array(img, dtype=np.float32)
    arr2 = arr2 * (1 - fog[..., None] * 0.30) + np.array(P["sky_bot"], np.float32) * fog[..., None] * 0.30
    img = Image.fromarray(np.clip(arr2, 0, 255).astype(np.uint8))

    if spec.get("water", True):
        img = add_water(img, P, int(horizon + H * 0.02), sun_x, sun_r, seed, refl=True, calm=0.6, t=t)

    return finish(img, seed, lift=(2, 2, 8), sat=1.14, contrast=1.12, vig=0.36)


# ══════════════════════════ 场景 4：沙漠 ══════════════════════════
def scene_desert(spec, t=0.0):
    """沙漠：层叠沙丘 + 仙人掌 + 烈日。"""
    P = PALETTES[spec.get("mood", "ember")]
    W, H = int(spec.get("w", 1000)), int(spec.get("h", 1330))
    seed = int(spec.get("seed", 3))
    rng = np.random.default_rng(seed)
    horizon = float(spec.get("horizon", 0.58)) * H
    sun_x, sun_y = float(spec.get("sunX", 0.30)) * W, float(spec.get("sunY", 0.24)) * H
    sun_r = float(spec.get("sunR", 0.034)) * min(W, H)

    arr = sky_frame(W, H, P, horizon / H, sun_x, sun_y, sun_r, 0.5, seed, t)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    # 沙丘：多层平滑曲线，受光面亮、背光面暗
    nlayer = int(spec.get("layers", 4))
    for i in range(nlayer):
        f = i / max(1, nlayer - 1)
        base = horizon + (H - horizon) * (0.10 + f * 0.30)
        hh = (H - horizon) * (0.22 - f * 0.10)
        yr = ridge(W, seed + 33 + i * 11, octaves=3, scale=1.6 + i * 0.5,
                   smooth=0.055, peak=1.0, rough=0.012)
        ys = base - yr * hh
        cd = lerp(lerp(P["far"], P["mid"], f), P["near"], 0.15 * f)
        img = shade_below(img, ys, seed + 50 + i, lerp(cd, P["sun"], 0.10), cd,
                          scale=2.6, strength=0.62)

    # 仙人掌 / 岩石剪影
    for k in range(int(spec.get("cacti", 3))):
        cx = rng.uniform(0.10, 0.90) * W
        ch = rng.uniform(0.10, 0.20) * H
        base = H * rng.uniform(0.82, 0.95)
        d = ImageDraw.Draw(img)
        col = lerp(P["near"], (0, 0, 0), 0.30)
        ww = ch * 0.12
        lw = max(2, int(ww * 1.6))
        # 主干
        d.line([(cx, base), (cx, base - ch)], fill=col, width=lw)
        # 左臂：横出一段再向上弯
        ay1 = base - ch * 0.46
        d.line([(cx - ww * 0.4, ay1), (cx - ww * 2.4, ay1)], fill=col, width=lw)
        d.line([(cx - ww * 2.4, ay1), (cx - ww * 2.4, ay1 - ch * 0.30)], fill=col, width=lw)
        # 右臂
        ay2 = base - ch * 0.62
        d.line([(cx + ww * 0.4, ay2), (cx + ww * 2.2, ay2)], fill=col, width=lw)
        d.line([(cx + ww * 2.2, ay2), (cx + ww * 2.2, ay2 - ch * 0.26)], fill=col, width=lw)

    # 热浪：地平线上方轻微的横向扰动
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    heat = np.sin(yy * 0.35 + np.sin(xx * 0.02) * 2.0) * \
        np.exp(-((yy / H - horizon / H) ** 2) / 0.006) * 0.5
    arr2 = np.array(img, dtype=np.float32) + heat[..., None] * np.array(P["accent"], np.float32) * 0.10
    img = Image.fromarray(np.clip(arr2, 0, 255).astype(np.uint8))

    return finish(img, seed, lift=(8, 2, 0), sat=1.14, contrast=1.10)

# ══════════════════════════ 场景 5：宇宙 ══════════════════════════
def scene_space(spec, t=0.0):
    """宇宙：星野 + 星云 + 行星（可带环）+ 流星。"""
    P = PALETTES[spec.get("mood", "cosmos")]
    W, H = int(spec.get("w", 1000)), int(spec.get("h", 1330))
    seed = int(spec.get("seed", 9))
    rng = np.random.default_rng(seed)

    # 深空底色
    arr = np.array(vgrad(W, H, [(0.0, P["sky_top"]), (0.55, P["sky_mid"]), (1.0, le := P["near"])],
                         power=1.1), dtype=np.float32)

    # 星云：两层噪声，颜色分离（紫 + 青）
    for k, (scale, col, amt) in enumerate(((2.2, P["halo"], 0.55), (4.5, P["accent"], 0.35))):
        nf = value_noise(W, H, seed + 11 + k * 23, scale=scale, octaves=6)
        neb = np.clip((nf - 0.48) * 2.4, 0, 1) ** 1.6
        arr = arr + neb[..., None] * np.array(col, np.float32) * amt

    # 星点：大小与亮度分三级，避免全是同尺寸圆点
    nstar = int(spec.get("stars", 900))
    for tier, (cnt, rmin, rmax, bright) in enumerate(((int(nstar * 0.7), 0.6, 1.2, 0.35),
                                                      (int(nstar * 0.25), 1.2, 2.0, 0.65),
                                                      (int(nstar * 0.05), 2.0, 3.4, 1.0))):
        for _si in range(max(1, cnt)):
            sx, sy = int(rng.integers(0, W)), int(rng.integers(0, H))
            r = rng.uniform(rmin, rmax)
            b = bright * rng.uniform(0.6, 1.0)
            tw = 1.0 + 0.35 * math.sin(t * math.tau * 2.0 + _si * 1.7)
            a = radial_a(W, H, sx, sy, r * 3.2, 3.0) * b * tw
            arr = arr + a[..., None] * np.array([255, 250, 240], np.float32) * 0.9

    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    # 行星（可选环）
    if spec.get("planet", True):
        pr = float(spec.get("planetR", 0.16)) * min(W, H)
        px = float(spec.get("planetX", 0.68)) * W
        py = float(spec.get("planetY", 0.62)) * H
        col_a = np.array(P["far"], np.float32)
        col_b = np.array(P["mid"], np.float32)
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        dd = ((xx - px) ** 2 + (yy - py) ** 2)
        inside = dd < pr * pr

        # 环要分前后画，否则会像「穿过」星球。
        # 顺序：整圈环 → 行星 → 环的前半（y>py），这样后半被挡住、前半压在前景。
        ring_lay = None
        if spec.get("ring", True):
            ring_lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            rd = ImageDraw.Draw(ring_lay)
            rw, rh = pr * 2.0, pr * 0.55
            for k in range(6):
                f = k / 5.0
                rd.ellipse([px - rw * (0.92 + f * 0.42), py - rh * (0.92 + f * 0.42),
                            px + rw * (0.92 + f * 0.42), py + rh * (0.92 + f * 0.42)],
                           outline=tuple(int(c) for c in P["water_lit"]) + (int(80 - f * 50),),
                           width=max(1, int(pr * 0.045)))
            img = Image.alpha_composite(img.convert("RGBA"), ring_lay).convert("RGB")

        # 行星本体
        nz = np.sqrt(np.clip(1 - dd / (pr * pr), 0, 1))
        shade = 0.18 + 0.95 * np.clip(nz, 0, 1) ** 0.7
        tilt = np.clip(0.55 - (xx - px) / (pr * 2.2), 0, 1)
        pcol = col_a[None, None, :] * (1 - tilt[..., None]) + col_b[None, None, :] * tilt[..., None]
        parr = np.array(img, dtype=np.float32)
        parr = np.where(inside[..., None], pcol * shade[..., None] * 1.5, parr)
        rim = np.exp(-((np.sqrt(dd) - pr) ** 2) / (pr * 0.045) ** 2)
        parr = parr + rim[..., None] * np.array(P["water_lit"], np.float32) * 0.55
        img = Image.fromarray(np.clip(parr, 0, 255).astype(np.uint8))

        # 环的前半：复制一份、只保留 y>py 的部分，压到行星前面
        if ring_lay is not None:
            front = ring_lay.copy()
            fm = np.array(front)
            fm[:int(py), :, 3] = 0
            front = Image.fromarray(fm)
            img = Image.alpha_composite(img.convert("RGBA"), front).convert("RGB")

    # 流星
    for _ in range(int(spec.get("meteors", 2))):
        d = ImageDraw.Draw(img, "RGBA")
        mx, my = rng.uniform(0.1, 0.9) * W, (rng.uniform(0.05, 0.45) + t * 0.5) % 1.0 * H
        ln = rng.uniform(0.10, 0.22) * H
        ang = math.radians(rng.uniform(200, 250))
        d.line([(mx, my), (mx + math.cos(ang) * ln, my + math.sin(ang) * ln)],
               fill=tuple(int(c) for c in P["accent"]) + (150,), width=2)
        d.line([(mx, my), (mx + math.cos(ang) * ln * 0.35, my + math.sin(ang) * ln * 0.35)],
               fill=(255, 255, 255, 220), width=2)

    return finish(img, seed, lift=(4, 0, 10), sat=1.08, contrast=1.10, vig=0.40)


# ══════════════════════════ 场景 6：森林 ══════════════════════════
def scene_forest(spec, t=0.0):
    """森林：多层树 + 光柱 + 雾 + 小径。"""
    P = PALETTES[spec.get("mood", "forest")]
    W, H = int(spec.get("w", 1000)), int(spec.get("h", 1330))
    seed = int(spec.get("seed", 13))
    rng = np.random.default_rng(seed)
    horizon = float(spec.get("horizon", 0.62)) * H
    sun_x, sun_y = float(spec.get("sunX", 0.62)) * W, float(spec.get("sunY", 0.22)) * H
    sun_r = float(spec.get("sunR", 0.040)) * min(W, H)

    arr = sky_frame(W, H, P, horizon / H, sun_x, sun_y, sun_r, 0.4, seed, t)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    # 远层树林：密集的细高剪影
    nl = int(spec.get("layers", 3))
    for li in range(nl):
        f = li / max(1, nl - 1)
        col = lerp(lerp(P["far"], P["mid"], f), P["near"], 0.35 * f)
        base = H * (0.66 + f * 0.16)
        top_var = 0.10 + f * 0.10
        d = ImageDraw.Draw(img)
        x = -W * 0.02
        while x < W * 1.02:
            tw = rng.uniform(0.008, 0.020) * W * (1 + f * 0.6)
            th = rng.uniform(top_var * 0.6, top_var * 1.4) * H * (1 + f * 0.35)
            lean = rng.uniform(-0.02, 0.02) * W
            d.polygon([(x, base), (x + tw * 2, base),
                       (x + tw + lean, base - th), (x + tw * 0.4 + lean, base - th * 0.98)],
                      fill=col)
            x += tw * rng.uniform(1.6, 3.2)

    # 地面
    yr = ridge(W, seed + 44, octaves=3, scale=2.2, smooth=0.05, peak=1.0)
    img = shade_below(img, (H * 1.06) - yr * H * 0.09, seed + 45,
                      lerp(P["near"], (0, 0, 0), 0.25), lerp(P["near"], P["mid"], 0.25),
                      scale=6.0, strength=0.45)

    # 小径：从底部向地平线收拢的亮带
    if spec.get("path", True):
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        pv = float(spec.get("pathX", 0.52)) * W
        d.polygon([(pv - W * 0.16, H), (pv + W * 0.16, H),
                   (pv + W * 0.012, horizon + H * 0.03), (pv - W * 0.012, horizon + H * 0.03)],
                  fill=tuple(lerp(P["accent"], P["far"], 0.35)) + (120,))
        img = Image.alpha_composite(img.convert("RGBA"), lay).convert("RGB")

    # 光柱：从太阳位置向下发散的锥形光束
    if spec.get("rays", True):
        arr2 = np.array(img, dtype=np.float32)
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        nrays = int(spec.get("rayCount", 5))
        for k in range(nrays):
            ang = math.radians(rng.uniform(72, 108))
            spread = rng.uniform(0.010, 0.030)
            dirx = math.cos(ang)
            dx = (xx - sun_x) / max(1.0, W) - dirx * ((yy - sun_y) / max(1.0, H)) * 0.6
            band = np.exp(-(dx ** 2) / (spread ** 2))
            fade = np.clip((yy - sun_y) / max(1.0, H - sun_y), 0, 1) ** 0.6
            arr2 = arr2 + (band * (1 - fade * 0.9) * 0.018)[..., None] \
                * np.array(P["sun"], np.float32)
        img = Image.fromarray(np.clip(arr2, 0, 255).astype(np.uint8))

    # 雾
    fog = np.exp(-((np.mgrid[0:H, 0:W][0] / H - horizon / H) ** 2) / 0.0045)
    arr3 = np.array(img, dtype=np.float32)
    arr3 = arr3 * (1 - fog[..., None] * 0.22) + np.array(P["sky_bot"], np.float32) * fog[..., None] * 0.22
    img = Image.fromarray(np.clip(arr3, 0, 255).astype(np.uint8))

    # 前景大树剪影
    for k in range(int(spec.get("trees", 3))):
        img = tree_silhouette(img, rng.uniform(0.05, 0.95) * W, H * rng.uniform(0.99, 1.06),
                              rng.uniform(0.13, 0.22) * H,
                              lerp(P["near"], (0, 0, 0), 0.55), seed + 300 + k, spread=1.2)

    return finish(img, seed, lift=(0, 2, 0), sat=1.06, contrast=1.16, vig=0.42)


SCENES = {
    "landscape": scene_landscape,
    "seascape":  scene_seascape,
    "cityscape": scene_cityscape,
    "desert":    scene_desert,
    "space":     scene_space,
    "forest":    scene_forest,
}


QUALITY_SSAA = {"draft": 1, "normal": 1, "high": 2, "ultra": 3, "max": 4}


def render(spec, t=0.0):
    """统一入口。支持超采样（SSAA）：先按 N 倍分辨率渲染再缩小，
    边缘与颗粒会干净得多——这是画质最关键的一步。"""
    name = spec.get("scene", spec.get("preset", "landscape"))
    fn = SCENES.get(name)
    if fn is None:
        raise SystemExit(f"未知 scene: {name}（可选 {', '.join(SCENES)}）")

    q = str(spec.get("quality", "high")).lower()
    ss = int(spec.get("ssaa", QUALITY_SSAA.get(q, 2)))
    ss = max(1, min(4, ss))

    W0 = int(spec.get("w", 1000))
    H0 = int(spec.get("h", 1330))
    if ss == 1:
        return fn(spec, t)

    big = dict(spec)
    big["w"] = W0 * ss
    big["h"] = H0 * ss
    img = fn(big, t)
    return img.resize((W0, H0), Image.LANCZOS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?")
    ap.add_argument("--out", "-o", default=None)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--quality", "-q", default=None, choices=list(QUALITY_SSAA))
    ap.add_argument("--t", type=float, default=None)
    a = ap.parse_args()
    if a.list:
        print("scene:", ", ".join(SCENES))
        print("mood:", ", ".join(PALETTES))
        print("\n通用: scene mood w h seed horizon sunX sunY sunR seed")
        print("landscape: mountainLayers mountainHeight trees treeCount water foreground")
        print("seascape:  water rocks rockCount lighthouse lightX foreground")
        print("cityscape: layers windows water")
        print("desert:    layers cacti")
        print("space:     stars planet planetX planetY planetR ring meteors")
        print("forest:    layers path pathX rays rayCount trees")
        return
    raw = sys.stdin.read() if a.spec in (None, "-") else open(a.spec, encoding="utf-8").read()
    spec = json.loads(raw)
    if a.quality:
        spec["quality"] = a.quality
    img = render(spec, float(a.t if a.t is not None else spec.get("t", 0.0)))
    out = a.out or spec.get("out") or "paint.png"
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    img.save(out)
    print(f"{out} {img.width}x{img.height}")


if __name__ == "__main__":
    main()

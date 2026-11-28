#!/usr/bin/env python3
"""
paint — 让任何语言模型都能画出高质量插画的渲染引擎。

设计哲学
--------
语言模型不擅长「手写像素」：让它写复杂路径，比例、光影、透视一定崩。
但它极其擅长「做选择」：选场景、选氛围、选配色、选构图。

所以把绘画拆成两半：
  · 模型只输出 **一份意图描述（JSON）** —— 十几个字段，不会写错；
  · 引擎负责 **所有专业执行** —— 分层绘制、大气透视、体积光影、材质、调色。

任何模型都能产出可发布的插画，且：
  · 文字与几何 100% 精确（扩散模型做不到）
  · 无限清晰、完全可复现、可微调

用法
----
  python3 paint.py spec.json -o out.png
  python3 paint.py --list
"""
import sys, os, json, math, argparse

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

FONT = next((p for p in ["/system/fonts/HONORSansVFCN.ttf",
                         "/system/fonts/DroidSansChinese.ttf",
                         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
             if os.path.exists(p)), "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")

PALETTES = {
    "dusk": {
        "sky_top": (30, 20, 50), "sky_mid": (146, 70, 88), "sky_bot": (255, 160, 84),
        "sun": (255, 232, 176), "halo": (255, 148, 78),
        "far": (142, 112, 140), "mid": (78, 56, 84), "near": (22, 14, 24),
        "water": (46, 32, 60), "water_lit": (255, 176, 124), "accent": (255, 208, 150),
    },
    "dawn": {
        "sky_top": (52, 76, 118), "sky_mid": (152, 170, 200), "sky_bot": (252, 214, 198),
        "sun": (255, 250, 238), "halo": (255, 218, 192),
        "far": (170, 186, 204), "mid": (114, 132, 158), "near": (46, 56, 76),
        "water": (118, 140, 162), "water_lit": (255, 228, 210), "accent": (255, 242, 222),
    },
    "night": {
        "sky_top": (6, 10, 26), "sky_mid": (16, 26, 54), "sky_bot": (50, 70, 104),
        "sun": (232, 240, 255), "halo": (128, 158, 212),
        "far": (40, 54, 84), "mid": (22, 32, 54), "near": (8, 12, 22),
        "water": (14, 22, 42), "water_lit": (170, 198, 238), "accent": (214, 232, 255),
    },
    "forest": {
        "sky_top": (166, 194, 180), "sky_mid": (206, 224, 202), "sky_bot": (238, 242, 220),
        "sun": (252, 254, 232), "halo": (226, 240, 196),
        "far": (148, 174, 148), "mid": (88, 122, 90), "near": (28, 52, 36),
        "water": (92, 124, 106), "water_lit": (214, 234, 204), "accent": (224, 242, 186),
    },
    "ember": {
        "sky_top": (20, 8, 10), "sky_mid": (90, 26, 20), "sky_bot": (232, 92, 36),
        "sun": (255, 228, 164), "halo": (255, 116, 34),
        "far": (108, 40, 34), "mid": (58, 20, 18), "near": (14, 6, 8),
        "water": (54, 18, 14), "water_lit": (255, 154, 70), "accent": (255, 184, 96),
    },
    "ice": {
        "sky_top": (40, 72, 104), "sky_mid": (128, 170, 198), "sky_bot": (228, 242, 250),
        "sun": (255, 255, 255), "halo": (208, 236, 250),
        "far": (178, 204, 222), "mid": (122, 154, 180), "near": (48, 70, 94),
        "water": (154, 190, 210), "water_lit": (244, 254, 255), "accent": (236, 250, 255),
    },
    "sakura": {
        "sky_top": (78, 56, 98), "sky_mid": (200, 146, 172), "sky_bot": (252, 222, 228),
        "sun": (255, 248, 244), "halo": (255, 210, 220),
        "far": (192, 152, 178), "mid": (142, 102, 132), "near": (64, 42, 64),
        "water": (176, 144, 174), "water_lit": (252, 226, 236), "accent": (255, 220, 232),
    },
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
    """山脊轮廓。rough>0 时叠一层高频抖动，避免「云朵感」。"""
    hh = max(48, w // 3)
    prof = value_noise(w, hh, seed, scale=scale, octaves=octaves).mean(axis=0)
    prof = (prof - prof.min()) / (prof.max() - prof.min() + 1e-9)
    prof = prof ** peak
    if rough > 0:
        hi = value_noise(w, max(16, w // 8), seed + 303, scale=scale * 4, octaves=3).mean(axis=0)
        prof = prof + (hi - 0.5) * rough
    prof = smooth1d(prof, max(3, int(w * smooth)))
    return np.clip(prof, 0, 1)


def fill_below(img, ys, color, alpha=255, bottom=None):
    W, H = img.size
    bottom = H if bottom is None else bottom
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pts = [(float(x), float(y)) for x, y in enumerate(ys)]
    pts += [(float(W), float(bottom)), (0.0, float(bottom))]
    d.polygon(pts, fill=tuple(color) + (alpha,))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def shade_below(img, ys, seed, color_a, color_b, scale=6.0, strength=0.55, alpha=255):
    """把剪影填成有明暗起伏的山体（不是纯色块）。"""
    W, H = img.size
    nf = value_noise(W, H, seed, scale=scale, octaves=5)
    # 高度方向的渐变：山顶亮、山脚暗
    top = float(np.min(ys))
    yy = np.mgrid[0:H, 0:W][0].astype(np.float32)
    vert = np.clip(1.0 - (yy - top) / max(1.0, H - top), 0.25, 1.0)
    k = (nf * strength + (1 - strength) * 0.5) * vert
    ca = np.array(color_a, dtype=np.float32)
    cb = np.array(color_b, dtype=np.float32)
    rgb = ca[None, None, :] * (1 - k[..., None]) + cb[None, None, :] * k[..., None]
    # 必须在同一个 Image 对象上创建 Draw 并保存引用。
    # 写成 ImageDraw.Draw(Image.fromarray(mask)) 的话，画的是临时对象，
    # mask 数组始终为 0，整座山会被贴成完全透明（这个 bug 极难从画面上看出来）。
    mask_img = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask_img)
    pts = [(float(x), float(y)) for x, y in enumerate(ys)] + [(float(W), float(H)), (0.0, float(H))]
    md.polygon(pts, fill=255)
    mask_img = mask_img.filter(ImageFilter.GaussianBlur(0.8))
    layer = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
    out = img.copy()
    out.paste(layer, (0, 0), mask_img if alpha >= 255 else mask_img.point(lambda v: int(v * alpha / 255)))
    return out


def tree_silhouette(img, x, base_y, height, color, seed, spread=1.0):
    """装一棵树：不规则树冠 + 细树干，比三角尖刺自然得多。"""
    W, H = img.size
    rng = np.random.default_rng(seed)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = tuple(color) + (255,)
    # 树干
    tw = max(1.5, height * 0.035)
    d.polygon([(x - tw, base_y), (x + tw, base_y),
               (x + tw * 0.5, base_y - height * 0.45), (x - tw * 0.5, base_y - height * 0.45)],
              fill=c)
    # 树冠：几团不规则椭圆叠成
    # 树冠：细分枝 + 窄树冠。团块太大时会变成「梨」。
    for br in range(3):
        ang = (-0.9 + br * 0.9) * spread
        bx = x + math.sin(ang) * height * 0.18
        by = base_y - height * (0.42 + br * 0.13)
        d.line([(x, base_y - height * 0.35), (bx, by)], fill=c, width=max(1, int(height * 0.022)))
    nblob = 9
    for i in range(nblob):
        t = i / (nblob - 1)
        cy = base_y - height * (0.48 + t * 0.52)
        cx = x + rng.uniform(-1, 1) * height * 0.11 * spread * (1 - t * 0.6)
        rx = height * (0.19 - t * 0.13) * rng.uniform(0.7, 1.2) * spread
        ry = rx * rng.uniform(0.8, 1.2)
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=c)
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def grain(img, seed, amount=4.0, size=1.5):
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


def vignette(img, strength=0.30):
    w, h = img.size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.sqrt(((xx / w - 0.5) * 2) ** 2 + ((yy / h - 0.5) * 2) ** 2) / 1.414
    v = 1.0 - np.clip(r, 0, 1) ** 2.0 * strength
    return Image.fromarray(np.clip(np.array(img, dtype=np.float32) * v[..., None], 0, 255).astype(np.uint8))


def grade(img, lift=(0, 0, 0), gamma=1.0, sat=1.0, contrast=1.0):
    arr = np.array(img, dtype=np.float32) / 255.0
    arr = np.clip(arr + np.array(lift, dtype=np.float32) / 255.0, 0, 1)
    arr = np.power(arr, 1.0 / max(1e-6, gamma))
    lum = arr @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    arr = lum[..., None] + (arr - lum[..., None]) * sat
    arr = np.clip((arr - 0.5) * contrast + 0.5, 0, 1)
    return Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8))


def scene_landscape(spec):
    P = PALETTES[spec.get("mood", "dusk")]
    W = int(spec.get("w", 1000))
    H = int(spec.get("h", 1330))
    seed = int(spec.get("seed", 7))
    rng = np.random.default_rng(seed)

    horizon = float(spec.get("horizon", 0.60)) * H
    sun_x = float(spec.get("sunX", 0.66)) * W
    sun_y = float(spec.get("sunY", 0.27)) * H
    sun_r = float(spec.get("sunR", 0.030)) * min(W, H)
    has_water = bool(spec.get("water", True))
    water_y = int(horizon + H * 0.03) if has_water else H
    hy = horizon / H

    # 天空
    base = vgrad(W, H, [(0.0, P["sky_top"]), (hy * 0.52, P["sky_mid"]),
                        (hy * 0.85, lerp(P["sky_mid"], P["sky_bot"], 0.70)),
                        (hy, P["sky_bot"])], power=1.20)
    arr = np.array(base, dtype=np.float32)

    for rad, col, s, pw in ((sun_r * 15, P["halo"], 0.18, 2.8),
                            (sun_r * 5.0, P["halo"], 0.32, 2.0),
                            (sun_r * 2.0, P["sun"], 0.52, 1.5)):
        arr = arr + radial_a(W, H, sun_x, sun_y, rad, pw)[..., None] * np.array(col, dtype=np.float32) * s
    arr = arr + radial_a(W, H, sun_x, sun_y, sun_r, 14.0)[..., None] * np.array(P["sun"], dtype=np.float32) * 1.2

    # 云
    gyy = np.mgrid[0:H, 0:W][0].astype(np.float32) / H
    for k, (sc, thr, amt, al) in enumerate(((1.9, 0.60, 2.0, 0.20), (3.6, 0.65, 2.8, 0.30))):
        nf = value_noise(W, H, seed + 13 + k * 17, scale=sc, octaves=6)
        band = np.exp(-((gyy - hy * 0.50) ** 2) / (0.080 - k * 0.026))
        cloud = np.clip((nf - thr) * amt, 0, 1) * band * al
        arr = arr + cloud[..., None] * np.array(lerp(P["accent"], P["sky_bot"], 0.30), dtype=np.float32)

    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

    # 远山：带岩理明暗，不是纯色块
    layers = int(spec.get("mountainLayers", 3))
    mh = float(spec.get("mountainHeight", 1.0))
    for i in range(layers):
        f = i / max(1, layers - 1)
        by = horizon - H * 0.004 + f * (H * 0.030)
        hh = H * (0.230 - 0.050 * f) * mh
        yr = ridge(W, seed + 21 + i * 9, octaves=5, scale=2.4 + i * 0.9,
                   smooth=0.022 + 0.006 * i, peak=1.20, rough=0.035)
        ys = by - yr * hh
        col_dark = lerp(lerp(P["far"], P["mid"], f), P["sky_bot"], 0.14 * (1 - f))
        col_lit = lerp(col_dark, P["sun"], 0.09)
        img = shade_below(img, ys, seed + 40 + i, col_dark, col_lit,
                          scale=5.0 - i * 1.0, strength=0.38)

    # 中景：树线 + 单独的树
    if spec.get("trees", True):
        yr = ridge(W, seed + 91, octaves=4, scale=7.0, smooth=0.010, peak=1.7, rough=0.05)
        ys = (horizon + H * 0.008) - yr * H * 0.030
        img = shade_below(img, ys, seed + 77, lerp(P["near"], P["mid"], 0.30),
                          lerp(P["near"], P["mid"], 0.05), scale=12.0, strength=0.5)
        for k in range(int(spec.get("treeCount", 4))):
            tx = rng.uniform(0.04, 0.96) * W
            th = rng.uniform(0.040, 0.085) * H
            img = tree_silhouette(img, tx, horizon + H * 0.012, th,
                                  lerp(P["near"], (0, 0, 0), 0.18), seed + 200 + k)

    # 水面
    if has_water and water_y < H:
        wpart = vgrad(W, H - water_y, [(0.0, lerp(P["water"], P["sky_bot"], 0.40)),
                                       (0.20, lerp(P["water"], P["sky_bot"], 0.16)),
                                       (1.0, P["water"])], power=0.75)
        img.paste(wpart, (0, water_y))

        Hw = H - water_y
        yy, xx = np.mgrid[0:Hw, 0:W].astype(np.float32)
        t = yy / max(1.0, Hw - 1)
        width = sun_r * (0.45 + t * 1.9)
        jit = np.sin(yy * 0.25 + xx * 0.012) * sun_r * 0.28 * t
        ra = np.exp(-(((xx - sun_x - jit) / np.maximum(2.0, width)) ** 2) * 1.9) * (0.42 - t * 0.26)
        ra *= (0.5 + 0.5 * value_noise(W, Hw, seed + 41, scale=30, octaves=3))
        cur = np.array(img.crop((0, water_y, W, H)), dtype=np.float32)
        cur = cur + ra[..., None] * np.array(P["water_lit"], dtype=np.float32) * 1.05
        nw = value_noise(W, max(16, Hw // 4), seed + 37, scale=24, octaves=4)
        nw = np.array(Image.fromarray((nw * 255).astype(np.uint8)).resize((W, Hw), Image.BILINEAR),
                      dtype=np.float32) / 255.0
        cur = cur * (0.95 + 0.12 * nw[..., None])
        img.paste(Image.fromarray(np.clip(cur, 0, 255).astype(np.uint8)), (0, water_y))

    # 前景
    if spec.get("foreground", True):
        yr = ridge(W, seed + 55, octaves=3, scale=2.0, smooth=0.050, peak=1.0)
        ys = (H * 1.03) - yr * H * 0.070
        img = shade_below(img, ys, seed + 61, lerp(P["near"], (0, 0, 0), 0.32),
                          lerp(P["near"], (0, 0, 0), 0.05), scale=9.0, strength=0.4)

    img = grade(img, lift=(6, 2, 2), gamma=1.02, sat=1.12, contrast=1.10)
    img = vignette(img, 0.32)
    img = grain(img, seed + 5, amount=3.6, size=1.5)
    return img


SCENES = {"landscape": scene_landscape}


def render(spec):
    fn = SCENES.get(spec.get("preset", "landscape"))
    if fn is None:
        raise SystemExit(f"未知 preset（可选 {', '.join(SCENES)}）")
    return fn(spec)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?")
    ap.add_argument("--out", "-o", default=None)
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        print("preset:", ", ".join(SCENES))
        print("mood:", ", ".join(PALETTES))
        return
    raw = sys.stdin.read() if a.spec in (None, "-") else open(a.spec, encoding="utf-8").read()
    spec = json.loads(raw)
    img = render(spec)
    out = a.out or spec.get("out") or "paint.png"
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    img.save(out)
    print(f"{out} {img.width}x{img.height}")


if __name__ == "__main__":
    main()

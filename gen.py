#!/usr/bin/env python3
"""
gen — 纯数值高级图形生成核心（numpy 向量化，CPU 即可）。

所有生成器签名统一为 gen(spec, t) -> uint8 ndarray (H, W, 3)。
t ∈ [0,1] 是时间参数：静态出图固定传 0，视频逐帧扫过 0→1。
不依赖任何模型，不联网。
"""
import math
import os

import numpy as np

TAU = math.pi * 2

# ASCII 生成器要画字符，字体链必须和 imgtool 保持一致：
# DroidSansChinese 只有 CJK 字形，拉丁与数字是空的，画出来会缺字。
_FONT_CANDIDATES = [
    "/system/fonts/HONORSansVFCN.ttf",
    "/system/fonts/DroidSansChinese.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
FONT_PATH = next((p for p in _FONT_CANDIDATES if os.path.exists(p)), _FONT_CANDIDATES[-1])


# ══════════════════ 工具：值噪声 / fbm ══════════════════
def _h(ix, iy, seed):
    """整数格点哈希 → [0,1)。全部 numpy 向量化。

    常数必须压到 int64 安全范围：seed 乘 1.44e18 这类大数在 numpy int64 上
    直接 OverflowError，所以先取模再用小素数混。
    """
    ix = np.asarray(ix, dtype=np.int64)
    iy = np.asarray(iy, dtype=np.int64)
    s = np.int64(int(seed) % 2147483647)
    h = (ix * 374761393 + iy * 668265263 + s * 144269504) & 0x7FFFFFFF
    h = (h ^ (h >> 13)) * 1274126177 & 0x7FFFFFFF
    h = h ^ (h >> 16)
    return (h & 0xFFFFFF).astype(np.float32) / 0xFFFFFF


def value_noise(x, y, seed=0):
    ix, iy = np.floor(x), np.floor(y)
    fx, fy = x - ix, y - iy
    # 平滑插值（smoothstep）
    ux = fx * fx * (3 - 2 * fx)
    uy = fy * fy * (3 - 2 * fy)
    a = _h(ix, iy, seed)
    b = _h(ix + 1, iy, seed)
    c = _h(ix, iy + 1, seed)
    d = _h(ix + 1, iy + 1, seed)
    return (a * (1 - ux) + b * ux) * (1 - uy) + (c * (1 - ux) + d * ux) * uy


def fbm(x, y, octaves=5, seed=0, lac=2.0, gain=0.5):
    total = np.zeros_like(x, dtype=np.float32)
    amp, freq, norm = 1.0, 1.0, 0.0
    for o in range(octaves):
        total += amp * value_noise(x * freq, y * freq, seed + o * 37)
        norm += amp
        amp *= gain
        freq *= lac
    return total / norm


# ══════════════════ 纹理缓存（视频提速关键） ══════════════════
# 即时算 fbm 每帧要几十次全图哈希（实测 480² 约 2 s/帧），视频根本跑不动。
# 改成：一次性烘一张可平铺的 fbm 纹理，之后每帧只做双线性采样（约 3 ms）。
# 动画靠平移/缩放采样坐标实现，视觉上是连续的，没有接缝也不会跳帧。
_TEX = {}


def make_fbm_tex(seed=0, octaves=5, size=1024, lac=2.0, gain=0.5):
    """生成 size×size 的可平铺 fbm 纹理，返回 float32 [0,1]。"""
    key = (int(seed), int(octaves), int(size), float(lac), float(gain))
    if key in _TEX:
        return _TEX[key]
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    total = np.zeros((size, size), dtype=np.float32)
    amp, norm = 1.0, 0.0
    for o in range(octaves):
        # 关键：坐标必须先归一化到 [0,1) 再乘格点数。
        # 直接拿整数像素索引 xx 乘频率，floor(xx*f) % f 对整数恒为 0，
        # 所有格点索引会塌成同一个值 —— 花纹整张退化成纯色（实测 std=0）。
        grid_n = max(1, int(round(lac ** o)))
        gx = (xx / size) * grid_n
        gy = (yy / size) * grid_n
        ix, iy = np.floor(gx), np.floor(gy)
        fx, fy = gx - ix, gy - iy
        ux = fx * fx * (3 - 2 * fx)
        uy = fy * fy * (3 - 2 * fy)
        # 取模让纹理在边界处首尾相接，可以无缝平铺
        i0 = ix.astype(np.int64) % grid_n
        i1 = (i0 + 1) % grid_n
        j0 = iy.astype(np.int64) % grid_n
        j1 = (j0 + 1) % grid_n
        a = _h(i0, j0, seed + o * 37)
        b = _h(i1, j0, seed + o * 37)
        c = _h(i0, j1, seed + o * 37)
        d = _h(i1, j1, seed + o * 37)
        total += amp * ((a * (1 - ux) + b * ux) * (1 - uy) + (c * (1 - ux) + d * ux) * uy)
        norm += amp
        amp *= gain
    tex = total / norm
    _TEX[key] = tex
    return tex


def sample_tex(tex, x, y):
    """双线性采样，x/y 为任意浮点（自动 wrap，可无限平移）。"""
    h, w = tex.shape
    gx, gy = x * w, y * h
    fx, fy = np.floor(gx), np.floor(gy)
    tx, ty = (gx - fx).astype(np.float32), (gy - fy).astype(np.float32)
    ix = fx.astype(np.int64) % w
    iy = fy.astype(np.int64) % h
    ix1 = (ix + 1) % w
    iy1 = (iy + 1) % h
    a = tex[iy, ix]; b = tex[iy, ix1]
    c = tex[iy1, ix]; d = tex[iy1, ix1]
    return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty


def _grid(W, H):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    return xx / W, yy / H


def _palette(name, t):
    """返回 4 个 RGB 锚点，随 t 缓慢漂移，让动画有呼吸感。

    name 可以是预设名，也可以直接给 [{r,g,b}, ...] 或 [[r,g,b], ...]（0-1），
    这样不新增预设也能精确调色。
    """
    if isinstance(name, (list, tuple)) and name and isinstance(name[0], (list, tuple, dict)):
        arr = np.array([(c["r"], c["g"], c["b"]) if isinstance(c, dict) else tuple(c) for c in name],
                       dtype=np.float32)
        if arr.max() > 1.5:
            arr = arr / 255.0
        return np.clip(arr, 0, 1)

    base = {
        "aurora":   [(0.02, 0.15, 0.18), (0.05, 0.55, 0.48), (0.35, 0.85, 0.62), (0.85, 0.98, 0.88)],
        "ember":    [(0.06, 0.02, 0.06), (0.45, 0.08, 0.12), (0.92, 0.35, 0.10), (1.00, 0.85, 0.45)],
        "ocean":    [(0.01, 0.03, 0.10), (0.04, 0.18, 0.42), (0.10, 0.52, 0.72), (0.70, 0.94, 1.00)],
        "violet":   [(0.04, 0.02, 0.10), (0.22, 0.06, 0.38), (0.55, 0.22, 0.72), (0.95, 0.80, 1.00)],
        "mono":     [(0.03, 0.03, 0.04), (0.28, 0.30, 0.34), (0.62, 0.65, 0.70), (0.97, 0.98, 1.00)],
        "sakura":   [(0.08, 0.02, 0.08), (0.48, 0.14, 0.32), (0.88, 0.48, 0.62), (1.00, 0.90, 0.94)],
    }.get(name, None)
    if base is None:
        base = [(0.02, 0.15, 0.18), (0.05, 0.55, 0.48), (0.35, 0.85, 0.62), (0.85, 0.98, 0.88)]
    arr = np.array(base, dtype=np.float32)
    # 轻微色相漂移
    shift = 0.06 * math.sin(t * TAU)
    arr[:, 0] = np.clip(arr[:, 0] + shift * 0.5, 0, 1)
    arr[:, 2] = np.clip(arr[:, 2] - shift * 0.5, 0, 1)
    return arr


def _ramp(v, pal):
    """把 [0,1] 标量场映射到调色板（4 段线性插值）。"""
    v = np.clip(v, 0, 1)[..., None]
    n = len(pal) - 1
    out = np.zeros(v.shape[:2] + (3,), dtype=np.float32)
    for i in range(n):
        lo, hi = i / n, (i + 1) / n
        m = (v[..., 0] >= lo) & (v[..., 0] <= hi)
        if not m.any():
            continue
        f = ((v[..., 0] - lo) / (hi - lo))[..., None]
        out = np.where(m[..., None], pal[i] * (1 - f) + pal[i + 1] * f, out)
    return out


# ══════════════════ 生成器 ══════════════════
def g_plasma(spec, t):
    """域扭曲 fbm 等离子——最出效果的一类抽象壁纸。"""
    W, H = spec["w"], spec["h"]
    nx, ny = _grid(W, H)
    seed = int(spec.get("seed", 3))
    sc = float(spec.get("scale", 1.35))
    warp = float(spec.get("warp", 0.9))
    speed = float(spec.get("speed", 1.0))

    T1 = make_fbm_tex(seed, 5)
    T2 = make_fbm_tex(seed + 11, 5)
    T3 = make_fbm_tex(seed + 23, 6)
    T4 = make_fbm_tex(seed + 41, 5)
    x, y = nx * sc, ny * sc * (H / W)
    # 每层用互质的非整数倍率，周期不对齐，否则能看到整齐的平铺重复（实测 3×3 花纹）
    q1 = sample_tex(T1, x * 1.0, y * 1.0)
    q2 = sample_tex(T2, x * 0.773 + 0.31, y * 0.891 + 0.17)
    xw = x + warp * (q1 - 0.5) + t * speed * 1.5
    yw = y + warp * (q2 - 0.5) + t * speed * 0.9
    r = sample_tex(T3, xw * 0.41, yw * 0.47)
    f = sample_tex(T4, xw * 0.43 + 0.9 * r, yw * 0.37 + 0.8 * r)

    v = 0.5 * (r + f)
    v = (v - v.min()) / (v.max() - v.min() + 1e-9)
    img = _ramp(v ** float(spec.get("gamma", 1.1)), _palette(spec.get("palette", "aurora"), t))
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_fractal(spec, t):
    """Mandelbrot / Julia，支持缩放动画。"""
    W, H = spec["w"], spec["h"]
    kind = spec.get("kind", "mandelbrot")
    iters = int(spec.get("iters", 120))
    zoom = float(spec.get("zoom", 1.0)) * (1 + t * float(spec.get("zoomRate", 1.5)))
    cx0 = float(spec.get("cx", -0.5 if kind == "mandelbrot" else 0.0))
    cy0 = float(spec.get("cy", 0.0))
    span = 2.6 / zoom
    pal = _palette(spec.get("palette", "violet"), t)

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    x = (xx / W - 0.5) * span * (W / H) * (H / W) + cx0
    y = (yy / H - 0.5) * span + cy0
    x = x.astype(np.float32); y = y.astype(np.float32)

    if kind == "julia":
        jr = float(spec.get("jr", -0.7269)) + 0.02 * math.sin(t * TAU)
        ji = float(spec.get("ji", 0.1889)) + 0.02 * math.cos(t * TAU)
        zr, zi = x.copy(), y.copy()
        cr, ci = np.full_like(x, jr), np.full_like(y, ji)
    else:
        zr, zi = np.zeros_like(x), np.zeros_like(y)
        cr, ci = x, y

    out = np.zeros_like(x)
    alive = np.ones_like(x, dtype=bool)
    np.seterr(over="ignore", invalid="ignore")
    for i in range(iters):
        zr2 = zr * zr
        zi2 = zi * zi
        zr, zi = zr2 - zi2 + cr, 2 * zr * zi + ci
        mag = zr2 + zi2
        esc = (mag > 4.0) & alive
        if esc.any():
            out[esc] = i + 1 - np.log2(np.log2(np.maximum(mag[esc], 2.0)))
            alive &= ~esc
        if not alive.any():
            break
    np.seterr(over="warn", invalid="warn")

    v = out / max(1, iters)
    v = np.power(np.clip(v, 0, 1), 0.42)
    v = np.where(out > 0, v, 0.0)
    img = _ramp(v, pal) * np.where(out > 0, 1.0, 0.02)[..., None]
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_meshgrad(spec, t):
    """多层径向渐变叠加（mesh gradient），适合做封面。"""
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 12))
    n = int(spec.get("blobs", 7))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "violet"), t)

    cx = rng.uniform(-0.2, 1.2, n)
    cy = rng.uniform(-0.2, 1.2, n)
    rr = rng.uniform(0.25, 0.65, n)
    phase = rng.uniform(0, TAU, n)

    ny, nx = _grid(W, H)[1], _grid(W, H)[0]
    acc = np.zeros((H, W), dtype=np.float32)
    wsum = np.zeros((H, W), dtype=np.float32)
    for i in range(n):
        ox = 0.12 * math.sin(t * TAU + phase[i])
        oy = 0.12 * math.cos(t * TAU + phase[i] * 1.3)
        d2 = (nx - cx[i] - ox) ** 2 + (ny - cy[i] - oy) ** 2
        w = np.exp(-d2 / (2 * rr[i] * rr[i]))
        acc += w * (0.2 + 0.8 * (i / max(1, n - 1)))
        wsum += w
    v = acc / (wsum + 1e-6)
    v = (v - v.min()) / (v.max() - v.min() + 1e-9)
    img = _ramp(v, pal)
    # 顶部压暗一点，留出放标题的位置
    grad = np.linspace(1.0, 0.55, H, dtype=np.float32)[:, None]
    img = img * grad[..., None]
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_nebula(spec, t):
    """星云 + 星点。fbm 做云，随机点做星。"""
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 5))
    nx, ny = _grid(W, H)
    sc = float(spec.get("scale", 1.0))
    x, y = nx * sc, ny * sc * (H / W)

    core = sample_tex(make_fbm_tex(seed, 6), x * 0.61 + t * 0.6, y * 0.53 - t * 0.35)
    dust = sample_tex(make_fbm_tex(seed + 91, 5), x * 0.87 + 0.33, y * 0.61 - 0.17)
    density = core * dust
    density = (density - density.min()) / (density.max() - density.min() + 1e-9)

    pal = _palette(spec.get("palette", "ocean"), t)
    img = _ramp(density ** 1.4, pal) * (0.35 + 0.75 * density)[..., None]

    # 星点
    rng = np.random.default_rng(seed)
    ns = int(spec.get("stars", 900))
    sx = rng.integers(0, W, ns)
    sy = rng.integers(0, H, ns)
    bright = rng.uniform(0.25, 1.0, ns) ** 2
    for i in range(ns):
        yy0, xx0 = sy[i], sx[i]
        b = bright[i]
        y1, y2 = max(0, yy0 - 1), min(H, yy0 + 2)
        x1, x2 = max(0, xx0 - 1), min(W, xx0 + 2)
        img[y1:y2, x1:x2, :] = np.clip(img[y1:y2, x1:x2, :] + b * 0.9, 0, 1)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_flow(spec, t):
    """流场丝线：沿噪声梯度场积分出连续曲线。

    旧实现两个问题：① 每次取方向都即时算 fbm 单点，方向场不连续，
    线条会退化成几乎垂直的直线；② 逐线逐点调 PIL.line，480² 要 30 秒。
    现在改成：预烘方向场纹理 + 所有线一次性向量化积分，再一次性绘制。
    """
    from PIL import Image, ImageDraw
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 8))
    nlines = int(spec.get("lines", 520))
    steps = int(spec.get("steps", 110))
    pal = _palette(spec.get("palette", "aurora"), t)
    rng = np.random.default_rng(seed)

    # 方向场纹理：低频、平滑，线才会打出自然的旋涡
    tex = make_fbm_tex(seed, 4, size=512)
    scale = float(spec.get("scale", 0.85))
    step_px = float(spec.get("step", 2.2))

    px = rng.uniform(0, W, nlines).astype(np.float32)
    py = rng.uniform(0, H, nlines).astype(np.float32)
    # 所有线的轨迹一次算完：形状 (steps, nlines)
    traj = np.empty((steps, nlines, 2), dtype=np.float32)
    for si in range(steps):
        a = sample_tex(tex, px / W * scale + t * 0.15, py / H * scale) * TAU * 2.0
        px = (px + np.cos(a) * step_px) % W
        py = (py + np.sin(a) * step_px) % H
        traj[si, :, 0] = px
        traj[si, :, 1] = py

    bg = Image.new("RGB", (W, H), tuple(int(c * 255) for c in pal[0]))
    d = ImageDraw.Draw(bg, "RGBA")

    # 坐标对 W/H 取模后，跨界那一步会从画面一侧瞬移到另一侧。
    # 直接连起来就是一条贯穿全图的直线（实测画面里全是竖线），
    # 所以检测到跳跃就断开，分成若干段分别画。
    for i in range(nlines):
        pts = [(float(traj[s, i, 0]), float(traj[s, i, 1])) for s in range(0, steps, 2)]
        if len(pts) < 2:
            continue
        segs, cur = [], [pts[0]]
        for k in range(1, len(pts)):
            if abs(pts[k][0] - cur[-1][0]) > W * 0.4 or abs(pts[k][1] - cur[-1][1]) > H * 0.4:
                if len(cur) > 1:
                    segs.append(cur)
                cur = [pts[k]]
            else:
                cur.append(pts[k])
        if len(cur) > 1:
            segs.append(cur)
        if not segs:
            continue
        fi = i / max(1, nlines - 1)
        col = pal[min(len(pal) - 1, int(fi * (len(pal) - 1) + 0.5))]
        alpha = int(28 + 90 * (0.5 + 0.5 * math.sin(fi * TAU + t * TAU)))
        rgb = (int(col[0] * 255), int(col[1] * 255), int(col[2] * 255), alpha)
        for sg in segs:
            d.line(sg, fill=rgb, width=1)

    return np.array(bg, dtype=np.uint8)


def g_interference(spec, t):
    """波干涉 + 摩尔纹。"""
    W, H = spec["w"], spec["h"]
    nx, ny = _grid(W, H)
    n = int(spec.get("sources", 6))
    seed = int(spec.get("seed", 2))
    rng = np.random.default_rng(seed)
    sx = rng.uniform(0, 1, n)
    sy = rng.uniform(0, 1, n)
    freq = float(spec.get("freq", 28))
    keep = 0.0
    for i in range(n):
        d = np.sqrt((nx - sx[i]) ** 2 + (ny - sy[i]) ** 2)
        keep += np.sin(d * freq - t * TAU * 2 + i)
    keep = keep / n
    v = (keep + 1) / 2
    img = _ramp(v, _palette(spec.get("palette", "mono"), t))
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_voronoi(spec, t):
    """沃罗诺伊细胞图，带有机漂移。"""
    W, H = spec["w"], spec["h"]
    n = int(spec.get("cells", 60))
    seed = int(spec.get("seed", 4))
    rng = np.random.default_rng(seed)
    px = rng.uniform(0, 1, n).astype(np.float32)
    py = rng.uniform(0, 1, n).astype(np.float32)
    phase = rng.uniform(0, TAU, n).astype(np.float32)

    nx, ny = _grid(W, H)
    best = np.full((H, W), 1e9, dtype=np.float32)
    second = np.full((H, W), 1e9, dtype=np.float32)
    idx = np.zeros((H, W), dtype=np.int32)
    for i in range(n):
        ox = 0.05 * math.sin(t * TAU + phase[i])
        oy = 0.05 * math.cos(t * TAU + phase[i])
        d = (nx - px[i] - ox) ** 2 + (ny - py[i] - oy) ** 2
        closer = d < best
        second = np.where(closer, best, np.minimum(second, d))
        best = np.where(closer, d, best)
        idx = np.where(closer, i, idx)
    edge = np.sqrt(second) - np.sqrt(best)          # 细胞边界
    cell = (idx % 5) / 5.0
    v = 0.65 * np.clip(edge * 6, 0, 1) + 0.35 * cell
    img = _ramp(v, _palette(spec.get("palette", "sakura"), t))
    img *= (0.55 + 0.45 * np.clip(edge * 4, 0, 1))[..., None]
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_tunnel(spec, t):
    """极坐标隧道，向前推进。"""
    W, H = spec["w"], spec["h"]
    nx, ny = _grid(W, H)
    dx, dy = nx - 0.5, ny - 0.5
    r = np.sqrt(dx * dx + dy * dy) + 1e-6
    a = np.arctan2(dy, dx)
    depth = 1.0 / r
    u = a / TAU * 4
    v = depth * 0.6 + t * 3.0
    f = sample_tex(make_fbm_tex(int(spec.get("seed", 6)), 5), u * 0.23 + t * 0.5, v * 0.117)
    shade = np.sin(v * 6 + f * 8) * 0.5 + 0.5
    shade = shade * np.clip(1.6 - r * 2.2, 0, 1)
    img = _ramp(shade, _palette(spec.get("palette", "ocean"), t))
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_terrain(spec, t):
    """2.5D 地形：fbm 高度场 + 高度着色。"""
    W, H = spec["w"], spec["h"]
    nx, ny = _grid(W, H)
    seed = int(spec.get("seed", 9))
    sc = float(spec.get("scale", 4.0))
    persp = np.clip(1.0 / (0.25 + ny), 0, 4)
    x = nx * sc * persp
    y = (ny * 2.2 + t * 0.4) * persp * 0.6
    hgt = sample_tex(make_fbm_tex(seed, 6), x / max(1e-6, sc) * 0.22, y / max(1e-6, sc) * 0.11)
    ridge = 1 - np.abs(hgt * 2 - 1)
    v = 0.45 * hgt + 0.55 * ridge
    v = (v - v.min()) / (v.max() - v.min() + 1e-9)
    img = _ramp(v, _palette(spec.get("palette", "ember"), t))
    water = v < 0.28
    img[water] = img[water] * 0.25 + np.array([0.02, 0.06, 0.14], dtype=np.float32)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)




# ══════════════════ 第二批生成器 ══════════════════

def g_bokeh(spec, t):
    """散景光斑：多个软圆叠在暗底上，壁纸/背景常用。

    性能要点：每个光斑只算它覆盖的局部窗口，不做全图距离。
    全图算 N 个光斑时 512² × 40 会慢到没法用。
    """
    W, H = spec["w"], spec["h"]
    n = int(spec.get("lights", 45))
    seed = int(spec.get("seed", 14))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "ember"), t)

    img = np.zeros((H, W, 3), dtype=np.float32)
    img[:] = pal[0] * 0.25

    for i in range(n):
        r = rng.uniform(0.04, 0.22) * min(W, H)
        cx = rng.uniform(-0.1, 1.1) * W + 0.04 * W * math.sin(t * TAU + i)
        cy = rng.uniform(-0.1, 1.1) * H + 0.04 * H * math.cos(t * TAU + i * 1.7)
        x0, x1 = int(max(0, cx - r * 2.2)), int(min(W, cx + r * 2.2))
        y0, y1 = int(max(0, cy - r * 2.2)), int(min(H, cy + r * 2.2))
        if x1 <= x0 or y1 <= y0:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(1.0, r)
        # 软边 + 环状高光，模拟失焦光斑的亮边
        core = np.exp(-(d ** 2) * 2.2)
        ring = np.exp(-((d - 0.92) ** 2) * 9.0) * 0.55
        a = np.clip(core + ring, 0, 1) * float(rng.uniform(0.25, 0.9))
        col = pal[1 + (i % max(1, len(pal) - 1))] if len(pal) > 1 else pal[0]
        img[y0:y1, x0:x1] += a[..., None] * col

    img = 1.0 - np.exp(-img * 1.15)          # 柔和色调映射，避免过曝
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_marble(spec, t):
    """大理石：多尺度正弦脉络被噪声扭曲。

    单一天地正弦会变成斑马纹（实测 veins=5 时条纹又粗又规则），
    必须叠 3 个尺度（1× / 2.7× / 5.9×）各自独立扭曲，才有石材质感。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 21))
    nx, ny = _grid(W, H)
    base_f = float(spec.get("veins", 3.2))
    turb = float(spec.get("turbulence", 2.2))

    texA = make_fbm_tex(seed, 6, size=512)
    texB = make_fbm_tex(seed + 17, 5, size=512)

    acc = np.zeros((H, W), dtype=np.float32)
    wsum = 0.0
    for i, (mult, w) in enumerate([(1.0, 1.0), (2.7, 0.55), (5.9, 0.3)]):
        f = base_f * mult
        warp = sample_tex(texA, nx * (0.3 * mult) + t * 0.03, ny * (0.3 * mult))
        warp2 = sample_tex(texB, nx * (0.21 * mult), ny * (0.27 * mult) + t * 0.02)
        arg = (nx * f + ny * f * 0.22
               + turb * (warp - 0.5) * 2.0
               + turb * 0.45 * (warp2 - 0.5)) * TAU
        acc += w * (0.5 + 0.5 * np.sin(arg))
        wsum += w
    v = acc / wsum

    # 收紧成细脉：抬高对比 + 在两侧压出暗边
    v = np.power(np.clip(v, 0, 1), float(spec.get("contrast", 3.0)))
    fine = sample_tex(make_fbm_tex(seed + 41, 5, size=512), nx * 1.6, ny * 1.6)
    v = np.clip(v * 0.85 + fine * 0.15, 0, 1)

    img = _ramp(v, _palette(spec.get("palette", "mono"), t))
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_topo(spec, t):
    """等高线地形图：高度场 + 等值线描边，数据感强。"""
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 31))
    nx, ny = _grid(W, H)
    levels = int(spec.get("levels", 18))
    sc = float(spec.get("scale", 1.3))

    T = make_fbm_tex(seed, 6)
    h = sample_tex(T, nx * sc + t * 0.06, ny * sc - t * 0.03)
    h = (h - h.min()) / (h.max() - h.min() + 1e-9)

    # 等值线：对 h*levels 取小数部分，靠近 0 的像素描边
    f = np.abs(((h * levels) % 1.0) - 0.5)
    line = np.clip(1.0 - f * 12.0, 0, 1)
    # 粗线（每 5 条一条主曲线）
    f2 = np.abs(((h * levels / 5.0) % 1.0) - 0.5)
    major = np.clip(1.0 - f2 * 7.0, 0, 1)

    pal = _palette(spec.get("palette", "ocean"), t)
    base = pal[0] * 0.55 + pal[1] * 0.45 * h[..., None]
    img = base * (1 - 0.55 * line[..., None])
    img = img * (1 - 0.85 * major[..., None]) + major[..., None] * pal[3] * 0.9
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_ink(spec, t):
    """水墨：阈值化噪声成墨块 + 飞白 + 纸纹。

    早期版本用径向渐变做墨晕，结果只是几个灰色圆点，完全不像水墨
    （实测 blobs=3 时画面只有三个斑）。水墨的形来自「噪声场的等值面」，
    所以这里用 domain warp 后取软阈值，边缘才会自然渗透。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 8))
    nx, ny = _grid(W, H)
    cover = float(spec.get("cover", 0.42))      # 墨占画面的比例
    soft = float(spec.get("soft", 0.055))       # 边缘渗透宽度

    texA = make_fbm_tex(seed, 6, size=512)
    texB = make_fbm_tex(seed + 13, 5, size=512)

    # 两次域扭曲，得到有机的墨块形状
    f = sample_tex(texA, nx * 0.9 + t * 0.05, ny * 0.9 - t * 0.03)
    g = sample_tex(texB, nx * 1.3 + 0.55 * (f - 0.5), ny * 1.3 + 0.55 * (f - 0.5))
    # 让墨块偏向上方/中央聚集，留出空白
    bias = 1.0 - 0.35 * np.sqrt((nx - 0.5) ** 2 + (ny - 0.55) ** 2)
    field = g * bias
    field = (field - field.min()) / (field.max() - field.min() + 1e-9)

    # 软阈值：按 cover 定阈值位置，边缘按 soft 渐变
    thr = 1.0 - cover
    ink = np.clip((field - thr) / max(1e-6, soft), 0, 1)
    ink = ink * ink * (3 - 2 * ink)             # smoothstep，边缘更自然

    # 浓淡：墨心更深
    depth = np.clip((field - thr) / 0.35, 0, 1)
    ink = ink * (0.45 + 0.55 * depth)

    # 飞白：高频噪声挖掉少量墨，模拟笔触干涩
    dry = sample_tex(make_fbm_tex(seed + 77, 6, size=512), nx * 7.0, ny * 2.4)
    ink = np.clip(ink - np.clip((dry - 0.62) * 2.2, 0, 1) * 0.55, 0, 1)

    # 纸纹
    paper = sample_tex(make_fbm_tex(seed + 91, 5, size=512), nx * 4.1, ny * 1.1)
    ink = np.clip(ink - (paper - 0.5) * 0.16, 0, 1)

    pal = _palette(spec.get("palette", "mono"), t)
    paper_col = np.array([0.945, 0.928, 0.885], dtype=np.float32) * 0.88 + pal[3] * 0.12
    ink_col = np.array([0.055, 0.055, 0.068], dtype=np.float32) * 0.85 + pal[0] * 0.15
    img = paper_col * (1 - ink[..., None]) + ink_col * ink[..., None]
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_grid(spec, t):
    """等距网格 / 伪 3D 地平线：赛博感，适合做底图。"""
    W, H = spec["w"], spec["h"]
    nx, ny = _grid(W, H)
    pal = _palette(spec.get("palette", "violet"), t)
    gx = float(spec.get("cellX", 18))
    gy = float(spec.get("cellY", 18))
    horizon = float(spec.get("horizon", 0.42))
    glow = float(spec.get("glow", 1.0))

    img = np.zeros((H, W, 3), dtype=np.float32)
    img[:] = pal[0]

    # 地平线以下：透视网格（y 越小越密）
    below = ny > horizon
    zv = np.where(below, (ny - horizon) / max(1e-6, 1 - horizon), 0.0)
    persp = 1.0 / np.maximum(zv, 1e-3) * 0.12
    # 横线
    hl = np.abs((persp % (1.0 / gy)) - 0.5 / gy)
    hline = np.clip(1.0 - hl * gy * 60.0, 0, 1) * below
    # 竖线（向消失点收拢）
    vx = (nx - 0.5) * persp * gx
    vl = np.abs((vx % 1.0) - 0.5)
    vline = np.clip(1.0 - vl * 9.0, 0, 1) * below

    grid = np.clip(hline + vline, 0, 1)
    img += grid[..., None] * pal[2] * glow * 0.9
    # 地平线辉光
    band = np.exp(-((ny - horizon) ** 2) / 0.0006)
    img += band[..., None] * pal[3] * 0.55 * glow
    # 上空渐变
    sky = np.clip((horizon - ny) / max(1e-6, horizon), 0, 1)
    img += (sky ** 2)[..., None] * pal[1] * 0.45
    img = 1.0 - np.exp(-img * 1.2)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_circuit(spec, t):
    """电路板：直角走线 + 焊盘 + 过孔。

    走线用局部窗口光栅化（线段到像素的最近距离），不做逐点循环。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 5))
    traces = int(spec.get("traces", 60))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "aurora"), t)

    img = np.zeros((H, W, 3), dtype=np.float32)
    img[:] = pal[0] * 0.5
    mask = np.zeros((H, W), dtype=np.float32)
    pads = np.zeros((H, W), dtype=np.float32)

    def seg(x0, y0, x1, y1, thick):
        """在局部窗口里画一条线（用距离场）。"""
        bx0, bx1 = int(max(0, min(x0, x1) - thick * 3)), int(min(W, max(x0, x1) + thick * 3))
        by0, by1 = int(max(0, min(y0, y1) - thick * 3)), int(min(H, max(y0, y1) + thick * 3))
        if bx1 <= bx0 or by1 <= by0:
            return
        yy, xx = np.mgrid[by0:by1, bx0:bx1].astype(np.float32)
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        if L2 < 1e-6:
            return
        tt = np.clip(((xx - x0) * dx + (yy - y0) * dy) / L2, 0, 1)
        px, py = x0 + tt * dx, y0 + tt * dy
        d = np.sqrt((xx - px) ** 2 + (yy - py) ** 2)
        m = np.clip(1.0 - (d - thick) / max(1.0, thick * 0.8), 0, 1)
        mask[by0:by1, bx0:bx1] = np.maximum(mask[by0:by1, bx0:bx1], m)

    step = min(W, H) / float(spec.get("grid", 16))
    for i in range(traces):
        x = round(rng.uniform(0, W) / step) * step
        y = round(rng.uniform(0, H) / step) * step
        L = int(rng.integers(2, 7))
        dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        dx, dy = dirs[int(rng.integers(0, 4))]
        for _ in range(L):
            nx2, ny2 = x + dx * step * int(rng.integers(1, 4)), y + dy * step * int(rng.integers(1, 4))
            seg(x, y, nx2, y, step * 0.16)
            seg(nx2, y, nx2, ny2, step * 0.16)
            x, y = nx2, ny2
            if rng.random() < 0.6:
                dx, dy = (dy, dx) if rng.random() < 0.5 else (-dy, -dx)
        # 焊盘
        pr = step * 0.3
        cx, cy = int(x), int(y)
        x0, x1 = max(0, int(cx - pr * 2)), min(W, int(cx + pr * 2) + 1)
        y0, y1 = max(0, int(cy - pr * 2)), min(H, int(cy + pr * 2) + 1)
        if x1 > x0 and y1 > y0:
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
            d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
            ring = np.clip(1.0 - np.abs(d - pr) / max(1.0, pr * 0.45), 0, 1)
            pads[y0:y1, x0:x1] = np.maximum(pads[y0:y1, x0:x1], ring)

    img += mask[..., None] * pal[1] * 1.0
    img += pads[..., None] * pal[3]
    # 板底噪点
    tex = sample_tex(make_fbm_tex(seed + 7, 5), nx_, ny_) if False else None
    img = 1.0 - np.exp(-img * 1.25)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_liquid(spec, t):
    """流体：多次域扭曲 + 镜面高光，像流动的金属或水银。"""
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 11))
    nx, ny = _grid(W, H)
    iters = int(spec.get("iters", 3))
    sc = float(spec.get("scale", 1.2))

    T = make_fbm_tex(seed, 6)
    x, y = nx * sc, ny * sc * (H / W)
    for i in range(iters):
        wx = sample_tex(T, x + 0.13 * i, y)
        wy = sample_tex(T, x, y + 0.21 * i)
        x = x + 0.55 * (wx - 0.5) + t * 0.25
        y = y + 0.55 * (wy - 0.5)

    h = sample_tex(make_fbm_tex(seed + 29, 6), x, y)
    h = (h - h.min()) / (h.max() - h.min() + 1e-9)

    # 用高度场的梯度做镜面高光（伪法线）
    gy, gx = np.gradient(h)
    spec_light = np.clip(1.0 - np.sqrt(gx ** 2 + gy ** 2) * 26.0, 0, 1) ** 1.5

    pal = _palette(spec.get("palette", "ocean"), t)
    img = _ramp(h, pal)
    img = img * (0.55 + 0.75 * spec_light[..., None])
    img = 1.0 - np.exp(-img * 1.35)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_halftone(spec, t):
    """半调网点：印刷风/波普风，网点半径随底层明暗变化。"""
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 6))
    nx, ny = _grid(W, H)
    cell = float(spec.get("cell", 14.0))
    ang = float(spec.get("angle", 0.35)) + t * 0.2

    # 底层明暗场
    base = sample_tex(make_fbm_tex(seed, 5), nx * 1.4, ny * 1.4)
    base = (base - base.min()) / (base.max() - base.min() + 1e-9)

    # 旋转坐标后做网格
    ca, sa = math.cos(ang), math.sin(ang)
    u = (nx * ca - ny * sa) * W / cell
    v = (nx * sa + ny * ca) * H / cell
    fu, fv = u - np.floor(u), v - np.floor(v)
    d = np.sqrt((fu - 0.5) ** 2 + (fv - 0.5) ** 2)

    radius = (1.0 - base) * 0.62
    dot = np.clip((radius - d) * 26.0, 0, 1)

    pal = _palette(spec.get("palette", "mono"), t)
    paper = pal[3] * 0.3 + np.array([0.97, 0.96, 0.94], dtype=np.float32) * 0.7
    ink = pal[0] * 0.7 + np.array([0.08, 0.08, 0.10], dtype=np.float32) * 0.3
    img = paper * (1 - dot[..., None]) + ink * dot[..., None]
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)




# ══════════════════ 第三批：现代技法 ══════════════════

def g_sdf(spec, t):
    """3D 场景：解析光线求交 + 软阴影 + 环境光遮蔽。

    不用 raymarching 步进（每像素几十次 SDF 求值，480² 要十几秒），
    球体与平面的光线求交有闭式解，一次算完就能拿到精确交点，
    阴影再对光源方向做一次求交即可。这是实时光栅化里的经典做法。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 4))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "violet"), t)
    nballs = int(spec.get("balls", 5))

    # 相机：位于 z=+3 看向原点，fov 控制视野
    fov = float(spec.get("fov", 1.15))
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u = (xx / W - 0.5) * 2.0 * (W / H)
    v = (yy / H - 0.5) * 2.0
    dirx, diry, dirz = u, v, np.full_like(u, -1.0 / fov)
    norm = np.sqrt(dirx ** 2 + diry ** 2 + dirz ** 2)
    dirx, diry, dirz = dirx / norm, diry / norm, dirz / norm
    ox, oy, oz = 0.0, 0.15, 2.05

    # 球体集合（随时间做小幅环绕）
    balls = []
    for i in range(nballs):
        ang0 = i / nballs * TAU
        ang = ang0 + t * TAU * 0.15
        r = 0.40 + 0.20 * math.sin(i * 2.1)
        cx = math.cos(ang) * (0.72 + 0.30 * math.sin(i * 1.7))
        cy = 0.10 + math.sin(ang * 1.3) * 0.55
        cz = math.sin(ang) * 0.55
        balls.append((np.float32(cx), np.float32(cy), np.float32(cz), np.float32(r)))

    best_t = np.full((H, W), 1e9, dtype=np.float32)
    hit_id = np.full((H, W), -1, dtype=np.int32)
    nrm = np.zeros((H, W, 3), dtype=np.float32)

    for bi, (cx, cy, cz, r) in enumerate(balls):
        # 球求交：|o + t d - c|² = r²
        ocx, ocy, ocz = ox - cx, oy - cy, oz - cz
        b = ocx * dirx + ocy * diry + ocz * dirz
        c = ocx * ocx + ocy * ocy + ocz * ocz - r * r
        disc = b * b - c
        hit = disc > 0
        sq = np.sqrt(np.maximum(disc, 0))
        tt = -b - sq
        ok = hit & (tt > 0.01) & (tt < best_t)
        if not ok.any():
            continue
        best_t = np.where(ok, tt, best_t)
        hit_id = np.where(ok, bi, hit_id)
        px = ox + dirx * tt
        py = oy + diry * tt
        pz = oz + dirz * tt
        nx_, ny_, nz_ = (px - cx) / r, (py - cy) / r, (pz - cz) / r
        nrm = np.where(ok[..., None], np.stack([nx_, ny_, nz_], axis=-1), nrm)

    # 地面（y = -1.1 平面）
    pg = (-1.1 - oy) / np.where(np.abs(diry) < 1e-6, 1e-6, diry)
    ground = (pg > 0.01) & (pg < best_t)
    best_t = np.where(ground, pg, best_t)
    gx = ox + dirx * pg
    gz = oz + dirz * pg
    nrm = np.where(ground[..., None], np.array([0.0, 1.0, 0.0], dtype=np.float32), nrm)

    hitany = hit_id >= 0
    # 光照：主光方向 + 半球环境光
    lx, ly, lz = -0.45, 0.86, 0.35
    ln = math.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / ln, ly / ln, lz / ln
    diff = np.clip(nrm[..., 0] * lx + nrm[..., 1] * ly + nrm[..., 2] * lz, 0, 1)

    px = ox + dirx * best_t
    py = oy + diry * best_t
    pz = oz + dirz * best_t

    # 软阴影：朝光源走一小段再求交
    sh = np.ones((H, W), dtype=np.float32)
    acc = np.zeros((H, W), dtype=np.float32)
    for k in range(1, 5):
        sx, sy, sz = px + lx * k * 0.22, py + ly * k * 0.22, pz + lz * k * 0.22
        for (cx, cy, cz, r) in balls:
            dd = np.sqrt((sx - cx) ** 2 + (sy - cy) ** 2 + (sz - cz) ** 2) - r
            acc = np.maximum(acc, np.clip(1.0 - dd * 6.0, 0, 1))
    sh = np.clip(1.0 - acc * 0.72, 0.28, 1.0)

    # 环境光遮蔽：法线方向的稀疏采样近似
    ao = np.clip(0.55 + 0.45 * nrm[..., 1], 0, 1)

    shade = diff * sh * 1.05 + ao * 0.55

    # 物体按 id 上色。用调色板偏亮的一端，否则整张图会糊成一团深色
    # （实测 pal[0] 做物体色时，暗紫背景配暗紫球，几乎看不出立体感）。
    obj_col = np.zeros((H, W, 3), dtype=np.float32)
    for bi in range(nballs):
        cc = pal[2 + (bi % max(1, len(pal) - 2))]
        obj_col = np.where((hit_id == bi)[..., None], cc, obj_col)
    obj_col = np.where(ground[..., None], pal[1] * 0.55, obj_col)

    # 背景：垂直渐变，上亮下暗，给主体当衬底
    bg = pal[2] * (0.22 + 0.42 * (1 - yy / H))[..., None] + pal[1] * 0.10
    img = np.where(hitany[..., None] | ground[..., None], obj_col * shade[..., None], bg)

    # 远处雾化
    fog = np.clip(best_t / 7.0, 0, 1)[..., None]
    img = img * (1 - fog * 0.45) + pal[0] * fog * 0.45

    img = 1.0 - np.exp(-np.clip(img, 0, None) * 1.9)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_reaction(spec, t):
    """Gray-Scott 反应扩散：图灵斑图，现代生成艺术的标志性效果。

    两次状态场 A/B 互相作用，B 吃掉 A、A 又被补回，
    稳定后自然长出斑点/条纹/迷宫——不是画出来的，是「长」出来的。

    性能要点：图灵斑图要上千步才长满，直接在 480² 上跑要二十几秒。
    这里把模拟场固定压到长边 ≤ 256，跑够步数后再放大——图案本身是低频的，
    放大后几乎看不出损失，速度却快一个量级。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 2))
    steps = int(spec.get("steps", 1100))
    feed = float(spec.get("feed", 0.0367))
    kill = float(spec.get("kill", 0.0649))
    da, db, dt = 1.0, 0.5, 1.0

    # 模拟分辨率：长边不超过 sim（默认 256）
    sim = int(spec.get("sim", 192))
    sc = min(1.0, sim / max(W, H))
    sw, sh = max(64, int(W * sc)), max(64, int(H * sc))

    rng = np.random.default_rng(seed)
    A = np.ones((sh, sw), dtype=np.float32)
    B = np.zeros((sh, sw), dtype=np.float32)

    # 撒种子：数量随面积放大，否则长不满整幅
    nseeds = int(spec.get("seeds", 28))
    for _ in range(nseeds):
        cx, cy = int(rng.integers(0, sw)), int(rng.integers(0, sh))
        r = int(rng.integers(max(2, min(sw, sh) // 50), max(3, min(sw, sh) // 16)))
        y0, y1 = max(0, cy - r), min(sh, cy + r)
        x0, x1 = max(0, cx - r), min(sw, cx + r)
        B[y0:y1, x0:x1] = 1.0
        A[y0:y1, x0:x1] = 0.0

    # t 控制生长进度，静态图（t=0）直接跑满
    run = steps if t <= 0.0 else max(1, int(steps * (0.25 + 0.75 * t)))

    def lap(Z):
        return (np.roll(Z, 1, 0) + np.roll(Z, -1, 0)
                + np.roll(Z, 1, 1) + np.roll(Z, -1, 1) - 4 * Z)

    for _ in range(run):
        R = A * B * B
        A += (da * lap(A) - R + feed * (1 - A)) * dt
        B += (db * lap(B) + R - (kill + feed) * B) * dt
        np.clip(A, 0, 1, out=A)
        np.clip(B, 0, 1, out=B)

    v = (B - B.min()) / (B.max() - B.min() + 1e-9)
    if (sw, sh) != (W, H):
        from PIL import Image as _I
        v = np.array(_I.fromarray((v * 255).astype(np.uint8)).resize((W, H), _I.BICUBIC), dtype=np.float32) / 255.0

    pal = _palette(spec.get("palette", "aurora"), t)
    img = _ramp(np.power(np.clip(v, 0, 1), float(spec.get("gamma", 0.85))), pal)
    # 边界锐化：让斑图轮廓更硬，别像糊了一层
    gy, gx = np.gradient(v)
    edge = np.clip(np.sqrt(gx ** 2 + gy ** 2) * 9.0, 0, 1)
    img = np.clip(img * (0.78 + 0.42 * edge[..., None]), 0, 1)
    return (img * 255).astype(np.uint8)


def g_metaball(spec, t):
    """元球：多个球的距离场用软融合相加，边缘自然粘连，像液态金属。

    关键在 smooth-min——直接取最小距离会看到硬边，用指数和才有液体张力。
    """
    W, H = spec["w"], spec["h"]
    n = int(spec.get("balls", 9))
    seed = int(spec.get("seed", 3))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "ocean"), t)

    nx, ny = _grid(W, H)
    aspect = W / H
    nx = (nx - 0.5) * aspect

    # 每个球有基础相位与半径，随时间做李萨如轨迹
    phase = rng.uniform(0, TAU, n).astype(np.float32)
    rad = rng.uniform(0.10, 0.20, n).astype(np.float32)
    amp = rng.uniform(0.16, 0.34, n).astype(np.float32)
    fx = rng.uniform(0.6, 1.7, n).astype(np.float32)
    fy = rng.uniform(0.6, 1.7, n).astype(np.float32)
    base = rng.uniform(-0.18, 0.18, (n, 2)).astype(np.float32)

    field = np.zeros((H, W), dtype=np.float32)
    for i in range(n):
        cx = base[i, 0] + amp[i] * math.sin(phase[i] + t * TAU * 0.8 * fx[i])
        cy = base[i, 1] + amp[i] * math.cos(phase[i] * 1.3 + t * TAU * 0.8 * fy[i])
        d2 = (nx - cx) ** 2 + (ny - 0.5 - cy) ** 2
        # 指数核求和 —— 软融合，球与球之间会自然拉丝
        field += np.exp(-d2 / (2 * rad[i] ** 2)) * rad[i] * 6.0

    # 表面用 smoothstep 而不是简单裁剪：直接 clip 出来是一层雾，
    # 球体没有明确轮廓（实测整张图像一团模糊的光晕）。
    thr = float(spec.get("threshold", 1.0))
    soft = float(spec.get("soft", 0.18))
    x = np.clip((field - thr) / max(1e-6, soft), 0, 1)
    surf = x * x * (3 - 2 * x)
    # 用场的梯度当伪法线算高光，出金属/凝胶质感
    gy, gx = np.gradient(field)
    spec_l = np.clip(1.0 - np.sqrt(gx ** 2 + gy ** 2) * 60.0, 0, 1) ** 2

    img = _ramp(np.clip(field / 2.4, 0, 1), pal)
    # 球外压暗、球面提亮，形成清晰轮廓
    img = img * (0.12 + 1.05 * surf[..., None])
    img += spec_l[..., None] * 0.55 * surf[..., None]
    img = 1.0 - np.exp(-np.clip(img, 0, None) * 1.7)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)




def g_truchet(spec, t):
    """Truchet 瓷砖：每格随机放置对角圆弧，相邻格自然接成连续曲线。

    这是现代平面设计里最常见的一类程序化图案——单格只用两种取法，
    整体却会长出流动的迷宫。全部用距离场向量化光栅化，没有逐格绘制。
    """
    W, H = spec["w"], spec["h"]
    cols = int(spec.get("cols", 12))
    rows = max(1, int(round(cols * H / W)))
    seed = int(spec.get("seed", 3))
    chord = float(spec.get("thickness", 0.075))
    pal = _palette(spec.get("palette", "mono"), t)

    nx, ny = _grid(W, H)
    gx, gy = nx * cols, ny * rows
    cx, cy = np.floor(gx), np.floor(gy)
    fx, fy = (gx - cx).astype(np.float32), (gy - cy).astype(np.float32)

    # 每格 0/1 决定弧线方向。用整点哈希保证抖动稳定、可按 t 缓慢翻转
    r = _h(cx.astype(np.int64), cy.astype(np.int64), seed)
    flip = (r + t * 0.35) % 1.0 > 0.5

    # 方向 A：圆心在 (0,0) 与 (1,1)；方向 B：圆心在 (1,0) 与 (0,1)
    dA1 = np.abs(np.sqrt(fx ** 2 + fy ** 2) - 0.5)
    dA2 = np.abs(np.sqrt((1 - fx) ** 2 + (1 - fy) ** 2) - 0.5)
    dB1 = np.abs(np.sqrt((1 - fx) ** 2 + fy ** 2) - 0.5)
    dB2 = np.abs(np.sqrt(fx ** 2 + (1 - fy) ** 2) - 0.5)
    dist = np.where(flip, np.minimum(dB1, dB2), np.minimum(dA1, dA2))

    line = np.clip(1.0 - dist / max(1e-6, chord), 0, 1)
    # 格线（可选），给图案加结构感
    edge_d = np.minimum(np.minimum(fx, 1 - fx), np.minimum(fy, 1 - fy))
    gridline = np.clip(1.0 - edge_d / 0.010, 0, 1) * float(spec.get('grid', 0.12))

    alpha = np.clip(line + gridline * (1 - line), 0, 1)
    bg = pal[3] * 0.25 + np.array([0.96, 0.95, 0.93], dtype=np.float32) * 0.75
    fg = pal[0] * 0.55 + np.array([0.07, 0.08, 0.10], dtype=np.float32) * 0.45
    img = bg * (1 - alpha[..., None]) + fg * alpha[..., None]
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_ascii(spec, t):
    """ASCII 字符画：把底层生成器当亮度场，映射成字符密度。

    性能要点：逐字符调 ImageDraw.text 实测 4000 个字符要 15 秒。
    改成先把字符集里的每个字符**预渲染成位图**，再按亮度用 numpy 高级索引
    一次性拼贴——同样的输出只要几十毫秒。
    """
    from PIL import Image, ImageDraw, ImageFont
    W, H = spec["w"], spec["h"]
    cols = int(spec.get("cols", 44))
    chars = spec.get("chars", " .`:-=+*oO#%@")
    cw = max(4, W // cols)
    chh = max(6, int(cw * 1.85))            # 字符单元的高宽比
    rows = max(1, H // chh)

    base_spec = {"gen": spec.get("base", "plasma"), "w": cols, "h": rows}
    for k in ("palette", "seed", "scale", "warp"):
        if k in spec:
            base_spec[k] = spec[k]
    arr = gen_render_inner(base_spec, t)
    lum = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]) / 255.0
    lum = np.clip(lum, 0, 1)

    # 预渲染每个字符成灰度位图
    f = ImageFont.truetype(FONT_PATH, max(6, int(cw * 0.98)))
    glyphs = []
    for chd in chars:
        g = Image.new("L", (cw, chh), 0)
        if chd != " ":
            ImageDraw.Draw(g).text((0, 0), chd, font=f, fill=255)
        glyphs.append(np.array(g, dtype=np.float32) / 255.0)
    G = np.stack(glyphs)                      # (nc, chh, cw)

    n = len(chars) - 1
    idx = np.clip((lum * n).astype(np.int32), 0, n)
    # 拼贴：把每个单元的字形按索引取出来，拼成大图
    canvas = G[idx]                           # (rows, cols, chh, cw)
    canvas = canvas.transpose(0, 2, 1, 3).reshape(rows * chh, cols * cw)
    if (cols * cw, rows * chh) != (W, H):
        canvas = np.array(Image.fromarray((canvas * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR),
                          dtype=np.float32) / 255.0

    pal = _palette(spec.get("palette", "mono"), t)
    bg = pal[0] * 0.85
    fg = pal[3] * 0.9 + np.array([1, 1, 1], dtype=np.float32) * 0.1
    img = bg * (1 - canvas[..., None]) + fg * canvas[..., None]
    # 底图颜色微弱透出，避免整张图只有黑白
    # 底图颜色微弱透出，避免整张图只有黑白（arr 是低分辨率，要先放大）
    base_col = np.array(Image.fromarray(arr).resize((W, H), Image.BILINEAR), dtype=np.float32) / 255.0
    img = img * 0.82 + base_col * 0.18
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_lsystem(spec, t):
    """L-system 植物：递归重写生成枝干，turtle 解释成线段。

    构图要点：不同规则的枝干长度差得极远，直接以固定起始段长绘制，
    结果不是冲出画布就是缩在角落（实测主干会顶穿画面顶部）。
    所以先只算坐标、不求包围盒，再按包围盒整体缩放平移到画布中央——
    任何规则都能自动铺满画面。
    """
    from PIL import Image, ImageDraw
    W, H = spec["w"], spec["h"]
    pal = _palette(spec.get("palette", "aurora"), t)
    presets = {
        "weed":  dict(axiom="F", rules={"F": "F[+F]F[-F]F"}, angle=22.5, iters=4),
        "bush":  dict(axiom="X", rules={"X": "F+[[X]-X]-F[-FX]+X", "F": "FF"}, angle=25.0, iters=4),
        "fern":  dict(axiom="X", rules={"X": "F-[[X]+X]+F[+FX]-X", "F": "FF"}, angle=22.5, iters=5),
        "tree":  dict(axiom="F", rules={"F": "FF+[+F-F-F]-[-F+F+F]"}, angle=22.5, iters=4),
        "coral": dict(axiom="F", rules={"F": "F[+F]F[-F][F]"}, angle=30.0, iters=5),
    }
    preset = presets.get(spec.get("preset", "fern"), presets["fern"])
    axiom = spec.get("axiom", preset["axiom"])
    rules = spec.get("rules", preset["rules"])
    angle = math.radians(float(spec.get("angle", preset["angle"])))
    iters = int(spec.get("iters", preset["iters"]))
    taper = float(spec.get("taper", 0.965))
    shrink = float(spec.get("shrink", 0.80))
    budget = int(spec.get("budget", 120000))

    s = axiom
    for _ in range(iters):
        s2 = "".join(rules.get(c, c) for c in s)
        s = s2
        if len(s) > budget:
            s = s[:budget]
            break

    # ── 第一遍：只算几何，不求包围盒 ──
    segs = []
    x = y = 0.0
    a = -math.pi / 2
    seg = 1.0
    stack = []
    limit = len(s) if t <= 0 else int(len(s) * (0.3 + 0.7 * t))
    for idx, c in enumerate(s):
        if idx >= limit:
            break
        if c in "FfG":
            nx_, ny_ = x + math.cos(a) * seg, y + math.sin(a) * seg
            segs.append((x, y, nx_, ny_, len(stack)))
            x, y = nx_, ny_
            seg *= taper
        elif c == "+":
            a -= angle
        elif c == "-":
            a += angle
        elif c == "[":
            stack.append((x, y, a, seg))
            seg *= shrink
        elif c == "]":
            if stack:
                x, y, a, seg = stack.pop()

    img = Image.new("RGB", (W, H), tuple(int(c * 255) for c in pal[0]))
    if not segs:
        return np.array(img, dtype=np.uint8)

    # ── 第二遍：包围盒 → 缩放平移到画布中央 ──
    xs = [p0[0] for p0 in segs] + [p0[2] for p0 in segs]
    ys = [p0[1] for p0 in segs] + [p0[3] for p0 in segs]
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    spanx = max(maxx - minx, 1e-6)
    spany = max(maxy - miny, 1e-6)
    margin = float(spec.get("margin", 0.90))
    scale = min(W * margin / spanx, H * margin / spany)
    ox = W / 2 - (minx + maxx) / 2 * scale
    oy = H / 2 - (miny + maxy) / 2 * scale

    d = ImageDraw.Draw(img, "RGBA")
    for x0, y0, x1, y1, depth in segs:
        dd = min(1.0, depth / 7.0)
        col = pal[1 + min(max(0, len(pal) - 2), int(dd * (len(pal) - 2)))]
        alpha = int(140 + 110 * dd)
        w = max(1, int(round(3.5 - dd * 2.6)))
        d.line([(x0 * scale + ox, y0 * scale + oy), (x1 * scale + ox, y1 * scale + oy)],
               fill=(int(col[0] * 255), int(col[1] * 255), int(col[2] * 255), alpha), width=w)
    return np.array(img, dtype=np.uint8)




# ══════════════════ 第四批：风格化与程序化 ══════════════════

def _base_image(spec, t, w=None, h=None):
    """按 spec 的 base 字段渲染一张底层图，供风格化生成器使用。"""
    bs = {"gen": spec.get("base", "plasma"), "w": w or spec["w"], "h": h or spec["h"]}
    for k in ("palette", "seed", "scale", "warp", "gamma"):
        if k in spec:
            bs[k] = spec[k]
    return gen_render_inner(bs, t)


def g_isovoxel(spec, t):
    """等距体素：高度场堆成立方体阵列，按深度排序绘制。

    这是现代建筑/数据可视化的常见风格。难点在正确的绘制顺序——
    等距投影下 (i+j) 小的格子在前方，必须按 (i+j) 递增画，
    否则后画的会盖住本该在前面的体素。
    """
    from PIL import Image, ImageDraw
    W, H = spec["w"], spec["h"]
    n = int(spec.get("grid", 22))
    seed = int(spec.get("seed", 5))
    pal = _palette(spec.get("palette", "violet"), t)
    hmax = float(spec.get("height", 7.0))

    # 高度场
    tex = make_fbm_tex(seed, 5, size=512)
    ii, jj = np.meshgrid(np.arange(n), np.arange(n))
    hh = sample_tex(tex, ii / n * 1.3 + t * 0.05, jj / n * 1.3)
    hh = (hh - hh.min()) / (hh.max() - hh.min() + 1e-9)
    hh = hh ** float(spec.get("pow", 1.5))
    levels = np.maximum(1, np.round(hh * hmax)).astype(int)

    img = Image.new("RGB", (W, H), tuple(int(c * 255) for c in pal[0]))
    d = ImageDraw.Draw(img, "RGBA")

    # 等距投影尺寸：必须按网格规模反算，否则体素会超出画布
    # （实测固定 zoom=1.5 时，22×22 的网格只有左下角露出来）。
    # 等距投影下横向跨度 = (i-j) ∈ [-n, n] → 宽 2n·cw，
    # 纵向跨度 = (i+j) ∈ [0, 2n] → 高 n·cw，剩余空间才留给高度。
    zoom = float(spec.get("zoom", 1.0))
    cw = (W * 0.90 / (2.0 * n)) * zoom
    ch = cw * 0.5
    used_h = n * cw
    zz = max(1.0, (H * 0.86 - used_h) / max(1.0, hmax)) * zoom
    cxp = W / 2
    cyp = (H * 0.86 - used_h) / 2 + used_h * 0.5 - H * 0.02

    def proj(i, j, k):
        return (cxp + (i - j) * cw, cyp + (i + j) * ch - k * zz)

    def shade(col, f):
        return (max(0, min(255, int(col[0] * 255 * f))),
                max(0, min(255, int(col[1] * 255 * f))),
                max(0, min(255, int(col[2] * 255 * f))))

    # 按 (i+j) 从远到近绘制
    for i in range(n):
        for j in range(n):
            k = levels[i, j]
            base = pal[1 + int((i + j) / (2 * n) * (len(pal) - 2))] * 1.15
            # 侧面
            top = proj(i, j, k)
            for kk in range(k):
                p0 = proj(i, j, kk)
                p1 = proj(i + 1, j, kk)
                p2 = proj(i + 1, j, kk + 1)
                p3 = proj(i, j, kk + 1)
                d.polygon([p0, p1, p2, p3], fill=shade(base, 0.62), outline=None)
                q0 = proj(i, j, kk)
                q1 = proj(i, j + 1, kk)
                q2 = proj(i, j + 1, kk + 1)
                q3 = proj(i, j, kk + 1)
                d.polygon([q0, q1, q2, q3], fill=shade(base, 0.40), outline=None)
            # 顶面
            t0 = proj(i, j, k)
            t1 = proj(i + 1, j, k)
            t2 = proj(i + 1, j + 1, k)
            t3 = proj(i, j + 1, k)
            d.polygon([t0, t1, t2, t3], fill=shade(base, 1.0), outline=None)

    return np.array(img, dtype=np.uint8)


def g_dither(spec, t):
    """抖动艺术：用 Bayer 有序抖动把画面压成有限色，1-bit 复古感。

    这是印刷/复古计算机美学的核心技法，比直接量化好看得多——
    抖动把量化误差变成规则网点，暗部层次仍然保留。
    """
    W, H = spec["w"], spec["h"]
    arr = _base_image(spec, t).astype(np.float32) / 255.0
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    size = int(spec.get("matrix", 8))
    bayer = {
        2: [[0, 2], [3, 1]],
        4: [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]],
        8: [[0, 32, 8, 40, 2, 34, 10, 42],
            [48, 16, 56, 24, 50, 18, 58, 26],
            [12, 44, 4, 36, 14, 46, 6, 38],
            [60, 28, 52, 20, 62, 30, 54, 22],
            [3, 35, 11, 43, 1, 33, 9, 41],
            [51, 19, 59, 27, 49, 17, 57, 25],
            [15, 47, 7, 39, 13, 45, 5, 37],
            [63, 31, 55, 23, 61, 29, 53, 21]],
    }.get(size, None)
    if bayer is None:
        bayer = [[(i * 8 + j) for j in range(8)] for i in range(8)]
        size = 8
    M = np.array(bayer, dtype=np.float32) / (size * size)
    tile = np.tile(M, (H // size + 1, W // size + 1))[:H, :W]

    levels = int(spec.get("levels", 2))
    v = lum + (tile - 0.5) / max(1, levels)
    q = np.floor(v * levels) / max(1, levels - 1)
    q = np.clip(q, 0, 1)

    pal = _palette(spec.get("palette", "mono"), t)
    if levels <= 2:
        dark = pal[0] * 0.6 + np.array([0.06, 0.06, 0.07], dtype=np.float32) * 0.4
        light = pal[3] * 0.2 + np.array([0.97, 0.96, 0.94], dtype=np.float32) * 0.8
        img = dark * (1 - q[..., None]) + light * q[..., None]
    else:
        img = _ramp(q, pal)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_glitch(spec, t):
    """故障艺术：块位移 + RGB 通道分离 + 扫描线 + 噪点。

    数据损坏美学（datamosh）。关键是要「局部损坏」而不是整张乱掉——
    按行随机挑选区段做横移，再叠加通道错位，才有真实的信号故障感。
    """
    W, H = spec["w"], spec["h"]
    arr = _base_image(spec, t).astype(np.float32) / 255.0
    rng = np.random.default_rng(int(spec.get("seed", 7)))
    intensity = float(spec.get("intensity", 1.0))

    out = arr.copy()
    # ① 横向条带位移
    nsl = int(28 * intensity)
    for _ in range(nsl):
        y0 = int(rng.integers(0, H))
        bh = int(rng.integers(2, max(3, H // 14)))
        shift = int(rng.normal(0, W * 0.06) * intensity)
        y1 = min(H, y0 + bh)
        out[y0:y1] = np.roll(out[y0:y1], shift, axis=1)

    # ② RGB 通道分离
    sep = int(round(3 * intensity))
    if sep > 0:
        out[:, :, 0] = np.roll(out[:, :, 0], sep, axis=1)
        out[:, :, 2] = np.roll(out[:, :, 2], -sep, axis=1)

    # ③ 扫描线
    lines = float(spec.get("scan", 0.85))
    out[::2] *= lines

    # ④ 噪点与色块
    noise = rng.normal(0, 0.045 * intensity, (H, W, 1))
    out = out + noise
    nblk = int(10 * intensity)
    for _ in range(nblk):
        bx, by = int(rng.integers(0, W)), int(rng.integers(0, H))
        bw, bh = int(rng.integers(4, W // 8 + 5)), int(rng.integers(2, H // 22 + 3))
        col = rng.uniform(0.4, 1.0, 3).astype(np.float32)
        out[by:by + bh, bx:bx + bw] = col

    return (np.clip(out, 0, 1) * 255).astype(np.uint8)




def _box_mean_var(img, r):
    """用积分图算半径 r 的窗口均值与方差，复杂度与窗口大小无关。

    直接 slice 出 (H,W,2r+1,2r+1) 的窗口视图，480² + r=4 就要 74 MB，
    手机上很容易被系统杀掉；积分图只多两份 H×W 的累加数组。
    """
    pad = np.pad(img, r + 1, mode="reflect")
    c = pad.cumsum(0).cumsum(1)
    c2 = (pad * pad).cumsum(0).cumsum(1)

    def area(A):
        return (A[r * 2 + 1:, r * 2 + 1:] - A[:-(r * 2 + 1), r * 2 + 1:]
                - A[r * 2 + 1:, :-(r * 2 + 1)] + A[:-(r * 2 + 1), :-(r * 2 + 1)])

    n = (2 * r + 1) ** 2
    m = area(c) / n
    m2 = area(c2) / n
    v = np.maximum(m2 - m * m, 0)
    return m[:img.shape[0], :img.shape[1]], v[:img.shape[0], :img.shape[1]]


def g_kuwahara(spec, t):
    """Kuwahara 笔触：对四象限分别求均值与方差，取方差最小的那个均值。

    这是非真实感渲染（NPR）里最经典的油画滤镜：平坦区域被抹平、
    边缘被保留，看起来像一坨一坨的笔触。为了速度用积分图算窗口统计。
    """
    W, H = spec["w"], spec["h"]
    arr = _base_image(spec, t).astype(np.float32) / 255.0
    r = max(1, int(spec.get("radius", 3)))

    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    best_v = np.full((H, W), 1e9, dtype=np.float32)
    out = np.zeros((H, W, 3), dtype=np.float32)

    sh_d, sh_r = (2 * r + 1), (2 * r + 1)
    for dy, dx in ((0, 0), (0, sh_r), (sh_d, 0), (sh_d, sh_r)):
        sub = np.roll(np.roll(lum, -dy, axis=0), -dx, axis=1)
        m, v = _box_mean_var(sub, r)
        take = v < best_v
        best_v = np.where(take, v, best_v)
        for ch in range(3):
            subc = np.roll(np.roll(arr[:, :, ch], -dy, axis=0), -dx, axis=1)
            mc, _ = _box_mean_var(subc, r)
            out[:, :, ch] = np.where(take, mc, out[:, :, ch])

    # 笔触感：轻微提高对比，边缘略锐
    out = np.clip((out - 0.5) * float(spec.get("contrast", 1.12)) + 0.5, 0, 1)
    return (out * 255).astype(np.uint8)


def g_nbody(spec, t):
    """N-body 引力粒子：粒子互相吸引，留下的轨迹像星云漩涡。

    用 numpy 一次性算所有粒子对的引力（O(n²) 但向量化），
    n 控制在 300 以内就能在手机上跑得动。
    """
    from PIL import Image, ImageDraw
    W, H = spec["w"], spec["h"]
    n = int(spec.get("particles", 220))
    steps = int(spec.get("steps", 90))
    seed = int(spec.get("seed", 9))
    g = float(spec.get("gravity", 0.004))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "violet"), t)

    # 初始位置：一个圆盘，带轻微旋转
    ang = rng.uniform(0, TAU, n).astype(np.float32)
    rad = (np.sqrt(rng.uniform(0.02, 1.0, n)) * 0.42).astype(np.float32)
    px = (0.5 + rad * np.cos(ang)).astype(np.float32)
    py = (0.5 + rad * np.sin(ang) * 0.85).astype(np.float32)
    # 切向初速，形成漩涡
    vx = (-np.sin(ang) * rad * 1.4).astype(np.float32)
    vy = (np.cos(ang) * rad * 1.4).astype(np.float32)

    img = Image.new("RGB", (W, H), tuple(int(c * 255) for c in pal[0]))
    d = ImageDraw.Draw(img, "RGBA")

    for step in range(steps):
        dx = px[None, :] - px[:, None]
        dy = py[None, :] - py[:, None]
        d2 = dx * dx + dy * dy + 1e-4
        inv = g / d2
        np.fill_diagonal(inv, 0.0)
        ax = (inv * dx).sum(1) * 0.001
        ay = (inv * dy).sum(1) * 0.001
        vx += ax
        vy += ay
        vx *= 0.999
        vy *= 0.999
        npx = px + vx * 0.004
        npy = py + vy * 0.004

        if step % 2 == 0:
            frac = step / max(1, steps - 1)
            col = pal[1 + min(len(pal) - 2, int(frac * (len(pal) - 2)))]
            a = int(40 + 120 * math.sin(frac * math.pi))
            for i in range(n):
                d.line([(px[i] * W, py[i] * H), (npx[i] * W, npy[i] * H)],
                       fill=(int(col[0] * 255), int(col[1] * 255), int(col[2] * 255), a), width=1)
        px, py = npx, npy

    return np.array(img, dtype=np.uint8)


def g_blueprint(spec, t):
    """工程蓝图：深蓝底、白色细线与中心标记，像正式施工图纸。

    结构感来自三级线条：细网格、粗主网格、几何主体（圆/框/标注）。
    """
    from PIL import Image, ImageDraw
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 2))
    rng = np.random.default_rng(seed)

    base = np.array(spec.get("bg", [0.05, 0.16, 0.32]), dtype=np.float32)
    img = Image.new("RGB", (W, H), tuple(int(c * 255) for c in base))
    d = ImageDraw.Draw(img, "RGBA")
    ink = tuple(int(c * 255) for c in (0.75, 0.88, 1.0))

    step = W / float(spec.get("grid", 26))
    # 细网格
    x = 0.0
    while x <= W:
        d.line([(x, 0), (x, H)], fill=ink + (36,), width=1)
        x += step / 5.0
    y = 0.0
    while y <= H:
        d.line([(0, y), (W, y)], fill=ink + (36,), width=1)
        y += step / 5.0
    # 主网格
    x = 0.0
    while x <= W:
        d.line([(x, 0), (x, H)], fill=ink + (95,), width=1)
        x += step
    y = 0.0
    while y <= H:
        d.line([(0, y), (W, y)], fill=ink + (95,), width=1)
        y += step

    # 主体几何：同心圆 + 十字中心线 + 角框
    cx, cy = W * 0.5, H * 0.5
    for i in range(3):
        rr = (0.16 + 0.09 * i) * min(W, H)
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=ink + (190,), width=2)
    d.line([(cx - W * 0.34, cy), (cx + W * 0.34, cy)], fill=ink + (140,), width=1)
    d.line([(cx, cy - H * 0.34), (cx, cy + H * 0.34)], fill=ink + (140,), width=1)

    # 随机子结构：矩形与斜线，位置由 seed 决定
    for _ in range(int(spec.get("parts", 7))):
        bx = int(rng.uniform(W * 0.08, W * 0.82))
        by = int(rng.uniform(H * 0.08, H * 0.82))
        bw = int(rng.uniform(W * 0.06, W * 0.22))
        bh = int(rng.uniform(H * 0.05, H * 0.18))
        d.rectangle([bx, by, bx + bw, by + bh], outline=ink + (170,), width=2)
        d.line([(bx, by), (bx + bw, by + bh)], fill=ink + (80,), width=1)

    # 角部标题栏
    bw, bh = int(W * 0.42), int(H * 0.13)
    bx, by = W - bw - int(W * 0.03), H - bh - int(H * 0.03)
    d.rectangle([bx, by, bx + bw, by + bh], outline=ink + (210,), width=2)
    d.line([(bx, by + bh // 2), (bx + bw, by + bh // 2)], fill=ink + (150,), width=1)
    d.line([(bx, by + bh // 4), (bx + bw, by + bh // 4)], fill=ink + (90,), width=1)

    # 整体加轻微网格透视暗角
    arr = np.array(img, dtype=np.float32) / 255.0
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    vig = 1.0 - 0.28 * (((xx / W - 0.5) ** 2 + (yy / H - 0.5) ** 2) ** 0.5) * 1.6
    arr = np.clip(arr * np.clip(vig, 0.6, 1.0)[..., None], 0, 1)
    return (arr * 255).astype(np.uint8)


GENERATORS = {
    "plasma": g_plasma, "fractal": g_fractal, "meshgrad": g_meshgrad,
    "nebula": g_nebula, "flow": g_flow, "interference": g_interference,
    "voronoi": g_voronoi, "tunnel": g_tunnel, "terrain": g_terrain,
    "bokeh": g_bokeh, "marble": g_marble, "topo": g_topo, "ink": g_ink,
    "grid": g_grid, "circuit": g_circuit, "liquid": g_liquid, "halftone": g_halftone,
    "sdf": g_sdf, "reaction": g_reaction, "metaball": g_metaball,
    "truchet": g_truchet, "ascii": g_ascii, "lsystem": g_lsystem,
    "isovoxel": g_isovoxel, "dither": g_dither, "glitch": g_glitch,
    "kuwahara": g_kuwahara, "nbody": g_nbody, "blueprint": g_blueprint,
}


def gen_render_inner(spec, t=0.0):
    """给 ascii 生成器用的内部渲染，直接按 gen 键调用，不做 spec 归一化。"""
    fn = GENERATORS.get(spec.get("gen", "plasma"))
    if fn is None:
        raise SystemExit("未知生成器: " + str(spec.get("gen")))
    return fn(spec, float(t))


def render(spec, t=0.0):
    """统一入口。spec 里必须带 w/h。"""
    kind = spec.get("gen", spec.get("type", "plasma"))
    fn = GENERATORS.get(kind)
    if fn is None:
        raise SystemExit(f"未知生成器: {kind}（可选 {', '.join(GENERATORS)}）")
    return fn(spec, float(t))

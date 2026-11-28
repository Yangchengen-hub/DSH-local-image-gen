#!/usr/bin/env python3
"""
gen — 纯数值高级图形生成核心（numpy 向量化，CPU 即可）。

所有生成器签名统一为 gen(spec, t) -> uint8 ndarray (H, W, 3)。
t ∈ [0,1] 是时间参数：静态出图固定传 0，视频逐帧扫过 0→1。
不依赖任何模型，不联网。
"""
import math
import numpy as np

TAU = math.pi * 2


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
    """流场 / 曲线艺术：用 fbm 的梯度做方向场，积分出丝线。"""
    from PIL import Image, ImageDraw
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 8))
    nlines = int(spec.get("lines", 420))
    steps = int(spec.get("steps", 90))
    pal = _palette(spec.get("palette", "aurora"), t)

    bg = Image.new("RGB", (W, H), tuple((pal[0] * 255).astype(int).tolist()))
    d = ImageDraw.Draw(bg, "RGBA")
    rng = np.random.default_rng(seed)

    def ang(x, y):
        return fbm(np.array([x / W * 4]), np.array([y / H * 4]), 4, seed)[0] * TAU * 2

    for i in range(nlines):
        x = rng.uniform(0, W)
        y = rng.uniform(0, H)
        pts = []
        for s in range(steps):
            a = ang(x, y)
            x += math.cos(a) * 2.4
            y += math.sin(a) * 2.4
            x = (x + W) % W
            y = (y + H) % H
            pts.append((x, y))
        fi = i / max(1, nlines - 1)
        col = pal[min(len(pal) - 1, int(fi * (len(pal) - 1) + 0.5))]
        alpha = int(60 + 150 * (0.5 + 0.5 * math.sin(fi * TAU + t * TAU)))
        c = (int(col[0] * 255), int(col[1] * 255), int(col[2] * 255), alpha)
        if len(pts) > 1:
            d.line(pts, fill=c, width=1)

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


GENERATORS = {
    "plasma": g_plasma, "fractal": g_fractal, "meshgrad": g_meshgrad,
    "nebula": g_nebula, "flow": g_flow, "interference": g_interference,
    "voronoi": g_voronoi, "tunnel": g_tunnel, "terrain": g_terrain,
}


def render(spec, t=0.0):
    """统一入口。spec 里必须带 w/h。"""
    kind = spec.get("gen", spec.get("type", "plasma"))
    fn = GENERATORS.get(kind)
    if fn is None:
        raise SystemExit(f"未知生成器: {kind}（可选 {', '.join(GENERATORS)}）")
    return fn(spec, float(t))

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
    """网格渐变：最近色斑 + softmax 混合。

    前两版都是「加权平均所有光斑」，值域被平均掉，出来仍是一片纯色。
    正确做法不是平均，而是**让每个像素归属最近的那个色斑**，
    只在交界处做 softmax 平滑——这样才有色块与过渡，才是 mesh gradient。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 12))
    n = int(spec.get("blobs", 9))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "violet"), t)
    nx, ny = _grid(W, H)

    tex = make_fbm_tex(seed + 3, 5, size=512)
    warp = sample_tex(tex, nx * 1.3 + t * 0.04, ny * 1.3) - 0.5
    px = nx + warp * 0.16
    py = ny + warp * 0.16

    cx = rng.uniform(-0.25, 1.25, n)
    cy = rng.uniform(-0.25, 1.25, n)
    phase = rng.uniform(0, TAU, n)
    soft = float(spec.get("softness", 0.10))

    # 每个色斑给一个调色板位置
    tone = np.linspace(0.08, 0.95, n)

    dists = np.empty((n, H, W), dtype=np.float32)
    for i in range(n):
        ox = 0.12 * math.sin(t * TAU + phase[i])
        oy = 0.12 * math.cos(t * TAU + phase[i] * 1.3)
        dists[i] = (px - cx[i] - ox) ** 2 + (py - cy[i] - oy) ** 2

    dmin = dists.min(axis=0)
    w = np.exp(-(dists - dmin[None]) / soft)
    wsum = w.sum(axis=0) + 1e-9
    v = (w * tone[:, None, None]).sum(axis=0) / wsum
    v = (v - v.min()) / (v.max() - v.min() + 1e-9)

    img = _ramp(0.10 + v * 0.85, pal)
    det = sample_tex(make_fbm_tex(seed + 61, 5, size=512), nx * 4.0, ny * 4.0)
    img = np.clip(img * (0.94 + 0.12 * det[..., None]), 0, 1)
    grad = np.linspace(1.0, 0.72, H, dtype=np.float32)[:, None]
    return (np.clip(img * grad[..., None], 0, 1) * 255).astype(np.uint8)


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
    """波干涉：多波源相乘 + 锐化 + 色相分离。

    旧版把各波源相加再平均，结果是一片灰白雾（对比度被平均掉了）。
    改成**相乘**——波峰相遇才亮、相消处全黑，条纹立刻锐利。
    再把三个不同频率的干涉图分别送进 RGB，得到色散边缘。
    """
    W, H = spec["w"], spec["h"]
    nx, ny = _grid(W, H)
    n = int(spec.get("sources", 6))
    seed = int(spec.get("seed", 2))
    rng = np.random.default_rng(seed)
    sx = rng.uniform(0.1, 0.9, n)
    sy = rng.uniform(0.1, 0.9, n)
    freq = float(spec.get("freq", 30))
    sharp = float(spec.get("sharp", 2.2))

    chans = []
    for c in range(3):
        acc = np.ones((H, W), dtype=np.float32)
        for i in range(n):
            d = np.sqrt((nx - sx[i]) ** 2 + (ny - sy[i]) ** 2)
            acc *= np.cos(d * freq * (1.0 + c * 0.06) - t * TAU * 2 + i)
        chans.append(acc)

    out = np.stack(chans, axis=-1)
    out = (out + 1) * 0.5
    out = np.power(np.clip(out, 0, 1), sharp)
    out = (out - out.min()) / (out.max() - out.min() + 1e-9)

    pal = _palette(spec.get("palette", "mono"), t)
    lum = out.mean(axis=2, keepdims=True)
    tint = (out - lum) * 1.4
    base = _ramp(lum[..., 0], pal)
    img = np.clip(base * (0.72 + 1.05 * lum) + tint * 0.45, 0, 1)
    return (img * 255).astype(np.uint8)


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
    """2.5D 地形：高度场分层着色（水/滩/草/岩/雪）+ 法线光照。

    旧版把 fbm 映射到一条橙色渐变，看起来像「流光的布」而不是地貌。
    真正像地形靠**按高度分层**：水、沙滩、草地、岩石、雪各自不同色，
    再叠加高度法线的明暗与远处雾。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 9))
    nx, ny = _grid(W, H)
    sc = float(spec.get("scale", 4.0))

    # 透视不能用 1/(a+ny)：靠近画面底部时它趋于无穷，
    # 纹理被拉成一条条纵向丝带（实测就是这样）。改成温和的线性压缩。
    # 采样跨度必须 <1 个纹理周期，否则画面上会看到整齐的横向重复。
    # 同时保留轻微透视：远处压缩、近处展开。
    persp = 0.55 + ny * 0.65
    x = nx * 0.26 * sc * persp
    y = (ny * 0.62 + t * 0.04) * 0.30
    # 单层 fbm 只有低频起伏，看起来像色斑不像山。
    # 叠一层高频细节（约 3 倍频）才有沟壑与碎石感。
    hgt = sample_tex(make_fbm_tex(seed, 6, size=1024), x, y)
    hgt = hgt * 0.72 + sample_tex(make_fbm_tex(seed + 19, 5, size=1024),
                                  x * 3.1 + 0.4, y * 3.1 + 0.2) * 0.28

    ridge = 1.0 - np.abs(hgt * 2 - 1)
    v = 0.40 * hgt + 0.60 * ridge
    v = (v - v.min()) / (v.max() - v.min() + 1e-9)
    v = np.power(v, float(spec.get("gamma", 1.25)))

    gy, gx = np.gradient(v)
    light = np.clip(0.55 - (gx * 26.0 + gy * 18.0), 0.12, 1.35)

    WATER = np.array([0.03, 0.12, 0.26], np.float32)
    SAND  = np.array([0.72, 0.66, 0.45], np.float32)
    GRASS = np.array([0.24, 0.46, 0.22], np.float32)
    ROCK  = np.array([0.40, 0.38, 0.36], np.float32)
    SNOW  = np.array([0.95, 0.96, 0.99], np.float32)

    hw = float(spec.get("water", 0.30))
    img = np.broadcast_to(GRASS, (H, W, 3)).copy()
    img = np.where((v < hw)[..., None], WATER, img)
    img = np.where(((v >= hw) & (v < hw + 0.045))[..., None], SAND, img)
    img = np.where(((v >= 0.60) & (v < 0.80))[..., None], ROCK, img)
    img = np.where((v >= 0.80)[..., None], SNOW, img)

    depth = (0.45 + 0.65 * v)[..., None]
    img = img * depth * light[..., None]

    wet = np.clip(1.0 - v / max(1e-6, hw), 0, 1) ** 2
    img = img + wet[..., None] * np.array([0.20, 0.42, 0.62], np.float32) * 0.55

    fog = (ny ** 1.6)[..., None] * 0.42
    img = img * (1 - fog) + np.array([0.62, 0.72, 0.82], np.float32) * fog

    img = 1.0 - np.exp(-np.clip(img, 0, None) * 1.18)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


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
    for i, (mult, w) in enumerate([(1.0, 1.0), (2.3, 0.62), (4.7, 0.40), (9.1, 0.22)]):
        f = base_f * mult
        warp = sample_tex(texA, nx * (0.3 * mult) + t * 0.03, ny * (0.3 * mult))
        warp2 = sample_tex(texB, nx * (0.21 * mult), ny * (0.27 * mult) + t * 0.02)
        arg = (nx * f * math.cos(0.5 + i * 0.7) + ny * f * math.sin(0.5 + i * 0.7)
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
    """Gray-Scott 反应扩散：图灵斑图。

    返工点：初版用 seeds=60 疯狂撒种 + 紫底，结果是一片紫上浮着稀疏裂纹，
    既不像斑图也很突兀。图灵斑图要的是**均匀细密的迷宫纹**，
    所以撒种要少而均匀、迭代要够、配色用低对比双色调。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 2))
    steps = int(spec.get("steps", 1400))
    feed = float(spec.get("feed", 0.0367))
    kill = float(spec.get("kill", 0.0649))
    da, db, dt = 1.0, 0.5, 1.0

    sim = int(spec.get("sim", 192))
    sc = min(1.0, sim / max(W, H))
    sw, sh = max(64, int(W * sc)), max(64, int(H * sc))

    rng = np.random.default_rng(seed)
    A = np.ones((sh, sw), dtype=np.float32)
    B = np.zeros((sh, sw), dtype=np.float32)

    # 撒种要少而均匀：几颗小种子足够长满，撒太多会提前饱和成大片同色
    nseeds = int(spec.get("seeds", 6))
    for _ in range(nseeds):
        cx = int(rng.integers(sh * 0 + sw // 5, sw - sw // 5))
        cy = int(rng.integers(sh // 5, sh - sh // 5))
        r = max(2, min(sw, sh) // 28)
        y0, y1 = max(0, cy - r), min(sh, cy + r)
        x0, x1 = max(0, cx - r), min(sw, cx + r)
        B[y0:y1, x0:x1] = 1.0
        A[y0:y1, x0:x1] = 0.0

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
        v = np.array(_I.fromarray((v * 255).astype(np.uint8)).resize((W, H), _I.BICUBIC),
                     dtype=np.float32) / 255.0

    # 低对比双色调：底色用调色板暗端，斑纹用中间色。
    # 原来直接 _ramp 到高饱和紫，反差过大显得突兀。
    pal = _palette(spec.get("palette", "aurora"), t)
    bgc = pal[0] * 0.75 + pal[1] * 0.25
    fgc = pal[2] * 0.62 + pal[3] * 0.38
    fg = np.power(np.clip(v, 0, 1), float(spec.get("gamma", 0.92)))
    img = bgc[None, None, :] * (1 - fg[..., None]) + fgc[None, None, :] * fg[..., None]

    # 把 v 当高度场做一次斜向光照，斑纹立刻有凹凸起伏，
    # 否则整张是均匀布纹、非常平。
    gy, gx = np.gradient(v)
    lx, ly = -0.62, -0.55
    shade = np.clip(0.86 - (gx * lx + gy * ly) * 22.0, 0.45, 1.45)
    img = np.clip(img * shade[..., None], 0, 1)

    # 边缘提亮，纹路更清晰
    edge = np.clip(np.sqrt(gx ** 2 + gy ** 2) * 4.5, 0, 1)
    img = np.clip(img + edge[..., None] * fgc * 0.22, 0, 1)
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




# ══════════════════ 第五批：光线追踪 / 城市 / 排版 / 形状文法 ══════════════════

def g_raytrace(spec, t):
    """真·光线追踪：球体场景 + 镜面反射 + 折射 + 软阴影。

    和 sdf 那版不同，这里做的是**递归反弹**：光线打到镜面球会再发一条反射线，
    打到玻璃球会折射进去。为了让手机上跑得动，内部按 sim 降分辨率渲染再放大。
    """
    W, H = spec["w"], spec["h"]
    sim = int(spec.get("sim", 300))
    sc = min(1.0, sim / max(W, H))
    sw, sh = max(64, int(W * sc)), max(64, int(H * sc))

    seed = int(spec.get("seed", 4))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "ocean"), t)
    bounces = int(spec.get("bounces", 2))
    fov = float(spec.get("fov", 1.6))
    nball = int(spec.get("balls", 5))

    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    u = (xx / sw - 0.5) * 2.0 * (W / H)
    v = (yy / sh - 0.5) * 2.0
    d = np.stack([u, v, np.full_like(u, -fov)], axis=-1)
    d /= np.linalg.norm(d, axis=-1, keepdims=True)

    # 材质：albedo / 反射率 / 折射率
    balls = []
    mats = []
    for i in range(nball):
        ang = i / nball * TAU + t * TAU * 0.2
        r = 0.30 + 0.11 * math.sin(i * 2.3)
        cx = math.cos(ang) * (0.85 + 0.30 * math.sin(i * 1.9))
        cy = math.sin(ang * 1.4) * 0.34 + 0.46
        cz = math.sin(ang * 1.1) * 0.62
        balls.append((cx, cy, cz, r))
        kind = i % 3
        base = pal[1 + (i % max(1, len(pal) - 1))]
        # 材质只做「镜面 / 半透明 / 哑光」三种。
        # 真折射在低分辨率 + 少反弹下会打出大量噪点（实测球面上全是麻点），
        # 半透明加高光反而干净锐利。
        if kind == 0:
            mats.append((np.array(base, np.float32), 0.70, 0.0))
        elif kind == 1:
            mats.append((np.array(np.clip(base * 1.5 + 0.12, 0, 1), np.float32), 0.30, 0.42))
        else:
            mats.append((np.array(base, np.float32), 0.12, 0.0))

    cam = np.array([0.0, 0.25, 2.25], dtype=np.float32)
    pix = np.zeros((sh, sw, 3), dtype=np.float32)
    thr = np.ones((sh, sw, 3), dtype=np.float32)
    ox = np.full((sh, sw), cam[0], np.float32)
    oy = np.full((sh, sw), cam[1], np.float32)
    oz = np.full((sh, sw), cam[2], np.float32)
    dx, dy, dz = d[..., 0].copy(), d[..., 1].copy(), d[..., 2].copy()

    light = np.array([-0.5, 0.82, 0.35], dtype=np.float32)
    light /= np.linalg.norm(light)

    for bounce in range(bounces + 1):
        best = np.full((sh, sw), 1e9, dtype=np.float32)
        hitn = np.zeros((sh, sw, 3), dtype=np.float32)
        hitc = np.zeros((sh, sw, 3), dtype=np.float32)
        refl = np.zeros((sh, sw), dtype=np.float32)
        refr = np.zeros((sh, sw), dtype=np.float32)
        found = np.zeros((sh, sw), dtype=bool)

        for bi, (cx, cy, cz, r) in enumerate(balls):
            ocx, ocy, ocz = ox - cx, oy - cy, oz - cz
            bcoef = ocx * dx + ocy * dy + ocz * dz
            cc = ocx * ocx + ocy * ocy + ocz * ocz - r * r
            disc = bcoef * bcoef - cc
            ok = disc > 0
            sq = np.sqrt(np.maximum(disc, 0))
            tt = -bcoef - sq
            ok &= (tt > 1e-3) & (tt < best)
            if not ok.any():
                continue
            best = np.where(ok, tt, best)
            px, py, pz = ox + dx * tt, oy + dy * tt, oz + dz * tt
            nx_, ny_, nz_ = (px - cx) / r, (py - cy) / r, (pz - cz) / r
            hitn = np.where(ok[..., None], np.stack([nx_, ny_, nz_], -1), hitn)
            col, rf, tr = mats[bi]
            hitc = np.where(ok[..., None], col, hitc)
            refl = np.where(ok, rf, refl)
            refr = np.where(ok, tr, refr)
            found = np.where(ok, True, found)

        # 地面
        pg = (-1.15 - oy) / np.where(np.abs(dy) < 1e-6, 1e-6, dy)
        gok = (pg > 1e-3) & (pg < best)
        if gok.any():
            best = np.where(gok, pg, best)
            hitn = np.where(gok[..., None], np.array([0.0, 1.0, 0.0], np.float32), hitn)
            hitc = np.where(gok[..., None], pal[1] * 0.4, hitc)
            refl = np.where(gok, 0.22, refl)
            refr = np.where(gok, 0.0, refr)
            found = np.where(gok, True, found)

        if not found.any():
            break

        # 着色：漫反射 + 高光
        ndl = np.clip(hitn[..., 0] * light[0] + hitn[..., 1] * light[1] + hitn[..., 2] * light[2], 0, 1)
        shade = 0.18 + 0.95 * ndl
        col = hitc * shade[..., None]
        pix += thr * np.where(found[..., None], col, 0.0)

        # 未命中的像素打背景（只在第一次）
        if bounce == 0:
            bn = (~found)[..., None]
            bg = (pal[0] * (0.4 + 0.5 * (1 - yy / sh))[..., None] + pal[1] * 0.12) * bn
            pix += bg

        # 生成下一条光线（只对命中且还有反弹预算的像素）
        go = found & (bounce < bounces) & ((refl + refr) > 0.01)
        if not go.any():
            break
        px = ox + dx * best
        py = oy + dy * best
        pz = oz + dz * best
        dn = dx * hitn[..., 0] + dy * hitn[..., 1] + dz * hitn[..., 2]
        rdx, rdy, rdz = dx - 2 * dn * hitn[..., 0], dy - 2 * dn * hitn[..., 1], dz - 2 * dn * hitn[..., 2]
        useR = go & (refl >= refr)
        dx = np.where(useR, rdx, dx)
        dy = np.where(useR, rdy, dy)
        dz = np.where(useR, rdz, dz)
        thr = thr * np.where(useR[..., None], refl[..., None] * 0.92 + 0.06,
                             np.full_like(thr, 0.92))
        # 起点偏置必须够大，否则反射线会打回自身表面，产生麻点
        eps = 0.012
        ox, oy, oz = np.where(go, px + hitn[..., 0] * eps, ox), np.where(go, py + hitn[..., 1] * eps, oy), np.where(go, pz + hitn[..., 2] * eps, oz)
        nd = np.sqrt(np.maximum(dx ** 2 + dy ** 2 + dz ** 2, 1e-9))
        dx, dy, dz = dx / nd, dy / nd, dz / nd

    pix = 1.0 - np.exp(-np.clip(pix, 0, None) * 1.5)
    img = (np.clip(pix, 0, 1) * 255).astype(np.uint8)
    if (sw, sh) != (W, H):
        from PIL import Image as _I
        img = np.array(_I.fromarray(img).resize((W, H), _I.BICUBIC))
    return img


def g_city(spec, t):
    """程序化城市：等距街区 + 高低建筑 + 规则窗格。

    清晰度靠三件事：
    ① **按 (i+j) 排序绘制**——等距投影里 (i+j) 小的更远，必须先画，
       否则后面画的楼会盖住本该在前面的楼（第一版就是这样穿模的）；
    ② 窗户按建筑立面的行列规则排列，不是随机撒点；
    ③ 不用任何高斯模糊，边缘一律硬边 + 细描边。
    """
    from PIL import Image, ImageDraw
    W, H = spec["w"], spec["h"]
    n = int(spec.get("blocks", 6))
    seed = int(spec.get("seed", 8))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "ocean"), t)
    night = bool(spec.get("night", True)) and not bool(spec.get("day", False))

    img = Image.new("RGB", (W, H), tuple(int(c * 255) for c in pal[0]))
    d = ImageDraw.Draw(img, "RGBA")

    # 投影必须按可用高度反算，否则高楼层会顶穿画布顶部
    # （实测 maxH=6 时楼顶超出画面约 200px）。
    # 地台纵向跨度 = n·cw；剩下的高度才留给楼体。
    maxh_pre = int(spec.get("maxH", 5))
    cw = W * 0.92 / (2.0 * n)
    ch = cw * 0.5
    used_h = n * cw
    cyp = H * 0.96 - used_h
    zz = max(2.0, (cyp - H * 0.05) / max(1.0, maxh_pre)) * float(spec.get("zoom", 1.0))
    cxp = W / 2

    def proj(i, j, k):
        return (cxp + (i - j) * cw, cyp + (i + j) * ch - k * zz)

    def sh(col, f, a=255):
        return (max(0, min(255, int(col[0] * 255 * f))),
                max(0, min(255, int(col[1] * 255 * f))),
                max(0, min(255, int(col[2] * 255 * f))), a)

    # 地台
    for i in range(n):
        for j in range(n):
            d.polygon([proj(i, j, 0), proj(i + 1, j, 0), proj(i + 1, j + 1, 0), proj(i, j + 1, 0)],
                      fill=sh(pal[0], 1.30))

    maxh = maxh_pre
    cells = [(i, j) for i in range(n) for j in range(n)]
    cells.sort(key=lambda c: c[0] + c[1])        # 远的先画，近的覆盖

    for (i, j) in cells:
        if rng.random() < 0.18:
            continue
        bh = int(rng.integers(1, max(2, maxh + 1)))
        base = pal[1 + int(rng.integers(0, max(1, len(pal) - 1)))]
        ins = 0.16
        a0, b0, a1, b1 = i + ins, j + ins, i + 1 - ins, j + 1 - ins

        # 侧面（左前 / 右前）
        d.polygon([proj(a0, b0, 0), proj(a1, b0, 0), proj(a1, b0, bh), proj(a0, b0, bh)],
                  fill=sh(base, 0.62), outline=sh(base, 0.30))
        d.polygon([proj(a0, b0, 0), proj(a0, b1, 0), proj(a0, b1, bh), proj(a0, b0, bh)],
                  fill=sh(base, 0.40), outline=sh(base, 0.22))
        # 顶面
        d.polygon([proj(a0, b0, bh), proj(a1, b0, bh), proj(a1, b1, bh), proj(a0, b1, bh)],
                  fill=sh(base, 1.05), outline=sh(base, 0.65))

        # 规则窗格：按立面行列铺
        rows = max(1, bh)
        cols = max(1, int(round((b1 - b0) * 2.2)))
        for r_ in range(rows):
            for c_ in range(cols):
                wu = a0 + (c_ + 0.5) / cols * (a1 - a0)
                wv = b0 + 0.5
                wk = r_ + 0.55
                if wk >= bh - 0.2:
                    continue
                lit = (night and rng.random() < 0.55)
                col = (255, 226, 158, 255) if lit else ((26, 36, 52, 255) if night else sh(base, 0.26))
                cp = proj(wu, wv, wk)
                wr = cw * 0.055
                hr = max(1.5, zz * 0.17)
                d.rectangle([cp[0] - wr, cp[1] - hr, cp[0] + wr, cp[1] + hr], fill=col)
                # 另一面
                cu = a0 + 0.5
                cv = b0 + (c_ + 0.5) / cols * (b1 - b0)
                cp2 = proj(cu, cv, wk)
                d.rectangle([cp2[0] - wr, cp2[1] - hr, cp2[0] + wr, cp2[1] + hr], fill=col)

    return np.array(img, dtype=np.uint8)




def g_poster(spec, t):
    """海报排版：生成器背景 + 程序化文字版式。

    字号不是写死的，是按「这行字的实际宽度」反推能塞进版心的最大值，
    所以长标题不会溢出、短标题不会太小——这是自动排版的核心。
    """
    from PIL import Image, ImageDraw, ImageFont, ImageFilter
    W, H = spec["w"], spec["h"]
    arr = _base_image(spec, t)
    img = Image.fromarray(arr).convert("RGB")

    # 底部压暗，给文字留出可读区
    veil = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    vd = ImageDraw.Draw(veil)
    for i in range(int(H * 0.55)):
        yy = H - i
        a = int(200 * (i / (H * 0.55)) ** 1.6)
        vd.line([(0, yy), (W, yy)], fill=(0, 0, 0, a))
    img = Image.alpha_composite(img.convert("RGBA"), veil).convert("RGB")
    d = ImageDraw.Draw(img)

    pad = W * 0.075
    title = str(spec.get("title", "LOCAL IMAGE GEN"))
    sub = str(spec.get("subtitle", ""))
    meta = str(spec.get("meta", ""))
    accent = spec.get("accent")
    if accent is None:
        accent = tuple(int(c * 255) for c in _palette(spec.get("palette", "aurora"), t)[2])
    else:
        accent = tuple(int(c * 255) for c in accent)

    def fit(text, maxw, start_px, min_px=12, weight=1.0):
        """按版心宽度反推字号：从大到小试，第一个塞得下就用它。"""
        f = start_px
        while f > min_px:
            fnt = ImageFont.truetype(FONT_PATH, int(f))
            if d.textlength(text, font=fnt) <= maxw:
                return int(f), fnt
            f -= max(1, int(start_px * 0.03))
        fnt = ImageFont.truetype(FONT_PATH, min_px)
        return min_px, fnt

    maxw = W - pad * 2
    ty = H * 0.62
    if title:
        fs, fnt = fit(title, maxw, int(W * 0.13))
        d.text((pad, ty), title, font=fnt, fill=(255, 255, 255))
        ty += fs * 1.18
    if sub:
        fs2, fnt2 = fit(sub, maxw, int(W * 0.048))
        d.text((pad, ty), sub, font=fnt2, fill=(225, 232, 240))
        ty += fs2 * 1.5

    # 装饰线
    ly = ty + H * 0.012
    d.line([(pad, ly), (pad + W * 0.10, ly)], fill=accent, width=max(2, int(W * 0.004)))
    ly += H * 0.03

    if meta:
        fs3, fnt3 = fit(meta, maxw, int(W * 0.034), 10)
        d.text((pad, ly), meta, font=fnt3, fill=accent)

    return np.array(img, dtype=np.uint8)


def g_shapegrammar(spec, t):
    """形状文法：矩形递归分裂。

    返工点：初版每个叶子从调色板随便挑色，粉、深紫、灰白混在一起，
    非常突兀。现在改成**同色系明度阶**——只用一个主色，
    叶子按深度取不同明度，整体才像一个设计作品而不是色块拼盘。
    """
    from PIL import Image, ImageDraw
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 6))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "violet"), t)
    depth = int(spec.get("depth", 6))
    split_p = float(spec.get("split", 0.88))
    gap = float(spec.get("gap", 0.016))

    img = Image.new("RGB", (W, H), tuple(int(c * 255) for c in pal[0]))
    d = ImageDraw.Draw(img)

    # 主色 + 明度阶
    main = pal[2]
    accent = pal[3]

    def mix(f):
        base = main * (1 - f) + accent * f
        return (max(0, min(255, int(base[0] * 255))),
                max(0, min(255, int(base[1] * 255))),
                max(0, min(255, int(base[2] * 255))))

    line_col = tuple(int(c * 255) for c in (pal[0] * 0.55))

    def rec(x, y, w, h, dep):
        if dep <= 0 or w < 10 or h < 10 or rng.random() > split_p:
            # 明度由深度与位置决定，不用随机色相
            f = 0.18 + 0.62 * (dep / max(1, depth)) + 0.20 * rng.random()
            g = w * gap
            d.rectangle([x + g, y + g, x + w - g, y + h - g], fill=mix(min(1.0, f)))
            # 细分隔线：统一用暗色，形成格律
            if w > 20 and h > 20 and rng.random() < 0.5:
                if w > h:
                    d.line([(x + w * 0.5, y + g), (x + w * 0.5, y + h - g)], fill=line_col, width=1)
                else:
                    d.line([(x + g, y + h * 0.5), (x + w - g, y + h * 0.5)], fill=line_col, width=1)
            return
        ratio = 0.36 + 0.28 * rng.random()
        if w >= h:
            w1 = w * ratio
            rec(x, y, w1, h, dep - 1)
            rec(x + w1, y, w - w1, h, dep - 1)
        else:
            h1 = h * ratio
            rec(x, y, w, h1, dep - 1)
            rec(x, y + h1, w, h - h1, dep - 1)

    rec(0, 0, float(W), float(H), depth)
    return np.array(img, dtype=np.uint8)


def g_liquidglass(spec, t):
    """液态玻璃（Liquid Glass）：透明玻璃体折射背景 + 边缘菲涅尔高光。

    这是当前设计语言里最热的一种材质。要点有三：
    ① **内部必须折射**——把背景按法线方向偏移采样，才有「厚玻璃」的错觉；
    ② **边缘必须亮**——菲涅尔项 (1-|N·V|)³ 在轮廓处拉出高光边；
    ③ 玻璃内部背景适度柔化（毛玻璃），但**外轮廓保持锐利**，
       所以只对玻璃内的采样做模糊，不碰整张图。
    """
    from PIL import Image, ImageFilter
    W, H = spec["w"], spec["h"]
    n = int(spec.get("blobs", 4))
    seed = int(spec.get("seed", 6))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "ocean"), t)

    bg = _base_image(spec, t)
    bg_img = Image.fromarray(bg)
    blur = bg_img.filter(ImageFilter.GaussianBlur(float(spec.get("frost", 6.0))))
    bgb = np.array(blur, dtype=np.float32) / 255.0
    bgo = bg.astype(np.float32) / 255.0

    nx, ny = _grid(W, H)
    aspect = W / H
    xs = (nx - 0.5) * aspect
    ys = ny - 0.5

    out = bgo.copy()
    for i in range(n):
        ang = i / n * TAU + t * TAU * 0.18
        cx = xs * 0 + 0.30 * math.cos(ang) * aspect * 0.55
        cy = 0.26 * math.sin(ang * 1.25)
        r = float(spec.get("radius", 0.155)) * (0.75 + 0.35 * rng.random())
        dx = xs - cx
        dy = ys - cy
        dist = np.sqrt(dx * dx + dy * dy) + 1e-6
        inside = dist < r
        if not inside.any():
            continue

        # 归一化位置 → 球面法线
        u = np.clip(dx / r, -1, 1)
        v = np.clip(dy / r, -1, 1)
        zz = np.sqrt(np.clip(1 - u * u - v * v, 0, 1))
        nxv, nyv, nzv = u, v, zz

        # 折射：背景采样坐标沿法线偏移，越靠边偏移越大
        strength = float(spec.get("refract", 0.11))
        sx = np.clip(nx + nxv * strength * (1 - zz) * 2.2, 0, 0.9999)
        sy = np.clip(ny + nyv * strength * (1 - zz) * 2.2, 0, 0.9999)
        ix = (sx * (W - 1)).astype(np.int32)
        iy = (sy * (H - 1)).astype(np.int32)
        refr = bgb[iy, ix]

        # 菲涅尔：轮廓亮、中心透
        fres = np.power(np.clip(1 - zz, 0, 1), 2.6)
        tint = pal[2] * 0.35 + np.array([1.0, 1.0, 1.0], np.float32) * 0.65
        # 内部要透：以折射后的背景为主，只在中部略提亮
        glass = refr * (0.78 + 0.32 * zz[..., None]) + tint * fres[..., None] * 0.65
        glass = glass * 1.12

        # 顶部镜面高光
        hi = np.exp(-(((u + 0.35) ** 2 + (v + 0.42) ** 2) / 0.035))
        glass += hi[..., None] * 0.85

        # 边缘描边，保证外轮廓锐利
        # 描边要细要淡：太粗会变成肥皂泡的塑料圈
        edge = np.clip(1.0 - np.abs(dist - r) / (r * 0.022), 0, 1)
        glass = glass * (1 - edge[..., None] * 0.30) + edge[..., None] * 0.72

        out = np.where(inside[..., None], glass, out)

    out = 1.0 - np.exp(-np.clip(out, 0, None) * 1.25)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def g_chrome(spec, t):
    """液态金属（Chrome）：球体高度场 → 法线 → 环境反射。

    试过用噪声梯度做法线，两头都不对：梯度小的时候整片是渐变色糊，
    梯度大的时候又碎成融化的塑料。真正让金属像金属的，是
    **明确的几何法线**（球体/波浪）配合**有条纹的环境贴图**——
    球体边缘法线急剧转向，反射到环境里就成了一圈亮脊。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 3))
    n = int(spec.get("blobs", 26))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "mono"), t)
    nx, ny = _grid(W, H)

    aspect = W / H
    xs = (nx - 0.5) * aspect
    ys = ny - 0.5

    # 高度场：若干软球叠加，形成连续的金属起伏
    h = np.zeros((H, W), dtype=np.float32)
    for i in range(n):
        cx = float(rng.uniform(-0.95, 0.95)) * aspect * 0.55
        cy = float(rng.uniform(-0.75, 0.75))
        r = float(rng.uniform(0.09, 0.20))
        h += np.exp(-(((xs - cx) ** 2 + (ys - cy) ** 2) / (2 * r * r))) * r
        if i % 3 == 2:
            h *= 1.0
    # 缓慢流动
    h = np.roll(h, int(t * 12), axis=0)
    h = np.roll(h, int(t * 7), axis=1)

    gy, gx = np.gradient(h)
    amp = float(spec.get("amp", 1.0))
    # 高度场是软球叠加，跨几十像素才变化一次，逐像素梯度只有 0.01 量级；
    # 不放大 20 倍以上，法线几乎不动，画面就是一片灰（std≈6）。
    nxs = np.clip(-gx * amp * 26.0, -0.95, 0.95)
    nys = np.clip(-gy * amp * 26.0, -0.95, 0.95)
    Rz = np.sqrt(np.clip(1.0 - nxs ** 2 - nys ** 2, 0.04, 1.0))

    # 环境贴图：竖直方向的影棚灯带（暗-亮-暗-亮），金属反射后成为条状高光
    def env_at(u):
        # 环境带要「硬」：正弦的柔边反射出来是雾，
        # 用高次幂把波峰压成窄亮带，才有金属那种一条条高光。
        v = np.sin(u * math.pi * 2.0) * 0.5 + 0.5
        return np.power(v, 3.0)

    tint = pal[2] * 0.25 + np.array([0.90, 0.92, 0.96], np.float32) * 0.75
    envv = env_at(nxs * 1.10 + nys * 0.30 + 0.10)

    # 天顶反射：法线朝上反天空、朝下落到暗部
    sky = np.clip(nys * 1.5 + 0.5, 0, 1)

    # 注意：这里不能再用 pow(Rz, k) 当高光。
    # 球心处 Rz≡1，那一项会把整个画面钉在 1.0，结果 std=0（实测四组参数全白）。
    # 金属的亮部必须由「法线转向环境亮带」产生，也就是 envv 与 sky 两项。
    # 基础亮度不能太低：envv 只在波峰为 1，其余接近 0，
    # 0.08 的底加上后段压缩会让整张图暗成一团（实测 mean≈20）。
    col = tint * (0.24 + 0.76 * envv)[..., None]
    col = col * (0.42 + 0.72 * sky[..., None])

    # 菲涅尔：轮廓处补亮，给球体明确边沿
    fres = np.power(np.clip(1.0 - Rz, 0, 1), 2.4) * 0.42
    col = col + fres[..., None] * tint * 0.85

    col = np.clip(col, 0, 1)
    # 锐化交界：金属的明暗过渡很短
    col = np.clip(col * 1.18 + 0.05, 0, 1)
    col = np.clip((col - 0.14) * 1.38 + 0.16, 0, 1)
    return (col * 255).astype(np.uint8)




# ══════════════════ 第七批：体积 / 流体 / 焦散 ══════════════════

def g_volumetric(spec, t):
    """体积云：多层密度切片沿视线积分，带单次散射光照。

    思路是「切片法」：不做真 3D 光线步进（480² × 64 步在手机上跑不动），
    而是叠 N 层二维密度场，每层用不同 z 偏移采样，
    再按远→近做 alpha 合成。视觉上和体渲染非常接近。
    """
    W, H = spec["w"], spec["h"]
    n = int(spec.get("layers", 26))
    seed = int(spec.get("seed", 7))
    nx, ny = _grid(W, H)
    pal = _palette(spec.get("palette", "ocean"), t)
    density = float(spec.get("density", 1.5))

    # 光源方向（左上方），用同一方向对每层做偏移采样充当自遮蔽
    lx, ly = -0.55, -0.40
    acc = np.zeros((H, W, 3), dtype=np.float32)
    trans = np.ones((H, W), dtype=np.float32)

    for i in range(n):
        z = i / (n - 1)
        # 每层一个缓慢流动的偏移
        ox = z * 0.35 + t * 0.10
        oy = z * 0.22 + t * 0.03
        texA = make_fbm_tex(seed, 5, size=512)
        d = sample_tex(texA, nx * 1.15 + ox, ny * 1.15 + oy)
        # 第二层细节
        d2 = sample_tex(make_fbm_tex(seed + 41, 5, size=512), nx * 2.6 - ox * 0.5, ny * 2.6)
        d = d * 0.68 + d2 * 0.32

        # 密度阈值：低层厚、高层薄，形成云底
        thr = 0.30 + 0.22 * z
        a = np.clip((d - thr) * density * 6.5, 0, 1)
        a = a * (1.0 - z * 0.55)
        if a.max() <= 0:
            continue

        # 自遮蔽：朝光源方向再采一次，差值当阴影
        ds = sample_tex(texA, nx * 1.15 + ox + lx * 0.09, ny * 1.15 + oy + ly * 0.09)
        shadow = np.clip(1.15 - (ds - d) * 5.5, 0.25, 1.0)

        # 颜色随高度变化（云底暗、云顶亮）
        # 云体本身要比天空亮得多，否则叠完只剩一片暗蓝（实测 mean≈21）
        base_c = pal[1] * (0.35 + 0.45 * (1 - z)) + pal[3] * (0.55 + 0.75 * z)
        shade = (0.55 + 0.85 * shadow) * (0.70 + 0.62 * (1 - z))
        layer_col = base_c[None, None, :] * shade[..., None] * 1.65

        aa = (a * 0.40)[..., None]
        acc += trans[..., None] * layer_col * aa
        trans *= (1 - aa[..., 0])

    # 天空底
    sky = pal[0] * (0.34 + 0.62 * (1 - ny))[..., None] + pal[1] * 0.22
    out = sky * trans[..., None] + acc
    out = 1.0 - np.exp(-np.clip(out, 0, None) * 1.55)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def g_fluid(spec, t):
    """卷曲噪声流体：速度场由 fbm 的旋度生成，染料被平流输运。

    不用真 NS 方程（压力投影要迭代 Poisson，手机上太贵），
    用 **curl noise** ——对噪声势场取旋度得到的无散度速度场，
    本身就是不可压的，平流出来的花纹和真流体几乎一样。
    """
    W, H = spec["w"], spec["h"]
    sim = int(spec.get("sim", 200))
    sc = min(1.0, sim / max(W, H))
    sw, sh = max(64, int(W * sc)), max(64, int(H * sc))
    seed = int(spec.get("seed", 5))
    steps = int(spec.get("steps", 60))
    pal = _palette(spec.get("palette", "aurora"), t)
    rng = np.random.default_rng(seed)

    # 势场
    psi = make_fbm_tex(seed, 5, size=512)
    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    u0, v0 = xx / sw, yy / sh

    # 染料：几团初始斑
    dye = np.zeros((sh, sw), dtype=np.float32)
    nd = int(spec.get("drops", 7))
    for i in range(nd):
        cx, cy = rng.uniform(0.15, 0.85), rng.uniform(0.15, 0.85)
        r = rng.uniform(0.05, 0.13)
        dye += np.exp(-(((u0 - cx) ** 2 + (v0 - cy) ** 2) / (2 * r * r)))
    dye = np.clip(dye, 0, 1)

    # 速度场：势场的旋度 → 无散度
    psz = sample_tex(psi, u0 * 1.6 + t * 0.05, v0 * 1.6)
    gy, gx = np.gradient(psz)
    vx = -gy * 0.9
    vy = gx * 0.9

    # 半拉格朗日平流
    # 平流必须用双线性插值。直接 astype(int32) 取最近像素会拉出一格格的
    # 方块（实测画面像电路板而不是流体），插值后才是连续的花纹。
    for _ in range(steps):
        fx = np.clip((u0 - vx * 0.9) * (sw - 1), 0, sw - 1.001)
        fy = np.clip((v0 - vy * 0.9) * (sh - 1), 0, sh - 1.001)
        x0 = fx.astype(np.int32); y0 = fy.astype(np.int32)
        tx = fx - x0; ty = fy - y0
        x1 = np.minimum(x0 + 1, sw - 1); y1 = np.minimum(y0 + 1, sh - 1)
        dye = (dye[y0, x0] * (1 - tx) * (1 - ty) + dye[y0, x1] * tx * (1 - ty)
               + dye[y1, x0] * (1 - tx) * ty + dye[y1, x1] * tx * ty)
        dye = dye * 0.99 + (np.roll(dye, 1, 0) + np.roll(dye, -1, 0)
                            + np.roll(dye, 1, 1) + np.roll(dye, -1, 1)) * 0.0025

    v = (dye - dye.min()) / (dye.max() - dye.min() + 1e-9)
    img = _ramp(v, pal)
    # 等高线感：加一点梯度描边，看起来更像流体模型
    gy2, gx2 = np.gradient(v)
    edge = np.clip(np.sqrt(gx2 ** 2 + gy2 ** 2) * 6.0, 0, 1)
    img = np.clip(img * (0.80 + 0.40 * edge[..., None]), 0, 1)

    out = (img * 255).astype(np.uint8)
    if (sw, sh) != (W, H):
        from PIL import Image as _I
        out = np.array(_I.fromarray(out).resize((W, H), _I.BICUBIC))
    return out


def g_caustics(spec, t):
    """水面焦散：折射光在水底聚焦出的亮网。

    物理上焦散亮度 ≈ 1/|det(J)|，J 是折射映射的雅可比。
    这里用噪声高度场的梯度直接构造这个映射，再取行列式——
    比「随便叠几层亮线」真实得多，因为亮纹位置由数学决定。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 12))
    nx, ny = _grid(W, H)
    pal = _palette(spec.get("palette", "ocean"), t)
    strength = float(spec.get("strength", 1.0))
    scale = float(spec.get("scale", 2.4))

    texA = make_fbm_tex(seed, 5, size=512)
    texB = make_fbm_tex(seed + 55, 4, size=512)
    h = sample_tex(texA, nx * scale + t * 0.22, ny * scale - t * 0.13)
    h += sample_tex(texB, nx * scale * 1.9 - t * 0.15, ny * scale * 1.9 + t * 0.10) * 0.45
    gy, gx = np.gradient(h)

    # 折射映射：像素被水的法线推着走
    mx = nx + gx * 3.2 * strength
    my = ny + gy * 3.2 * strength
    # 雅可比行列式（用离散差分近似）
    jx = np.gradient(mx, axis=1)
    jy = np.gradient(my, axis=0)
    det = np.abs(jx * jy) + 1e-6

    # det 归一化后再取倒数：不归一化时 det 只有 1e-4 量级，
    # 1/(det*260) 恒等于十几，clip 之后整幅全亮（第一版就是一片纯蓝）。
    dn = det / (np.median(det) + 1e-9)
    caust = np.clip(1.0 / (dn * 0.75 + 0.35), 0, 1.6) - 0.35
    caust = np.power(np.clip(caust, 0, 1.2), 2.0)

    base = pal[0] * 0.55 + pal[1] * 0.25
    lit = pal[2] * 0.7 + np.array([1.0, 1.0, 1.0], np.float32) * 0.45
    img = base * (0.65 + 0.35 * caust[..., None]) + lit * np.power(caust, 1.4)[..., None] * 0.95
    img = 1.0 - np.exp(-np.clip(img, 0, None) * 1.2)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_glasscaustic(spec, t):
    """玻璃折射焦散：球体把光聚成亮环，落在地面上。

    用「距离场的折射位移」近似：球把背后的取样坐标向边缘压缩，
    压缩比例越大的地方越亮。这比叠高光更像真实的玻璃聚光。
    """
    W, H = spec["w"], spec["h"]
    n = int(spec.get("balls", 3))
    seed = int(spec.get("seed", 4))
    rng = np.random.default_rng(seed)
    pal = _palette(spec.get("palette", "mono"), t)
    nx, ny = _grid(W, H)
    aspect = W / H
    xs = (nx - 0.5) * aspect
    ys = ny - 0.5

    # 地面纹理
    flo = make_fbm_tex(seed + 9, 4, size=512)
    ground = sample_tex(flo, nx * 2.2, ny * 2.2)
    img = np.zeros((H, W, 3), dtype=np.float32)
    img += pal[0] * 0.75
    img += ground[..., None] * pal[1] * 0.20

    for i in range(n):
        cx = 0.34 * math.cos(i / n * TAU + t * 0.5) * aspect * 0.6
        cy = 0.26 * math.sin(i / n * TAU * 1.3 + t * 0.5)
        r = float(rng.uniform(0.13, 0.22))
        dx = xs - cx
        dy = ys - cy
        dist = np.sqrt(dx * dx + dy * dy) + 1e-6

        # 球内：折射
        inside = dist < r
        u = np.clip(dx / r, -1, 1)
        v = np.clip(dy / r, -1, 1)
        zz = np.sqrt(np.clip(1 - u * u - v * v, 0, 1))
        # 焦散环：光线在 zz 小的地方被压缩
        ring = np.exp(-((1 - zz) - 0.86) ** 2 / 0.004)
        glow = np.exp(-((1 - zz) - 0.55) ** 2 / 0.03) * 0.6
        caust = np.clip(ring * 1.5 + glow, 0, 1.6)

        glass = pal[2] * (0.30 + 0.35 * zz[..., None]) + caust[..., None] * 0.85
        img = np.where(inside[..., None], glass, img)

        # 地面上的投影焦散：球下方一圈亮斑
        proj = np.exp(-(((dist - r * 1.55) / (r * 0.75)) ** 2)) * 0.55
        img += proj[..., None] * pal[3] * 0.55

    img = 1.0 - np.exp(-np.clip(img, 0, None) * 1.3)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)




# ══════════════════ 第八批：烟 / 火 / 极光 / 水面 / 泛光 ══════════════════

def _blackbody(temp):
    """温度(0-1) → RGB，近似黑体辐射：暗红→橙→黄→白。"""
    t = np.clip(temp, 0, 1)
    r = np.clip(t * 2.6, 0, 1)
    g = np.clip((t - 0.28) * 2.4, 0, 1)
    b = np.clip((t - 0.68) * 2.6, 0, 1)
    return np.stack([r, g, b], axis=-1)


def g_smoke(spec, t):
    """烟雾：上浮的卷曲噪声，密度沿高度衰减。

    和 volumetric 的区别是「定向」——烟有明确的上升方向，
    所以采样坐标随高度做水平偏移，形成左右摇摆的烟柱。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 9))
    nx, ny = _grid(W, H)
    pal = _palette(spec.get("palette", "mono"), t)
    rise = float(spec.get("rise", 1.6))
    density = float(spec.get("density", 2.0))

    texA = make_fbm_tex(seed, 5, size=512)
    texB = make_fbm_tex(seed + 31, 5, size=512)

    # 烟的源头在底部中间
    srcx = 0.5 + 0.06 * math.sin(t * TAU)
    # 随高度增加的水平摆动（剪切），让烟柱弯曲
    shear = (1 - ny) ** 1.4 * rise * 0.55
    sway = np.sin((1 - ny) * 5.0 + t * TAU * 0.8) * sheer_amp(spec) if False else np.sin((1 - ny) * 4.5 + t * TAU * 0.7) * 0.12

    sx = nx + shear + sway
    sy = ny * (1.0 + 0.15) - t * rise * 0.22
    d = sample_tex(texA, sx * 1.5, sy * 1.5)
    d2 = sample_tex(texB, sx * 3.4 - 0.3, sy * 3.4 + 0.2)
    dens = d * 0.66 + d2 * 0.34

    # 越靠上越稀
    falloff = np.clip(1.0 - ny * 0.95, 0.05, 1.0) ** 0.9
    # 横向从源头扩散
    spread = np.exp(-((nx - srcx) ** 2) / (0.06 + (1 - ny) * 0.22))
    a = np.clip((dens - 0.30) * density * 5.0, 0, 1) * falloff * spread
    a = np.clip(a * 1.20, 0, 1)

    # 光照：从左上方打，用偏移采样估算遮蔽
    ds = sample_tex(texA, sx * 1.5 - 0.05, sy * 1.5 - 0.05)
    shade = np.clip(1.0 - (ds - d) * 4.5, 0.35, 1.25)

    dark = pal[0] * 0.9 + np.array([0.10, 0.10, 0.12], np.float32) * 0.6
    lite = pal[3] * 0.72 + np.array([1.0, 1.0, 1.0], np.float32) * 0.30
    col = dark * (1 - shade[..., None] * 0.75) + lite * shade[..., None] * 0.85

    out = pal[0] * (0.20 + 0.30 * (1 - ny))[..., None] + col * a[..., None] * 1.25
    out = 1.0 - np.exp(-np.clip(out, 0, None) * 1.35)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def sheer_amp(spec):
    return 1.0


def g_fire(spec, t):
    """火焰：温度场向上湍流扩散 + 黑体辐射上色。

    颜色不是「随便配的红黄渐变」，而是温度映射——底部热到发白、
    中段橙黄、顶部暗红，这正是黑体辐射的规律。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 4))
    nx, ny = _grid(W, H)
    heat = float(spec.get("heat", 1.25))
    turb = float(spec.get("turbulence", 1.4))

    texA = make_fbm_tex(seed, 5, size=512)
    texB = make_fbm_tex(seed + 71, 4, size=512)

    # 底部热源：越靠下温度越高
    base = np.clip(1.0 - ny * 1.05, 0, 1) ** 1.15

    # 湍流：向上推进 + 水平扭曲
    fx = nx * 2.2 + 0.18 * np.sin(ny * 7.0 - t * TAU)
    fy = ny * 2.0 + t * 2.2
    n1 = sample_tex(texA, fx, fy)
    n2 = sample_tex(texB, fx * 2.3 + 0.4, fy * 2.3)
    noise = (n1 * 0.6 + n2 * 0.4)

    temp = base * (0.55 + noise * 1.25 * turb) * heat
    # 火焰边缘被拉成丝状
    temp = np.clip(temp, 0, 1.35)
    temp = np.power(temp, 0.85)

    rgb = _blackbody(np.clip(temp, 0, 1))
    # 高温处加白芯
    core = np.clip((temp - 0.82) * 3.2, 0, 1)
    rgb = np.clip(rgb + core[..., None] * 0.9, 0, 1)

    # 背景：暗色的烟与余烬
    bg = np.array([0.04, 0.015, 0.01], np.float32)[None, None, :]
    bg = bg + _blackbody(np.clip((1 - ny) * 0.10, 0, 1)) * 0.6
    out = bg * 0.55 + rgb * np.clip(temp * 1.25, 0, 1)[..., None]
    out = 1.0 - np.exp(-np.clip(out, 0, None) * 1.25)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def g_aurora(spec, t):
    """极光：若干条竖直光带，用三维正弦曲面投影到画布。

    单画竖向渐变会像窗帘。极光的形态来自「光幕在视线里被压缩」，
    所以这里对每条带用 sin 做水平摆动，边缘用高斯衰减，再叠加底部绿色辉光。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 5))
    nx, ny = _grid(W, H)
    pal = _palette(spec.get("palette", "aurora"), t)
    bands = int(spec.get("bands", 5))
    rng = np.random.default_rng(seed)

    # 纹理只烘一次。原来在 bands 循环里按 seed+b*17 各建一份，
    # 5 条带就是 5 张 512² 纹理，首帧 9 秒。
    streak_tex = make_fbm_tex(seed + 7, 4, size=512)

    img = np.zeros((H, W, 3), dtype=np.float32)
    # 夜空 + 星点
    img += (pal[0] * 0.55)[None, None, :] * (0.35 + 0.85 * (1 - ny))[..., None]
    ns = int(spec.get("stars", 420))
    sx = rng.integers(0, W, ns); sy = rng.integers(0, H, ns)
    br = rng.uniform(0.2, 0.9, ns) ** 2
    for i in range(ns):
        if sy[i] < H * 0.75:
            img[sy[i], sx[i], :] += br[i] * 0.8

    for b in range(bands):
        x0 = rng.uniform(-0.15, 1.15)
        amp = rng.uniform(0.04, 0.16)
        freq = rng.uniform(1.1, 3.2)
        phase = rng.uniform(0, TAU)
        width = rng.uniform(0.03, 0.10)
        # 光幕：中心线随高度摆动
        centre = x0 + amp * np.sin(ny * freq * math.pi + phase + t * TAU * 0.35)
        d = np.abs(nx - centre)
        band = np.exp(-(d ** 2) / (2 * width ** 2))
        # 高度上淡出 + 底边更亮
        vert = np.clip(1.0 - ny * 0.85, 0, 1) ** 1.5
        # 竖向细丝
        streak = 0.6 + 0.6 * sample_tex(streak_tex, nx * 9.0, ny * 0.8 + t * 0.2)
        col = pal[1 + (b % max(1, len(pal) - 1))]
        img += (band * vert * streak)[..., None] * col * 0.95

    # 地平线辉光
    hz = np.exp(-((ny - 0.92) ** 2) / 0.0035)
    img += hz[..., None] * pal[2] * 0.55

    img = 1.0 - np.exp(-np.clip(img, 0, None) * 1.15)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_waves(spec, t):
    """水面：多方向正弦波叠加的高度场 + 法线反射 + 菲涅尔。

    波形要「多方向」才不假：单一方向的 sin 会变成规则条纹。
    这里叠 5 组不同波长与方向的波，再加一层噪声细浪。
    """
    W, H = spec["w"], spec["h"]
    seed = int(spec.get("seed", 6))
    nx, ny = _grid(W, H)
    pal = _palette(spec.get("palette", "ocean"), t)
    calm = float(spec.get("calm", 1.0))

    h = np.zeros((H, W), dtype=np.float32)
    # 波长决定「像水还是像斑」。频率低到只有 5~13 个周期时，
    # 波纹被放大成一块块的色斑（实测就是这样）；提到 20~45 个周期才是水面。
    dirs = [(1.0, 0.35, 26.0), (-0.7, 0.9, 19.0), (0.4, -0.9, 34.0), (-1.0, -0.3, 15.0), (0.8, 0.7, 45.0)]
    for k, (dx, dy, f) in enumerate(dirs):
        ph = k * 1.7 + t * TAU * (0.5 + k * 0.12)
        h += np.sin((nx * dx + ny * dy) * f * math.pi + ph) / (k + 1.6)
    h += sample_tex(make_fbm_tex(seed, 5, size=512), nx * 7.5, ny * 7.5) * 0.02
    h *= calm

    gy, gx = np.gradient(h)
    # 梯度必须放大到 40 倍量级：波高 h 只有 1 左右、波长几十像素，
    # 逐像素梯度约 0.01，乘 2.6 之后法线仍是竖直的，
    # 菲涅尔项恒为 0，整幅只剩水色（实测就是一片纯深蓝）。
    wave_amp = float(spec.get("waveAmp", 20.0))
    nxs = np.clip(-gx * wave_amp, -1, 1)
    nys = np.clip(-gy * wave_amp, -1, 1)
    Rz = np.sqrt(np.clip(1 - nxs ** 2 - nys ** 2, 0.02, 1))

    # 反射天空：上方亮、下方深
    sky = pal[2] * 0.65 + np.array([0.75, 0.86, 1.0], np.float32) * 0.35
    refl = sky[None, None, :] * (0.35 + 0.65 * np.clip(nys * 1.6 + 0.55, 0, 1))[..., None]

    # 水体本色 + 菲涅尔
    water = pal[1] * 0.55 + pal[0] * 0.35
    fres = np.power(np.clip(1 - Rz, 0, 1), 2.0)
    img = water * (1 - fres[..., None] * 0.9) + refl * (fres[..., None] * 0.95)

    # 高光点：法线朝光源的位置出星芒
    lx, ly = -0.45, -0.62
    dot = np.clip(nxs * lx + nys * ly, 0, 1)
    sp = np.power(dot, 90.0) * 2.2
    img += sp[..., None] * np.array([1.0, 1.0, 1.0], np.float32)

    img = 1.0 - np.exp(-np.clip(img, 0, None) * 1.2)
    return (np.clip(img, 0, 1) * 255).astype(np.uint8)


def g_bloom(spec, t):
    """泛光（Bloom）滤镜：亮部溢出到周围，夜景/霓虹必备。

    用「逐级降采样再放大相加」代替大半径高斯——既能做大范围扩散，
    又不用在原生分辨率上跑大核卷积（手机上会卡死）。
    """
    from PIL import Image, ImageFilter
    W, H = spec["w"], spec["h"]
    arr = _base_image(spec, t).astype(np.float32) / 255.0
    strength = float(spec.get("strength", 0.85))
    thr = float(spec.get("threshold", 0.62))
    levels = int(spec.get("levels", 4))

    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    bright = np.clip(lum - thr, 0, None)
    bright = bright / (bright.max() + 1e-6)
    src = arr * bright[..., None]

    acc = np.zeros_like(arr)
    cur = src
    for lv in range(levels):
        im = Image.fromarray((np.clip(cur, 0, 1) * 255).astype(np.uint8))
        sw, sh = max(8, W >> (lv + 1)), max(8, H >> (lv + 1))
        small = im.resize((sw, sh), Image.BILINEAR).filter(ImageFilter.GaussianBlur(1.6))
        up = small.resize((W, H), Image.BILINEAR)
        acc += np.array(up, dtype=np.float32) / 255.0 * (1.0 / (lv + 1))

    out = arr + acc * strength
    out = 1.0 - np.exp(-np.clip(out, 0, None) * 1.05)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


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
    "raytrace": g_raytrace, "city": g_city,
    "poster": g_poster, "shapegrammar": g_shapegrammar,
    "liquidglass": g_liquidglass, "chrome": g_chrome,
    "volumetric": g_volumetric, "fluid": g_fluid,
    "caustics": g_caustics, "glasscaustic": g_glasscaustic,
    "smoke": g_smoke, "fire": g_fire, "aurora": g_aurora,
    "waves": g_waves, "bloom": g_bloom,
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

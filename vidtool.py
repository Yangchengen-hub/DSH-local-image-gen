#!/usr/bin/env python3
"""
vidtool — 纯本地程序化视频生成（numpy 逐帧渲染 + ffmpeg 编码）。

不依赖任何模型，不联网。渲染用的是 gen.py 里那套生成器，
时间参数 t 从 0 扫到 1，所以同一份 spec 既能出静态图也能出动画。

用法:
  python3 vidtool.py spec.json                 # 出 out.mp4
  python3 vidtool.py spec.json -o x.gif        # 出 GIF
  python3 vidtool.py spec.json --preview 8     # 只渲 8 帧看看
  python3 vidtool.py --list                    # 可用生成器与参数
"""
import sys, os, json, argparse, subprocess, shutil, time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen  # noqa: E402


def have_ffmpeg():
    return shutil.which("ffmpeg") is not None


def render_mp4(spec, out, frames, fps, W, H, loop=True, progress=True):
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
        "-an",
        "-c:v", "libx264", "-preset", "veryfast",
        "-crf", str(spec.get("crf", 20)),
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        out,
    ]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t0 = time.time()
    try:
        for i in range(frames):
            # loop=True 时首尾相接（第 0 帧和第 frames 帧同相），适合做无限循环背景
            t = (i / frames) if loop else (i / max(1, frames - 1))
            arr = gen.render(spec, t)
            if arr.shape[0] != H or arr.shape[1] != W:
                raise SystemExit(f"生成器输出尺寸 {arr.shape[1]}x{arr.shape[0]} 与请求 {W}x{H} 不符")
            p.stdin.write(arr.tobytes())
            if progress and (i % max(1, frames // 10) == 0 or i == frames - 1):
                el = time.time() - t0
                eta = el / (i + 1) * (frames - i - 1)
                print(f"  {i + 1}/{frames} 帧  {el:.1f}s  ETA {eta:.0f}s", flush=True)
        p.stdin.close()
    except BrokenPipeError:
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
        raise SystemExit("ffmpeg 提前退出：" + err[:400])
    err = p.stderr.read().decode("utf-8", "replace")
    p.wait()
    if p.returncode != 0:
        raise SystemExit("ffmpeg 失败：" + err[:400])


def to_gif(mp4, gif, fps, width=None):
    vf = f"fps={fps}"
    if width:
        vf += f",scale={width}:-1:flags=lanczos"
    vf += ",split[a][b];[a]palettegen=max_colors=192[p];[b][p]paletteuse=dither=bayer"
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4,
                        "-vf", vf, "-loop", "0", gif],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("GIF 转码失败：" + (r.stderr or "")[:300])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?")
    ap.add_argument("--out", "-o")
    ap.add_argument("--preview", type=int, default=0, help="只渲染前 N 帧")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--fps", type=int)
    ap.add_argument("--duration", type=float)
    ap.add_argument("--w", type=int)
    ap.add_argument("--h", type=int)
    a = ap.parse_args()

    if a.list:
        print("生成器:", ", ".join(gen.GENERATORS))
        print("\n公共参数: w, h, gen, seed, palette "
              "(aurora/ember/ocean/violet/mono/sakura), crf, fps, duration")
        return

    if not have_ffmpeg():
        raise SystemExit("没有 ffmpeg，先装：apt-get install -y ffmpeg")

    raw = sys.stdin.read() if a.spec in (None, "-") else open(a.spec, encoding="utf-8").read()
    spec = json.loads(raw)

    W = a.w or spec.get("w", 480)
    H = a.h or spec.get("h", 480)
    fps = a.fps or spec.get("fps", 24)
    dur = a.duration or spec.get("duration", 6)
    frames = a.preview or int(round(fps * dur))
    loop = spec.get("loop", True)
    out = a.out or spec.get("out") or "out.mp4"

    if not out.lower().endswith(".mp4"):
        out = os.path.splitext(out)[0] + ".mp4"

    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    spec["w"], spec["h"] = W, H

    print(f"生成器 {spec.get('gen', 'plasma')} · {W}x{H} · {fps}fps · {frames} 帧 · "
          f"{frames / fps:.1f}s")
    render_mp4(spec, out, frames, fps, W, H, loop=loop)

    final = out
    if a.spec and a.spec.lower().endswith(".gif") or (a.out or "").lower().endswith(".gif"):
        gif = os.path.splitext(out)[0] + ".gif"
        to_gif(out, gif, min(fps, 15), width=min(W, 480))
        final = gif

    size = os.path.getsize(final) / 1048576
    print(f"完成 {final}  {size:.2f}MB")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
paintvid — 把 paint 引擎渲染成视频。

同一份场景描述，扫过 t∈[0,1] 就是一段动画：云会飘、水会流、
光晕会呼吸、星星会闪。不需要任何视频模型。

用法
----
  python3 paintvid.py spec.json -o out.mp4
  python3 paintvid.py spec.json -o out.gif --fps 15
  python3 paintvid.py spec.json --preview 8          # 先渲 8 帧看效果
"""
import sys, os, json, argparse, subprocess, shutil, time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paint  # noqa: E402


def have_ffmpeg():
    return shutil.which("ffmpeg") is not None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?")
    ap.add_argument("--out", "-o", default="out.mp4")
    ap.add_argument("--fps", type=int, default=None)
    ap.add_argument("--duration", type=float, default=None)
    ap.add_argument("--frames", type=int, default=None, help="覆盖总帧数")
    ap.add_argument("--preview", type=int, default=0)
    ap.add_argument("--quality", "-q", default=None)
    a = ap.parse_args()

    if not have_ffmpeg():
        raise SystemExit("需要 ffmpeg：apt-get install -y ffmpeg")

    raw = sys.stdin.read() if a.spec in (None, "-") else open(a.spec, encoding="utf-8").read()
    spec = json.loads(raw)
    if a.quality:
        spec["quality"] = a.quality

    W = int(spec.get("w", 720))
    H = int(spec.get("h", 958))
    fps = a.fps or int(spec.get("fps", 24))
    dur = a.duration or float(spec.get("duration", 6))
    frames = a.preview or a.frames or int(round(fps * dur))
    loop = bool(spec.get("loop", True))
    out = a.out if a.out.lower().endswith(".mp4") else os.path.splitext(a.out)[0] + ".mp4"

    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)

    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(fps), "-i", "-", "-an",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", str(spec.get("crf", 19)),
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    t0 = time.time()
    try:
        for i in range(frames):
            # loop=True 时首尾同相，可以无缝循环播放
            t = (i / frames) if loop else (i / max(1, frames - 1))
            img = paint.render(spec, t)
            if img.size != (W, H):
                img = img.resize((W, H))
            p.stdin.write(np.array(img.convert("RGB"), dtype=np.uint8).tobytes())
            if i % max(1, frames // 10) == 0 or i == frames - 1:
                el = time.time() - t0
                print(f"  {i + 1}/{frames} 帧  {el:.1f}s  ETA {el / (i + 1) * (frames - i - 1):.0f}s", flush=True)
        p.stdin.close()
    except BrokenPipeError:
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
        raise SystemExit("ffmpeg 提前退出：" + err[:300])

    err = p.stderr.read().decode("utf-8", "replace")
    p.wait()
    if p.returncode != 0:
        raise SystemExit("ffmpeg 失败：" + err[:300])

    final = out
    if a.out.lower().endswith(".gif"):
        gif = os.path.splitext(out)[0] + ".gif"
        vf = f"fps={min(fps, 15)},scale={min(W, 480)}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=192[p];[b][p]paletteuse=dither=bayer"
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", out,
                            "-vf", vf, "-loop", "0", gif], capture_output=True, text=True)
        if r.returncode == 0:
            final = gif

    print(f"完成 {final}  {os.path.getsize(final) / 1048576:.2f}MB")


if __name__ == "__main__":
    main()

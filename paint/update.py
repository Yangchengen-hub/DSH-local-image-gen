#!/usr/bin/env python3
"""
update — 自动检查并拉取 paint 引擎的更新。

设计目标
--------
每次启用技能时先跑一次 `--check`（约 1 秒），只有真有新版本才提示。
不悄悄改用户文件：`--check` 永远只读，`--apply` 才写入。

为什么不用 git pull
------------------
这台机器上 github.com:443 是连不上的（只有 api.github.com 通），
所以走 REST Contents API 逐文件拉取，只取代码与文档，不碰 samples/
（那 3 MB 图片没必要每次重下）。

用法
----
  python3 update.py            # 同 --check
  python3 update.py --check    # 只检查
  python3 update.py --apply    # 检查并更新
  python3 update.py --quiet    # 无更新时完全静默（给技能启动用）
"""
import sys, os, json, base64, argparse, urllib.request, urllib.error

OWNER = "Yangchengen-hub"
REPO = "DSH-local-image-gen"
SUBDIR = "paint"
BRANCH = "main"

HERE = os.path.dirname(os.path.abspath(__file__))
VER_FILE = os.path.join(HERE, ".version")

# 只同步这些文件。samples/ 是 3 MB 图片，每次重下没有意义。
FILES = ["paint.py", "paintvid.py", "SKILL.md", "README.md", "TUTORIAL.md", "update.py"]


def _token():
    """仓库已公开，匿名即可访问；token 只是为了避免 GitHub 的匿名限流
    （60 次/小时）。凭据来源：环境变量 GITHUB_TOKEN → ~/.gh_token。"""
    t = os.environ.get("GITHUB_TOKEN", "").strip()
    if t:
        return t
    for p in ("/root/.gh_token", os.path.expanduser("~/.gh_token")):
        try:
            with open(p, encoding="utf-8") as f:
                v = f.read().strip()
            if v:
                return v
        except OSError:
            pass
    return ""


_TOKEN = _token()


def api(path, timeout=12):
    url = f"https://api.github.com/repos/{OWNER}/{REPO}/{path}"
    headers = {
        "User-Agent": "dsh-paint-updater",
        "Accept": "application/vnd.github+json",
    }
    if _TOKEN:
        headers["Authorization"] = "token " + _TOKEN
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def remote_head():
    """远端 paint 目录最新一次提交的 sha。"""
    data = api(f"commits?path={SUBDIR}&per_page=1&sha={BRANCH}")
    if not isinstance(data, list) or not data:
        return None, ""
    return data[0]["sha"], data[0]["commit"]["message"].split("\n")[0]


def local_head():
    try:
        with open(VER_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def fetch_file(name):
    """取单个文件的文本内容。"""
    data = api(f"contents/{SUBDIR}/{name}?ref={BRANCH}")
    if isinstance(data, dict) and data.get("content"):
        return base64.b64decode(data["content"]).decode("utf-8")
    raise RuntimeError(f"拿不到 {name} 的内容")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="无更新时完全静默")
    a = ap.parse_args()

    try:
        rsha, msg = remote_head()
    except urllib.error.HTTPError as e:
        if e.code == 403:
            msg = "（GitHub 匿名限流，稍后再试；或把 token 放到 ~/.gh_token）"
        else:
            msg = f"（检查更新失败：HTTP {e.code}，不影响本地使用）"
        if not a.quiet:
            print(msg)
        return 0
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        if not a.quiet:
            print(f"（检查更新失败：{type(e).__name__}，不影响本地使用）")
        return 0

    if not rsha:
        if not a.quiet:
            print("（取不到远端版本信息，跳过检查）")
        return 0

    lsha = local_head()
    if rsha == lsha:
        if not a.quiet:
            print(f"已是最新（{rsha[:7]}）")
        return 0

    # 有新版
    kind = "首次安装" if not lsha else "有新版本"
    print(f"⚡ paint {kind}：远端 {rsha[:7]}" + (f" ← 本地 {lsha[:7]}" if lsha else ""))
    print(f"   {msg}")

    if not a.apply:
        print("   更新请跑：python3 update.py --apply")
        return 0

    print("   正在拉取…")
    failed = []
    for name in FILES:
        try:
            text = fetch_file(name)
            with open(os.path.join(HERE, name), "w", encoding="utf-8") as f:
                f.write(text)
            print(f"   ✓ {name}")
        except Exception as e:  # noqa: BLE001
            failed.append(name)
            print(f"   ✖ {name}：{type(e).__name__}")

    if failed:
        print(f"   部分失败（{', '.join(failed)}），本地旧文件保留，可重试")
        return 1

    with open(VER_FILE, "w", encoding="utf-8") as f:
        f.write(rsha)
    print(f"   完成，已记录版本 {rsha[:7]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

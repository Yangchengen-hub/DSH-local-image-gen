# paint 使用教程

> 从零到出图，一步一步来。不需要懂渲染，不需要会画画。

---

## 第 0 步：先确认能跑

```sh
cd ~/.dsh/skills/paint-illustration
python3 paint.py --list
```

**看到这个就对了**：

```
scene: landscape, seascape, cityscape, desert, space, forest
mood: dusk, dawn, night, forest, ember, ice, sakura, cosmos
```

看不到的话，装依赖：

```sh
pip install pillow numpy
```

---

## 第 1 步：出你的第一张图

复制这一整行，粘进终端，回车：

```sh
echo '{"scene":"landscape","mood":"dusk"}' | python3 paint.py - -o first.png
```

一秒钟后你会看到：

```
first.png 1000x1330
```

去 `/sdcard/Download/DSH-Go/` 或当前目录找 `first.png`。**这就是你的第一张画。**

---

## 第 2 步：换个情绪

刚才那张是黄昏。现在试试深夜——只改 `mood` 一个词：

```sh
echo '{"scene":"landscape","mood":"night"}' | python3 paint.py - -o night.png
```

八种 mood 都试一遍，你就知道哪个合你胃口：

| 写这个 | 得到 |
|---|---|
| `dusk` | 紫粉橙，黄昏 |
| `dawn` | 蓝灰粉，清晨 |
| `night` | 深蓝，月夜 |
| `forest` | 湿润绿 |
| `ember` | 红黑，灼热 |
| `ice` | 青白，干净 |
| `sakura` | 粉紫，柔和 |
| `cosmos` | 深紫，宇宙 |

---

## 第 3 步：换个场景

改 `scene` 一个词，整幅画换掉：

```sh
echo '{"scene":"space","mood":"cosmos"}' | python3 paint.py - -o space.png
echo '{"scene":"cityscape","mood":"night"}' | python3 paint.py - -o city.png
echo '{"scene":"seascape","mood":"dusk"}' | python3 paint.py - -o sea.png
echo '{"scene":"desert","mood":"ember"}' | python3 paint.py - -o desert.png
echo '{"scene":"forest","mood":"forest"}' | python3 paint.py - -o forest.png
```

---

## 第 4 步：Ranger 换构图

同一个 `scene` + `mood`，`seed` 不同就是另一座山、另一片云：

```sh
for s in 1 2 3 4 5; do
  echo "{\"scene\":\"landscape\",\"mood\":\"dusk\",\"seed\":$s}" | python3 paint.py - -o seed$s.png
done
```

**试 5 个 seed 通常能找到满意的那张。** 这是最省力的调参方式。

---

## 第 5 步：调光

想让画面有故事感？把太阳压低（逆光）：

```json
{"scene":"seascape","mood":"dusk","sunY":0.42}
```

| 想要 | 怎么改 |
|---|---|
| 逆光、戏剧性 | `sunY` 0.38~0.45 |
| 侧光、对比强 | `sunX` 0.18 或 0.82 |
| 高光、清透 | `sunY` 0.18 |
| 天空多点 | `horizon` 0.40 |
| 地面多点 | `horizon` 0.72 |

> **别把 `sunX` 设成 0.5** —— 正中央构图会立刻变呆。用 0.33 或 0.66（三分点）。

---

## 第 6 步：提高画质

默认是 `high`（2 倍超采样）。想要更清晰：

```json
{"quality":"ultra"}
```

| 档位 | 超采样 | 1080×1440 耗时 |
|---|---|---|
| `draft` | 1× | 2 秒（试构图用这个） |
| `normal` | 1× | 2 秒 |
| `high` | 2× | 10 秒（默认） |
| `ultra` | 3× | 40 秒 |
| `max` | 4× | **2 分 16 秒** |

**推荐流程**：`draft` 试 5 个 seed → 选定 → `max` 出终图。

---

## 第 7 步：设尺寸

```json
{"w":1080,"h":1920}
```

| 用途 | 尺寸 |
|---|---|
| 手机壁纸 | 1080×1920 |
| 电脑壁纸 | 2560×1440 |
| 平板 / 封面 | 2048×1536 |
| 社交平台方图 | 1080×1080 |
| 印刷 A4 | 2480×3508 |

**没有上限**，想多大给多大，只是慢一些。

---

## 第 8 步：出视频

先写一个 spec 文件：

```sh
cat > myvid.json <<'EOF'
{"scene":"seascape","mood":"dusk","w":720,"h":960,"fps":24,"duration":6,"loop":true}
EOF
```

然后：

```sh
python3 paintvid.py myvid.json -o myvid.mp4
```

**先试渲 8 帧**确认效果（几秒就完）：

```sh
python3 paintvid.py myvid.json --preview 8
```

视频里会动的东西：

| 元素 | 动什么 |
|---|---|
| 云 | 慢慢飘（有风感） |
| 水面 | 波纹向下推进 |
| 光晕 | 一呼一吸 |
| 星星 | 各自闪烁（星空场景） |
| 流星 | 划过 |

`loop: true` 时首尾接得上，**可以无缝循环**。

---

## 第 9 步：出 GIF

```sh
python3 paintvid.py myvid.json -o myvid.gif
```

自动转成 192 色 GIF，体积小，适合聊天表情或网页。

---

## 第 10 步：保持最新

技能会自动检查更新。手动检查：

```sh
python3 update.py --check
```

有新版会提示，拉取：

```sh
python3 update.py --apply
```

只同步代码和文档（4 个文件，约 40 KB），不动 `samples/` 里的示例图。

> **需要 GitHub token**：仓库是私有的，匿名访问会 404。
> 把 token 放到 `~/.gh_token` 或设环境变量 `GITHUB_TOKEN` 即可。

---

## 常见需求怎么描述

| 你想要 | 这样说 / 这样写 |
|---|---|
| 手机壁纸，黄昏 | `{"scene":"landscape","mood":"dusk","w":1080,"h":1920}` |
| 要有故事感 | 加 `"sunY":0.40`（逆光） |
| 安静治愈 | `mood` 换 `dawn`，`scene` 换 `forest` |
| 赛博朋克夜城 | `{"scene":"cityscape","mood":"night","windows":true}` |
| 极简留白 | `{"scene":"landscape","mood":"ice","mountainLayers":1,"trees":false}` |
| 宏大宇宙 | `{"scene":"space","mood":"cosmos","ring":true}` |
| 要动态背景 | 用 `paintvid.py`，加 `"loop":true` |
| 要印刷级 | `"quality":"max"`，尺寸拉到 2480×3508 |

---

## 出图后必做

**看一眼再交付。** 五个检查点：

- [ ] 地平线位置对不对？太高压抑、太低空
- [ ] 太阳有没有被山挡住？
- [ ] 主体有没有偏出画面？
- [ ] 有没有接缝、色块、明显重复？
- [ ] 是不是你要的那个情绪？

**不对就只改一个参数重来。** 一次改三个，你永远不知道是哪个起了作用。

---

## 出问题了

| 现象 | 原因 | 怎么修 |
|---|---|---|
| 图很平、没层次 | 没设 `mood`，或用了默认太阳位置 | 加 `"sunY":0.38` 做逆光 |
| 太阳不见了 | 被山挡住了 | 调高 `sunY` 或调低 `horizon` |
| 太暗 / 太亮 | mood 不匹配 | 换 mood，或后期用 `grade` |
| 画面空 | 细节太少 | 加 `treeCount`、`water`、`rails` |
| 视频接缝 | 老版本 bug | `update.py --apply` 更新 |
| 渲染特别慢 | 画质档位太高 | 降 `quality`，或减 `duration` |
| 报 `No module named PIL` | 缺依赖 | `pip install pillow numpy` |

---

## 一句话总结

**改 `mood` 换情绪，改 `scene` 换场景，改 `seed` 换构图，改 `sunY` 换光线，改 `quality` 换画质。**

五个参数就能玩很久。其余参数都是锦上添花。

<sub>**极风工作室** · Jifeng Studio</sub>

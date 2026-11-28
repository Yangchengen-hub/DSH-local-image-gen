# paint · 全能插画与动画引擎

> **让任何语言模型都会画画。包括不会画画的那些。**

![效果](samples/hero.png)

<p align="center">
  <b>零模型权重 · 零联网 · 1.5 秒出图 · 构图可精确指定 · 同一份描述直接出视频</b>
</p>

<p align="center">
  <code>MIT License</code> · <code>Python 3.9+</code> · <code>仅需 Pillow + numpy</code> · <code>极风工作室</code>
</p>

---

## 三十秒看懂

```json
{"scene":"space","mood":"cosmos"}
```

把这一行交给引擎，得到上面左侧那张星空。

你不需要会画画，不需要懂渲染，不需要装模型。**只要会说清「想要什么」。**

---

## 十个亮点

### ① 任何模型都能用，7B 也行

不是「需要大模型才画得好」的那种。模型只输出 12 个字段，**全有默认值，写错也不崩**。写 `{"scene":"space"}` 就能出图。

绘画能力从「模型的本事」变成了「工具的本事」。

### ② 零模型权重，零联网

没有任何 `.safetensors`、没有 `.gguf`、不调 API。只有两个 Python 文件 + Pillow/numpy。

**总大小 40 KB**，下载即用。对比扩散模型动辄 2–6 GB。

### ③ 构图完全可控，不是祈祷

太阳在哪、地平线多高、山几层、要不要水——**全部可指定坐标**。

```
sunX: 0.66   ← 太阳就在右侧三分点
horizon: 0.45 ← 天空占 45%
```

扩散模型做不到这一点，同一个 prompt 跑十次得到十个构图。

### ④ 同 seed 同结果，可复现

`seed: 7` 永远得到同一张图。改一行代码、换一个参数，变化可预期。

做批量素材、A/B 对比、版本迭代时，这是刚需。

### ⑤ 1.5 秒出图，2 分钟出印刷级

| 画质 | 分辨率 | 耗时 |
|---|---|---|
| `normal` | 400×530 | **1.5 秒** |
| `high` | 600×790 | 6 秒 |
| `max` | 1080×1440 | **2 分 16 秒** |

用的是手机 CPU（联发科 MT6769V，8 核，**无 GPU**）。

### ⑥ 五档画质，要多少给多少

`draft` → `normal` → `high` → `ultra` → `max`

本质是**超采样**：先按 1×/2×/3×/4× 分辨率渲染再缩回。边缘、颗粒、渐变都干净得多。

分辨率无上限，2000×3000 也行。

### ⑦ 同一份描述直接出视频

```sh
python3 paintvid.py spec.json -o out.mp4
```

云会飘、水会流、光会呼吸、星会闪。**不需要另一个「图生视频」模型**。

`loop: true` 时首尾同相，**可以无缝循环播放**。支持 60fps。

### ⑧ 每个细节都遵循真实规律

不是「随便配个渐变」，而是：

- **大气透视**：越远越淡、越蓝、对比越低
- **光线一致**：所有受光面朝同一个太阳
- **水面倒影**：竖直亮带 + 水平抖动 + 横向拉丝，越近越散
- **黑体辐射**：没有，但色彩分级用的是电影调色逻辑（lift/gamma/saturation/contrast 四轴）

### ⑨ 文字和几何 100% 准确

扩散模型著名的「手指六根、文字乱码」在这里不存在——因为**根本没有 AI 参与绘制**，每个形状都是精确坐标。

### ⑩ 完全本地，隐私安全

不联网、不上传、不调 API。你的描述和图片自始至终只在你机器上。

---

## 六种场景

| 场景 | 效果 | 一句话 |
|---|---|---|
| `landscape` | ![山川](samples/wall-land.png) | 山川湖泊，最通用 |
| `seascape` | ![海景](samples/movie-sea.png) | 大海灯塔，讲故事 |
| `cityscape` | ![城市](samples/cyber-city.png) | 城市天际线，赛博夜 |
| `desert` | ![沙漠](samples/waste.png) | 沙漠沙丘，荒凉 |
| `space` | ![星空](samples/wall-space.png) | 星空行星，宏大 |
| `forest` | ![森林](samples/secret.png) | 密林光柱，静谧 |

---

## 八套配色

| mood | 画面 | 适合 |
|---|---|---|
| `dusk` | 紫→粉→橙 | 温暖、希望，**最出片** |
| `dawn` | 蓝灰→淡粉 | 清晨薄雾 |
| `night` | 深蓝月色 | 冷、静、孤 |
| `forest` | 湿润绿 | 自然、森系 |
| `ember` | 红黑强对比 | 灼热、警示 |
| `ice` | 青白干净 | 简洁、科技 |
| `sakura` | 粉紫柔和 | 温柔、浪漫 |
| `cosmos` | 深紫+星光 | 宇宙、科幻 |

---

## 三分钟上手

> 第一次用的话，先看 [TUTORIAL.md](TUTORIAL.md) —— 那里有十步保姆级教程。

### 装

```sh
pip install pillow numpy      # 必需
apt install -y ffmpeg         # 只出视频才要
```

### 出第一张图

```sh
cd ~/.dsh/skills/paint-illustration

echo '{"scene":"landscape","mood":"dusk"}' | python3 paint.py - -o my-art.png
```

### 出第一段视频

```sh
echo '{"scene":"seascape","mood":"dusk","fps":24,"duration":6,"loop":true}' > v.json
python3 paintvid.py v.json -o my-video.mp4
```

### 看全部参数

```sh
python3 paint.py --list
```

### 保持最新

```sh
python3 update.py --check    # 看有没有新版（约 1 秒）
python3 update.py --apply    # 拉取更新
```

只同步 4 个代码/文档文件（约 40 KB），不动 `samples/` 示例图。

> 仓库是私有的，需要 token：放 `~/.gh_token` 或设 `GITHUB_TOKEN`。

### 完整教程

从零开始的分步教程见 **[TUTORIAL.md](TUTORIAL.md)** —— 十步从出第一张图到出视频、GIF、调光、调画质。

---

## 十二个现成配方（直接抄）

```jsonc
// 手机壁纸 · 黄昏山湖
{"scene":"landscape","mood":"dusk","w":1080,"h":1920,"quality":"high","sunY":0.32}

// 手机壁纸 · 星空
{"scene":"space","mood":"cosmos","w":1080,"h":1920,"quality":"high","ring":true,"meteors":2}

// 电脑壁纸 · 极简冰原
{"scene":"landscape","mood":"ice","w":2560,"h":1440,"mountainLayers":1,"trees":false}

// 电影感 · 逆光海景
{"scene":"seascape","mood":"dusk","sunY":0.42,"horizon":0.44,"lighthouse":true,"quality":"ultra"}

// 赛博夜城
{"scene":"cityscape","mood":"night","horizon":0.74,"windows":true,"water":true}

// 荒原
{"scene":"desert","mood":"ember","horizon":0.62,"cacti":2}

// 秘境森林
{"scene":"forest","mood":"forest","rays":true,"path":true,"trees":3}

// 温柔樱色
{"scene":"landscape","mood":"sakura","sunY":0.36,"treeCount":3}

// 动态壁纸 · 云飘
{"scene":"landscape","mood":"dawn","w":720,"h":1280,"fps":24,"duration":8,"loop":true}

// 动态壁纸 · 星空闪烁
{"scene":"space","mood":"cosmos","w":720,"h":1280,"fps":24,"duration":10,"loop":true,"meteors":2}

// 印刷级主图（实测 2 分 16 秒）
{"scene":"landscape","mood":"dusk","w":1080,"h":1440,"quality":"max","sunY":0.33,"horizon":0.58}

// 60fps 视频（实测 6 分半）
{"scene":"landscape","mood":"dusk","w":720,"h":960,"fps":60,"duration":3,"loop":true,"quality":"normal","crf":16}
```

---

## 参数详解

### 通用参数（所有场景）

| 参数 | 范围 | 默认 | 作用 |
|---|---|---|---|
| `scene` | 六选一 | landscape | 画什么场景 |
| `mood` | 八选一 | 随场景 | 整套配色 = 情绪 |
| `quality` | draft/normal/high/ultra/max | high | 画质档位（超采样倍数） |
| `ssaa` | 1–4 | — | 手动指定超采样，覆盖 quality |
| `w` `h` | 任意整数 | 1000×1330 | 输出尺寸 |
| `seed` | 整数 | 7 | **换数字＝换构图** |
| `horizon` | 0.3–0.85 | 场景相关 | 地平线高度 |
| `sunX` `sunY` | 0–1 | 0.66 / 0.27 | 光源位置 |
| `sunR` | 0.01–0.08 | 0.030 | 太阳大小 |

### 视频专用

| 参数 | 默认 | 作用 |
|---|---|---|
| `fps` | 24 | 帧率（可 60） |
| `duration` | 6 | 时长（秒） |
| `loop` | true | 首尾同相，可无缝循环 |
| `crf` | 19 | 画质（越小越好，16 高画质） |

### 各场景专属

| 场景 | 专属参数 |
|---|---|
| `landscape` | `mountainLayers` 山层数 · `mountainHeight` 山高 · `trees` 树线 · `treeCount` 树数量 · `water` 水面 · `foreground` 前景 |
| `seascape` | `rocks` 礁石 · `rockCount` 数量 · `lighthouse` 灯塔 · `lightX` 灯塔位置 · `foreground` |
| `cityscape` | `layers` 建筑层数 · `windows` 窗光 · `water` 水面 |
| `desert` | `layers` 沙丘层数 · `cacti` 仙人掌数量 |
| `space` | `stars` 星点密度 · `planet` 行星 · `planetX/Y/R` 位置与大小 · `ring` 行星环 · `meteors` 流星数量 |
| `forest` | `layers` 树林层数 · `path` 小径 · `pathX` 位置 · `rays` 光柱 · `rayCount` 数量 · `trees` 前景树 |

---

## 常见问题

**Q：能画人吗？**
不能。人、动物、写实照片都需要扩散模型。这个引擎只做**风景与场景**。

**Q：和 Midjourney / SD 比怎么样？**
两个方向。
- **它赢**：照片级写实、人物、复杂有机形
- **这里赢**：构图精确可指定、结果可复现、1.5 秒出图、零模型依赖、文字几何准确

**Q：为什么我的图很平？**
八成是没设 `mood`，或者 `sunY` 用了默认值。加 `sunY:0.38` 做逆光试试。

**Q：怎么让山更壮观？**
`mountainHeight` 调到 1.3，`mountainLayers` 3 层，`horizon` 压到 0.5。

**Q：视频太慢怎么办？**
`quality` 降到 `normal`，尺寸降到 720×960，或 `--preview 8` 先看 8 帧。

**Q：想要更多场景？**
加一个 `scene_xxx` 函数注册进 `SCENES` 就行，详见下面的扩展。

---

## 技术细节（给好奇的人）

### 渲染分层

```
天空渐变（三段） → 三层光晕（散射） → 双层云 → 三层山（带岩理明暗）
    → 树线 → 水面倒影 → 前景 → 颗粒 → 暗角 → 色彩分级
```

每一层都遵循两条绘画规律：**大气透视**（越远越淡越蓝）、**光源一致**（所有受光面朝同一侧）。

### 为什么这么快

- 全部用 numpy 向量化，没有逐像素 Python 循环
- 噪声预烘成纹理，逐帧只做双线性采样（比现算快 12 倍）
- 超采样在最终尺寸上做，不在中间尺寸反复缩放

### 视频的动从哪来

同一份场景描述里有一个时间参数 `t ∈ [0,1]`：

| 元素 | 怎么动 |
|---|---|
| 云 | 采样坐标随 t 平移（2 倍尺寸噪声滑动取样，无接缝） |
| 水波 | 纵向相位推进 |
| 光晕 | 强度乘 `1 + 0.06·sin(2πt)` 呼吸 |
| 星星 | 每颗独立相位闪烁 |
| 流星 | 位置随 t 移动 |

### 扩展

**加场景**：`SCENES` 注册 `scene_xxx(spec, t) -> PIL.Image`，复用：
`sky_frame` 天空 · `ridge` 山脊 · `shade_below` 带明暗剪影 · `tree_silhouette` 树 · `add_water` 水面 · `finish` 后期

**加配色**：`PALETTES` 加一条，键要齐：
`sky_top sky_mid sky_bot sun halo far mid near water water_lit accent`

---

## 许可

MIT —— 随便用、随便改、商用也行。

<sub>**极风工作室** · Jifeng Studio</sub>

# local-image-gen

本地出图与出视频的技能包：**不联网、不调用任何模型、不产生 token 消耗**，纯靠 Pillow/数值计算把数据和数学函数画成 PNG / MP4。

给 [dsh-go](https://github.com/NANA7MI0/dsh-purge-go) 这类能在手机上跑 shell 的 AI 助手用，也可以当独立命令行工具。

---

## 它是什么

两条产线，解决两类完全不同的需求：

| 产线 | 干什么 | 适合 |
|---|---|---|
| **A · 结构图** | 按数据精确排版 | 图表、状态卡、架构图、表格、封面、徽标 |
| **B · 抽象视觉** | 用数学函数生成画面 | 壁纸、动态背景、抽象艺术、循环视频 |

同一份 spec 既能出静态图也能出动画——所有生成器签名统一 `gen(spec, t)`，`t ∈ [0,1]` 是时间参数。

---

## 它不是文生图

**这个包不能「画一只猫」。** 没有扩散模型，没有图像生成 API。它生成的是**由数据与数学决定**的图形：

- 结构图：你给数字和文字，它排版。
- 抽象视觉：你给参数和种子，它算出一张图。

需要写实画面、具体对象、动漫角色时，这个包帮不上——那类必须有扩散模型。

---

## 安装

零依赖安装，只需要 Pillow 与 numpy；出视频再加 ffmpeg。

```sh
pip install pillow numpy
apt install -y ffmpeg      # 只出视频才需要
```

把 `SKILL.md` 和三个 `.py` 放进宿主技能目录即可，例如：

```sh
cp -r local-image-gen ~/.dsh/skills/
```

---

## 产线 A：结构图

```sh
echo '{"type":"chart","kind":"bar","title":"月度","categories":["1月","2月"],"series":[{"name":"销量","values":[12,19]}]}' \
  | python3 imgtool.py - -o out.png
```

| type | 用途 | 关键字段 |
|---|---|---|
| `card` | 状态卡 / 海报 | `items:[{label,value,tone}]` |
| `chart` | 柱 / 条 / 线 / 环 | `kind`、`categories`、`series:[{name,values}]` |
| `flow` | 流程 / 架构图 | `nodes:[{id,label}]`、`edges:[{from,to}]`、`cols` |
| `cover` | 渐变封面 | `seed`、`colors` |
| `table` | 表格图 | `columns`、`rows` |
| `badge` | 小标签 | `text` |

公共字段：`w` `h` `theme`(dark/light) `tone`(accent/accent2/warn/bad/muted)。
`python3 imgtool.py --list` 看全部。

---

## 产线 B：抽象视觉

```sh
# 静态图
python3 -c "
import gen
from PIL import Image
Image.fromarray(gen.render({'gen':'plasma','palette':'aurora','w':1080,'h':1920,'seed':3}, 0)).save('wall.png')"

# 视频
echo '{"gen":"plasma","palette":"aurora","w":480,"h":480,"fps":24,"duration":5}' > v.json
python3 vidtool.py v.json -o out.mp4
python3 vidtool.py v.json --preview 12        # 先渲 12 帧试效果
```

### 生成器

| 名称 | 效果 | 关键参数 |
|---|---|---|
| `plasma` | 域扭曲极光 / 流体 | `scale` `warp` `gamma` |
| `nebula` | 星云 + 星点 | `stars` `scale` |
| `fractal` | Mandelbrot / Julia | `kind` `iters` `zoom` `zoomRate` `jr` `ji` |
| `voronoi` | 沃罗诺伊细胞 | `cells` |
| `tunnel` | 极坐标隧道 | — |
| `terrain` | 2.5D 地形 | `scale` |
| `meshgrad` | 网格渐变 | `blobs` |
| `interference` | 波干涉 / 摩尔纹 | `sources` `freq` |
| `flow` | 流场丝线（慢，建议静态） | `lines` `steps` |

### 调色板

预设：`aurora` `ember` `ocean` `violet` `mono` `sakura`

也可以直接传 RGB 数组（0–1 或 0–255 都认），不用新增预设：

```json
"palette": [[0.13,0.05,0.06],[0.45,0.15,0.15],[0.80,0.42,0.38],[0.98,0.78,0.72]]
```

---

## 性能

实测机型：MT6769V（8 核 A55/A75），480×480：

| 生成器 | 稳态耗时 |
|---|---|
| `terrain` / `tunnel` | 110–140 ms |
| `meshgrad` / `interference` | 165 ms |
| `plasma` / `nebula` | 200–230 ms（首帧烘纹理 2–8 s） |
| `voronoi` | 390 ms |
| `fractal` | 570 ms |
| `flow` | ~30 s |

120 帧视频约 25–45 秒渲完。

---

## 三个实现上的坑（改代码前必读）

### 1. 中文字体不能随便挑

很多 Android 系统字体（如 `DroidSansChinese.ttf`）**只含 CJK 字形，数字和拉丁字母是空的**。用了会出现「61/61」整段消失、英文变空白，而中文看着完全正常——非常容易漏判。

本包默认字体链第一个是 `HONORSansVFCN.ttf`（中英数字符号全覆盖），找不到才回退。

### 2. 噪声纹理必须先归一化坐标

生成可平铺 fbm 纹理时，如果拿**整数像素索引**乘频率，`floor(x * f) % f` 对整数恒为 0，所有格点索引会塌成同一个值——整张纹理退化成纯色（`std = 0`）。

正确写法是先归一化到 `[0,1)` 再乘格点数：

```python
gx = (xx / size) * grid_n
i0 = np.floor(gx).astype(np.int64) % grid_n
```

### 3. 采样范围决定会不会露馅

`sample_tex` 的坐标跨度超过 **1 个纹理周期**，画面上就会看到整齐的平铺重复（典型的 3×3 花纹）。

解决办法是各层用**互质的非整数倍率**（如 0.773 / 0.891 / 0.417），周期不对齐，肉眼就看不出重复。

### 附：视频性能的关键

每帧现算 fbm 要几十次全图哈希，实测 480² 约 2 秒/帧，视频完全跑不动。

本包改成**预烘一张可平铺噪声纹理 + 双线性采样**，动画靠平移采样坐标实现——同样的画面从 1998 ms 降到 166 ms，**约 12 倍**。

---

## 目录

```
local-image-gen/
├── SKILL.md       宿主技能描述（frontmatter + 用法 + 坑）
├── imgtool.py     结构图：card/chart/flow/cover/table/badge
├── gen.py         抽象视觉核心：9 个生成器 + 纹理缓存 + 调色板
├── vidtool.py     逐帧渲染 → ffmpeg 编码 mp4/gif
└── examples/      示例产物
```

## 许可

MIT。Pillow（MIT-CMU）、numpy（BSD）、ffmpeg（LGPL/GPL）各自遵循自己的许可。

# DSH-local-image-gen

> 本地出图与出视频技能包 —— **零联网、零模型、零 token**。用 Pillow 排版结构图，用 numpy 数值函数生成抽象视觉，用 ffmpeg 逐帧编码成视频。

**极风工作室** · Jifeng Studio

---

## 命名说明（别看混了）

这套东西在三个地方出现，名字不完全一样，指的是一回事：

| 场景 | 名称 | 说明 |
|---|---|---|
| **GitHub 仓库** | `DSH-local-image-gen` | 因为账号下已有同名占用，加 `DSH-` 前缀区分 |
| **技能名（宿主看到）** | `local-image-gen` | `SKILL.md` 里的 `name` 字段，也是我调用的名字 |
| **本地目录** | `~/.dsh/skills/local-image-gen/` | 装在技能目录下的位置 |

代码内部没有任何 `DSH-` 前缀，仓库改名不影响运行。

---

## 一句话说清它是什么

**它把「数据」和「数学函数」变成图片和视频，全程在你自己的机器上算完。**

- 你给一组数字和一段文字 → 它排成一张专业图表或状态卡
- 你给一个种子和一组参数 → 它算出一张极光、星云、分形、隧道
- 你给一个时长和帧率 → 它逐帧渲染并编码成 mp4

**它不联网、不下载模型、不调用任何 API、不烧一个 token。**

---

## 它不是什么（这条最重要）

**这不是文生图。**

没有扩散模型、没有图像生成 API、没有云端推理。你让它「画一只赛博朋克猫」，它做不到——这不是权限问题，是这套工具根本没有理解语义、生成写实画面的能力。

它生成的是**由数据与数学决定**的图形：

| 你想要的 | 能不能做 | 说明 |
|---|---|---|
| 柱状图/折线图/环形图 | ✅ 能 | 给数据，精确排版 |
| 状态卡、海报、表格 | ✅ 能 | 文字准确，永不糊字 |
| 流程/架构示意图 | ✅ 能 | 节点与连线自动布局 |
| 抽象壁纸、动态背景 | ✅ 能 | 数学生成，无限种子 |
| 循环视频、动画底片 | ✅ 能 | 逐帧渲染 + 编码 |
| 写实照片、动漫角色 | ❌ 不能 | 需要扩散模型 |
| 具体物体的插画 | ❌ 不能 | 同上 |

**判断标准**：你要的是「按规格排版」还是「按想象绘画」？前者可以，后者不行。

---

## 特点

**1. 零依赖运行**
只需要 Pillow + numpy；出视频再加 ffmpeg。全是 BSD/GPL 开源件，无商业授权问题，无远程调用。

**2. 文字永不出错**
结构图里的每一个字都是精确绘制，不是「生成」出来的。不存在 AI 画图常见的错字、糊字、乱码——因为根本没有 AI 参与排版。

**3. 同一份 spec，图与视频通用**
所有生成器签名统一 `gen(spec, t)`，`t ∈ [0,1]` 是时间参数。静态图传 `t=0`，视频扫过 0→1。改一个字段就能把壁纸变成动态背景。

**4. 中文渲染可靠**
内置正确的中文字体选择逻辑，规避了 Android 系统字体「只有 CJK、没有拉丁与数字」这个巨坑（详见下文）。

**5. 12 倍性能优化**
视频要逐帧渲染，最初每帧现算噪声要 2 秒，视频根本跑不动。改用**预烘可平铺噪声纹理 + 双线性采样**后降到 166ms —— 这是能不能出视频的分水岭。

**6. 纯 CPU，手机能跑**
不需要 GPU、NPU、CUDA。实测在联发科 MT6769V（8 核 A55/A75）上，480×480 单帧 110–230ms，120 帧视频 25–45 秒渲完。

**7. 6 套调色板 + 自定义色**
`aurora` `ember` `ocean` `violet` `mono` `sakura`，也可以直接传 RGB 数组精确调色。

**8. 三十三个生成器，六个方向**
自然类（极光/星云/散景/流体/大理石/水墨/地形/等高线）、几何类（分形/细胞/隧道/干涉/半调/网格渐变）、结构类（赛博网格/电路板/流场）、现代技法类（3D 光线求交/反应扩散/元球/Truchet/ASCII/L-system）、风格化类（等距体素/油画笔触/抖动/故障/粒子/蓝图）、3D 与版式类（光线追踪/程序化城市/海报排版/形状文法）。四种是滤镜，可套在任意生成器上。

**9. 不占 token**
生成过程完全本地，不产生任何模型调用。只有把成图读回来核对时才会产生少量视觉 token。

---

## 亮点（技术上值得说的地方）

### 亮点一：噪声纹理缓存 —— 12 倍提速

逐帧渲染最大的敌人是重复计算。原始实现每帧即时计算 fbm 噪声（多层哈希插值），480×480 一帧要 **1998ms**，一段 5 秒视频（120 帧）得跑 4 分钟，体验极差。

改造思路是**把噪声烘成纹理**：一次生成可平铺的 1024×1024 fbm 纹理（约 2–8 秒），之后每帧只做双线性采样，动画靠平移采样坐标实现。

| 生成器 | 改造前 | 改造后 | 提升 |
|---|---|---|---|
| plasma | 1998 ms | 166 ms | **12×** |
| nebula | 1276 ms | 180 ms | **7×** |
| tunnel | 694 ms | 127 ms | **5.5×** |
| terrain | 659 ms | 113 ms | **5.8×** |

### 亮点二：可平铺纹理，动画无接缝

纹理生成时对格点索引取模，保证首尾相接，采样时可以无限平移而不出现接缝。这是「循环视频」能成立的前提。

### 亮点三：互质非整数倍率，消除平铺重复

纹理可平铺带来一个副作用：采样范围超过一个周期时，画面会出现整齐的 3×3 重复花纹，一眼假。

解决办法是各层用**互质的非整数倍率**（0.773 / 0.891 / 0.417 / 0.613 …），周期不对齐，肉眼就看不出重复。这是纯数学技巧，不需要任何后处理。

### 亮点四：流场从 32 秒压到 0.9 秒

流场艺术要沿噪声梯度积分几千条曲线，朴素实现是「逐线逐点调 PIL.line」，480² 要 **32 秒**，视频完全没戏。

两个改动就解决了：**所有线的轨迹用 numpy 一次性向量化积分**（形状 `steps × nlines × 2`），再一次性绘制。顺手还修了一个视觉 bug——坐标对画布取模后，跨界那一步会从一侧瞬移到另一侧，直接连起来就是贯穿全图的直线，必须检测跳跃、断成多段画。

### 亮点五：3D 场景用解析求交，不是光线步进

`raymarching` 每像素要迭代几十次 SDF，480² 直接十几秒。但这套场景全是球和平面——**光线与球/平面的交点有闭式解**，一次算完就能拿到精确交点。软阴影再对光源方向做一次稀疏求交即可。

结果是完整的 3D 立体感（光照、软阴影、环境光遮蔽、远处雾化），单帧 **875 ms**。

### 亮点六：反应扩散在低分辨率跑满再放大

Gray-Scott 要上千步才长满整幅，直接 480² 上跑要 30 秒以上。但图灵斑图本身是**低频**的——把模拟场压到长边 192 跑满 1100 步，再双三次放大回目标尺寸，肉眼几乎看不出损失，速度却快一个量级（7.9 秒）。

### 亮点七：L-system 自动适配构图

不同规则的枝干长度差得极远，固定起始段长会导致「主干顶穿画面」或「缩在角落」。正确做法是**两遍处理**：先只算坐标求包围盒，再整体缩放平移到画布中央。任何规则都能自动铺满。

### 亮点八：ASCII 用预渲染字形拼贴

逐字符调 `ImageDraw.text`，4000 个字符要 15 秒。改成先把字符集每个字符预渲染成位图，再按亮度用 numpy 高级索引一次性拼贴——同样输出只要 **684 ms**。

### 亮点九：Kuwahara 用积分图，不切窗口

油画笔触要对每个像素的四个象限分别求均值与方差。直接切 `(H,W,2r+1,2r+1)` 的窗口视图，480² 半径 4 就要 **74 MB**，手机上很容易被系统杀掉。

改用**积分图**（summed-area table）算窗口统计，内存只多两份 `H×W` 累加数组，耗时与窗口大小无关。

### 亮点十：等距体素必须先算投影范围

等距投影下横向跨度是 `(i-j) ∈ [-n, n]`、纵向是 `(i+j) ∈ [0, 2n]`。固定缩放会导致 22×22 的网格只露出左下角（第一版就是这个结果）。正确做法是按网格规模反算 `cw = W·0.9/(2n)`，剩余高度才留给体素层数。

### 亮点十一：光线追踪靠「起点偏置」消除麻点

反射光线如果从交点原处出发，会立刻打回自身表面，球面上全是麻点（第一版就是这样）。正确做法是沿法线方向偏移一个足够大的 `eps`（0.012），让反射线从表面外侧起飞。

另外把真折射换成了「半透明 + 高光」：低分辨率 + 少反弹下的折射极难收敛，噪点比质感更明显。

### 亮点十二：城市必须按 (i+j) 排序绘制

等距投影里 `(i+j)` 小的格子更远。按 `i` 再 `j` 的双重循环绘制，后面画的楼会盖住本该在前面的楼——穿模就是从这里来的。正确做法是先按 `(i+j)` 排序再画。

### 亮点十三：海报字号按版心反推

写死字号必然出现长标题溢出或短标题太小。`g_poster` 里从大往小试字号，第一个能塞进版心的就用它——标题、副标题、署名各有一套起始值与下限。

### 亮点十四：数据驱动的排版引擎

结构图不是「画」出来的，是**算**出来的：

- 文字宽度用 `textlength` 实测，超宽自动截断加省略号
- 中文按字符折行，不依赖分词
- 流程图按列数反算 box 宽度，保证不出画布
- 坐标轴刻度收敛到 1/2/5×10ⁿ，不会出现 0/1/2/4/5 这种跳数

---


## 效果画廊

三十三个生成器，同一套参数出图，全部本地计算。完整大图见 [`gallery/`](gallery/)。

![全部生成器总览](gallery/_all.png)

## 快速开始

```sh
# 1. 装依赖
pip install pillow numpy
apt install -y ffmpeg        # 只出视频才需要

# 2. 装进技能目录
cp -r local-image-gen ~/.dsh/skills/
```

### 三十秒出一个图

```sh
cd ~/.dsh/skills/local-image-gen

echo '{"type":"card","title":"今日概览",
       "items":[{"label":"任务","value":"12 项"},
                {"label":"完成","value":"9 项","tone":"accent"},
                {"label":"延期","value":"3 项","tone":"warn"}]}' \
  | python3 imgtool.py - -o /sdcard/Download/DSH-Go/card.png
```

### 三十秒出一个视频

```sh
echo '{"gen":"plasma","palette":"aurora","w":480,"h":480,"fps":24,"duration":5}' > v.json
python3 vidtool.py v.json -o /sdcard/Download/DSH-Go/bg.mp4
```

---

## 使用文档

### 产线 A：结构图（`imgtool.py`）

适合**要求文字准确、版式规整**的场景。

```sh
python3 imgtool.py spec.json -o out.png
echo '{...}' | python3 imgtool.py - -o out.png
python3 imgtool.py --list                    # 查全部字段
```

#### 六种 type

| type | 用途 | 必填字段 | 可选 |
|---|---|---|---|
| `card` | 状态卡 / 海报 / 概览 | `title`、`items:[{label,value,tone}]` | `subtitle` `footer` `rowH` `gap` |
| `chart` | 柱 / 条 / 线 / 环 | `kind`、`categories`、`series` | `unit` `caption` `title` |
| `flow` | 流程 / 架构图 | `nodes:[{id,label,tone}]`、`edges:[{from,to,label}]` | `cols` `boxW` `boxH` |
| `cover` | 渐变封面 / 壁纸 | `w`、`h` | `seed` `colors` `title` `subtitle` `blur` `grain` |
| `table` | 表格图 | `columns`、`rows` | `rowH` `title` |
| `badge` | 小标签 | `text` | `size` `pad` `bg` `fg` |

`chart` 的 `kind` 取值：`bar`（柱）、`hbar`（条）、`line`（线）、`donut`（环）。

#### 公共字段

| 字段 | 作用 | 默认 |
|---|---|---|
| `w` / `h` | 画布尺寸 | 多数类型自动计算 |
| `theme` | `dark` / `light` | `dark` |
| `tone` | `accent` `accent2` `warn` `bad` `muted` | `accent` |
| `out` | 输出路径 | 命令行 `-o` 优先 |

局部覆盖：命令行 `--scale 2` 出 2 倍图。

#### 示例：柱状图

```json
{
  "type": "chart", "kind": "bar",
  "title": "月度销量", "unit": " 件", "caption": "数据来源：内部统计",
  "categories": ["1月", "2月", "3月"],
  "series": [
    {"name": "线上", "values": [120, 190, 240]},
    {"name": "线下", "values": [90, 110, 130]}
  ]
}
```

#### 示例：流程图

```json
{
  "type": "flow", "title": "请求链路", "cols": 4,
  "nodes": [
    {"id": 1, "label": "用户请求"},
    {"id": 2, "label": "网关校验", "tone": "accent2"},
    {"id": 3, "label": "业务处理"},
    {"id": 4, "label": "落库", "tone": "warn"}
  ],
  "edges": [{"from":1,"to":2},{"from":2,"to":3},{"from":3,"to":4,"label":"异步"}]
}
```

---

### 产线 B：抽象视觉（`gen.py` + `vidtool.py`）

适合**要求好看、有氛围**的场景。产物是数学图形的美学效果，不是具象画面。

#### 静态图

```sh
python3 -c "
import gen
from PIL import Image
Image.fromarray(gen.render({'gen':'plasma','palette':'aurora','w':1080,'h':1920,'seed':3}, 0)).save('wall.png')"
```

#### 视频

```sh
python3 vidtool.py spec.json -o out.mp4
python3 vidtool.py spec.json --preview 12       # 只渲 12 帧试效果，很快
python3 vidtool.py spec.json -o out.gif         # 输出 GIF
```

视频 spec 的额外字段：

| 字段 | 作用 | 默认 |
|---|---|---|
| `fps` | 帧率 | 24 |
| `duration` | 秒数 | 6 |
| `loop` | 首尾相接（可无缝循环） | true |
| `crf` | 画质（越小越好，18–28） | 20 |

#### 三十三个生成器

**自然类**

| 名称 | 效果 | 关键参数 |
|---|---|---|
| `plasma` | 域扭曲极光 / 流体质感 | `scale` `warp` `gamma` `speed` |
| `nebula` | 星云 + 星点 | `stars` `scale` |
| `bokeh` | 散景光斑（失焦虚化） | `lights` |
| `liquid` | 流体 / 水银质感 + 镜面高光 | `iters` `scale` |
| `marble` | 大理石多尺度脉络 | `veins` `turbulence` `contrast` |
| `ink` | 水墨墨块 + 飞白 + 纸纹 | `cover` `soft` `blobs` |
| `terrain` | 2.5D 地形 + 水面 | `scale` |
| `topo` | 等高线地形图 | `levels` `scale` |

**几何 / 数学类**

| 名称 | 效果 | 关键参数 |
|---|---|---|
| `fractal` | Mandelbrot / Julia 分形 | `kind` `iters` `zoom` `zoomRate` `jr` `ji` `cx` `cy` |
| `voronoi` | 沃罗诺伊细胞 | `cells` |
| `tunnel` | 极坐标隧道（向前推进） | — |
| `interference` | 波干涉 / 摩尔纹 | `sources` `freq` |
| `halftone` | 半调网点（印刷 / 波普风） | `cell` `angle` |
| `meshgrad` | 网格渐变（Apple 风） | `blobs` |

**科技 / 结构类**

| 名称 | 效果 | 关键参数 |
|---|---|---|
| `grid` | 等距透视网格 / 赛博地平线 | `cellX` `cellY` `horizon` `glow` |
| `circuit` | 电路板走线 + 焊盘 | `traces` `grid` |
| `flow` | 流场积分曲线 | `lines` `steps` `scale` `step` |

**现代技法类**

| 名称 | 效果 | 关键参数 |
|---|---|---|
| `sdf` | 3D 场景：球体光线求交 + 软阴影 + 环境光 | `balls` `fov` |
| `reaction` | Gray-Scott 反应扩散（图灵斑图） | `steps` `feed` `kill` `seeds` `sim` |
| `metaball` | 元球液态融合 + 镜面高光 | `balls` `threshold` `soft` |
| `truchet` | Truchet 瓷砖连续曲线 | `cols` `thickness` `grid` |
| `ascii` | ASCII 字符画（底层可选任意生成器） | `base` `cols` `chars` |
| `lsystem` | L-system 植物（五种预设） | `preset` `iters` `angle` `shrink` `taper` |

**风格化 / 程序化类**

| 名称 | 效果 | 关键参数 |
|---|---|---|
| `isovoxel` | 等距体素阵列（高度场堆立方体） | `grid` `height` `zoom` `pow` |
| `kuwahara` | Kuwahara 油画笔触（滤镜） | `base` `radius` `contrast` |
| `dither` | Bayer 有序抖动（1-bit / 多级） | `base` `matrix` `levels` |
| `glitch` | 故障艺术（块位移+通道分离+扫描线） | `base` `intensity` `scan` |
| `nbody` | N-body 引力粒子轨迹 | `particles` `steps` `gravity` |
| `blueprint` | 工程蓝图（网格+几何+标题栏） | `grid` `parts` `bg` |

**3D / 版式类**

| 名称 | 效果 | 关键参数 |
|---|---|---|
| `raytrace` | 真光线追踪：镜面反射 + 半透明 + 多次反弹 | `balls` `bounces` `sim` `fov` |
| `city` | 程序化城市：等距街区 + 楼层窗格 | `blocks` `maxH` `night` |
| `poster` | 海报排版：生成器背景 + 自动版式 | `base` `title` `subtitle` `meta` `accent` |
| `shapegrammar` | 形状文法：矩形递归分裂 | `depth` `split` `gap` |

> `kuwahara` / `dither` / `glitch` 是**滤镜**：用 `base` 指定底层生成器，例如
> `{"gen":"dither","base":"nebula","matrix":8,"levels":2}`。

#### 调色板

预设：`aurora`（极光青绿）、`ember`（余烬橙红）、`ocean`（深海蓝）、`violet`（紫罗兰）、`mono`（灰阶）、`sakura`（樱粉）

自定义（0–1 或 0–255 都认）：

```json
"palette": [[0.13,0.05,0.06],[0.45,0.15,0.15],[0.80,0.42,0.38],[0.98,0.78,0.72]]
```

---

## 注意事项（血泪教训，改代码前必读）

### 坑一：中文字体不能随便挑

Android 系统里很多中文字体（典型如 `DroidSansChinese.ttf`）**只包含 CJK 字形，数字和拉丁字母是空的**。

后果非常隐蔽：中文显示完全正常，而「61/61」整段消失、英文变空白——因为那些字符在这个字体里根本没有字形。

**正确做法**：用 `HONORSansVFCN.ttf`（中英数字符号全覆盖）。本包已内置这条优先链，并做了回退。

### 坑二：噪声纹理必须先归一化坐标

生成可平铺 fbm 纹理时，如果拿**整数像素索引**乘频率：

```python
gx = xx * freq          # ❌ xx 是整数
i0 = np.floor(gx) % freq
```

因为 `floor(n * f) % f` 对整数 n 恒等于 0，所有格点索引会塌成同一个值，**整张纹理退化成纯色**（`std = 0`），画面上就是一片死板。

**正确写法**：先归一化到 `[0,1)` 再乘格点数。

```python
gx = (xx / size) * grid_n
i0 = np.floor(gx).astype(np.int64) % grid_n
```

### 坑三：采样范围决定会不会露馅

`sample_tex` 的坐标跨度一旦超过**一个纹理周期**，画面就会出现整齐的平铺重复（典型的 3×3 花纹），一眼假。

**解决办法**：各层用互质的非整数倍率，周期不对齐。改倍率时保持非整数、别超 1.5 个周期。

### 坑四：`flow` 生成器很慢

它用 PIL 逐条画线，480×480 约 **30 秒**一张。早期版本单帧要 30 秒，现已改为「方向场纹理 + 向量化积分」，降到 0.9 秒，视频可用。

### 坑五：视频输出的硬要求

- 必须装 `ffmpeg`，且要带 `libx264` 编码器
- 输出分辨率建议偶数（H.264 的 yuv420p 要求）
- `duration × fps` 就是渲染帧数，直接决定耗时，先跑 `--preview` 试

### 坑六：出图后要核对

生成完**一定用读图工具看一遍**再交付，重点检查：文字溢出、元素出界、数字缺失。这三个是最常见的问题，肉眼一眼就能看出来。

---

## 性能数据

实测机型：**联发科 MT6769V**（8 核 A55/A75），分辨率 480×480，纯 CPU：

| 生成器 | 稳态耗时 | 首帧额外开销 |
|---|---|---|
| `halftone` | 58 ms | 0.2 s |
| `topo` | 95 ms | 0.4 s |
| `grid` | 127 ms | 0.1 s |
| `terrain` | 113 ms | 0.5 s |
| `tunnel` | 127 ms | 0.5 s |
| `plasma` | 166 ms | 1.7 s（烘纹理） |
| `meshgrad` | 163 ms | 0.2 s |
| `interference` | 171 ms | 0.2 s |
| `ink` | 177 ms | 0.6 s（烘纹理） |
| `nebula` | 180 ms | 1.0 s（烘纹理） |
| `marble` | 238 ms | 0.6 s（烘纹理） |
| `bokeh` | 260 ms | 0.1 s |
| `circuit` | 278 ms | 0.1 s |
| `voronoi` | 390 ms | 0.4 s |
| `liquid` | 457 ms | 0.9 s（烘纹理） |
| `fractal` | 570 ms | 0.6 s |
| `flow` | 935 ms | 0.2 s（烘纹理） |
| `truchet` | 140 ms | 0.02 s |
| `lsystem` | 103 ms | 0.01 s |
| `ascii` | 684 ms | 取决于底层生成器 |
| `sdf` | 875 ms | — |
| `metaball` | 875 ms | — |
| `reaction` | 7925 ms | 模拟 1100 步（内部 192² 再放大） |
| `isovoxel` | 314 ms | 逐体素多边形绘制 |
| `dither` | 1248 ms | 含底层生成器 |
| `glitch` | 332 ms | |
| `kuwahara` | 1396 ms | 积分图窗口统计 |
| `nbody` | 514 ms | O(n²) 引力，220 粒子 |
| `blueprint` | 474 ms | |
| `shapegrammar` | 48 ms | 递归分裂 |
| `city` | 117 ms | 等距街区 |
| `raytrace` | 565 ms | 内部 300² 再放大 |
| `poster` | 2.0 s | 含背景生成器 + 字号自适应 |

**换算**：120 帧（5 秒 @24fps）视频，约 25–45 秒渲完。

---

## 常见问题

**Q：能画一只猫吗？**
不能。没有扩散模型，画不出具象画面。这是能力边界，不是配置问题。

**Q：会消耗 API token 吗？**
生成过程零消耗。只有把成图交给模型「看」时才会产生少量视觉 token。

**Q：能在电脑上跑吗？**
能。只依赖 Pillow/numpy/ffmpeg，任何 Python 3 环境都行。手机只是其中一个部署场景。

**Q：视频能循环播放吗？**
能。`loop: true`（默认）时最后一帧与第一帧同相，接起来无缝。

**Q：怎么让画面更好看？**
调三个东西最有效：`seed`（换一张完全不同的图）、`palette`（换色系）、`scale`/`warp`（换形态复杂度）。

**Q：为什么我的图是纯色的？**
大概率踩了「坑二」——噪声纹理坐标没归一化。检查 `make_fbm_tex` 的实现。

---

## 目录结构

```
local-image-gen/
├── SKILL.md        宿主技能描述（frontmatter + 用法 + 坑位提示）
├── imgtool.py      产线 A：card / chart / flow / cover / table / badge
├── gen.py          产线 B 核心：17 个生成器 + 纹理缓存 + 调色板
├── vidtool.py      逐帧渲染 → ffmpeg 编码 mp4/gif
├── gallery/        17 个生成器的标准示例 + _all.png 总览
├── README.md       本文件
├── LICENSE         MIT
└── .gitignore
```

---

## 环境要求

| 项 | 要求 |
|---|---|
| Python | 3.9+ |
| Pillow | 9.0+（实测 13.0.0） |
| numpy | 1.20+（实测 2.5.5） |
| ffmpeg | 仅出视频需要，需含 libx264 |
| 内存 | 512 MB 可用即可（480×480） |
| GPU | **不需要** |

---

## 许可

**MIT** —— 随便用、随便改、商用也行，保留版权声明即可。

依赖许可：Pillow（MIT-CMU）、numpy（BSD）、ffmpeg（LGPL/GPL，取决于编译选项），各自遵循自己的许可条款。

---

## 关于

**极风工作室 · Jifeng Studio**

做点能真正跑起来、不依赖云、不烧 token 的本地工具。

相关项目：
- `dsh-go-native-check` —— Android 设备反作弊检测视角体检
- `jifeng-dsh` —— DSH 环境配置
- `jifeng-music-downloader` —— 音乐下载器

问题、建议、想要新的生成器，提 issue 就行。

---

<sub>本项目由 **极风工作室** 开发维护 · MIT License</sub>

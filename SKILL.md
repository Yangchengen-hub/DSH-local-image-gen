---
name: local-image-gen
description: 本地出图与出视频：Pillow 排版的图表/卡片/流程/表格，以及 numpy 数值渲染的高级抽象视觉（等离子、分形、星云、沃罗诺伊、隧道、地形等），可逐帧渲染成 mp4/gif。纯本地零联网、不调用任何模型、不产生 token 消耗。
whenToUse: 需要产出图片或视频文件时——数据可视化、状态卡、架构图、封面海报、抽象壁纸、动态背景/循环视频。或需要「不联网、不烧 token」地生成视觉素材。注意：这不是文生图/文生视频，画不出写实画面或具体对象，那类需要扩散模型。
role: media
enabled: true
---

## 能力边界（先看，别答错）

| 能做 | 不能做 |
|---|---|
| 数据驱动的图表、卡片、流程、表格 | 文生图（「画只猫」） |
| 数学生成的抽象视觉（极光/星云/分形/隧道/细胞/波） | 文生视频、写实或动漫画面 |
| 逐帧动画 → mp4 / gif | 需要扩散模型的成品级插画 |

本机**没有**扩散模型，也不调图像 API。用户要「画个具体的东西」时直接说明这条边界，别硬凑。

## 两条产线

### 产线 A：结构图（要准确排版）

```sh
cd ~/.dsh/skills/local-image-gen
echo '{"type":"chart","kind":"bar","title":"标题","categories":["A","B"],"series":[{"values":[3,7]}]}' \
  | python3 imgtool.py - -o /sdcard/Download/DSH-Go/x.png
```

type：`card` / `chart`(bar·hbar·line·donut) / `flow` / `cover` / `table` / `badge`。
`python3 imgtool.py --list` 看全部字段。

### 产线 B：高级抽象视觉（要好看）

```sh
# 静态图
python3 -c "
import sys; sys.path.insert(0,'.')
import gen; from PIL import Image
Image.fromarray(gen.render({'gen':'plasma','palette':'aurora','w':1080,'h':1920,'seed':3},0)).save('x.png')"

# 视频
echo '{"gen":"plasma","palette":"aurora","w":480,"h":480,"fps":24,"duration":5}' > v.json
python3 vidtool.py v.json -o x.mp4      # 加 --preview 12 先试渲
```

**44 个生成器**

自然类：`plasma`（域扭曲极光）、`nebula`（星云）、`bokeh`（散景光斑）、`liquid`（流体+高光）、`marble`（大理石）、`ink`（水墨+飞白）、`terrain`（2.5D 地形）、`topo`（等高线）

几何类：`fractal`（Mandelbrot/Julia）、`voronoi`（细胞）、`tunnel`（极坐标隧道）、`interference`（波干涉）、`halftone`（半调网点）、`meshgrad`（网格渐变）

科技类：`grid`（透视网格）、`circuit`（电路板）、`flow`（流场曲线）

现代技法类：`sdf`（3D 光线求交+软阴影）、`reaction`（Gray-Scott 图灵斑图）、`metaball`（元球融合）、`truchet`（Truchet 瓷砖）、`ascii`（字符画，底层可选任意生成器）、`lsystem`（L-system 植物，5 种预设）

风格化类：`isovoxel`（等距体素）、`kuwahara`（油画笔触）、`dither`（抖动）、`glitch`（故障）、`nbody`（粒子）、`blueprint`（蓝图）

3D / 版式类：`raytrace`（真光线追踪）、`city`（程序化城市）、`poster`（海报排版）、`shapegrammar`（形状文法）

材质类：`liquidglass`（液态玻璃）、`chrome`（液态金属）

体积与光学类：`volumetric`（体积云）、`fluid`（curl noise 流体）、`caustics`（水面焦散）、`glasscaustic`（玻璃聚光焦散）

元素类：`smoke`（烟）、`fire`（火焰，黑体辐射上色）、`aurora`（极光光幕）、`waves`（水面，多方向波）、`bloom`（泛光滤镜）

**滤镜型**：`ascii` / `kuwahara` / `dither` / `glitch` / `poster` / `liquidglass` 都支持 `base` 字段套在任意生成器上，例如 `{"gen":"dither","base":"nebula"}`。

**调色板** `palette`：`aurora` `ember` `ocean` `violet` `mono` `sakura`。

所有生成器签名统一 `gen(spec, t)`，`t∈[0,1]`。静态图传 `t=0`，视频扫过 0→1 —— 同一份 spec 两用。

## 性能实测（480×480，MT6769V）

| 生成器 | 稳态 | 说明 |
|---|---|---|
| halftone / topo | 58–95ms | 最快 |
| lsystem / grid / terrain / tunnel | 100–130ms | 快 |
| truchet | 140ms | |
| plasma / ink / nebula / meshgrad / interference | 165–180ms | 首帧烘纹理 0.6–1.7s |
| isovoxel / glitch | 310–330ms | |
| marble / bokeh / circuit | 240–280ms | |
| blueprint / nbody | 470–510ms | |
| voronoi / liquid | 390–460ms | |
| fractal | 570ms | 逐轮迭代 |
| ascii | 684ms | 取决于底层 |
| sdf / metaball | 875ms | 3D 求交 / 场梯度 |
| flow | 935ms | 向量化积分 |
| dither / kuwahara | 1.2–1.4s | 含底层生成器 |
| reaction | 7.9s | 模拟类，别用于长视频 |
| shapegrammar | 48ms | 递归分裂 |
| city | 117ms | 等距街区 |
| raytrace | 565ms | 内部 300² 再放大 |
| poster | 2.0s | 含背景生成器 |
| chrome | 679ms | 几何法线 |
| liquidglass | 1.9s | 含背景 + 毛玻璃 |
| volumetric | 2.5s | 26 层切片 |
| fluid | 1.0s | 200² 平流 |
| caustics | 337ms | |
| glasscaustic | 741ms | |
| waves | 498ms | |
| bloom | 701ms | 含底层 |
| fire | 1.2s | |
| aurora | 1.6s | |
| smoke | 1.7s | |

**视频换算**：120 帧约 25-45 秒。默认 480×480@24fps。

## 三个必须知道的坑

1. **中文字体**：只能用 `/system/fonts/HONORSansVFCN.ttf`。`DroidSansChinese.ttf` **只有 CJK 字形，数字和拉丁字母是空的**——用了会出现「61/61」整段消失而中文正常。imgtool 已内置正确回退链。

2. **噪声纹理必须坐标归一化**：`make_fbm_tex` 里若拿整数像素索引乘频率，`floor(xx*f) % f` 对整数恒为 0，所有格点塌成同一个值，**整张图退化成纯色（std=0）**。必须先 `(xx/size)*grid_n` 再取模。

3. **采样范围决定是否露馅**：`sample_tex` 坐标跨度超过 1 个纹理周期就会看到整齐的平铺重复（3×3 花纹）。各生成器的倍率已调到 ≈1 个周期，且用互质非整数倍率让周期不对齐。**改倍率时保持非整数、别超 1.5 周期。**

## 自己扩

- 结构图：`imgtool.py` 的 `DISPATCH` 按 type 分发，写 `draw_*(spec, th)` 返回 PIL Image 再注册。
- 生成器：`gen.py` 的 `GENERATORS` 里加 `g_xxx(spec, t)`，用 `make_fbm_tex`+`sample_tex` 保证速度。
- 颜色一律从 `th[...]` 取，别硬编码，否则 light 主题会瞎。
- 出图后**用 read_image 核一遍**再交付，重点看：文字溢出、元素出界、数字缺失。

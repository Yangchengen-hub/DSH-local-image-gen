---
name: paint-illustration
description: 全能插画与动画引擎。任何语言模型按「四层决策」工作——先路由（听懂用户要什么）→ 选场景 → 调参数 → 出图检查，输出十几字段 JSON，引擎完成全部专业渲染（天空散射、大气透视、体积光、水面倒影、材质、胶片颗粒、色彩分级），并可直接变成无缝循环视频。六场景 × 八配色 × 五档画质。纯本地、零联网、零模型依赖。
whenToUse: 用户要「画一张画」「来张风景/海景/城市/星空/森林/沙漠」「做个壁纸」「生成背景图」「配图」，或要「动态背景」「循环视频」「让这张图动起来」时。
role: media
enabled: true
---

# 四层决策流程

```
用户一句话
   ↓ ① 路由：听懂他要什么（情绪/用途/尺寸）
   ↓ ② 选场景：六个里挑最贴的
   ↓ ③ 调参数：每个参数是一个独立工具，按需取用
   ↓ ④ 出图 → read_image 检查 → 不对就改一个参数重来
```

**永远按这个顺序。** 跳过①②直接写参数，出来的图必然不对味。

---

# ① 路由表：用户的话 → 你要做的事

| 用户说 | 路由到 | 关键参数 |
|---|---|---|
| 「做个手机壁纸」 | landscape 或 space | `w:1080 h:1920 quality:high` |
| 「电脑壁纸 / 横屏」 | landscape | `w:2560 h:1440` |
| 「要暗色的 / 夜晚」 | — | `mood:night` |
| 「温暖一点 / 有希望」 | — | `mood:dusk` + 逆光 |
| 「冷一点 / 科技感」 | cityscape 或 space | `mood:ice` 或 `cosmos` |
| 「安静 / 治愈 / 清新」 | forest 或 seascape | `mood:dawn` |
| 「有故事感 / 电影感」 | seascape 或 cityscape | **逆光** `sunY:0.40` |
| 「宏大 / 宇宙 / 星空」 | space | `mood:cosmos ring:true` |
| 「孤独 / 守望」 | seascape | `lighthouse:true` |
| 「繁华 / 都市 / 霓虹」 | cityscape | `mood:night windows:true` |
| 「荒凉 / 热 / 极限」 | desert | `mood:ember` |
| 「神秘 / 探索」 | forest | `rays:true path:true` |
| 「简约 / 留白」 | landscape | `mountainLayers:1 trees:false` |
| 「热闹 / 有生命」 | landscape 或 forest | `treeCount:6` |
| 「做视频 / 动图 / 循环」 | 任意 | 用 `paintvid.py`，`loop:true` |
| 「要印刷 / 极高画质」 | — | `quality:ultra` 或 `max` |
| 「随便来一张」 | landscape | 全默认，换个 `seed` |

**没听懂就问一句**，别瞎猜。但多数情况能从上表推出。

---

# ② 选场景：六个方向的决策

| 场景 | 一句话 | 什么时候选 |
|---|---|---|
| `landscape` | 山 + 湖 + 树 | 万能默认，表达辽阔、旅程、内心 |
| `seascape` | 海 + 礁石 + 灯塔 | 孤独、守望、远方、时间 |
| `cityscape` | 天际线 + 窗光 | 现代、夜归、繁华背后 |
| `desert` | 沙丘 + 仙人掌 | 荒凉、坚持、灼热 |
| `space` | 星云 + 行星 | 宏大、科幻、渺小 |
| `forest` | 密林 + 光柱 + 小径 | 静谧、探索、神圣 |

**拿不准就选 `landscape`** —— 它最通用，七个参数能调出很大变化。

---

# ③ 参数即工具（每个解决一个问题）

## 工具 A：`mood` —— 定整套配色（影响最大）

**什么时候用**：永远都要用。这是第一个该定的参数。

| 值 | 画面 | 情绪 |
|---|---|---|
| `dusk` | 紫→粉→橙 | 温暖、希望、最出片 |
| `dawn` | 蓝灰→淡粉 | 清新、薄雾 |
| `night` | 深蓝月色 | 冷、静、孤 |
| `forest` | 湿润绿 | 自然 |
| `ember` | 红黑强对比 | 灼热、警示 |
| `ice` | 青白 | 干净、科技 |
| `sakura` | 粉紫 | 柔和、浪漫 |
| `cosmos` | 深紫+星光 | 宇宙 |

## 工具 B：`sunY` / `sunX` —— 定光线角度（第二重要）

**解决什么**：画面的戏剧性与立体感。

| 想要 | 怎么设 |
|---|---|
| 常规、稳 | 默认 `0.66 / 0.27` |
| **逆光、有故事** | `sunY:0.38~0.45`（太阳压在地平线附近） |
| 侧光、对比强 | `sunX:0.18` 或 `0.82` |
| 高光、清透 | `sunY:0.18`（太阳高挂） |

**别做的**：`sunX:0.5` 正中央——构图立刻变呆。

## 工具 C：`horizon` —— 定天地比例

| 值 | 效果 | 用在 |
|---|---|---|
| 0.35–0.45 | 天空为主 | 云、星光、日落 |
| 0.55–0.62 | 均衡 | 大多数 |
| 0.70–0.80 | 地面为主 | 城市、沙漠、森林 |

## 工具 D：`quality` —— 定画质

| 值 | 超采样 | 用在 |
|---|---|---|
| `draft` | 1× | 试构图，秒出 |
| `normal` | 1× | 日常 |
| `high` | 2× | **默认，发布级** |
| `ultra` | 3× | 印刷 |
| `max` | 4× | 极致（1080×1440 约 2 分钟） |

**流程建议**：先用 `draft` 试 3~5 个 `seed` 找构图，选定后再 `high` 出终图。

## 工具 E：`seed` —— 换构图

同一套参数下换一座山、换一片云。不满意就 `seed+1`，试 5 个通常能找到好的。

## 工具 F：`water` —— 加倒影

画面立刻深一层。landscape / cityscape 默认开；想突出地面质感（沙漠、森林）时关。

## 工具 G：`trees` / `treeCount` —— 加生命与尺度

给观众参照物，山才显得高。`treeCount` 0–10，3–5 最自然，超过 8 会杂乱。

## 工具 H：`lighthouse`（海景）—— 加「守望」意象

一个光点就能让画面有故事。配 `lightX:0.18` 放左侧三分点。

## 工具 I：`windows`（城市）—— 加「有人住着」的温度

关了是冷冰冰的剪影，开着是万家灯火。

## 工具 J：`rays`（森林）—— 加神圣感

光柱从树冠缝隙射下。配 `mood:dawn` 或 `forest` 最好。

## 工具 K：`ring` / `meteors`（星空）—— 科幻标志

`ring:true` 带环行星（环会正确被球体遮挡）；`meteors:1~4` 流星数量。

## 工具 L：`planetX/planetY/planetR`（星空）

定位 0.66/0.62 是三分点，`planetR` 0.16 合适。

---

# ④ 出图检查清单

出完**必须 `read_image` 看一遍**：

- [ ] 地平线位置对不对？太高压抑、太低空
- [ ] 太阳有没有被山挡住？（挡住了调 `sunY` 或 `horizon`）
- [ ] 主体有没有偏出画面？
- [ ] 有没有接缝、色块、明显重复？
- [ ] 整体是不是用户要的情绪？

**不对就只改一个参数重来**，别一次改三个——否则不知道哪个起作用。

---

# 配方库（直接抄）

```jsonc
// 手机壁纸 · 黄昏山湖
{"scene":"landscape","mood":"dusk","w":1080,"h":1920,"quality":"high","sunY":0.32}

// 手机壁纸 · 星空
{"scene":"space","mood":"cosmos","w":1080,"h":1920,"quality":"high","ring":true,"meteors":2}

// 电脑壁纸 · 极简
{"scene":"landscape","mood":"ice","w":2560,"h":1440,"mountainLayers":1,"trees":false,"quality":"high"}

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

// 最高画质主图（实测 2 分 16 秒）
{"scene":"landscape","mood":"dusk","w":1080,"h":1440,"quality":"max","sunY":0.33,"horizon":0.58}

// 最高帧率视频（实测 6 分半 / 180 帧）
{"scene":"landscape","mood":"dusk","w":720,"h":960,"fps":60,"duration":3,"loop":true,"quality":"normal","crf":16}
```

---

# 调用

```sh
cd ~/.dsh/skills/paint-illustration

# 静态图
echo '{"scene":"landscape","mood":"dusk"}' | python3 paint.py - -o out.png

# 视频
echo '{"scene":"seascape","mood":"dusk","fps":24,"duration":6}' > v.json
python3 paintvid.py v.json -o out.mp4
python3 paintvid.py v.json --preview 8      # 先渲 8 帧试
```

---

# 全参数速查

| 参数 | 范围 | 默认 | 解决的问题 |
|---|---|---|---|
| `scene` | 六选一 | landscape | 画什么 |
| `mood` | 八选一 | 随场景 | 什么情绪 |
| `quality` | draft/normal/high/ultra/max | high | 多清晰 |
| `ssaa` | 1–4 | — | 手动指定超采样 |
| `w` `h` | 任意 | 1000×1330 | 多大 |
| `seed` | 整数 | 7 | 换构图 |
| `horizon` | 0.3–0.85 | 场景相关 | 天地比例 |
| `sunX` `sunY` | 0–1 | 0.66/0.27 | 光从哪来 |
| `sunR` | 0.01–0.08 | 0.030 | 太阳多大 |
| `fps` `duration` `loop` `crf` | 视频 | 24/6/true/19 | 动画 |

**场景专属**：
`landscape` mountainLayers mountainHeight trees treeCount water foreground
`seascape` rocks rockCount lighthouse lightX foreground
`cityscape` layers windows water
`desert` layers cacti
`space` stars planet planetX planetY planetR ring meteors
`forest` layers path pathX rays rayCount trees

---

# 性能实测（MT6769V，纯 CPU）

| 任务 | 耗时 |
|---|---|
| 400×530 `normal` | ~1.5 秒 |
| 600×790 `high`（2×） | ~6 秒 |
| 1080×1440 `max`（4×，内部 4320×5760） | **2 分 16 秒** |
| 视频 720×960 `normal` 60fps×180 帧 | **6 分 30 秒** |
| 视频 `high`（2×）同规格 | 约 25 分钟（不推荐） |

---

# 与扩散模型的真实边界

| | 本引擎 | 扩散模型 |
|---|---|---|
| 构图 | **可指定坐标** | 祈祷 |
| 可复现 | **同 seed 同结果** | 每次不同 |
| 速度 | 1.5 秒–2 分钟 | 数十秒起 |
| 依赖 | **零权重** | 数 GB |
| 动画 | **同参数直接出片** | 需额外模型 |
| 照片级写实 | ✗ | **✓** |
| 人物/动物 | ✗ | **✓** |

风景、场景、氛围、壁纸：这引擎又快又准。写实照片和人物：做不到，别吹。

---

# 四个血泪坑

1. **`ImageDraw.Draw(Image.fromarray(arr))` 无效** —— 画在临时对象上。表现为「整层被贴成完全透明」。
2. **动画不能用 `np.roll`** —— 会留竖直接缝。改成 2 倍尺寸噪声 + 滑动取样。
3. **函数内 `t` 别复用** —— `t = yy/(H-1)` 会把时间参数覆盖成数组。
4. **山脊必须充分平滑** —— 噪声直接当轮廓会变成一排尖刺。

---

# 扩展

- **加场景**：`SCENES` 注册 `scene_xxx(spec, t)`，复用 `sky_frame`/`ridge`/`shade_below`/`tree_silhouette`/`add_water`/`finish`
- **加配色**：`PALETTES` 加一条，键要齐：`sky_top sky_mid sky_bot sun halo far mid near water water_lit accent`

---

# 第 0 步（每次启用都做）：检查更新

**调用本技能前，先跑这一条**（约 1 秒，无更新时什么都不输出）：

```sh
cd ~/.dsh/skills/paint-illustration && python3 update.py --quiet
```

只要它没输出，就说明是最新版，直接干活。

输出 `⚡ paint 有新版本` 时，问用户一句「检测到 paint 有新版本，要更新吗？」——同意就跑：

```sh
python3 update.py --apply
```

只同步 `paint.py` / `paintvid.py` / `SKILL.md` / `README.md` 四个文件（约 40 KB），不动 `samples/` 里的示例图。

> 仓库是私有的，需要 token：放 `~/.gh_token` 或设环境变量 `GITHUB_TOKEN`。
> 没有 token 会报「检查更新失败」，不影响本地出图，跳过去就行。

---

# 完整教程

详细的分步教程见 [TUTORIAL.md](TUTORIAL.md)：从出第一张图到出视频、GIF、调光、调画质、常见问题。

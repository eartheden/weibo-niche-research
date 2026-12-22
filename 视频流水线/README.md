# 视频流水线 · cinetic-studio（文章 → 1080×1920 竖版短片）

把每天的内容（卡片 + 文案）再做成一条竖版短视频：**1080×1920 / 60fps / H.264 + AAC**，约 28–36 秒，带中文旁白、原创 120BPM 节拍配乐与音效、烧屏大字 + 数据动效 + 片尾互动问题。画面与声音由 `make_video.py` 一次生成，不依赖任何版权素材。

## 一行命令

```bash
cd "/Users/liamwang/WorkBuddy/自媒体运营/视频流水线"
python3 make_video.py "briefs/2026-12-21-工资袋NO.03-年终奖计税.json"
# 只出静帧检查（逗号分隔秒数）：
python3 make_video.py "briefs/2026-12-21-工资袋NO.03-年终奖计税.json" --stills 1.0,3.6,11.9,26.0
```

产物写到 `out/<YYYY-MM-DD>/`：

- `<日期>-<slug>.mp4`（交付片）
- `<日期>-<slug>-封面.png`（1080×1920 封面，取钩子高潮帧）
- `work/`（中间文件：分镜静帧、配乐 premix、审查报告；**不入库**）

单条渲染约 1 分钟（8 核 Mac，2115 帧）。

## brief JSON（每天写一份）

位置：`视频流水线/briefs/YYYY-MM-DD-<栏目><编号>-<短名>.json`。参考样例：`briefs/2026-12-21-工资袋NO.03-年终奖计税.json`。

```jsonc
{
  "date": "2026-12-21",
  "slug": "工资袋NO.03-年终奖计税",
  "brand": "阿麦的职场笔记",
  "column": "工资袋",
  "no": "NO.03",
  "month": "2026.12",
  "footer": "先算再选 · 阿麦",
  "bottom_hint": "存下来，发年终奖前算一遍",
  "colors": { "bg": "#17181C", "fg": "#F5EDE0", "accent": "#FF7A4D" },  // 默认深墨数据报配色
  "voice": "Tingting",
  "rate": 225,
  "bpm": 120,
  "scenes": [ /* 见下：按顺序排 3–5 个场景 */ ]
}
```

### 场景类型（`kind`，按顺序自由组合）

| kind | 用途 | 关键字段 |
|---|---|---|
| `hook` | 开场 3–5s 钩子：一个核心数字 + 一句冲突 + 橙色大横带砸出结论 | `kicker` `label` `big`（数字字符串）`unit` `line1` `prefix`（横带前缀，默认「多交 」）`accent`（大字）`accent_unit` `note` |
| `panel` | 单个方案/明细面板：大数字滚动 + 3 行推导 + 结论条 | `chip` `win`(bool 是否橙色高亮) `sub` `num`（数字）`unit` `rows`（3 组 `[左,右]`）`row_at`（3 个 0–1 的旁白进度点，默认 `[0.10,0.44,0.80]`）`verdict` `note` |
| `compare` | 两方对比：两条增长条 + 差额大字 + 两条决策规则 | `kicker` `title` `bars`（2 组 `{label,num,tone:"accent"|"fg"}`）`diff_num` `decisions`（2 组 `[条件,结论]`）`note` |
| `outro` | 收束：两行金句 + 互动问题 + 2×2 选项 + 品牌落款 | `line1` `line2` `sub` `question` `options`（4 组 `[A,选项]`）`hint` |

每个场景都必须有 `narration`（旁白文本，一段 15–45 字）。

### 写 brief 的硬规则（与日更口径一致）

1. 数字、政策口径、示例标注必须与当天卡片/文案一致：示例数字必须标「示例」；个税/社保/劳动法写「以最新政策为准」，不写没把握的条号。
2. `narration` **用汉字写数字**（如「三万六」「两千五百二」「百分之三」），避免语音把 `3.6 万`、`1080` 读错；`big`/`num`/`verdict` 等画面文字仍用阿拉伯数字。
3. 旁白总时长控制在 28–32 秒（≈ 115–135 字），成片 32–36 秒；太长就删次要句。
4. 开头 2 秒必须有可见变化（数字滚动 / 横带砸入）；画面文字一条信息只出现一次，不堆字。
5. 成片默认深墨 + 奶油 + 焦橙三色，与卡片 S1 视觉同源；如需其他风格族，改 `colors` 即可（保持三色体系）。
6. 片尾 `options` 必须与当天卡片 `.ask` 的互动题一致；`hint` 用卡片底部口令。

## 脚本流程（`make_video.py`）

1. 读 brief → 调 macOS `say -v Tingting -r 225 --data-format=LEF32@48000` 逐场景合成旁白，自动裁静音、80Hz 高通、RMS 归一。
2. 按旁白实际时长排时间线（场景对齐 0.25s，即 120BPM 的半拍），并算出每行文字的出现时刻。
3. 用 `cinetic-studio` 的 `stage` 节奏函数（`travel` / `arrive` / `phase`）驱动 skia 逐帧绘制；`stage.render` 直接管道输出 H.264（Rec.709、yuv420p、60fps、CRF16）。
4. `numpy/scipy` 现场合成原创配乐（Am–F–C–G 和弦、底鼓/踩镲/拍手/贝斯/琶音/延迟、侧链泵感）与音效（whoosh / boom / ding / tick），旁白出现时自动压低配乐约 7dB。
5. `stage.finish` 两遍 loudnorm 到 −14.5 LUFS、真峰 −1.8 dBTP，AAC 320k 封装。

## 质量自检（改版或换题型后做一次）

```bash
cd out/<日期>
S=/Users/liamwang/.workbuddy/skills/cinetic-studio/scripts
ffprobe -v error -show_entries format=duration -show_entries stream=codec_name,width,height,r_frame_rate -of default=nw=1 <file>.mp4
python3 $S/review.py <file>.mp4 --web --fps 60 --size 1080x1920 --seconds <时长> --max-peak -1 --out work/review
ffmpeg -v error -y -i <file>.mp4 -vf "fps=1/2.5,scale=270:480,tile=5x3" -frames:v 1 work/contact-sheet.png
```

- `review.py` 的 `errors` 应为 `[]`；响度约 −14.5 LUFS、真峰 ≤ −1 dBTP。
- 抽帧看图：无截断、无压字、无豆腐块（中文误用等宽字体）。
- 旁白可用系统转写核一遍关键词和数字读音（已实测 2026-12-21 成片数字全部读对）。

## 后续可扩展

- 新内容形态（清单/对比/对话/时间轴）可继续加 `kind`，或直接改本文件里的场景函数；保持「1 条 25–38s、竖版、旁白 + 原创配乐」的交付口径。
- 公众号「老树闲谈」要出视频时，同样写一份 brief（把 `brand/column/colors` 换掉）即可直接跑，不需要改脚本。

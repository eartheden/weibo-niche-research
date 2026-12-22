#!/usr/bin/env python3
"""阿麦的内容视频流水线（cinetic-studio）。

把一篇日更图文（brief JSON）变成 1080x1920 / 60fps 竖版短片：
  - 画面：cinetic-studio 的 stage/节奏函数 + skia 绘制（深墨/奶油/焦橙三色）
  - 旁白：macOS 中文语音（say，可用 brief.voice / brief.rate 调整）
  - 配乐与音效：numpy 合成的原创 120BPM 极简节拍（无版权素材）
  - 交付：st.render + st.finish 输出 H.264/AAC MP4 + 封面 PNG

用法：
  python3 make_video.py briefs/2026-12-21-工资袋NO.03-年终奖计税.json
  python3 make_video.py <brief.json> --stills 0.5,2.6,3.2   # 只出几张静帧检查
  python3 make_video.py <brief.json> --out-dir <dir>
"""
import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import skia
import soundfile as sf
from PIL import Image
from scipy import signal
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

SKILL_SCRIPTS = Path("/Users/liamwang/.workbuddy/skills/cinetic-studio/scripts")
if not SKILL_SCRIPTS.exists():
    SKILL_SCRIPTS = Path.home() / ".workbuddy/skills/cinetic-studio/scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))
import stage as st  # noqa: E402

W, H, FPS, SR = 1080, 1920, 60, 48000
BG = (0x17, 0x18, 0x1C)
FG = (0xF5, 0xED, 0xE0)
ACC = (0xFF, 0x7A, 0x4D)
MUTED = (0xA9, 0xA0, 0x92)


def hx(s):
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


class Painter:
    def __init__(self, colors):
        self.bg = hx(colors.get("bg", "#17181C"))
        self.fg = hx(colors.get("fg", "#F5EDE0"))
        self.acc = hx(colors.get("accent", "#FF7A4D"))
        self._fonts = {}
        self.surface = skia.Surface(W, H)
        self.canvas = self.surface.getCanvas()
        self.bg_image = self._make_bg()

    # ---------- primitives ----------
    def font(self, size, weight=500, mono=False):
        key = (mono, weight, size)
        if key not in self._fonts:
            fam = "Menlo" if mono else "PingFang SC"
            tf = skia.Typeface.MakeFromName(fam, skia.FontStyle(weight, 5, skia.FontStyle.kUpright_Slant))
            f = skia.Font(tf, size)
            f.setEdging(skia.Font.Edging.kAntiAlias)
            f.setSubpixel(True)
            self._fonts[key] = f
        return self._fonts[key]

    def _runs(self, s, mono):
        if not mono:
            return [(False, s)]
        runs, cur, cur_m = [], "", None
        for ch in s:
            m = ord(ch) < 128
            if cur_m is None or m == cur_m:
                cur += ch
                cur_m = m
            else:
                runs.append((cur_m, cur))
                cur, cur_m = ch, m
        if cur:
            runs.append((cur_m, cur))
        return runs

    def measure(self, s, size, weight=500, mono=False):
        return sum(self.font(size, weight, m).measureText(t) for m, t in self._runs(s, mono))

    def text(self, c, s, x, y, size, weight=500, color=None, alpha=1.0, align="left", mono=False):
        if alpha <= 0.001 or not s:
            return 0.0
        runs = self._runs(s, mono)
        ws = [self.font(size, weight, m).measureText(t) for m, t in runs]
        total = sum(ws)
        if align == "center":
            x -= total / 2
        elif align == "right":
            x -= total
        p = skia.Paint(AntiAlias=True, Color=skia.Color(*(color or self.fg)))
        p.setAlphaf(float(max(0.0, min(1.0, alpha))))
        cx = x
        for (m, t), w in zip(runs, ws):
            c.drawString(t, cx, y, self.font(size, weight, m), p)
            cx += w
        return total

    def rect(self, c, x, y, w, h, color, alpha=1.0):
        if alpha <= 0.001 or w <= 0 or h <= 0:
            return
        p = skia.Paint(AntiAlias=True, Color=skia.Color(*color))
        p.setAlphaf(float(max(0.0, min(1.0, alpha))))
        c.drawRect(skia.Rect.MakeXYWH(x, y, w, h), p)

    def rrect(self, c, x, y, w, h, r, fill=None, stroke=None, sw=2, alpha=1.0, fill_alpha=None):
        rect = skia.Rect.MakeXYWH(x, y, w, h)
        if fill is not None:
            p = skia.Paint(AntiAlias=True, Color=skia.Color(*fill))
            p.setAlphaf(float(max(0.0, min(1.0, alpha if fill_alpha is None else fill_alpha))))
            c.drawRoundRect(rect, r, r, p)
        if stroke is not None:
            p = skia.Paint(AntiAlias=True, Color=skia.Color(*stroke))
            p.setAlphaf(float(max(0.0, min(1.0, alpha))))
            p.setStyle(skia.Paint.kStroke_Style)
            p.setStrokeWidth(sw)
            c.drawRoundRect(rect, r, r, p)

    def line(self, c, x0, y0, x1, y1, color, alpha=1.0, sw=2):
        if alpha <= 0.001:
            return
        p = skia.Paint(AntiAlias=True, Color=skia.Color(*color))
        p.setAlphaf(float(max(0.0, min(1.0, alpha))))
        p.setStrokeWidth(sw)
        p.setStyle(skia.Paint.kStroke_Style)
        c.drawLine(x0, y0, x1, y1, p)

    def _make_bg(self):
        s = skia.Surface(W, H)
        c = s.getCanvas()
        c.clear(skia.Color(*self.bg))
        # 细网格，深墨底上的轻微结构感
        for x in range(0, W + 1, 90):
            c.drawLine(x, 0, x, H, skia.Paint(Color=skia.Color(*self.fg), Alphaf=0.035, StrokeWidth=1))
        for y in range(0, H + 1, 90):
            c.drawLine(0, y, W, y, skia.Paint(Color=skia.Color(*self.fg), Alphaf=0.035, StrokeWidth=1))
        # 顶部与底部渐暗（压住角落）
        paint = skia.Paint()
        paint.setShader(skia.GradientShader.MakeLinear(
            points=[(0, 0), (W, H)],
            colors=[skia.Color(*self.bg, 235), skia.Color(*self.bg, 0), skia.Color(*self.bg, 0), skia.Color(*self.bg, 220)],
            positions=[0.0, 0.28, 0.72, 1.0]))
        c.drawPaint(paint)
        return s.makeImageSnapshot()

    # ---------- chrome ----------
    def chrome(self, c, ctx, brand_alpha=1.0):
        a = self.fg
        self.rect(c, 84, 104, 14, 14, self.acc, brand_alpha)
        self.text(c, ctx["brand"], 112, 122, 30, 600, a, brand_alpha * 0.95)
        bw = self.measure(ctx["brand"], 30, 600)
        self.text(c, " / " + ctx["column"], 112 + bw, 122, 30, 500, a, brand_alpha * 0.62)
        self.text(c, f"{ctx['no']} · {ctx['month']}", 996, 122, 26, 500, a, brand_alpha * 0.55, "right", mono=True)
        self.line(c, 84, 152, 996, 152, a, brand_alpha * 0.18, 2)

    def bottom_chrome(self, c, ctx):
        self.line(c, 84, 1766, 996, 1766, self.fg, 0.18, 2)
        self.text(c, ctx["footer"], 84, 1812, 28, 600, self.fg, 0.9)
        self.text(c, ctx["bottom_hint"], 996, 1812, 26, 500, self.fg, 0.5, "right")


def ease(t, a, b):
    return st.travel(t, a, b)


# =====================================================================
# 场景绘制
# =====================================================================

def scene_hook(P, c, T, dur, s, ctx, timing):
    acc, fg = P.acc, P.fg
    # kicker
    p = ease(T, 0.05, 0.55)
    if p > 0:
        c.save()
        c.translate(0, (1 - p) * 36)
        P.rect(c, 84, 272, 8, 36, acc, p)
        P.text(c, s["kicker"], 108, 302, 30, 600, acc, p, "left", mono=True)
        c.restore()

    # 标签
    p = ease(T, 0.15, 0.65)
    if p > 0:
        c.save()
        c.translate(0, (1 - p) * 40)
        P.text(c, s["label"], 84, 462, 74, 600, fg, p * 0.9)
        c.restore()

    # 大数字 3.6 万（滚动）
    big = float(s["big"])
    val = big * st.arrive(T, 0.2, 1.05)
    p = ease(T, 0.15, 0.5)
    if p > 0:
        c.save()
        c.translate(0, (1 - p) * 50)
        num_s = f"{val:.1f}".rstrip("0").rstrip(".") or "0"
        wnum = P.text(c, num_s, 84, 748, 300, 700, fg, p, "left", mono=True)
        P.text(c, s["unit"], 84 + wnum + 18, 748, 112, 600, acc, p)
        # 下划线生长
        pw = st.travel(T, 0.35, 1.15)
        P.rect(c, 84, 790, 760 * pw, 10, acc, 0.95)
        c.restore()

    # 第一句
    p = ease(T, 1.0, 1.45)
    if p > 0:
        c.save()
        c.translate((1 - p) * -40, 0)
        P.text(c, s["line1"], 84, 936, 84, 600, fg, p)
        c.restore()

    # 橙色大横带：多交 2,520 元
    tA = timing["accent"]
    if T >= tA:
        p = st.arrive(T, tA, tA + 0.32)
        sc = 1 + 0.16 * (1 - p)
        band_y, band_h = 1016, 312
        # 横带从左右滑入
        pb = ease(T, tA, tA + 0.28)
        inset = (1 - pb) * 120
        P.rect(c, -30 + inset, band_y, W + 60 - inset * 2, band_h, acc, 1.0)
        c.save()
        cx, cy = W / 2, band_y + band_h / 2
        c.translate(cx, cy)
        c.scale(sc, sc)
        c.translate(-cx, -cy)
        a = min(1.0, p * 1.4)
        segs = [(s.get("prefix", "多交 "), 78, 600, False), (s["accent"], 176, 700, True), (" " + s["accent_unit"], 78, 600, False)]
        total_w = sum(P.measure(x, sz, wt, mo) for x, sz, wt, mo in segs)
        x = cx - total_w / 2
        base = cy + 66
        for txt, sz, wt, mo in segs:
            x += P.text(c, txt, x, base, sz, wt, P.bg, a, "left", mono=mo)
        c.restore()

    # 备注
    p = ease(T, timing["note"], timing["note"] + 0.4)
    if p > 0:
        P.text(c, s.get("note", ""), 84, 1440, 28, 500, fg, p * 0.55)


def scene_panel(P, c, T, dur, s, ctx, timing):
    acc, fg = P.acc, P.fg
    win = bool(s.get("win"))
    num = float(s["num"])
    # chip
    p = ease(T, 0.08, 0.5)
    if p > 0:
        c.save()
        c.translate(0, (1 - p) * 30)
        chip = s["chip"]
        cw = P.measure(chip, 34, 600) + 56
        if win:
            P.rrect(c, 84, 244, cw, 64, 32, fill=acc, alpha=p)
            P.text(c, chip, 84 + 28, 288, 34, 600, P.bg, p)
        else:
            P.rrect(c, 84, 244, cw, 64, 32, stroke=fg, sw=2, alpha=p * 0.45)
            P.text(c, chip, 84 + 28, 288, 34, 600, fg, p * 0.92)
        c.restore()
    # 副标题
    p = ease(T, 0.2, 0.6)
    if p > 0:
        P.text(c, s["sub"], 84, 382, 32, 500, fg, p * 0.6)

    # 大数字滚动
    p = ease(T, 0.12, 0.5)
    if p > 0:
        c.save()
        c.translate(0, (1 - p) * 40)
        val = num * st.travel(T, 0.18, 1.08)
        col = acc if win else fg
        wnum = P.text(c, f"{val:,.0f}", 84, 706, 250, 700, col, p, "left", mono=True)
        P.text(c, s["unit"], 84 + wnum + 14, 706, 64, 600, fg, p * 0.85)
        c.restore()
    pw = st.travel(T, 0.3, 1.1)
    P.rect(c, 84, 752, 912 * pw, 4, fg, 0.22)

    # 明细卡
    card_y, card_h = 804, 430
    pc = ease(T, 0.25, 0.65)
    if pc > 0:
        P.rrect(c, 84, card_y, 912, card_h, 24, fill=fg, fill_alpha=0.045, alpha=pc)
        P.rrect(c, 84, card_y, 912, card_h, 24, stroke=acc if win else fg,
                sw=2, alpha=(0.78 if win else 0.2) * pc)
    rows = s["rows"]
    for i, (k, v) in enumerate(rows):
        t0 = timing["rows"][i]
        pr = ease(T, t0, t0 + 0.45)
        if pr <= 0:
            continue
        y = card_y + 34 + i * 128
        c.save()
        c.translate((1 - pr) * 30, 0)
        P.text(c, k, 124, y + 40, 30, 700, acc, pr, mono=False)
        P.text(c, v, 124, y + 96, 40, 500, fg, pr * 0.95)
        c.restore()
        if i < len(rows) - 1:
            P.line(c, 124, y + 118, 956, y + 118, fg, 0.12 * pr, 2)

    # 结论条
    verdict = s.get("verdict")
    pv = ease(T, timing["verdict"], timing["verdict"] + 0.45)
    if verdict and pv > 0:
        c.save()
        c.translate(0, (1 - pv) * 30)
        if win:
            P.rrect(c, 84, 1282, 912, 100, 18, fill=acc, alpha=pv)
            P.text(c, verdict, 540, 1348, 44, 600, P.bg, pv, "center")
        else:
            P.rrect(c, 84, 1282, 912, 100, 18, fill=fg, fill_alpha=0.07, alpha=pv)
            P.rrect(c, 84, 1282, 912, 100, 18, stroke=fg, sw=2, alpha=0.22 * pv)
            P.text(c, verdict, 540, 1348, 44, 600, fg, pv * 0.92, "center")
        c.restore()

    p = ease(T, timing["note"], timing["note"] + 0.4)
    if p > 0:
        P.text(c, s.get("note", ""), 84, 1452 if verdict else 1322, 28, 500, fg, p * 0.5)


def scene_compare(P, c, T, dur, s, ctx, timing):
    acc, fg = P.acc, P.fg
    # kicker + 标题
    p = ease(T, 0.05, 0.45)
    if p > 0:
        P.text(c, s.get("kicker", "对比"), 84, 292, 30, 700, acc, p, "left", mono=True)
    p = ease(T, 0.12, 0.55)
    if p > 0:
        c.save()
        c.translate(0, (1 - p) * 30)
        P.text(c, s["title"], 84, 396, 78, 600, fg, p)
        c.restore()

    bars = s["bars"]
    vmax = max(b["num"] for b in bars)
    track_w = 912
    for i, b in enumerate(bars):
        y0 = 480 + i * 178
        pb = ease(T, 0.35 + 0.14 * i, 1.05 + 0.14 * i)
        if pb <= 0:
            continue
        col = acc if b.get("tone") == "accent" else fg
        P.text(c, b["label"], 84, y0 + 36, 36, 600, fg, min(1.0, pb * 1.5) * 0.92)
        val = b["num"] * pb
        P.text(c, f"{val:,.0f} 元", 996, y0 + 36, 40, 700, col, min(1.0, pb * 1.5), "right", mono=True)
        P.rrect(c, 84, y0 + 58, track_w, 74, 16, fill=fg, fill_alpha=0.08, alpha=1.0)
        fw = max(18.0, track_w * (b["num"] / vmax) * pb)
        P.rrect(c, 84, y0 + 58, fw, 74, 16, fill=col, alpha=1.0)

    # 差额大字
    tA = timing["diff"]
    if T >= tA:
        p = st.arrive(T, tA, tA + 0.3)
        sc = 1 + 0.14 * (1 - p)
        cy = 1002
        c.save()
        c.translate(W / 2, cy)
        c.scale(sc, sc)
        c.translate(-W / 2, -cy)
        a = min(1.0, p * 1.4)
        segs = [("多交 ", 58, 600, False), (s["diff_num"], 168, 700, True), (" 元", 58, 600, False)]
        tw = sum(P.measure(x, sz, wt, mo) for x, sz, wt, mo in segs)
        x = W / 2 - tw / 2
        for txt, sz, wt, mo in segs:
            x += P.text(c, txt, x, cy + 60, sz, wt, acc, a, "left", mono=mo)
        c.restore()

    # 怎么选
    p = ease(T, timing["dec0"] - 0.3, timing["dec0"])
    if p > 0:
        P.line(c, 84, 1088, 996, 1088, fg, 0.15 * p, 2)
        P.text(c, "怎么选", 84, 1150, 32, 700, acc, p * 0.85, "left", mono=True)

    for i, (k, v) in enumerate(s["decisions"]):
        t0 = timing["dec"][i]
        pr = ease(T, t0, t0 + 0.5)
        if pr <= 0:
            continue
        y = 1186 + i * 204
        c.save()
        c.translate(0, (1 - pr) * 44)
        P.rrect(c, 84, y, 912, 180, 22, fill=fg, fill_alpha=0.045, stroke=fg, sw=2, alpha=0.18 * pr)
        P.rect(c, 84, y + 28, 8, 124, acc, pr)
        P.text(c, k, 126, y + 66, 38, 500, fg, pr * 0.82)
        P.text(c, "→ " + v, 126, y + 136, 52, 600, acc, pr)
        c.restore()

    p = ease(T, 1.2, 1.6)
    if p > 0:
        P.text(c, s.get("note", "示例数字 · 以最新政策和你的实际收入为准"), 84, 1620, 28, 500, fg, p * 0.5)


def scene_outro(P, c, T, dur, s, ctx, timing):
    acc, fg = P.acc, P.fg
    # 第一句
    p = ease(T, 0.15, 0.6)
    if p > 0:
        c.save()
        c.translate(0, (1 - p) * 46)
        P.text(c, s["line1"], 84, 452, 104, 600, fg, p)
        c.restore()
    # 第二句橙色大字
    t2 = timing["line2"]
    if T >= t2:
        p = st.arrive(T, t2, t2 + 0.35)
        sc = 1 + 0.14 * (1 - p)
        c.save()
        c.translate(84, 600)
        c.scale(sc, sc)
        P.text(c, s["line2"], 0, 0, 118, 600, acc, min(1.0, p * 1.5))
        c.restore()
    # 小字
    p = ease(T, timing["sub"], timing["sub"] + 0.45)
    if p > 0:
        P.text(c, s["sub"], 84, 706, 38, 500, fg, p * 0.65)
    # 互动问题
    p = ease(T, timing["q"], timing["q"] + 0.45)
    if p > 0:
        P.line(c, 84, 782, 996, 782, fg, 0.16 * p, 2)
        P.text(c, s["question"], 84, 878, 58, 600, fg, p)
    # 选项 2x2
    opts = s["options"]
    for i, (k, v) in enumerate(opts):
        t0 = timing["opts"] + i * 0.09
        pr = ease(T, t0, t0 + 0.4)
        if pr <= 0:
            continue
        col, row = i % 2, i // 2
        x = 84 + col * 468
        y = 930 + row * 132
        c.save()
        c.translate(0, (1 - pr) * 24)
        P.rrect(c, x, y, 444, 108, 18, fill=fg, fill_alpha=0.05, stroke=fg, sw=2, alpha=0.2 * pr)
        P.text(c, k, x + 32, y + 68, 38, 700, acc, pr, "left", mono=True)
        P.text(c, v, x + 94, y + 68, 42, 500, fg, pr * 0.95)
        c.restore()
    # 品牌落款
    p = ease(T, timing["brand"], timing["brand"] + 0.5)
    if p > 0:
        P.line(c, 84, 1244, 996, 1244, fg, 0.16 * p, 2)
        P.rect(c, 84, 1298, 18, 18, acc, p)
        P.text(c, ctx["brand"], 120, 1322, 54, 600, fg, p)
        P.text(c, ctx["column"] + " · " + ctx["no"] + " · " + ctx["month"], 120, 1392, 30, 500, fg, p * 0.55, "left", mono=True)
        P.text(c, s.get("hint", ctx["bottom_hint"]) + " · 阿麦", 84, 1502, 36, 600, fg, p * 0.92)


SCENES = {
    "hook": scene_hook,
    "panel": scene_panel,
    "compare": scene_compare,
    "outro": scene_outro,
}


# =====================================================================
# 旁白与音乐
# =====================================================================

def synth_narration(text, voice, rate, out_dir):
    key = hashlib.sha1(f"{voice}|{rate}|{text}".encode("utf8")).hexdigest()[:12]
    out = out_dir / f"{key}.wav"
    if not out.exists():
        subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(out),
                        "--data-format=LEF32@48000", text], check=True)
    y, sr = sf.read(out, dtype="float32")
    assert sr == SR, sr
    if y.ndim > 1:
        y = y.mean(axis=1)
    env = np.abs(y)
    idx = np.where(env > 0.008)[0]
    if len(idx) == 0:
        return np.zeros(int(0.1 * SR), dtype="float32")
    a = max(0, idx[0] - int(0.02 * SR))
    b = min(len(y), idx[-1] + int(0.05 * SR))
    y = y[a:b].astype("float32")
    # 80Hz 高通 + 归一
    sos = signal.butter(2, 80 / (SR / 2), "highpass", output="sos")
    y = signal.sosfilt(sos, y).astype("float32")
    rms = float(np.sqrt(np.mean(y ** 2)) + 1e-9)
    y = y * (0.095 / rms)
    y = np.tanh(y * 1.15) / 1.15
    return y.astype("float32")


def midi_hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def build_music(total, bpm=120):
    n = int(round(total * SR))
    t_all = np.arange(n) / SR
    beat = 60.0 / bpm
    rs = np.random.RandomState(20261221)

    def add(buf, y, t0, gain=1.0):
        i = int(round(t0 * SR))
        if i >= len(buf):
            return
        m = min(len(y), len(buf) - i)
        buf[i:i + m] += y[:m] * gain

    # ---- 和弦：Am F C G，每个 2 秒（4 拍） ----
    music_pad = np.zeros(n, dtype="float32")
    chords = [
        (33, [57, 60, 64], [69, 72, 76, 72]),  # Am
        (41, [53, 57, 60], [65, 69, 72, 69]),  # F
        (36, [48, 55, 64], [67, 72, 76, 72]),  # C
        (31, [55, 59, 62], [67, 71, 74, 71]),  # G
    ]
    for ci, (bass_m, pad_ms, arp_ms) in enumerate(chords):
        t0 = ci * 2.0
        # pad
        dur = 2.15
        nt = int(dur * SR)
        tt = np.arange(nt) / SR
        pad = np.zeros(nt, dtype="float32")
        for m in pad_ms:
            f = midi_hz(m)
            for det in (-5, 0, 6):
                pad += np.sin(2 * np.pi * f * 2 ** (det / 1200) * tt + 0.25 * np.sin(2 * np.pi * 0.18 * tt)).astype("float32")
        pad /= (len(pad_ms) * 3)
        env = np.minimum(tt / 0.45, 1.0) * np.minimum((dur - tt) / 0.5, 1.0)
        add(music_pad, pad * env * 0.5, t0)

    # ---- 鼓、贝斯、琶音 ----
    music_drum = np.zeros(n, dtype="float32")
    music_kick = np.zeros(n, dtype="float32")
    music_bass = np.zeros(n, dtype="float32")
    music_arp = np.zeros(n, dtype="float32")

    # kick
    tk = np.arange(int(0.42 * SR)) / SR
    fk = 46 + 110 * np.exp(-tk * 28)
    kick = (np.sin(2 * np.pi * np.cumsum(fk) / SR) * np.exp(-tk * 10.5)
            + 0.20 * np.exp(-tk * 320) * np.sin(2 * np.pi * 1900 * tk)).astype("float32")
    # hat
    th = np.arange(int(0.09 * SR)) / SR
    noise = rs.randn(len(th)).astype("float32")
    noise = np.diff(noise, prepend=0.0)
    noise = np.diff(noise, prepend=0.0)
    hat = (noise * np.exp(-th * 58)).astype("float32")
    # clap
    tc = np.arange(int(0.22 * SR)) / SR
    cn = rs.randn(len(tc)).astype("float32")
    sos_c = signal.butter(2, [900 / (SR / 2), 3600 / (SR / 2)], "bandpass", output="sos")
    cn = signal.sosfilt(sos_c, cn).astype("float32")
    clap_env = np.zeros(len(tc), dtype="float32")
    for d0 in (0.0, 0.018, 0.036):
        seg = np.arange(len(tc)) / SR >= d0
        clap_env += np.where(seg, np.exp(-(tc - d0) * np.where(seg, 42, 0) * 0), 0)
    clap_env = (np.exp(-tc * 26) + 0.6 * np.exp(-((tc - 0.02) ** 2) / 0.00006) * 0 + 0.3 * np.exp(-tc * 80))
    clap = (cn * clap_env * 0.55).astype("float32")

    beats = int(math.ceil(total / beat))
    for b in range(beats):
        tb = b * beat
        if tb > total - 1.15:
            break
        add(music_kick, kick, tb, 0.72)
        if b % 4 in (1, 3):
            add(music_drum, clap, tb, 0.42)
    # hats on 16th grid
    n16 = int(total / (beat / 4))
    for i in range(n16):
        th0 = i * beat / 4
        if th0 > total - 0.9:
            break
        pos = i % 4
        if pos == 2:
            add(music_drum, hat, th0, 0.26)
        elif pos in (1, 3):
            add(music_drum, hat, th0, 0.10)

    # bass：8 分音符根音
    n8 = int(total / (beat / 2))
    for i in range(n8):
        t0 = i * (beat / 2)
        if t0 > total - 1.0:
            break
        chord = chords[int(t0 // 2.0) % 4]
        m = chord[0] + (12 if (i % 8 == 5) else 0)
        f = midi_hz(m)
        dur = beat * 0.48
        nt = int(dur * SR)
        tt = np.arange(nt) / SR
        env = np.minimum(tt / 0.008, 1.0) * np.exp(-tt * 5.5)
        y = (np.sin(2 * np.pi * f * tt) + 0.42 * np.sin(2 * np.pi * 2 * f * tt)
             + 0.16 * np.sin(2 * np.pi * 3 * f * tt)) * env
        add(music_bass, y.astype("float32"), t0, 0.42)

    # arp：16 分音符，带 ping-pong 延迟
    n16 = int(total / (beat / 4))
    pat = [0, 1, 2, 1, 3, 2, 1, 2, 0, 1, 2, 3, 1, 2, 1, 0]
    for i in range(n16):
        t0 = i * beat / 4
        if t0 > total - 0.9:
            break
        chord = chords[int(t0 // 2.0) % 4]
        m = chord[2][pat[i % 16] % 4]
        f = midi_hz(m)
        dur = 0.42
        nt = int(dur * SR)
        tt = np.arange(nt) / SR
        y = np.sin(2 * np.pi * f * tt + 0.9 * np.exp(-tt * 11) * np.sin(2 * np.pi * 2 * f * tt)) * np.exp(-tt * 7.5)
        add(music_arp, (y * 0.30).astype("float32"), t0, 1.0 if i % 4 == 0 else 0.72)

    # 延迟回声：3/16 音符，左右交替
    delay_n = int(round(beat * 0.75 * SR))
    arp_st = np.zeros((n, 2), dtype="float32")
    arp_mono = music_arp
    arp_st[:, 0] += arp_mono * 0.62
    arp_st[:, 1] += arp_mono * 0.62
    g = 0.34
    for k in range(1, 4):
        d = delay_n * k
        if d >= n:
            break
        pan = (0.85, 0.35) if k % 2 == 1 else (0.35, 0.85)
        arp_st[d:, 0] += arp_mono[:n - d] * g * pan[0]
        arp_st[d:, 1] += arp_mono[:n - d] * g * pan[1]
        g *= 0.42

    # pad 立体声
    pad_st = np.stack([music_pad * 0.9, music_pad * 0.75], axis=1)
    bass_st = np.stack([music_bass, music_bass], axis=1)
    drum_st = np.stack([music_drum * 1.05, music_drum * 0.9], axis=1)
    kick_st = np.stack([music_kick, music_kick], axis=1)

    # sidechain pump（不含 kick）
    pump = (1.0 - 0.26 * np.exp(-((t_all % beat) * 18))).astype("float32")
    body = (arp_st * 0.9 + pad_st * 0.55 + bass_st * 0.9 + drum_st * 0.8) * pump[:, None]
    music = body * 0.52 + kick_st * 0.5
    # 结尾收束：最后 1.5 秒抽掉鼓，只留 pad/arp 余韵
    end_fade = np.ones(n, dtype="float32")
    tail = 1.2
    if total > tail:
        i0 = int((total - tail) * SR)
        end_fade[i0:] = np.linspace(1.0, 0.42, n - i0) ** 0.8
    music *= end_fade[:, None]
    return music.astype("float32")


def sfx_whoosh(rs):
    dur = 0.42
    nt = int(dur * SR)
    tt = np.arange(nt) / SR
    x = rs.randn(nt).astype("float32")
    sos = signal.butter(2, [350 / (SR / 2), 4200 / (SR / 2)], "bandpass", output="sos")
    y = signal.sosfilt(sos, x).astype("float32")
    env = np.sin(np.pi * tt / dur) ** 2
    return (y * env * 0.55).astype("float32")


def sfx_boom(rs):
    dur = 1.2
    nt = int(dur * SR)
    tt = np.arange(nt) / SR
    f = 42 + 60 * np.exp(-tt * 12)
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 3.2) * 0.8
    click = rs.randn(nt).astype("float32") * np.exp(-tt * 90) * 0.25
    return (y + click).astype("float32")


def sfx_ding():
    dur = 1.3
    nt = int(dur * SR)
    tt = np.arange(nt) / SR
    y = (np.sin(2 * np.pi * 1318.5 * tt) * np.exp(-tt * 4.5)
         + 0.55 * np.sin(2 * np.pi * 1977.8 * tt) * np.exp(-tt * 5.5)
         + 0.3 * np.sin(2 * np.pi * 2637.0 * tt) * np.exp(-tt * 8.0))
    return (y * 0.5).astype("float32")


def sfx_tick():
    dur = 0.05
    nt = int(dur * SR)
    tt = np.arange(nt) / SR
    y = np.sin(2 * np.pi * 1900 * tt) * np.exp(-tt * 160)
    return (y * 0.5).astype("float32")


def build_audio(brief, timeline, total, voice_clips):
    n = int(round(total * SR))
    rs = np.random.RandomState(77)
    music = build_music(total, bpm=int(brief.get("bpm", 120)))

    voice = np.zeros((n, 2), dtype="float32")
    for (scene, clip) in zip(timeline, voice_clips):
        i0 = int(round((scene["start"] + scene["lead"]) * SR))
        m = min(len(clip), n - i0)
        if m > 0:
            c = clip[:m]
            # 轻微立体声展宽（左右 12ms 不同相位）
            voice[i0:i0 + m, 0] += c
            voice[i0:i0 + m, 1] += c * 0.97
            if m > 480:
                d = 480
                voice[i0 + d:i0 + m, 1] += c[:m - d] * 0.10

    # 旁白活动包络 → 压低配乐
    env = np.abs(voice).max(axis=1)
    act = (env > 0.012).astype("float32")
    act = maximum_filter1d(act, size=int(0.18 * SR))
    act = gaussian_filter1d(act, sigma=0.07 * SR)
    duck = (1.0 - 0.52 * np.clip(act, 0, 1)).astype("float32")

    sfx = np.zeros((n, 2), dtype="float32")

    def place(sig, t0, gain=1.0, pan=0.0):
        i = int(round(t0 * SR))
        if i >= n or i + len(sig) <= 0:
            return
        if i < 0:
            sig = sig[-i:]
            i = 0
        m = min(len(sig), n - i)
        l = gain * (1 - max(0, pan) * 0.6)
        r = gain * (1 + min(0, pan) * 0.6)
        sfx[i:i + m, 0] += sig[:m] * l
        sfx[i:i + m, 1] += sig[:m] * r

    # 场景切换 whoosh
    for sc in timeline[1:]:
        place(sfx_whoosh(rs), sc["start"] - 0.16, 0.32, pan=0.15)
    # 钩子冲击与提示音
    hook = timeline[0]
    place(sfx_boom(rs), hook["start"] + hook["timing"]["accent"] - 0.02, 0.42)
    place(sfx_ding(), hook["start"] + hook["timing"]["accent"] + 0.01, 0.28, pan=0.15)
    # 对比差额 ding
    cmp_ = next((x for x in timeline if x["scene"]["kind"] == "compare"), None)
    if cmp_:
        place(sfx_boom(rs), cmp_["start"] + cmp_["timing"]["diff"] - 0.02, 0.32)
        place(sfx_ding(), cmp_["start"] + cmp_["timing"]["diff"] + 0.01, 0.24, pan=-0.1)
    # outro 第二句
    out = next((x for x in timeline if x["scene"]["kind"] == "outro"), None)
    if out:
        place(sfx_boom(rs), out["start"] + out["timing"]["line2"] - 0.02, 0.30)
    # 数字滚动时轻 tick（钩子 + 两个方案）
    tick = sfx_tick()
    for sc in timeline:
        if sc["scene"]["kind"] in ("hook", "panel"):
            for k in range(0, 10):
                place(tick, sc["start"] + 0.22 + k * 0.085, 0.10 + 0.02 * (k % 2), pan=-0.25 + 0.05 * k)

    premix = voice * 0.95 + music * duck[:, None] + sfx * 0.9
    # 软限制
    peak = float(np.max(np.abs(premix)))
    if peak > 0.98:
        premix *= 0.98 / peak
    return premix.astype("float32")


# =====================================================================
# 时间线
# =====================================================================

def build_timeline(brief, work_dir):
    voice = brief.get("voice", "Tingting")
    rate = int(brief.get("rate", 225))
    narr_dir = work_dir / "narration"
    narr_dir.mkdir(parents=True, exist_ok=True)

    clips = []
    scenes = []
    for sc in brief["scenes"]:
        text = sc["narration"].strip()
        clip = synth_narration(text, voice, rate, narr_dir)
        speech = len(clip) / SR
        is_outro = sc["kind"] == "outro"
        lead = 0.25
        tail = 1.45 if is_outro else 0.40
        raw = lead + speech + tail
        dur = math.ceil(raw / 0.25 - 1e-6) * 0.25
        if is_outro:
            dur = max(dur, lead + speech + 1.35)
            dur = math.ceil(dur / 0.25 - 1e-6) * 0.25
        scenes.append({"scene": sc, "speech": speech, "lead": lead, "tail": tail, "dur": dur})
        clips.append(clip)

    t = 0.0
    for sc in scenes:
        sc["start"] = t
        sc["end"] = t + sc["dur"]
        t = sc["end"]
    total = t

    # 时间线各元素
    for sc in scenes:
        s = sc["scene"]
        kind = s["kind"]
        T = sc["start"]
        L = sc["lead"]
        sp = sc["speech"]
        dur = sc["dur"]
        if kind == "hook":
            sc["timing"] = {
                "accent": round(max(1.9, L + sp * 0.56) * 100) / 100,
                "note": round(min(dur - 0.9, L + sp * 0.78), 2),
            }
        elif kind == "panel":
            fr = s.get("row_at", [0.10, 0.44, 0.80])
            sc["timing"] = {
                "rows": [round(L + sp * f, 2) for f in fr],
                "verdict": round(L + sp * 0.88, 2),
                "note": 1.4,
            }
        elif kind == "compare":
            sc["timing"] = {
                "diff": 0.92,
                "dec0": 1.55,
                "dec": [1.55, 3.55],
            }
        elif kind == "outro":
            sc["timing"] = {
                "line2": 1.95,
                "sub": 2.75,
                "q": 3.55,
                "opts": 3.95,
                "brand": 5.0,
            }
        sc["start"] = T
    return scenes, clips, total


def make_scene_fn(P, brief, timeline, total, ctx):
    starts = [x["start"] for x in timeline]

    def scene(t, frame):
        c = P.canvas
        c.save()
        c.drawImage(P.bg_image, 0, 0)
        # 当前场景
        idx = 0
        for i, sc in enumerate(timeline):
            if t + 1e-9 >= sc["start"]:
                idx = i
        sc = timeline[idx]
        T = t - sc["start"]
        dur = sc["dur"]
        kind = sc["scene"]["kind"]

        # 顶部/底部常驻
        P.chrome(c, ctx)
        if kind != "outro":
            P.bottom_chrome(c, ctx)

        # 场景内容（轻微推镜，避免整屏静止）
        z = 1.0 + 0.018 * st.travel(T, 0.0, max(0.1, dur))
        c.save()
        c.translate(W / 2, H / 2)
        c.scale(z, z)
        c.translate(-W / 2, -H / 2)
        SCENES[kind](P, c, T, dur, sc["scene"], ctx, sc["timing"])
        c.restore()

        # 场景切换扫光
        if idx > 0 and T < 0.22:
            pw = st.travel(T, 0.0, 0.22)
            P.rect(c, -340 + (W + 680) * pw, 1742, 340, 8, P.acc, 0.9 * (1 - T / 0.22) ** 0.4)

        c.restore()
        arr = P.surface.makeImageSnapshot().toarray()
        return np.ascontiguousarray(arr[..., :3])
    return scene


def save_png(rgb, path):
    Image.fromarray(rgb).save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("brief")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--stills", default=None, help="逗号分隔的时间点（秒），只出静帧")
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args()

    brief_path = Path(args.brief).resolve()
    brief = json.loads(brief_path.read_text(encoding="utf8"))
    root = brief_path.parent.parent
    out_dir = Path(args.out_dir).resolve() if args.out_dir else (root / "out" / brief["date"])
    work_dir = out_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)

    P = Painter(brief.get("colors", {}))
    ctx = {
        "brand": brief["brand"],
        "column": brief["column"],
        "no": brief["no"],
        "month": brief["month"],
        "footer": brief["footer"],
        "bottom_hint": brief.get("bottom_hint", "存下来，发给需要的人"),
    }
    timeline, clips, total = build_timeline(brief, work_dir)
    scene_fn = make_scene_fn(P, brief, timeline, total, ctx)

    print(f"总时长 {total:.2f}s / {round(total * FPS)} 帧")
    for sc in timeline:
        s = sc["scene"]
        print(f"  {sc['start']:5.2f}-{sc['end']:5.2f}  {s['kind']:8s} speech={sc['speech']:.2f}s")

    if args.stills:
        stills_dir = work_dir / "stills"
        stills_dir.mkdir(exist_ok=True)
        for ts in [float(x) for x in args.stills.split(",")]:
            f = int(round(ts * FPS))
            rgb = scene_fn(f / FPS, f)
            p = stills_dir / f"still-{ts:05.2f}.png"
            save_png(rgb, p)
            print("still", p)
        return

    out_mp4 = out_dir / (brief["date"] + "-" + brief["slug"] + ".mp4")
    out_cover = out_dir / (brief["date"] + "-" + brief["slug"] + "-封面.png")
    if args.no_render:
        print("no-render: skip")
        return

    t0 = time.time()
    picture = work_dir / "picture.mp4"
    if picture.exists():
        picture.unlink()
    st.render(scene_fn, str(picture), total, width=W, height=H, fps=FPS,
              samples=1, crf=16, threads=4)
    print(f"picture done in {time.time() - t0:.1f}s")

    premix = build_audio(brief, timeline, total, clips)
    if out_mp4.exists():
        out_mp4.unlink()
    st.finish(str(picture), str(out_mp4), total, FPS, premix, cues=(), fade=0.9, lufs=-14.5, log=None)
    print(f"finished in {time.time() - t0:.1f}s -> {out_mp4}")

    # 封面：钩子横带出现后
    hook = timeline[0]
    cover_t = hook["start"] + hook["timing"]["accent"] + 0.55
    f = int(round(cover_t * FPS))
    save_png(scene_fn(f / FPS, f), out_cover)
    print("cover ->", out_cover)


if __name__ == "__main__":
    main()

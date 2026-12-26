#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""04-rubric/check.py —— 逐条判定 rubric.md 的 10 条判据，另加 5 条结构断言。

在 task/ 目录下运行：

    python 04-rubric/check.py

两种打开方式（file:// 与本地服务）各跑一遍全部判据；全部通过时退出码 0。
输出只含判定结果与确定的实测值，不含墙上时钟、端口、绝对路径、浏览器版本。
"""

import csv
import itertools
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.stdout.reconfigure(encoding="utf-8", newline="\n")

VIEWPORT = {"width": 1024, "height": 640}
TURNS = 1.5        # 整段进度里环形转的圈数（rubric M1）
TOL_DASH = 0.5     # px，描边长度
TOL_ANGLE = 0.1    # 度，环形朝向
TOL_FILL = 1.0     # px，阶段条已填宽度
TOL_GEOM = 0.5     # px，与参考图比几何
MIN_FONT = 12.0    # px
MIN_CONTRAST = 4.5
TOL_SEEK = 0.01    # ms，定位接口
RESUME_BOUND_MS = 250   # 续播后第一次前进不超过暂停值 + 250 ms（rubric B1）
FREEZE_FRAMES = 30
REPLAY_FRAMES = 20
WAIT_MS = 30000
GOTO_MS = 60000

R_NAMES = [
    "环形描边随进度",
    "阶段条逐段填满",
    "播放与暂停冻结帧",
    "悬停提示",
    "百分比与阶段中位时长对得上",
    "构建与启动说明",
]
TOPIC = {"场景": "加载动画", "题型": "Visual Coding SVG 与动画", "难度": "中等"}

REQUIRED_FILES = [
    "01-brief/需求原文.md",
    "02-inputs/load_stages.csv",
    "02-inputs/参考图-终态.svg",
    "03-reference/index.html",
    "03-reference/src/ringloader.js",
    "03-reference/src/stagebar.js",
    "03-reference/src/pauseframe.js",
    "03-reference/assets/style.css",
    "03-reference/README.md",
    "04-rubric/rubric.md",
    "04-rubric/check.py",
    "05-licenses/来源与授权.md",
    "tools/seedstages.py",
]

CRITERIA = [
    ("L1", "同屏与无横向滚动"),
    ("L2", "文字可读"),
    ("L3", "终态与参考图一致"),
    ("B1", "播放与暂停冻结帧"),
    ("B2", "悬停提示"),
    ("B3", "阶段条逐段填满"),
    ("B4", "两种方式启动、零外链、无位图"),
    ("M1", "环形描边与朝向随进度"),
    ("M2", "阶段条已填宽度与中位时长占比一致"),
    ("M3", "百分比与累计中位时长一致"),
]
# 执行顺序：L3 要在 M3 让动画自然播完之后读终态，B4 最后统计整个过程的请求与报错。
EXEC_ORDER = ["L1", "L2", "B1", "B2", "B3", "M1", "M2", "M3", "L3", "B4"]

READ_JS = r"""() => {
  const q = (s) => document.querySelector(s);
  const qa = (s) => Array.from(document.querySelectorAll(s));
  const box = (el) => { const b = el.getBoundingClientRect(); return { x: b.left, y: b.top, w: b.width, h: b.height }; };
  const arc = q('#ring-arc');
  const rotor = q('#ring-rot');
  const fill = q('#bar-fill');
  const track = q('#bar-track');
  const tip = q('#tip');
  const root = document.documentElement;
  return {
    t: window.__probe.frameMs(),
    tl: window.__probe.timelineMs(),
    viewport: { w: window.innerWidth, h: window.innerHeight },
    scrollW: root.scrollWidth,
    clientW: root.clientWidth,
    ringBox: box(q('#ring')),
    barBox: box(q('#bar')),
    ring: {
      r: arc.r.baseVal.value,
      strokeWidth: parseFloat(getComputedStyle(arc).strokeWidth),
      dash: getComputedStyle(arc).strokeDasharray,
      transform: getComputedStyle(rotor).transform,
      stroke: getComputedStyle(arc).stroke,
    },
    bar: {
      fillWidth: fill.width.baseVal.value,
      trackWidth: track.width.baseVal.value,
      fillColor: getComputedStyle(fill).fill,
      trackColor: getComputedStyle(track).fill,
    },
    segs: qa('.seg-hit').map((el) => ({
      key: el.dataset.key, state: el.dataset.state,
      x: el.x.baseVal.value, w: el.width.baseVal.value, box: box(el),
    })),
    panelState: q('#panel').dataset.state,
    pct: q('#ring-pct').textContent,
    stage: q('#ring-stage').textContent,
    clock: q('#clock').textContent,
    ms: qa('.seg-ms').map((el) => el.textContent),
    tip: {
      hidden: tip.hidden, title: q('.tip-title').textContent, text: tip.textContent,
      name: q('#tip-name').textContent, ms: q('#tip-ms').textContent, box: box(tip),
    },
    icon: (() => { const l = document.querySelector('link[rel="icon"]'); return l ? l.getAttribute('href') : null; })(),
    media: document.querySelectorAll('canvas, img, image').length,
  };
}"""

TEXT_STYLES_JS = r"""() => {
  const bgOf = (el) => {
    let n = el;
    while (n && n.nodeType === 1) {
      const c = getComputedStyle(n).backgroundColor;
      if (c && c !== 'transparent' && !/^rgba\(0, 0, 0, 0\)$/.test(c)) return c;
      n = n.parentElement;
    }
    return 'rgb(255, 255, 255)';
  };
  const fgOf = (el) => (el.ownerSVGElement ? getComputedStyle(el).fill : getComputedStyle(el).color);
  const selectors = ['.eyebrow', 'h1', '.lede', '#chip', '#clock', '#now', '#ring-pct', '#ring-stage',
    '.seg-name', '.seg-ms', '#btn-play', '#btn-pause', '.hint', '#tip-name', '#tip-ms', '#tip-samples'];
  const out = [];
  selectors.forEach((sel) => {
    document.querySelectorAll(sel).forEach((el, i) => {
      out.push({ id: sel + (i ? '#' + i : ''), size: parseFloat(getComputedStyle(el).fontSize), fg: fgOf(el), bg: bgOf(el) });
    });
  });
  return out;
}"""

# 逐帧记录动画自身的当前时间（currentTime），给 B1 判「续播从当前帧接着走」用。
WATCH_JS = r"""() => {
  window.__frames = [];
  const step = () => {
    window.__frames.push(window.__probe.timelineMs());
    if (window.__frames.length < 1200) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}"""


# ---------- 读文件 ----------

def read_text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def read_csv():
    with open(ROOT / "02-inputs" / "load_stages.csv", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def read_reference(keys):
    root = ET.parse(ROOT / "02-inputs" / "参考图-终态.svg").getroot()

    def node(ref_id):
        found = root.find(".//*[@id='%s']" % ref_id)
        if found is None:
            raise ValueError(ref_id)
        return found

    def num(ref_id, name):
        return float(node(ref_id).get(name))

    def color(ref_id, name):
        return hex_to_rgb(node(ref_id).get(name))

    bar_x = num("ref-bar-fill", "x")
    segs = {}
    for key in keys:
        segs[key] = {
            "x": num("ref-seg-" + key, "x") - bar_x,
            "w": num("ref-seg-" + key, "width"),
        }
    return {
        "r": num("ref-ring-arc", "r"),
        "strokeWidth": num("ref-ring-arc", "stroke-width"),
        "barWidth": num("ref-bar-fill", "width"),
        "segs": segs,
        "arcColor": color("ref-ring-arc", "stroke"),
        "fillColor": color("ref-bar-fill", "fill"),
        "trackColor": color("ref-bar-track", "fill"),
    }


def load_data():
    """从 CSV 算出各阶段中位数与累计值；读参考图的几何。读不出来时留空，后面的断言自然失败。"""
    data = {"stages": [], "cumulative": [], "total": 0, "ref": None, "broken": True}
    try:
        fieldnames, rows = read_csv()
        order, samples, labels = [], {}, {}
        for row in rows:
            key = row["stage"]
            if key not in samples:
                order.append(key)
                samples[key] = []
                labels[key] = row["label"]
            samples[key].append(int(row["ms"]))
        medians = [int(statistics.median(samples[key])) for key in order]
        cumulative = list(itertools.accumulate(medians))
        data.update({
            "fieldnames": fieldnames,
            "rows": rows,
            "stages": list(zip(order, [labels[key] for key in order], medians)),
            "cumulative": cumulative,
            "total": cumulative[-1] if cumulative else 0,
            "broken": False,
        })
    except Exception:
        return data
    try:
        data["ref"] = read_reference([stage[0] for stage in data["stages"]])
    except Exception:
        data["ref"] = None
    return data


# ---------- 小工具 ----------

def parse_dash(text):
    return float(re.findall(r"-?\d+(?:\.\d+)?", text)[0])


def parse_angle(matrix):
    if matrix.strip() == "none":
        return 0.0
    nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e[+-]?\d+)?", matrix)]
    return math.degrees(math.atan2(nums[1], nums[0])) % 360


def parse_rgb(text):
    return tuple(int(round(float(v))) for v in re.findall(r"-?\d+(?:\.\d+)?", text)[:3])


def hex_to_rgb(text):
    text = text.strip().lstrip("#")
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def luminance(rgb):
    def linear(v):
        c = v / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg, bg):
    hi, lo = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def angle_gap(a, b):
    gap = abs(a - b) % 360
    return min(gap, 360 - gap)


def fmt_box(box):
    return "x=%.1f–%.1f, y=%.1f–%.1f" % (box["x"], box["x"] + box["w"], box["y"], box["y"] + box["h"])


def boxes_apart(a, b):
    return (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"]
            or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])


def yes_no(flag):
    return "是" if flag else "否"


def read(page):
    return page.evaluate(READ_JS)


def freeze(page, ms):
    """把时间轴停在 ms，返回定位误差是否在容差内。"""
    got = page.evaluate("ms => window.__probe.freezeAt(ms)", ms)
    return abs(got - ms) <= TOL_SEEK


def wait_frames(page, count):
    page.evaluate(
        """(n) => new Promise((resolve) => {
          let left = n;
          const step = () => (--left <= 0 ? resolve() : requestAnimationFrame(step));
          requestAnimationFrame(step);
        })""",
        count,
    )


def wait_tip_shown(page):
    page.wait_for_function(
        """() => {
          const t = document.querySelector('#tip');
          return !t.hidden && parseFloat(getComputedStyle(t).opacity) > 0.99;
        }""",
        timeout=WAIT_MS,
    )


def wait_tip_hidden(page):
    page.wait_for_function("() => document.querySelector('#tip').hidden", timeout=WAIT_MS)


def frame_error(state, total):
    """按时间轴毫秒算期望值，返回（描边偏差 px，朝向偏差 °，已填宽度偏差 px）。"""
    p = state["t"] / total
    circumference = 2 * math.pi * state["ring"]["r"]
    dash_err = abs(parse_dash(state["ring"]["dash"]) - circumference * p)
    angle_err = angle_gap(parse_angle(state["ring"]["transform"]), (360 * TURNS * p) % 360)
    fill_err = abs(state["bar"]["fillWidth"] - state["bar"]["trackWidth"] * p)
    return dash_err, angle_err, fill_err


def frame_matches(state, total):
    dash_err, angle_err, fill_err = frame_error(state, total)
    return dash_err <= TOL_DASH and angle_err <= TOL_ANGLE and fill_err <= TOL_FILL


# ---------- 结构断言 ----------

def check_T1():
    missing = [rel for rel in REQUIRED_FILES if not (ROOT / rel).is_file()]
    missing_dirs = [d for d in ("01-brief", "02-inputs", "03-reference", "04-rubric") if not (ROOT / d).is_dir()]
    ok = not missing and not missing_dirs
    if ok:
        measured = "四个部分目录齐全；交付清单 %d 个文件齐全" % len(REQUIRED_FILES)
    else:
        measured = "缺：%s" % "、".join(missing_dirs + missing)
    return ok, measured


def parse_brief():
    text = read_text("01-brief/需求原文.md")
    return [(int(n), name.strip()) for n, name in re.findall(r"^-\s*R(\d)\s+([^：:\n]+)[：:]", text, re.M)]


def parse_rubric():
    text = read_text("04-rubric/rubric.md")
    blocks = {}
    for part in re.split(r"^###\s+", text, flags=re.M)[1:]:
        blocks[part.split()[0]] = part
    found = re.findall(r"^###\s+([LBM]\d)\s+(.+?)（对应需求\s+(R\d+(?:、R\d)*)）\s*$", text, re.M)
    items = []
    for cid, title, refs in found:
        body = blocks.get(cid, "")
        complete = all(mark in body for mark in ("- 判定办法：", "- 达标条件（是/否）：", "- check.py 断言："))
        items.append({"id": cid, "title": title, "refs": [int(r[1:]) for r in refs.split("、")], "complete": complete})
    return items


def parse_rubric_table():
    """rubric.md 末尾「需求与判据对照」表：{需求编号: [判据编号, …]}。"""
    text = read_text("04-rubric/rubric.md")
    table = {}
    for n, cells in re.findall(r"^\|\s*R(\d)\s+[^|]*\|\s*([^|]+?)\s*\|\s*$", text, re.M):
        table[int(n)] = [cell.strip() for cell in cells.split("、") if cell.strip()]
    return table


def check_T2():
    brief_items = parse_brief()
    rubric = parse_rubric()
    table = parse_rubric_table()
    ids = [item["id"] for item in rubric]
    groups = {prefix: sum(1 for cid in ids if cid.startswith(prefix)) for prefix in "LBM"}
    refs = {}
    for item in rubric:
        for r in item["refs"]:
            refs.setdefault(r, []).append(item["id"])
    ok = (
        brief_items == [(i + 1, R_NAMES[i]) for i in range(6)]
        and ids == [cid for cid, _ in CRITERIA]
        and groups == {"L": 3, "B": 4, "M": 3}
        and all(item["complete"] for item in rubric)
        and sorted(refs) == [1, 2, 3, 4, 5, 6]
        and all(1 <= r <= 6 for item in rubric for r in item["refs"])
        and sorted(table) == [1, 2, 3, 4, 5, 6]
        and all(sorted(table[r]) == sorted(refs.get(r, [])) for r in range(1, 7))
    )
    if ok:
        cover = "；".join("R%d→%s" % (r, "/".join(refs[r])) for r in range(1, 7))
        measured = "需求 R1–R6 齐全；判据 %d 条（视觉 %d / 功能 %d / 定量 %d）；标题与对照表一致；%s" % (
            len(ids), groups["L"], groups["B"], groups["M"], cover)
    else:
        measured = "需求条目 %d 条；判据 %d 条（视觉 %d / 功能 %d / 定量 %d）；对照表与标题%s；覆盖 R%s" % (
            len(brief_items), len(ids), groups["L"], groups["B"], groups["M"],
            "一致" if sorted(table) == [1, 2, 3, 4, 5, 6]
            and all(sorted(table[r]) == sorted(refs.get(r, [])) for r in range(1, 7)) else "不一致",
            "、".join(str(r) for r in sorted(refs)))
    return ok, measured


def check_T3():
    doc = read_text("05-licenses/来源与授权.md")
    files = sorted(
        p.relative_to(ROOT).as_posix()
        for d in ("02-inputs", "03-reference")
        for p in (ROOT / d).rglob("*")
        if p.is_file()
    )
    missing = [f for f in files if f not in doc]
    phrases = ["本单样本许可", "允许改写", "不转售", "不向第三方再分发", "tools/seedstages.py", "种子", "系统字体"]
    lacking = [p for p in phrases if p not in doc]
    cc_by = "cc by" in doc.lower()
    ok = not missing and not lacking and not cc_by
    parts = ["登记文件 %d 个" % len(files)]
    if missing:
        parts.append("未登记：%s" % "、".join(missing))
    if lacking:
        parts.append("缺声明：%s" % "、".join(lacking))
    parts.append("许可声明齐全" if not lacking else "")
    parts.append("未出现 CC BY" if not cc_by else "出现了 CC BY")
    return ok, "；".join(p for p in parts if p)


def check_T4():
    brief = read_text("01-brief/需求原文.md")
    brief_topic = {}
    for key in TOPIC:
        m = re.search(r"^-\s*%s[：:]\s*(.+?)\s*$" % key, brief, re.M)
        brief_topic[key] = m.group(1) if m else None
    m = re.search(r"<title>(.*?)</title>", read_text("03-reference/index.html"), re.S)
    parts = [p.strip() for p in m.group(1).split("·")] if m else []
    title_topic = dict(zip(("场景", "题型", "难度"), parts[-3:])) if len(parts) >= 3 else {}
    ok = all(brief_topic.get(k) == TOPIC[k] == title_topic.get(k) for k in TOPIC)
    measured = "需求原文：场景=%s、题型=%s、难度=%s；页面标题：场景=%s、题型=%s、难度=%s" % (
        brief_topic.get("场景"), brief_topic.get("题型"), brief_topic.get("难度"),
        title_topic.get("场景"), title_topic.get("题型"), title_topic.get("难度"))
    return ok, measured


def check_T5(data):
    shape_ok = False
    if not data["broken"]:
        rows = data["rows"]
        stages = data["stages"]
        shape_ok = (
            data["fieldnames"] == ["stage", "label", "attempt", "ms"]
            and len(rows) == 12
            and len(stages) == 4
            and all([int(r["attempt"]) for r in rows if r["stage"] == stage[0]] == [1, 2, 3] for stage in stages)
            and all(r["label"] == stage[1] for r in rows for stage in stages if r["stage"] == stage[0])
            and all(int(r["ms"]) > 0 for r in rows)
        )
    # 校验模式：脚本只比对、不写盘，两个文件都与重新生成的内容逐字节一致时退出码 0。
    try:
        proc = subprocess.run(
            [sys.executable, "tools/seedstages.py", "--check"], cwd=str(ROOT),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        verify_ok = proc.returncode == 0
    except Exception:
        verify_ok = False
    # 从零生成：临时目录里只有脚本，产出的两个文件应与仓库内文件逐字节一致。
    same_csv = same_js = False
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "tools").mkdir()
        shutil.copy2(ROOT / "tools" / "seedstages.py", tmp / "tools" / "seedstages.py")
        try:
            proc = subprocess.run(
                [sys.executable, "tools/seedstages.py"], cwd=str(tmp),
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            if proc.returncode == 0:
                same_csv = (tmp / "02-inputs" / "load_stages.csv").read_bytes() == (ROOT / "02-inputs" / "load_stages.csv").read_bytes()
                same_js = (tmp / "03-reference" / "src" / "ringloader.js").read_bytes() == (ROOT / "03-reference" / "src" / "ringloader.js").read_bytes()
        except Exception:
            same_csv = same_js = False
    ok = shape_ok and verify_ok and same_csv and same_js
    measured = "CSV %d 行 = %d 阶段 × 3 次采样：%s；校验模式（--check，不写盘）%s；空目录从零生成：CSV 逐字节一致 %s、ringloader.js 逐字节一致 %s" % (
        0 if data["broken"] else len(data["rows"]),
        0 if data["broken"] else len(data["stages"]),
        yes_no(shape_ok), "通过" if verify_ok else "未通过", yes_no(same_csv), yes_no(same_js))
    return ok, measured


# ---------- 判据 ----------

def check_L1(page, data, trace):
    s = read(page)
    vw, vh = s["viewport"]["w"], s["viewport"]["h"]
    ring, bar = s["ringBox"], s["barBox"]

    def inside(box):
        return box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["w"] <= vw and box["y"] + box["h"] <= vh

    ok = (inside(ring) and inside(bar) and boxes_apart(ring, bar)
          and ring["w"] >= 160 and bar["w"] >= 400 and s["scrollW"] <= s["clientW"])
    measured = "环形 %s；阶段条 %s；视口 %d×%d；scrollWidth %d / clientWidth %d" % (
        fmt_box(ring), fmt_box(bar), vw, vh, s["scrollW"], s["clientW"])
    return ok, measured


def check_L2(page, data, trace):
    samples = []
    # 播放中：悬停第 2 段，让提示框出现
    page.locator("#seg-" + data["stages"][1][0]).hover()
    wait_tip_shown(page)
    samples.append(("播放中", page.evaluate(TEXT_STYLES_JS)))
    page.mouse.move(2, 2)
    wait_tip_hidden(page)
    # 已暂停
    freeze(page, 1350)
    samples.append(("已暂停", page.evaluate(TEXT_STYLES_JS)))
    # 已完成：从末段起点接着播到自然结束
    freeze(page, data["cumulative"][-2] if len(data["cumulative"]) > 1 else 0)
    page.click("#btn-play")
    page.wait_for_function("() => document.querySelector('#panel').dataset.state === 'done'", timeout=WAIT_MS)
    samples.append(("已完成", page.evaluate(TEXT_STYLES_JS)))

    items = [(state, item) for state, group in samples for item in group]
    sizes = [item["size"] for _state, item in items]
    ratios = [contrast(parse_rgb(item["fg"]), parse_rgb(item["bg"])) for _state, item in items]
    min_size = min(sizes)
    worst = ratios.index(min(ratios))
    ok = min_size >= MIN_FONT and min(ratios) >= MIN_CONTRAST
    measured = "播放中 / 已暂停 / 已完成三种状态共 %d 个文字元素取样：最小字号 %.0f px；最低对比度 %.2f:1（%s，%s）" % (
        len(items), min_size, ratios[worst], items[worst][1]["id"], items[worst][0])
    return ok, measured


def check_L3(page, data, trace):
    ref = data["ref"]
    s = read(page)
    if ref is None:
        return False, "参考图几何读取失败"
    if s["panelState"] != "done":
        return False, "动画没有播到自然结束（面板状态 %s）" % s["panelState"]
    circumference = 2 * math.pi * s["ring"]["r"]
    dash = parse_dash(s["ring"]["dash"])
    full_ring = abs(dash - circumference) <= TOL_DASH
    full_bar = abs(s["bar"]["fillWidth"] - s["bar"]["trackWidth"]) <= TOL_FILL
    geometry = (
        abs(s["ring"]["r"] - ref["r"]) <= TOL_GEOM
        and abs(s["ring"]["strokeWidth"] - ref["strokeWidth"]) <= TOL_GEOM
        and abs(s["bar"]["trackWidth"] - ref["barWidth"]) <= TOL_GEOM
        and len(s["segs"]) == len(ref["segs"])
        and all(abs(seg["x"] - ref["segs"][seg["key"]]["x"]) <= TOL_GEOM
                and abs(seg["w"] - ref["segs"][seg["key"]]["w"]) <= TOL_GEOM for seg in s["segs"])
    )
    colors = (
        parse_rgb(s["ring"]["stroke"]) == ref["arcColor"]
        and parse_rgb(s["bar"]["fillColor"]) == ref["fillColor"]
        and parse_rgb(s["bar"]["trackColor"]) == ref["trackColor"]
    )
    ok = full_ring and full_bar and geometry and colors
    measured = "描边 %.2f / 周长 %.2f px；已填 %.2f / 总宽 %.2f px；半径 %g、线宽 %g；四段 %s；颜色 %s" % (
        dash, circumference, s["bar"]["fillWidth"], s["bar"]["trackWidth"],
        s["ring"]["r"], s["ring"]["strokeWidth"], yes_no(geometry), yes_no(colors))
    return ok, measured


def check_B1(page, data, trace):
    total = data["total"]
    anchor = 1800
    freeze(page, anchor)
    s0 = read(page)
    page.click("#btn-play")
    page.wait_for_function("ms => window.__probe.frameMs() > ms + 150", arg=anchor, timeout=WAIT_MS)
    page.click("#btn-pause")
    page.wait_for_function("() => document.querySelector('#panel').dataset.state === 'paused'", timeout=WAIT_MS)
    a = read(page)
    wait_frames(page, FREEZE_FRAMES)
    b = read(page)
    angle_a, angle_b = parse_angle(a["ring"]["transform"]), parse_angle(b["ring"]["transform"])
    d_angle = angle_gap(angle_a, angle_b)
    d_fill = abs(a["bar"]["fillWidth"] - b["bar"]["fillWidth"])
    d_time = abs(a["tl"] - b["tl"])
    frozen = d_angle == 0 and d_fill == 0 and d_time == 0 and a["panelState"] == "paused"
    # 续播：先装逐帧记录器，再点播放；记录器记的是动画自身的 currentTime。
    page.evaluate(WATCH_JS)
    page.click("#btn-play")
    page.wait_for_function("ms => window.__frames.some((t) => t > ms + 1)", arg=a["tl"], timeout=WAIT_MS)
    times = page.evaluate("() => window.__frames.slice()")
    not_restarted = min(times) >= a["tl"] - TOL_SEEK
    first_advance = next((t for t in times if t > a["tl"] + 1), None)
    no_jump = first_advance is not None and first_advance - a["tl"] <= RESUME_BOUND_MS
    d = read(page)
    consistent = d["panelState"] == "playing" and d["t"] > a["t"] and frame_matches(d, total)
    # 播完后再点播放：回到开头重播。停在末段起点接着播到自然结束，再装一次记录器。
    freeze(page, data["cumulative"][-2] if len(data["cumulative"]) > 1 else 0)
    page.click("#btn-play")
    page.wait_for_function("() => document.querySelector('#panel').dataset.state === 'done'", timeout=WAIT_MS)
    page.evaluate(WATCH_JS)
    page.click("#btn-play")
    wait_frames(page, REPLAY_FRAMES)
    replay = page.evaluate("() => window.__frames.slice()")
    first_back = next((t for t in replay if t < total - 1), None)
    replayed = first_back is not None and first_back <= RESUME_BOUND_MS
    tail = replay[replay.index(first_back):] if first_back is not None else []
    advancing = bool(tail) and all(y >= x for x, y in zip(tail, tail[1:])) and tail[-1] > tail[0]
    ok = frozen and not_restarted and no_jump and consistent and replayed and advancing
    measured = "定位 %d ms：朝向 %.2f°、条宽 %.2f px；暂停后隔 %d 帧再读：朝向差 %.2f°、条宽差 %.2f px；续播逐帧记录：时间轴未回零 %s、首次前进不超过 +%d ms %s、画面与时间轴一致 %s；播完后再点播放：首次离开终点不超过 %d ms %s、其后继续增加 %s" % (
        anchor, parse_angle(s0["ring"]["transform"]), s0["bar"]["fillWidth"], FREEZE_FRAMES,
        d_angle, d_fill, yes_no(not_restarted), RESUME_BOUND_MS, yes_no(no_jump), yes_no(consistent),
        RESUME_BOUND_MS, yes_no(replayed), yes_no(advancing))
    return ok, measured


def check_B2(page, data, trace):
    titles = []
    ok = True
    placed = True
    for key, label, median in data["stages"]:
        page.locator("#seg-" + key).hover()
        wait_tip_shown(page)
        s = read(page)
        seg = next(x for x in s["segs"] if x["key"] == key)
        tip, sb = s["tip"]["box"], seg["box"]
        vw, vh = s["viewport"]["w"], s["viewport"]["h"]
        in_view = tip["x"] >= 0 and tip["y"] >= 0 and tip["x"] + tip["w"] <= vw and tip["y"] + tip["h"] <= vh
        placed = placed and in_view and boxes_apart(tip, sb)
        hit = (s["tip"]["name"] == label and s["tip"]["ms"] == "中位耗时 %d ms" % median
               and in_view and boxes_apart(tip, sb))
        ok = ok and hit
        titles.append(s["tip"]["title"])
    page.mouse.move(2, 2)
    wait_tip_hidden(page)
    hidden = read(page)["tip"]["hidden"]
    ok = ok and hidden
    measured = "四段提示框：%s；不遮挡阶段段且在视口内：%s；移开后隐藏：%s" % (
        "｜".join(titles), yes_no(placed), yes_no(hidden))
    return ok, measured


def check_B3(page, data, trace):
    parts = []
    ok = True
    for k, (key, label, median) in enumerate(data["stages"]):
        start = data["cumulative"][k - 1] if k else 0
        ms = start + median // 2
        freeze(page, ms)
        s = read(page)
        width = s["bar"]["fillWidth"]
        segs = s["segs"]
        inside = segs[k]["x"] + 1 < width < segs[k]["x"] + segs[k]["w"] - 1
        before = all(width >= seg["x"] + seg["w"] for seg in segs[:k])
        after = all(width <= seg["x"] for seg in segs[k + 1:])
        active = [seg["key"] for seg in segs if seg["state"] == "active"]
        named = s["stage"] == label and active == [key]
        ok = ok and inside and before and after and named
        parts.append("第 %d 段中点 %d ms：条宽 %.2f px（该段 %.2f–%.2f），当前段 %s" % (
            k + 1, ms, width, segs[k]["x"], segs[k]["x"] + segs[k]["w"], "、".join(active) or "无"))
    return ok, "；".join(parts)


def check_B4(page, data, trace):
    s = read(page)
    external = [url for url in trace["requests"] if not data["is_local"](url)]
    readme = read_text("03-reference/README.md")
    commands = ["双击", "python -m http.server 4173 --directory 03-reference", "python 04-rubric/check.py"]
    lacking = [c for c in commands if c not in readme]
    icon_ok = s["icon"] == "data:,"
    ok = not trace["errors"] and not external and s["media"] == 0 and icon_ok and not lacking
    measured = "控制台 error %d；外部请求 %d；canvas/img/image 元素 %d；icon 为 data:,：%s；README 启动与判定命令%s" % (
        len(trace["errors"]), len(external), s["media"], yes_no(icon_ok),
        "齐全" if not lacking else "缺 " + "、".join(lacking))
    return ok, measured


def check_M1(page, data, trace):
    total = data["total"]
    points = [((data["cumulative"][k - 1] if k else 0) + median // 2) for k, (_key, _label, median) in enumerate(data["stages"])]
    points.append(total)
    max_dash = max_angle = max_seek = 0.0
    ok = True
    for ms in points:
        seek_err = abs(page.evaluate("ms => window.__probe.freezeAt(ms)", ms) - ms)
        s = read(page)
        p = ms / total
        circumference = 2 * math.pi * s["ring"]["r"]
        dash_err = abs(parse_dash(s["ring"]["dash"]) - circumference * p)
        angle_err = angle_gap(parse_angle(s["ring"]["transform"]), (360 * TURNS * p) % 360)
        max_seek = max(max_seek, seek_err)
        max_dash = max(max_dash, dash_err)
        max_angle = max(max_angle, angle_err)
        ok = ok and seek_err <= TOL_SEEK and dash_err <= TOL_DASH and angle_err <= TOL_ANGLE
    measured = "%d 个定位点（%s ms）：描边最大偏差 %.2f px、朝向最大偏差 %.2f°；定位误差 %.2f ms" % (
        len(points), "/".join(str(ms) for ms in points), max_dash, max_angle, max_seek)
    return ok, measured


def check_M2(page, data, trace):
    total = data["total"]
    parts = []
    ok = True
    for end in data["cumulative"]:
        freeze(page, end)
        s = read(page)
        expected = s["bar"]["trackWidth"] * end / total
        width = s["bar"]["fillWidth"]
        ok = ok and abs(width - expected) <= TOL_FILL
        parts.append("%d ms：实测 %.2f / 期望 %.2f px" % (end, width, expected))
    return ok, "；".join(parts)


def check_M3(page, data, trace):
    total = data["total"]
    s = read(page)
    shown = [int(re.match(r"\s*(\d+)\s*ms", text).group(1)) if re.match(r"\s*(\d+)\s*ms", text) else -1 for text in s["ms"]]
    medians = [median for _key, _label, median in data["stages"]]
    total_text = s["clock"].split("/")[-1].strip()
    durations_ok = shown == medians and total_text == "%.2f s" % (total / 1000)
    readings = []
    percents_ok = True
    for end in data["cumulative"]:
        freeze(page, end)
        got = read(page)["pct"]
        expected = "%d%%" % math.floor(100 * end / total + 0.5)
        percents_ok = percents_ok and got == expected
        readings.append(got)
    # 从末段起点接着播到自然结束
    if data["cumulative"]:
        freeze(page, data["cumulative"][-2] if len(data["cumulative"]) > 1 else 0)
        page.click("#btn-play")
        page.wait_for_function("() => document.querySelector('#panel').dataset.state === 'done'", timeout=WAIT_MS)
        final = read(page)["pct"]
    else:
        final = "未读到"
    ok = durations_ok and percents_ok and final == "100%"
    measured = "耗时标签 %s ms（CSV 中位数 %s）；总时长 %s；阶段结束时刻百分比 %s；自然播完 %s" % (
        "/".join(str(v) for v in shown), "/".join(str(v) for v in medians), total_text,
        "/".join(readings), final)
    return ok, measured


CHECKS = {
    "L1": check_L1, "L2": check_L2, "L3": check_L3,
    "B1": check_B1, "B2": check_B2, "B3": check_B3, "B4": check_B4,
    "M1": check_M1, "M2": check_M2, "M3": check_M3,
}


# ---------- 运行 ----------

def clean_error(text):
    """报错文本压成一行，去掉本机路径，截到 160 字符。"""
    text = " ".join(text.split()).replace(ROOT.as_uri(), "<task>").replace(str(ROOT), "<task>")
    return text[:160]


def run_mode(browser, mode, url, data):
    trace = {"errors": [], "requests": []}
    results = {}
    page = None
    opened = False
    try:
        page = browser.new_page(viewport=VIEWPORT)
        page.set_default_timeout(WAIT_MS)
        page.on("console", lambda m: trace["errors"].append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: trace["errors"].append(str(e)))
        page.on("request", lambda r: trace["requests"].append(r.url))
        page.goto(url, wait_until="load", timeout=GOTO_MS)
        opened = True
        page.wait_for_function("() => window.__probe && window.__probe.frameMs() > 0", timeout=WAIT_MS)
    except Exception as exc:
        reason = "%s（%s）" % ("页面已打开但脚本未就绪" if opened else "页面打开失败", type(exc).__name__)
        if trace["errors"]:
            reason += "；控制台：" + " ｜ ".join(clean_error(e) for e in trace["errors"][:3])
        return {cid: (False, reason) for cid, _ in CRITERIA}
    try:
        for cid in EXEC_ORDER:
            try:
                results[cid] = CHECKS[cid](page, data, trace)
            except Exception as exc:
                results[cid] = (False, "判定过程异常（%s）" % type(exc).__name__)
    finally:
        page.close()
    return results


def report(cid, name, mode, ok, measured):
    tag = "[PASS]" if ok else "[FAIL]"
    where = "（%s）" % mode if mode else ""
    print("%s %s %s%s｜实测：%s" % (tag, cid, name, where, measured))


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    data = load_data()
    print("== 结构断言 ==")
    structural = [
        ("T1", "目录与交付清单", check_T1),
        ("T2", "需求与判据双向覆盖", check_T2),
        ("T3", "来源与授权登记", check_T3),
        ("T4", "选题一致", check_T4),
        ("T5", "输入数据与生成脚本", lambda: check_T5(data)),
    ]
    struct_pass = 0
    for tid, name, fn in structural:
        try:
            ok, measured = fn()
        except Exception as exc:
            ok, measured = False, "判定过程异常（%s）" % type(exc).__name__
        struct_pass += ok
        report(tid, name, "", ok, measured)

    reference_dir = ROOT / "03-reference"
    file_url = (reference_dir / "index.html").as_uri()
    file_base = reference_dir.resolve().as_uri()
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(reference_dir)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    origin = "http://127.0.0.1:%d" % port

    crit_pass = 0
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                for mode, url, is_local in (
                    ("file://", file_url, lambda u: u == file_base or u.startswith(file_base + "/")),
                    ("本地服务", origin + "/", lambda u: u.startswith(origin + "/")),
                ):
                    data["is_local"] = is_local
                    results = run_mode(browser, mode, url, data)
                    print("== 判据 · %s ==" % mode)
                    for cid, name in CRITERIA:
                        ok, measured = results[cid]
                        crit_pass += ok
                        report(cid, name, mode, ok, measured)
            finally:
                browser.close()
    except Exception as exc:
        print("== 判据 · 浏览器 ==")
        print("[FAIL] 浏览器启动失败（%s）" % type(exc).__name__)
    finally:
        server.shutdown()
        server.server_close()

    total_crit = len(CRITERIA) * 2
    all_ok = struct_pass == len(structural) and crit_pass == total_crit
    print("== 汇总 ==")
    print("结构断言 %d 项：PASS %d，FAIL %d" % (len(structural), struct_pass, len(structural) - struct_pass))
    print("判据 %d 条 × 2 种打开方式 = %d 项：PASS %d，FAIL %d" % (
        len(CRITERIA), total_crit, crit_pass, total_crit - crit_pass))
    print("全部通过" if all_ok else "有未通过项")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

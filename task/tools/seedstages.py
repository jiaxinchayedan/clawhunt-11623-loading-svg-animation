#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""seedstages.py —— 用固定种子合成「地图瓦片加载」四个阶段的耗时采样，并产出页面加载的环形脚本。

本脚本不联网、不读任何真实接口，一次写出两个文件：

1. ``02-inputs/load_stages.csv``：4 个阶段 × 3 次采样 = 12 个数据行，字段
   ``stage,label,attempt,ms``。页面按每个阶段三次采样的中位数取驱动时长。
2. ``03-reference/src/ringloader.js``（整份）：顶部的阶段数据，加上环形逻辑
   （取中位数、算时间轴、按进度改描边长度与朝向）。页面用 ``<script>`` 直接加载它。
   环形逻辑是本单自写的代码，作为模板文本放在下面的 ``RING_SOURCE`` 里；
   仓库里没有这个文件时，脚本会从零生成它。

随机数是本文件自带的线性同余序列：

    state = (state × 1103515245 + 12345) mod 2^31，取 state 的高 16 位

不依赖 random 模块的实现细节，任何 Python 3 版本跑出来的结果都一样。

用法（在 task/ 目录下）::

    python tools/seedstages.py            # 写出上面两个文件
    python tools/seedstages.py --check    # 只比对、不写盘：两个文件都与重新生成的内容逐字节一致时退出码 0
"""

import argparse
from pathlib import Path
import statistics
import sys

SEED = 11623
STEP_MS = 10

# (阶段 key, 中文名, 采样下限 ms, 采样上限 ms)，上下限都取得到
STAGES = (
    ("lookup", "检索", 560, 740),
    ("transfer", "传输", 1300, 1600),
    ("decompress", "解压", 900, 1140),
    ("stitch", "拼接", 2100, 2500),
)

# 环形逻辑（自写）。原样写进 src/ringloader.js 的阶段数据之后。
RING_SOURCE = r'''/* 环形加载器：取中位数、算时间轴，按进度改描边长度（strokeDasharray）与朝向（rotate）。 */
(function () {
  'use strict';

  var TURNS = 1.5; // 整段进度里环形一共转 1.5 圈

  function median(samples) {
    var sorted = samples.slice().sort(function (a, b) { return a - b; });
    return sorted[(sorted.length - 1) >> 1];
  }

  var seed = window.RING_STAGE_SEED;
  var stages = seed.stages.map(function (item, index) {
    return Object.freeze({
      index: index,
      key: item.key,
      label: item.label,
      samples: item.samples,
      median: median(item.samples),
    });
  });

  var cumulative = [];
  var total = 0;
  stages.forEach(function (stage) {
    total += stage.median;
    cumulative.push(total);
  });

  // 毫秒落在哪一段：返回第一个「累计时长 > 毫秒」的段；走完全程算最后一段。
  function stageIndexAt(ms) {
    for (var i = 0; i < cumulative.length; i += 1) {
      if (ms < cumulative[i]) return i;
    }
    return stages.length - 1;
  }

  function percentText(p) {
    return Math.round(p * 100) + '%';
  }

  var arc = document.getElementById('ring-arc');
  var rotor = document.getElementById('ring-rot');
  var pctText = document.getElementById('ring-pct');
  var stageText = document.getElementById('ring-stage');
  var cx = arc.cx.baseVal.value;
  var cy = arc.cy.baseVal.value;
  var radius = arc.r.baseVal.value;
  var circumference = 2 * Math.PI * radius;

  // p ∈ [0, 1]：描边长度 = 周长 × p，朝向 = 360° × 圈数 × p。
  function render(p) {
    var length = circumference * p;
    arc.style.strokeDasharray = length.toFixed(2) + ' ' + circumference.toFixed(2);
    rotor.setAttribute('transform', 'rotate(' + (360 * TURNS * p).toFixed(2) + ' ' + cx + ' ' + cy + ')');
    pctText.textContent = percentText(p);
    stageText.textContent = stages[stageIndexAt(p * total)].label;
  }

  window.RingLoader = Object.freeze({
    seed: seed.seed,
    stepMs: seed.stepMs,
    stages: Object.freeze(stages),
    cumulative: Object.freeze(cumulative),
    total: total,
    turns: TURNS,
    radius: radius,
    circumference: circumference,
    stageIndexAt: stageIndexAt,
    percentText: percentText,
    render: render,
  });
})();
'''

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "02-inputs" / "load_stages.csv"
RING_PATH = ROOT / "03-reference" / "src" / "ringloader.js"


def lcg(seed):
    """线性同余序列，逐次产出 state 的高 16 位。"""
    state = seed
    while True:
        state = (state * 1103515245 + 12345) % (1 << 31)
        yield state >> 15


def build_rows(seed=SEED):
    """每个阶段在各自的区间内取三个互不相同的采样值，按采样顺序排列。"""
    rnd = lcg(seed)
    rows = []
    for key, label, low, high in STAGES:
        slots = (high - low) // STEP_MS + 1
        picked = []
        while len(picked) < 3:
            ms = low + STEP_MS * (next(rnd) % slots)
            if ms not in picked:
                picked.append(ms)
        for attempt, ms in enumerate(picked, start=1):
            rows.append({"stage": key, "label": label, "attempt": attempt, "ms": ms})
    return rows


def render_csv(rows):
    lines = ["stage,label,attempt,ms"]
    lines.extend("{stage},{label},{attempt},{ms}".format(**row) for row in rows)
    return "\n".join(lines) + "\n"


def render_ring_js(rows):
    """完整的 src/ringloader.js：文件头、阶段数据、环形逻辑。"""
    by_stage = {}
    for row in rows:
        by_stage.setdefault(row["stage"], []).append(row)
    lines = [
        "/* 地图瓦片加载进度 · 环形加载器。",
        " * 本文件整份由 tools/seedstages.py 生成（种子 %d），请勿手改：" % SEED,
        " * 阶段数据来自脚本的 build_rows()，环形逻辑来自脚本里的 RING_SOURCE。",
        " */",
        "window.RING_STAGE_SEED = Object.freeze({",
        "  seed: %d," % SEED,
        "  stepMs: %d," % STEP_MS,
        "  stages: Object.freeze([",
    ]
    for key, label, _low, _high in STAGES:
        samples = ", ".join(str(row["ms"]) for row in by_stage[key])
        lines.append(
            '    Object.freeze({ key: "%s", label: "%s", samples: Object.freeze([%s]) }),'
            % (key, label, samples)
        )
    lines += ["  ]),", "});", ""]
    return "\n".join(lines) + "\n" + RING_SOURCE


def main(argv=None):
    # 输出固定为 UTF-8 + LF：调用方（check.py）按 UTF-8 读管道，不受本机控制台编码影响。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    parser = argparse.ArgumentParser(description="合成阶段耗时采样，写出 CSV 与 src/ringloader.js")
    parser.add_argument("--check", action="store_true", help="只比对、不写盘")
    args = parser.parse_args(argv)

    rows = build_rows()
    csv_bytes = render_csv(rows).encode("utf-8")
    ring_bytes = render_ring_js(rows).encode("utf-8")

    if args.check:
        same_csv = CSV_PATH.is_file() and CSV_PATH.read_bytes() == csv_bytes
        same_ring = RING_PATH.is_file() and RING_PATH.read_bytes() == ring_bytes
        print("seedstages --check: %s %s" % (
            CSV_PATH.relative_to(ROOT).as_posix(), "一致" if same_csv else "不一致或缺失"))
        print("seedstages --check: %s %s" % (
            RING_PATH.relative_to(ROOT).as_posix(), "一致" if same_ring else "不一致或缺失"))
        ok = same_csv and same_ring
        print("seedstages --check: %s" % ("全部一致" if ok else "有不一致"))
        return 0 if ok else 1

    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    CSV_PATH.write_bytes(csv_bytes)
    RING_PATH.parent.mkdir(parents=True, exist_ok=True)
    RING_PATH.write_bytes(ring_bytes)

    print("seedstages: seed=%d step=%d ms rows=%d" % (SEED, STEP_MS, len(rows)))
    total = 0
    for key, label, _low, _high in STAGES:
        samples = [row["ms"] for row in rows if row["stage"] == key]
        med = int(statistics.median(samples))
        total += med
        print("  %-5s %s 采样 %s 中位数 %d" % (key, label, "/".join(map(str, samples)), med))
    print("  合计中位数 %d ms" % total)
    print("已写出 %s" % CSV_PATH.relative_to(ROOT).as_posix())
    print("已写出 %s" % RING_PATH.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())

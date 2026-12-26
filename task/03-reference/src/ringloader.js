/* 地图瓦片加载进度 · 环形加载器。
 * 本文件整份由 tools/seedstages.py 生成（种子 11623），请勿手改：
 * 阶段数据来自脚本的 build_rows()，环形逻辑来自脚本里的 RING_SOURCE。
 */
window.RING_STAGE_SEED = Object.freeze({
  seed: 11623,
  stepMs: 10,
  stages: Object.freeze([
    Object.freeze({ key: "lookup", label: "检索", samples: Object.freeze([580, 650, 720]) }),
    Object.freeze({ key: "transfer", label: "传输", samples: Object.freeze([1360, 1470, 1420]) }),
    Object.freeze({ key: "decompress", label: "解压", samples: Object.freeze([1030, 1070, 1060]) }),
    Object.freeze({ key: "stitch", label: "拼接", samples: Object.freeze([2330, 2370, 2230]) }),
  ]),
});

/* 环形加载器：取中位数、算时间轴，按进度改描边长度（strokeDasharray）与朝向（rotate）。 */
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

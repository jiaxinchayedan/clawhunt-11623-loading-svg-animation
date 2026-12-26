/* 阶段条：按各阶段中位时长的累计值填充 rect 宽度；悬停阶段段弹提示框。 */
(function () {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var loader = window.RingLoader;

  var WIDTH = 600; // 阶段条总宽（px，viewBox 1:1）
  var TOP = 22; // 条的上沿
  var HEIGHT = 16; // 条高
  var GAP = 2; // 段间分隔宽
  var TIP_LIFT = 6; // 提示框底边离阶段名行顶边的距离（px）

  var wrap = document.getElementById('bar-wrap');
  var svg = document.getElementById('bar');
  var tip = document.getElementById('tip');
  var tipName = document.getElementById('tip-name');
  var tipMs = document.getElementById('tip-ms');
  var tipSamples = document.getElementById('tip-samples');

  function node(name, attrs, parent) {
    var el = document.createElementNS(SVG_NS, name);
    Object.keys(attrs).forEach(function (attr) { el.setAttribute(attr, attrs[attr]); });
    parent.appendChild(el);
    return el;
  }

  // 第 i 段右边界（也是第 i+1 段左边界）的 x：总宽 × 前 i+1 段中位时长占比。
  function edge(i) {
    return WIDTH * loader.cumulative[i] / loader.total;
  }

  var defs = node('defs', {}, svg);
  var clip = node('clipPath', { id: 'bar-clip' }, defs);
  node('rect', { x: 0, y: TOP, width: WIDTH, height: HEIGHT, rx: HEIGHT / 2 }, clip);

  var segments = loader.stages.map(function (stage, i) {
    var x0 = i ? edge(i - 1) : 0;
    var x1 = edge(i);
    var name = node('text', { 'class': 'seg-name', x: (x0 + 1).toFixed(2), y: 13 }, svg);
    name.textContent = stage.label;
    var ms = node('text', { 'class': 'seg-ms', x: (x0 + 1).toFixed(2), y: 56 }, svg);
    ms.textContent = stage.median + ' ms';
    return { stage: stage, x0: x0, x1: x1, name: name, ms: ms, hit: null };
  });

  node('rect', { id: 'bar-track', 'class': 'bar-track', x: 0, y: TOP, width: WIDTH, height: HEIGHT, rx: HEIGHT / 2 }, svg);
  var fill = node('rect', {
    id: 'bar-fill', 'class': 'bar-fill', x: 0, y: TOP, width: 0, height: HEIGHT, 'clip-path': 'url(#bar-clip)',
  }, svg);

  // 段间分隔画在填充之上；悬停用的透明矩形画在最上层。
  segments.slice(0, -1).forEach(function (seg) {
    node('rect', { 'class': 'bar-gap', x: (seg.x1 - GAP / 2).toFixed(2), y: TOP, width: GAP, height: HEIGHT }, svg);
  });
  segments.forEach(function (seg) {
    seg.hit = node('rect', {
      id: 'seg-' + seg.stage.key,
      'class': 'seg-hit',
      'data-key': seg.stage.key,
      x: seg.x0.toFixed(2),
      y: TOP - 4,
      width: (seg.x1 - seg.x0).toFixed(2),
      height: HEIGHT + 8,
      tabindex: 0,
      role: 'img',
      'aria-label': seg.stage.label + '，中位耗时 ' + seg.stage.median + ' 毫秒',
    }, svg);
  });

  // p ∈ [0, 1]：已填宽度 = 总宽 × p（p 本身就是累计中位时长占比）。
  function render(p) {
    fill.setAttribute('width', (WIDTH * p).toFixed(2));
    var index = loader.stageIndexAt(p * loader.total);
    var finished = p >= 1;
    segments.forEach(function (seg, i) {
      var state = finished || i < index ? 'done' : (i === index ? 'active' : 'todo');
      seg.hit.setAttribute('data-state', state);
      seg.name.setAttribute('data-state', state);
      seg.ms.setAttribute('data-state', state);
    });
  }

  var tipAnim = null;

  function showTip(seg) {
    tipName.textContent = seg.stage.label;
    tipMs.textContent = '中位耗时 ' + seg.stage.median + ' ms';
    tipSamples.textContent = '三次采样 ' + seg.stage.samples.join(' / ') + ' ms';
    tip.hidden = false;
    var wrapBox = wrap.getBoundingClientRect();
    var segBox = seg.hit.getBoundingClientRect();
    var tipBox = tip.getBoundingClientRect();
    var center = segBox.left + segBox.width / 2 - wrapBox.left;
    var left = Math.min(Math.max(center - tipBox.width / 2, 0), wrapBox.width - tipBox.width);
    tip.style.left = left.toFixed(1) + 'px';
    tip.style.top = (-TIP_LIFT - tipBox.height).toFixed(1) + 'px';
    tip.style.setProperty('--caret', (center - left).toFixed(1) + 'px');
    seg.hit.setAttribute('aria-describedby', 'tip');
    if (tipAnim) tipAnim.cancel();
    tipAnim = tip.animate(
      [{ opacity: 0, transform: 'translateY(6px)' }, { opacity: 1, transform: 'translateY(0)' }],
      { duration: 140, easing: 'cubic-bezier(.2,.8,.2,1)', fill: 'forwards' }
    );
  }

  function hideTip(seg) {
    if (tipAnim) {
      tipAnim.cancel();
      tipAnim = null;
    }
    tip.hidden = true;
    if (seg) seg.hit.removeAttribute('aria-describedby');
  }

  segments.forEach(function (seg) {
    seg.hit.addEventListener('pointerenter', function () { showTip(seg); });
    seg.hit.addEventListener('pointerleave', function () { hideTip(seg); });
    seg.hit.addEventListener('focus', function () { showTip(seg); });
    seg.hit.addEventListener('blur', function () { hideTip(seg); });
  });

  window.StageBar = Object.freeze({
    width: WIDTH,
    top: TOP,
    height: HEIGHT,
    segments: Object.freeze(segments),
    render: render,
  });
})();

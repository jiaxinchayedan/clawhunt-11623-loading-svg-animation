/* 主时间轴与冻结帧：Web Animations API 驱动进度 --p，播放与暂停把动画冻结在当前帧。 */
(function () {
  'use strict';

  var loader = window.RingLoader;
  var bar = window.StageBar;
  var total = loader.total;

  var panel = document.getElementById('panel');
  var chip = document.getElementById('chip');
  var clock = document.getElementById('clock');
  var now = document.getElementById('now');
  var btnPlay = document.getElementById('btn-play');
  var btnPause = document.getElementById('btn-pause');

  // 把 --p 注册成 <number>，Web Animations API 才能把它从 0 线性插值到 1。
  var registered = typeof CSS !== 'undefined' && typeof CSS.registerProperty === 'function';
  if (registered) {
    CSS.registerProperty({ name: '--p', syntax: '<number>', inherits: true, initialValue: '0' });
  }

  // 整页只有这一个 Animation：时长 = 四段中位时长之和。
  var master = panel.animate({ '--p': [0, 1] }, { duration: total, easing: 'linear', fill: 'both' });

  function clamp01(v) {
    return v < 0 ? 0 : (v > 1 ? 1 : v);
  }

  // 进度取自 --p 的计算值（也就是动画的当前帧）；浏览器不支持注册自定义属性时退回 currentTime。
  function progress() {
    if (registered) {
      var value = parseFloat(getComputedStyle(panel).getPropertyValue('--p'));
      if (isFinite(value)) return clamp01(value);
    }
    return clamp01((master.currentTime || 0) / total);
  }

  function seconds(ms) {
    return (ms / 1000).toFixed(2) + ' s';
  }

  function setState(state) {
    panel.setAttribute('data-state', state);
    chip.textContent = state === 'playing' ? '播放中' : (state === 'paused' ? '已暂停' : '已完成');
    btnPlay.setAttribute('aria-pressed', String(state === 'playing'));
    btnPause.setAttribute('aria-pressed', String(state === 'paused'));
  }

  var lastP = -1;

  function render(force) {
    var p = progress();
    if (!force && p === lastP) return;
    lastP = p;
    var ms = p * total;
    loader.render(p);
    bar.render(p);
    clock.textContent = seconds(ms) + ' / ' + seconds(total);
    now.textContent = '当前：' + loader.stages[loader.stageIndexAt(ms)].label;
  }

  // 播放：从当前帧接着走；已经播完时先回到起点再重播。
  function play() {
    if (master.playState === 'finished') master.currentTime = 0;
    master.play();
    setState('playing');
    render(true);
  }

  // 暂停：把动画冻结在当前帧。
  function pause() {
    master.pause();
    // 停下的时刻再显式写回一次：--p 的动画值要到下一帧才刷新，写回后当前帧立即生效。
    var at = master.currentTime;
    if (at !== null) master.currentTime = at;
    setState('paused');
    render(true);
  }

  btnPlay.addEventListener('click', play);
  btnPause.addEventListener('click', pause);
  master.addEventListener('finish', function () {
    setState('done');
    render(true);
  });

  function tick() {
    render(false);
    requestAnimationFrame(tick);
  }

  setState('playing');
  render(true);
  requestAnimationFrame(tick);

  // 只给判定脚本用的定位接口：把时间轴停在指定毫秒并立即渲染这一帧。页面按钮不调用它。
  window.__probe = Object.freeze({
    freezeAt: function (ms) {
      var target = Math.min(Math.max(Number(ms) || 0, 0), total);
      master.pause();
      master.currentTime = target;
      setState('paused');
      render(true);
      return master.currentTime;
    },
    frameMs: function () {
      return lastP * total; // 屏幕上这一帧对应的时间轴毫秒
    },
    timelineMs: function () {
      return master.currentTime; // 动画自身的当前时间
    },
  });
})();

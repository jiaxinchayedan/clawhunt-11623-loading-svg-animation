# 参考成品 · 地图瓦片加载进度加载动画

零构建、零外链的原生脚本 + SVG 页面：环形描边随进度伸缩并旋转，四段阶段条逐段填满，播放与暂停冻结当前帧，悬停阶段段弹提示框。

## 启动

- 方式一：双击 `index.html`，用浏览器直接打开（file://）。
- 方式二：在 `task/` 目录下执行 `python -m http.server 4173 --directory 03-reference`，然后打开 `http://127.0.0.1:4173/`。

两种方式都不需要联网，也不需要安装任何前端依赖。

## 判定

在 `task/` 目录下执行：

```
python 04-rubric/check.py
```

需要 Python 3 与 Playwright 的 Chromium（`pip install playwright`，再 `playwright install chromium`）。脚本自己挑空闲端口起本地服务，两种打开方式各跑一遍全部判据；全部通过时退出码 0。输出是 UTF-8。

## 文件

| 文件 | 内容 |
|---|---|
| `index.html` | 页面骨架：环形 SVG、阶段条容器、提示框、两个按钮 |
| `assets/style.css` | 版式、配色、字号 |
| `src/ringloader.js` | 整份由 `tools/seedstages.py` 生成：阶段数据（key、中文名、三次采样）与环形逻辑（取中位数、算时间轴、按进度改 `strokeDasharray` 与 `rotate`） |
| `src/stagebar.js` | 阶段条：按中位时长占比分段，填充 `rect` 的宽度随进度增长；悬停提示 |
| `src/pauseframe.js` | 主时间轴（Web Animations API）、播放与暂停、读数刷新、判定用定位接口 |

`src/ringloader.js` 不要手改：要改阶段数据或环形逻辑，就改 `tools/seedstages.py` 再运行它；仓库里没有这个文件时脚本会从零生成。`python tools/seedstages.py --check` 只比对、不写盘，两个文件都与重新生成的内容逐字节一致时退出码 0。

改 `tools/seedstages.py` 里的 `RING_SOURCE` 之后必须重跑 `python 04-rubric/check.py`：模板是 Python 原始字符串，脚本自己不检查其中的 JavaScript 语法。

## 机制

- 每个阶段的驱动时长取三次采样的中位数，四段之和 5460 ms 是整条时间轴的时长。
- 整页只有一个 `Animation`：`panel.animate({'--p': [0, 1]}, {duration: 5460, easing: 'linear', fill: 'both'})`。`--p` 注册为 `<number>`，每帧读它的计算值作为进度。
- 「暂停」调 `master.pause()`，进度停在当前帧；「播放」调 `master.play()`，从当前帧接着走，播完后再点会从头重播。
- 环形：描边长度 = 周长 × 进度，朝向 = 540° × 进度。阶段条：已填宽度 = 600 × 进度。百分比 = 四舍五入（100 × 进度）。
- 浏览器不支持注册自定义属性时，进度退回读 `master.currentTime`。
- 四个阶段段可以用 Tab 键聚焦，聚焦时同样弹出提示框（合同只要求鼠标悬停，这是额外的键盘可达性）。

## 判定用定位接口

`window.__probe.freezeAt(ms)` 把时间轴停在指定毫秒并立即渲染这一帧，返回停下的毫秒数；`window.__probe.frameMs()` 返回屏幕上这一帧对应的时间轴毫秒数；`window.__probe.timelineMs()` 返回动画自身的 `currentTime`。这个接口只给 `check.py` 用，页面上的「播放」「暂停」按钮不调用它。

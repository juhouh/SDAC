# 可运行交互骨架

> **何时读**：需要**可操作**地演示原理、流程或参数变化（`knowledge-artifact-spec.md` 的 A2–A4 档）。
> **与既有规范的分工**：

| 已有 reference | 管什么 | 本文件的位置 |
|:--|:--|:--|
| `knowledge-artifact-spec.md` §2 | 动画强度 A0–A4 的分级与适用 | 本文件给**A2–A4 的可抄骨架** |
| `explainer-interaction-patterns.md` | 状态机与高亮的行为规范、尺寸与可达性 | 本文件给**HTML 结构与最小脚本**，行为细节仍以它为准 |
| `interaction-design-theory.md` | 交互设计原理 | 本文件给**实现**，不讲原理 |

**为什么需要本文件**：`templates/*.jsx` 未随包分发，条文只说"用 inline CSS + vanilla JS"，每次重新发明导致质量不稳。以下四个骨架是**可直接粘贴**的最小实现，改内容不改结构。

---

## 0. 共性契约（四个骨架都适用）

| 契约 | 要求 | 标记 |
|:--|:--|:--|
| **状态说明** | 每次状态变化必须有文字说明"现在是什么状态、为什么" | `data-anim-explain` |
| **播放控制** | 至少提供 上一 / 下一 / 重置 三件；单一状态类型可省 上一 | `data-prev` `data-next` `data-reset` |
| **降级** | `prefers-reduced-motion` 下取消过渡，但**保留步进能力**（信息量不减） | 媒体查询 |
| **主模块唯一** | 整页只允许一个 `data-primary`，必须是承载核心解释的那个 | `data-primary` |
| **无障碍** | 每个控件有 `aria-label`；状态说明区用 `aria-live="polite"` | — |

**状态说明的写法**：写「状态 + 原因」，不写「现象 + 感叹」。
- 合格：「第 2 步：梯度为负，参数向正方向更新，因为负梯度指向函数下降方向。」
- 不合格：「看！它动了！」

---

## 1. 通用最小脚本（四个骨架共用，约 35 行）

粘一次即可，不用为每个骨架重写。

```html
<script>
(function () {
  document.querySelectorAll('[data-anim]').forEach(function (root) {
    var steps = Array.prototype.slice.call(root.querySelectorAll('[data-step]'));
    if (!steps.length) return;
    var i = 0;
    var explain = root.querySelector('[data-anim-explain]');
    var idx = root.querySelector('.anim-idx');

    function render() {
      steps.forEach(function (el, k) { el.classList.toggle('on', k === i); });
      if (idx) idx.textContent = (i + 1) + ' / ' + steps.length;
      if (explain) explain.textContent = steps[i].dataset.explain || '';
    }
    function go(d) {
      i = Math.min(steps.length - 1, Math.max(0, i + d));
      render();
    }
    root.querySelectorAll('[data-prev]').forEach(function (b) {
      b.addEventListener('click', function () { go(-1); });
    });
    root.querySelectorAll('[data-next]').forEach(function (b) {
      b.addEventListener('click', function () { go(1); });
    });
    root.querySelectorAll('[data-reset]').forEach(function (b) {
      b.addEventListener('click', function () { i = 0; render(); });
    });
    steps.forEach(function (el, k) {
      el.addEventListener('click', function () {
        if (el.dataset.step !== undefined) { i = k; render(); }
      });
    });
    render();
  });
})();
</script>
```

```css
.anim [data-step] { display: none; }
.anim [data-step].on { display: block; }
.anim .ctrl { display: flex; gap: 8px; align-items: center; }
.anim button { min-height: 40px; min-width: 64px; }
@media (prefers-reduced-motion: reduce) {
  .anim *, .anim *::before, .anim *::after {
    transition: none !important; animation: none !important;
  }
}
```

---

## 2. B1 步进器（`data-anim="stepper"`）

**用途**：有确定顺序的过程（算法迭代、反应步骤、协议握手）。
**承载**：每一步的中间状态与判断依据。

```html
<figure class="anim" data-anim="stepper" data-primary>
  <div class="stage">
    <div data-step data-explain="第 1 步：初始化参数 w₀=3，此时梯度为 6，方向为正。">
      <svg viewBox="0 0 480 140" role="img" aria-label="起始点位于极小值右侧">
        <path d="M20 120 Q240 10 460 120" fill="none" stroke="#5F5E5A" stroke-width="1.5"/>
        <circle cx="380" cy="52" r="5" fill="#A32D2D"/>
        <text x="392" y="52" font-size="12" fill="#2C2C2A" dominant-baseline="central">w₀</text>
      </svg>
    </div>
    <div data-step data-explain="第 2 步：沿负梯度移动，w₁=1.8，损失从 9.0 降到 3.2。">
      <svg viewBox="0 0 480 140" role="img" aria-label="向右下方移动到更低点">
        <path d="M20 120 Q240 10 460 120" fill="none" stroke="#5F5E5A" stroke-width="1.5"/>
        <circle cx="380" cy="52" r="5" fill="#B4B2A9"/>
        <circle cx="300" cy="84" r="5" fill="#A32D2D"/>
        <path d="M378 56 L306 82" fill="none" stroke="#185FA5" stroke-width="1.5" marker-end="url(#ar)"/>
        <text x="312" y="84" font-size="12" fill="#2C2C2A">w₁</text>
      </svg>
    </div>
    <div data-step data-explain="第 3 步：梯度趋近 0，w₃=0.2，与极小值距离小于 0.05，判定收敛。">
      <svg viewBox="0 0 480 140" role="img" aria-label="收敛到极小值附近">
        <path d="M20 120 Q240 10 460 120" fill="none" stroke="#5F5E5A" stroke-width="1.5"/>
        <circle cx="240" cy="65" r="6" fill="#0F6E56"/>
        <text x="252" y="65" font-size="12" fill="#2C2C2A">w*</text>
      </svg>
    </div>
  </div>
  <div class="ctrl">
    <button data-prev aria-label="上一步">上一步</button>
    <span class="anim-idx" aria-live="polite"></span>
    <button data-next aria-label="下一步">下一步</button>
    <button data-reset aria-label="重置到第一步">重置</button>
  </div>
  <p class="explain" data-anim-explain aria-live="polite"></p>
  <figcaption>图 1 ｜ 梯度下降的三次迭代：步长固定时，参数沿负梯度方向单调靠近极小值。</figcaption>
</figure>
```

**要点**：每步的 `data-explain` 必须包含**数值变化**，不能只说"变小了"。

---

## 3. B2 状态机（`data-anim="statemachine"`）

**用途**：状态有限且转移有条件（订单状态、协议状态、细胞周期）。

```html
<figure class="anim" data-anim="statemachine">
  <div data-step data-explain="初始态：未提交。此时只有「提交」一条合法转移。">
    <p class="badge" data-state="draft">未提交</p>
  </div>
  <div data-step data-explain="转移：提交 → 待审。触发条件是必填项齐全，缺少则停留在未提交。">
    <p class="badge" data-state="pending">待审</p>
  </div>
  <div data-step data-explain="转移：待审 → 已通过 / 已驳回。驳回后回到未提交，但保留上次意见。">
    <p class="badge" data-state="done">已通过</p>
    <p class="badge" data-state="rejected">已驳回</p>
  </div>
  <div class="ctrl">
    <button data-prev aria-label="上一个状态">上一状态</button>
    <span class="anim-idx" aria-live="polite"></span>
    <button data-next aria-label="下一个状态">下一状态</button>
    <button data-reset aria-label="重置">重置</button>
  </div>
  <p class="explain" data-anim-explain aria-live="polite"></p>
</figure>
```

**要点**：每次转移必须写出**触发条件**，没有条件的箭头等于没画。

---

## 4. B3 参数按钮组（`data-anim="param"`）

**用途**：演示"改变一个变量，结果怎么随之变化"（A3 可控仿真）。
**关键**：**用 ± 按钮组代替滑块**。宿主环境禁止 `input/textarea/select` 时（如教学载体）滑块会被判为违规控件，而 ± 按钮同样能表达连续调节，且可键盘操作。

```html
<figure class="anim" data-anim="param" data-primary>
  <div data-step data-explain="学习率 0.01：每步更新幅度小，200 轮后仍未收敛。">
    <svg viewBox="0 0 480 160" role="img" aria-label="学习率 0.01 时的收敛曲线，下降缓慢">
      <path d="M40 140 L40 20 M40 140 L460 140" fill="none" stroke="#888780" stroke-width="1"/>
      <path d="M40 40 Q200 130 460 132" fill="none" stroke="#185FA5" stroke-width="2"/>
      <text x="44" y="16" font-size="12" fill="#444441">损失 / 无量纲</text>
      <text x="400" y="156" font-size="12" fill="#444441">轮次 / 轮</text>
    </svg>
  </div>
  <div data-step data-explain="学习率 0.1：60 轮左右收敛，是当前目标函数的稳定区间上限。">
    <svg viewBox="0 0 480 160" role="img" aria-label="学习率 0.1 时的收敛曲线，快速下降到平台">
      <path d="M40 140 L40 20 M40 140 L460 140" fill="none" stroke="#888780" stroke-width="1"/>
      <path d="M40 40 Q120 130 200 131 L460 131" fill="none" stroke="#0F6E56" stroke-width="2"/>
      <text x="44" y="16" font-size="12" fill="#444441">损失 / 无量纲</text>
      <text x="400" y="156" font-size="12" fill="#444441">轮次 / 轮</text>
    </svg>
  </div>
  <div data-step data-explain="学习率 1.2：超过 2/L≈1.0 的稳定上限，损失震荡发散，数值溢出。">
    <svg viewBox="0 0 480 160" role="img" aria-label="学习率 1.2 时损失震荡并上升">
      <path d="M40 140 L40 20 M40 140 L460 140" fill="none" stroke="#888780" stroke-width="1"/>
      <path d="M40 100 L110 40 L180 120 L250 30 L320 135 L390 22 L460 140"
            fill="none" stroke="#A32D2D" stroke-width="2"/>
      <text x="44" y="16" font-size="12" fill="#444441">损失 / 无量纲</text>
      <text x="400" y="156" font-size="12" fill="#444441">轮次 / 轮</text>
    </svg>
  </div>
  <div class="ctrl">
    <button data-prev aria-label="减小参数">− 学习率</button>
    <span class="anim-idx" aria-live="polite"></span>
    <button data-next aria-label="增大参数">+ 学习率</button>
    <button data-reset aria-label="重置参数">重置</button>
  </div>
  <p class="explain" data-anim-explain aria-live="polite"></p>
  <figcaption>图 2 ｜ 学习率与收敛行为：超过 2/L 后损失震荡发散，0.1 附近最平稳。</figcaption>
</figure>
```

**要点**：
- 每个取值档位都要给出**具体数值**与**该数值下的结论**，不能只有"大 / 中 / 小"。
- 档位 3–5 个为宜；超过 5 个改用连续滑块（仅当宿主允许表单控件）。
- 必须有一个档位展示**失败形态**（发散 / 溢出），否则读者不知道边界在哪。

---

## 5. B4 路径高亮（`data-anim="path"`）

**用途**：在已有网络 / 结构图中逐段讲解某条路径（数据流、依赖链、调用链）。

```html
<figure class="anim" data-anim="path">
  <div data-step data-explain="第 1 段：客户端发起请求，经网关转发，此时后端尚未收到。">
    <svg viewBox="0 0 480 120" role="img" aria-label="客户端到网关的高亮路径">
      <rect x="20" y="40" width="96" height="40" rx="6" fill="#E6F1FB" stroke="#185FA5" stroke-width="0.5"/>
      <rect x="180" y="40" width="96" height="40" rx="6" fill="#F1EFE8" stroke="#888780" stroke-width="0.5"/>
      <rect x="340" y="40" width="96" height="40" rx="6" fill="#F1EFE8" stroke="#888780" stroke-width="0.5"/>
      <text x="68" y="60" font-size="12" text-anchor="middle" dominant-baseline="central" fill="#0C447C">客户端</text>
      <text x="228" y="60" font-size="12" text-anchor="middle" dominant-baseline="central" fill="#444441">网关</text>
      <text x="388" y="60" font-size="12" text-anchor="middle" dominant-baseline="central" fill="#444441">服务端</text>
      <path d="M116 60 L180 60" fill="none" stroke="#A32D2D" stroke-width="2"/>
    </svg>
  </div>
  <div data-step data-explain="第 2 段：网关完成鉴权后转发到服务端，携带用户标识。">
    <svg viewBox="0 0 480 120" role="img" aria-label="网关到服务端的高亮路径">
      <rect x="20" y="40" width="96" height="40" rx="6" fill="#F1EFE8" stroke="#888780" stroke-width="0.5"/>
      <rect x="180" y="40" width="96" height="40" rx="6" fill="#E6F1FB" stroke="#185FA5" stroke-width="0.5"/>
      <rect x="340" y="40" width="96" height="40" rx="6" fill="#F1EFE8" stroke="#888780" stroke-width="0.5"/>
      <text x="68" y="60" font-size="12" text-anchor="middle" dominant-baseline="central" fill="#444441">客户端</text>
      <text x="228" y="60" font-size="12" text-anchor="middle" dominant-baseline="central" fill="#0C447C">网关</text>
      <text x="388" y="60" font-size="12" text-anchor="middle" dominant-baseline="central" fill="#444441">服务端</text>
      <path d="M276 60 L340 60" fill="none" stroke="#A32D2D" stroke-width="2"/>
    </svg>
  </div>
  <div class="ctrl">
    <button data-prev aria-label="上一段">上一段</button>
    <span class="anim-idx" aria-live="polite"></span>
    <button data-next aria-label="下一段">下一段</button>
    <button data-reset aria-label="重置">重置</button>
  </div>
  <p class="explain" data-anim-explain aria-live="polite"></p>
</figure>
```

**要点**：高亮靠**颜色 + 线宽**双重编码，不只靠颜色（见 `figure-selection.md` §7）。未高亮部分不要隐藏——保留全局上下文，否则读者不知道这段在整体中的位置。

---

## 6. 选择哪个骨架

| 内容特征 | 骨架 |
|:--|:--|
| 有确定顺序、每步状态可描述 | B1 步进器 |
| 状态有限、转移有触发条件 | B2 状态机 |
| 一个变量连续变化、结果随之改变 | B3 参数按钮组 |
| 已有结构 / 网络，需逐段讲某条路径 | B4 路径高亮 |
| 只是"它长什么样" | **不用动效**——用示意图（`figure-selection.md`） |

---

## 7. 禁止清单

| 禁止 | 理由 |
|:--|:--|
| 装饰性动效（无信息位移） | 增加认知负荷、无信息增益 |
| 自动播放且不可暂停 | 读者无法在关键帧停留 |
| 无状态说明的动画 | 看到变化但不知道为什么，等于没讲 |
| 一个页面多个 `data-primary` | 注意力被分散，核心解释不突出 |
| 用 `input[type=range]` / `select` 做调节（宿主禁表单控件时） | 会被判为违规控件；改用 B3 的 ± 按钮组 |
| 依赖外部库（GSAP / D3 / anime.js） | 单文件交付、离线可用是硬约束 |

---

## 8. 自检

- [ ] 每个 `[data-anim]` 内有 `data-anim-explain`，且说明是「状态 + 原因」
- [ ] 每个 `[data-anim]` 内有 `data-reset`
- [ ] 步进类有 `data-prev` 与 `data-next`
- [ ] 整页只有一个 `data-primary`，且它就是承载核心解释的那个
- [ ] 有 `prefers-reduced-motion` 媒体查询覆盖所有动效
- [ ] 无外部依赖、无装饰性动效、无自动播放不可控
- [ ] 宿主禁表单控件时，调节类交互已改为按钮组

> 机械可判项见 `scripts/check_presentation.py`；「状态说明是否真的解释了原因」「主模块是否承载核心解释」必须人判。

/* 白星 · 她的样子（状态 → 34 张立绘）
   ← 从 index.html 拆出来的一块：**表格、选图规则、交叉淡入、视差、图鉴页**都在这里。

   ★ 想加图 / 改规则，只动本文件里的 PORTRAITS / PORTRAIT_RULES 两张表。
   ★ 外面只通过下面这几个口子跟它打交道：
        refreshPortrait()        —— 状态变了，重新选一张（幂等，重复调用无害）
        setPortraitEvent(ev)     —— 这一轮的事件（传 null = 清空）
        patchPortraitEvent(ev)   —— 有事件才覆盖，没事件保留上一轮的
        greetBriefly(ms)         —— 刚打开那几秒"她看见你了"
*/
import { $ } from "./dom.js";

/* 预览钩子（给我自己截图用的）：`?hour=18.5` 把钟表和立绘钉在某个时刻，
   免得为了看一眼深夜得等到半夜。不传就用真实时间。 */
const _HOUR = (() => {
  const raw = new URLSearchParams(location.search).get("hour");
  const n = raw === null ? NaN : parseFloat(raw);
  return Number.isFinite(n) ? ((n % 24) + 24) % 24 : null;
})();/* ── 她的样子：状态 → 图 ──────────────────────────
   ★★ 两张表管到底。想加图**只动这两张**，别处一个字不用改：
        PORTRAITS       —— 有哪些图（原图中文名 `cn` ←→ 文件名 `slug`）
        PORTRAIT_RULES  —— 什么时候用哪张（**顺序即优先级**，第一条命中的胜出）
   加一张图：① 原图（**中文名.png**）丢进 `source-assets/人物图/`
             ② 这儿 PORTRAITS 加一行  ③ 想让它出现，在 PORTRAIT_RULES 的某条里塞进 slugs
             ④ 跑 `python gen_portraits.py` 转 480x640 的 WebP 进 static/portraits/
   ★ 哪张什么时候出现看不清？地址后面加 `?portraits=1` —— 图鉴页，全铺开对一遍。
   ★ **同一个状态有几张图就都塞进同一条 slugs**（比如害羞有 3 张）——
     规则命中时在这些图里**随机挑一张**（每 3 分钟重掷）。别一张用一张晾着。
   ⚠️ 现在只有「惊讶 / 惊讶站起」两张挂不上：**没有一个"惊讶"的事件**可用
      （自评事件只有 user_low / warmth_received / mentioned_other / nothing）。
      想让它们出现，得先给 appraise.py 加一个事件。
   ★ `cn` 必须跟 `人物图\` 里的文件名**一字不差** —— gen_portraits.py 靠它对表。 */
const PORTRAITS = [
  // 平常
  { slug: "base1",        cn: "基础状态1" },
  { slug: "base2",        cn: "基础状态2" },
  { slug: "calm",         cn: "平静" },
  { slug: "smile",        cn: "微笑" },
  // 她手上的事（画画 / 看书）
  { slug: "paint",        cn: "画画" },
  { slug: "calm-read",    cn: "平静看书" },
  { slug: "read",         cn: "认真看书" },
  { slug: "earnest",      cn: "认真" },
  { slug: "study",        cn: "学习" },
  // 生活（慢轴要用的）
  { slug: "coffee",       cn: "闲暇喝咖啡" },
  { slug: "gaze-out",     cn: "侧身望向窗外" },
  { slug: "sleep",        cn: "闭眼睡觉" },
  { slug: "sleepy",       cn: "困倦" },
  { slug: "sleepy-chin",  cn: "困倦撑脸" },
  // 看见你
  { slug: "greet",        cn: "打招呼" },
  { slug: "happy-wave",   cn: "开心挥手" },
  { slug: "happy-look",   cn: "开心的看过来" },
  { slug: "lean-in",      cn: "探身看过来" },
  { slug: "peek",         cn: "偷偷看你" },
  // 高兴 / 暖
  { slug: "happy",        cn: "开心" },
  { slug: "warm",         cn: "内心温暖" },
  { slug: "relieved",     cn: "欣慰的看过来" },
  // 羞
  { slug: "shy",          cn: "害羞1" },
  { slug: "shy-2",        cn: "害羞2" },
  { slug: "shy-down",     cn: "害羞低头" },
  // 不好的
  { slug: "sad",          cn: "内心悲伤" },
  { slug: "worry",        cn: "担心" },
  // 疑问 / 吃惊
  { slug: "puzzled",      cn: "疑惑" },
  { slug: "puzzled-tilt", cn: "疑惑侧头" },
  { slug: "surprise",     cn: "惊讶" },
  { slug: "surprise-up",  cn: "惊讶站起" },
  // 说话当下
  { slug: "think",        cn: "认真思考" },
  { slug: "hush",         cn: "嘘，安静点" },
  { slug: "listen",       cn: "认真倾听" },
];
const PORTRAIT_KEYS = PORTRAITS.map((p) => p.slug);

/* ── 什么时候穿哪件 ────────────────────────────────
   ★ 分两条轴，**快轴压慢轴**：
     快轴 = 这一轮正在发生的事（停顿 / 她组织语言 / 你带来的事件 / 心情档）
     慢轴 = **她自己一个人的样子** —— 出处 life.md 第 2 节「她的一天」。
            这一条**跟对话无关**：你不说话，她也在过日子，不是站在那儿不动。
   ★ 一条规则给**多个 slug** 时，按一个慢节拍（DAY_CYCLE_MS）在里头轮 ——
     同一件事的不同瞬间，于是她会换姿势，像个活人而不是雕塑。
     ⚠️ 节拍必须慢：快了就成了幻灯片。而且你一发消息快轴立刻接管（她"抬头看你"），
        所以轮换你多半根本看不见，只会在"回过神"时发现她姿势变了。
   ★ `hit` 只读上下文（`portraitCtx()`），不碰 DOM —— 所以 `?portraits=1` 那页
     能**离线把每条规则跑一遍**，算清楚每张图归哪条管。 */
const DAY_CYCLE_MS = 3 * 60 * 1000;      // 慢轴的"换姿势"节拍，也是重掷随机的节拍
const PORTRAIT_RULES = [
  // ── 快轴：这一轮正在发生的事（顺序即优先级）──
  { why: "她说到一半停住了",   slugs: ["hush"],  hit: (c) => c.pausing },
  { why: "她正在组织语言",     slugs: ["think"], hit: (c) => c.turnActive },
  // 刚打开那几秒 = 她抬头看见你：挥手 / 看过来 / 探身 / 偷瞄，说的都是这一件事
  { why: "刚打开，她看见你了",
    slugs: ["greet", "happy-wave", "happy-look", "lean-in", "peek"], hit: (c) => c.greet },
  { why: "你状态不好",         slugs: ["worry", "listen"],            hit: (c) => c.event === "user_low" },
  // ★ 被暖到有三张"羞"、还有"开心" —— 全塞进来，随机挑
  { why: "被暖到",
    slugs: ["shy", "shy-2", "shy-down", "happy"],                     hit: (c) => c.event === "warmth_received" },
  { why: "你提到了别人",       slugs: ["puzzled", "puzzled-tilt"],    hit: (c) => c.event === "mentioned_other" },
  { why: "心情偏暖",           slugs: ["warm", "relieved", "smile"],  hit: (c) => c.band === "暖" },
  { why: "心情偏低",           slugs: ["sad"],                        hit: (c) => c.band === "低" },
  // ── 慢轴：她一个人的时候（life.md 第 2 节作息表）──
  { why: "睡了",
    slugs: ["sleep", "sleepy-chin", "sleepy"],          hit: (c) => c.hour >= 23 || c.hour < 6.5 },
  { why: "上午，画画 / 看书",
    slugs: ["paint", "calm-read", "read"],              hit: (c) => c.hour >= 6.5 && c.hour < 12 },
  { why: "下午，手边的事",
    slugs: ["study", "coffee", "gaze-out"],             hit: (c) => c.hour >= 12 && c.hour < 18 },
  { why: "灯下翻书",
    slugs: ["read", "earnest", "calm"],                 hit: (c) => c.hour >= 18 && c.hour < 23 },
  // ── 兜底 ──
  { why: "平常",               slugs: ["base1", "base2"], hit: () => true },
];

let _pfKey = null;          // 当前挂的是哪张
let _pfEvent = null;        // 这一轮的事件（user_low / warmth_received / …）
let _pfGreetUntil = 0;      // 刚打开那几秒：她跟你打招呼
let _pfPin = null;          // ?portraits=1 里点住的那张（只看不改，调试用）

/* 此刻几点 —— `?hour=` 是给我截图用的预览口子（钉住某个时刻） */
function currentHour() {
  if (_HOUR !== null) return _HOUR;
  const d = new Date();
  return d.getHours() + d.getMinutes() / 60;
}
/* 她现在的"处境" —— 规则只认这个，不认 DOM，所以离线也能算 */
function portraitCtx() {
  return {
    pausing: document.body.classList.contains("pausing"),
    turnActive: document.body.classList.contains("turn-active"),
    greet: Date.now() < _pfGreetUntil,
    event: _pfEvent,
    band: document.body.dataset.band,
    hour: currentHour(),
  };
}
function matchPortraitRule() {
  const ctx = portraitCtx();
  return PORTRAIT_RULES.find((r) => r.hit(ctx)) || PORTRAIT_RULES[PORTRAIT_RULES.length - 1];
}
let _pfBeat = -1, _pfPool = null, _pfPick = null;
/* 一个状态有多张图 → **随机**挑一张。
   ⚠️ 必须**一拍之内记住**结果：`tickClock` 每 20 秒就刷一次，
      若每次现掷 `Math.random()`，她会在两张图之间来回闪（而且图鉴页也会跟着抖）。
      所以按节拍（DAY_CYCLE_MS）掷一次，这一拍之内返回同一个。 */
function pickFromPool(slugs) {
  const beat = Math.floor(Date.now() / DAY_CYCLE_MS);
  if (beat !== _pfBeat || slugs !== _pfPool) {
    _pfBeat = beat;
    _pfPool = slugs;
    _pfPick = slugs[Math.floor(Math.random() * slugs.length)];
  }
  return _pfPick;
}
function pickPortrait() {
  if (_pfPin) return _pfPin;                       // 图鉴页钉住的，优先
  return pickFromPool(matchPortraitRule().slugs);
}
/* ★ 换图 = **交叉淡入**，不是硬切：旧图先留在下层 #portraitPrev，新图淡入完了再撤。
   （以前是同一个 img 换 src —— 旧图瞬间消失、新图从白底淡进来，看着像闪一下。） */
const PF_FADE_MS = 340;
let _pfFadeTimer = 0;
function setPortraitSrc(src) {
  const cur = $("portraitImg");
  const prev = $("portraitPrev");
  const had = cur.getAttribute("src");
  if (!had) { cur.src = src; return; }   // 第一张：没有"旧"可接
  if (had === src) return;
  prev.src = had;
  prev.style.opacity = "1";
  cur.src = src;
  cur.classList.remove("enter");
  void cur.offsetWidth;                  // 强制重排 —— 不这样动画不会重放
  cur.classList.add("enter");
  clearTimeout(_pfFadeTimer);
  _pfFadeTimer = setTimeout(() => {
    prev.style.opacity = "0";
    prev.removeAttribute("src");         // 撤掉底图，省一份解码缓存
  }, PF_FADE_MS);
}

/* ★ 护栏：状态图是装饰，它出任何错都不许拖垮聊天（同"窗外景"那条原则） */
function refreshPortrait() {
  try {
    const key = pickPortrait();
    if (key === _pfKey) return;
    _pfKey = key;
    setPortraitSrc("/static/portraits/" + key + ".webp");
    drawPortraitBoard();             // 图鉴页开着的话，把"当前命中"跟着挪
  } catch (err) {
    console.warn("状态图切换失败：", err);
  }
}

/* 视差：鼠标在窗口里动 → 立绘**反向**漂一点点（她跟着你的视线微微让开）。
   ★ 幅度只有 ±5px、而且带 .35s 缓动 —— 大了就成了 3D 贴纸。
   ★ 只在"细指针设备 + 系统没要求减少动效"时开：触屏没有 mousemove，
     开了减少动效的人也不该被晃。 */
function initPortraitMotion() {
  const sway = $("pfSway");
  if (!sway) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  if (!window.matchMedia("(pointer: fine)").matches) return;
  let frame = 0, nx = 0, ny = 0;
  window.addEventListener("mousemove", (e) => {
    nx = (e.clientX / window.innerWidth - .5) * -2;   // -1 … 1，反向
    ny = (e.clientY / window.innerHeight - .5) * -2;
    if (frame) return;                                 // 一帧只写一次，别跟着每个像素算
    frame = requestAnimationFrame(() => {
      frame = 0;
      sway.style.setProperty("--px", (nx * 5).toFixed(1) + "px");
      sway.style.setProperty("--py", (ny * 4).toFixed(1) + "px");
    });
  }, { passive: true });
}
/* 25 张一共 0.7MB，开局一次全拉 —— 之后换图是瞬时的，不会白一下 */
function preloadPortraits() {
  for (const k of PORTRAIT_KEYS) new Image().src = "/static/portraits/" + k + ".webp";
}

/* ── 图鉴页：`?portraits=1` ────────────────────────
   ★ 它是**给你核对用的**：加了新图、我改了规则，打开这页就知道挂上没挂上，
     不用问我、也不用翻代码。顺带把"哪几张从没被用过"直接标出来（虚线框）。
   ★ 规则只认 `portraitCtx()`，不碰 DOM —— 所以这页能把每条规则跑一遍反查归属。 */
const _PF_BOARD = new URLSearchParams(location.search).has("portraits");
function portraitRulesFor(slug) {
  return PORTRAIT_RULES.filter((r) => r.slugs.includes(slug));
}
function drawPortraitBoard() {
  if (!_PF_BOARD) return;
  const grid = $("pfGrid");
  if (!grid) return;
  const active = pickPortrait();
  grid.innerHTML = "";
  for (const { slug, cn } of PORTRAITS) {
    const rules = portraitRulesFor(slug);
    const tile = document.createElement("button");
    tile.className = "pf-tile" + (rules.length ? "" : " unused")
      + (slug === active ? " active" : "") + (slug === _pfPin ? " pinned" : "");
    tile.innerHTML =
      `<img src="/static/portraits/${slug}.webp" alt="">` +
      `<span class="pf-cn">${cn}</span>` +
      `<span class="pf-why">${rules.length ? rules.map((r) => r.why).join(" / ") : "还没挂规则"}</span>` +
      `<span class="pf-slug">${slug}</span>`;
    tile.addEventListener("click", () => {
      _pfPin = _pfPin === slug ? null : slug;
      _pfKey = null;              // 强制重刷 —— 钉的正好是当前那张时，标记也得动
      refreshPortrait();
    });
    grid.appendChild(tile);
  }
}
function initPortraitBoard() {
  if (!_PF_BOARD) return;
  const board = $("pfBoard");
  if (!board) return;
  board.hidden = false;
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { board.hidden = true; _pfPin = null; _pfKey = null; refreshPortrait(); }
  });
  drawPortraitBoard();
}
/* 调试口子 `?pfswap=1`：每 1.2s 强制换下一张，轮着来。
   ★ 存在的理由：**交叉淡入静态截图看不出来** —— 得能在淡入中途截到"两张叠着"的那一帧，
     才能确认它不是硬切。和 `?hour=` / `?weather=` / `?portraits=1` 是同一类口子。 */
export function initPortraitPreview() {
  if (!new URLSearchParams(location.search).has("pfswap")) return;
  let i = 0;
  setInterval(() => {
    i = (i + 1) % PORTRAIT_KEYS.length;
    _pfKey = PORTRAIT_KEYS[i];
    setPortraitSrc("/static/portraits/" + _pfKey + ".webp");
  }, 1200);
}

/* 事件对"选图"是输入、对"聊天"是输出 —— 所以给两个明确的口子，
   而不是把 _pfEvent 变成谁都能写的全局变量。 */
export function setPortraitEvent(ev) { _pfEvent = ev || null; }      // 传 null = 清空
export function patchPortraitEvent(ev) { if (ev) _pfEvent = ev; }    // 没事件就保留

/** 刚打开那几秒算"打招呼"窗口（选图规则里 greet 那条读它）。 */
export function greetBriefly(ms) { _pfGreetUntil = Date.now() + ms; }

export { refreshPortrait, initPortraitMotion, initPortraitBoard, preloadPortraits };

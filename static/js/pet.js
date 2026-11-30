/* 白星 · 桌宠窗口的逻辑
   ← 和主界面 index.html 是**两套壳、同一套后端**：/api/chat、/api/tts、/api/session/start 全不变。

   ★ 这里只保留桌宠需要的：会动的她 + 一个气泡 + 输入框 + 按住说话。
     历史回显、氛围条、雨、钟表、图鉴页都留在主界面（`run.py --full`）。

   ★ 拖拽只认页头 #bar —— pywebview 的 easy_drag 会让整页都能拖，输入框里选字会被抢走。
     真正挪窗口的是 run.py 里的 PetApi.move_by()。
*/

import { $ } from "./dom.js";
import { readSSE } from "./sse.js";
import { setVoice, ttsFeed, ttsFlush, ttsPause, ttsReset, ttsLevel } from "./tts.js";
import { createRig } from "../live2d/rig.js";

const qs = new URLSearchParams(location.search);
const errors = [];
window.addEventListener("error", (e) => errors.push(String(e.message || e)));

let rig = null;            // createRig 之后才有
let busy = false;          // 她正在说，别让第二句插队
let activeCtl = null;
let lastEvent = null;      // 上一轮的事件（决定表情）
let lastBand = "";         // 暖 / 平 / 低

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ── 主题 / 开关 ────────────────────────────────────
   和主界面共用后端 state 表，所以在哪边改的另一边都记得。 */
function setTheme(mode, persist) {
  document.documentElement.dataset.theme = mode;
  const btn = $("themeToggle");
  btn.textContent = mode === "dark" ? "昼" : "夜";   // 字是"点了会变成什么"
  btn.title = mode === "dark" ? "切到白天" : "切到夜里";
  if (persist) {
    fetch("/api/theme", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ theme: mode }),
    }).catch(() => {});
  }
}

function setWeb(on, persist) {
  const btn = $("webToggle");
  btn.dataset.on = on ? "1" : "0";
  btn.textContent = on ? "网" : "断";
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.title = on ? "可以联网查东西（点一下关掉）" : "已关：她不会联网（点一下打开）";
  if (persist) {
    fetch("/api/web", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: on }),
    }).catch(() => {});
  }
}

/* ── 表情：事件 → rig.js 里的 EXPRESSIONS 名字 ───────
   ★ 权重顺序：具体事件 > 心情档位。没有事件时才按暖/平/低挑。 */
function expressionFor(event, band, thinking) {
  if (thinking) return "think";
  if (event === "warmth_received") return "warm";
  if (event === "user_low") return "worry";
  if (event === "mentioned_other") return "sad";
  if (band === "暖") return "smile";
  if (band === "低") return "worry";
  return "calm";
}
function settle(ms = 420) {
  rig?.setExpression(expressionFor(lastEvent, lastBand, false), ms);
}

/* ── 气泡 ──────────────────────────────────────────── */
function say(text, append = false) {
  const b = $("bubble");
  b.hidden = false;
  b.textContent = append ? b.textContent + text : text;
  b.scrollTop = b.scrollHeight;
}
function hush() {
  const b = $("bubble");
  b.hidden = true;
  b.textContent = "";
}

/* ── 发一句话 ──────────────────────────────────────── */
async function send() {
  if (busy) return;
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = "";
  $("input").style.height = "auto";
  hush();
  busy = true;
  $("send").disabled = true;
  rig?.setExpression("think", 260);
  ttsReset();                       // 上一轮还在播的音频作废

  const ctl = new AbortController();
  activeCtl = ctl;
  try {
    const resp = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text }),
      signal: ctl.signal,
    });
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    for await (const { name, data } of readSSE(resp)) {
      switch (name) {
        case "start":
          // 只记状态，**不换表情** —— 她还在想，先保持 think
          if (data.event !== undefined) lastEvent = data.event || null;
          if (data.band) lastBand = data.band;
          break;
        case "delta":
          say(data.text, true);
          ttsFeed(data.text);
          break;
        case "pause":
          ttsPause(data.seconds);
          await sleep(Math.min(4, Math.max(0, data.seconds || 0)) * 1000);
          break;
        case "mood":
          if (data.event !== undefined) lastEvent = data.event || null;
          if (data.band) lastBand = data.band;
          settle();                 // 话说完的这一刻，脸当场变
          break;
        case "status":
          if (data.text) $("statusLine").textContent = data.text;
          break;
        case "error":
          say("\n（" + data.message + "）", true);
          ttsReset();
          break;
        case "done":
          ttsFlush();               // 把最后半句也说了
          break;
      }
    }
  } catch (e) {
    if (e.name !== "AbortError") {
      say("\n（连不上她。）", true);
      $("conn").dataset.state = "off";
    }
  } finally {
    busy = false;
    activeCtl = null;
    $("send").disabled = false;
    settle(420);
    $("input").focus();
  }
}

/* ── 按住说话 ────────────────────────────────────────
   录音在**服务端**（asr.py），这里只负责按下的时机。
   ★ 松开后把文字填进输入框，**不自动发送** —— 转错了你还能改。 */
let recording = false;

async function micDown(e) {
  e.preventDefault();
  if (recording || busy || $("mic").disabled) return;
  recording = true;
  $("mic").classList.add("rec");
  say("在听……");
  try {
    const r = await fetch("/api/asr/begin", { method: "POST" });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(d.detail || ("HTTP " + r.status));
    }
  } catch (err) {
    recording = false;
    $("mic").classList.remove("rec");
    say("（" + err.message + "）");
  }
}

async function micUp() {
  if (!recording) return;
  recording = false;
  $("mic").classList.remove("rec");
  say("转写中……");
  try {
    const r = await fetch("/api/asr/end", { method: "POST" });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || ("HTTP " + r.status));
    if (d.text) {
      $("input").value = d.text;
      $("input").focus();
      hush();
    } else {
      say("（没听清，再说一次？）");
    }
  } catch (err) {
    say("（" + err.message + "）");
  }
}

/* ── 拖窗口 ────────────────────────────────────────── */
let dragAt = null;
function bindDrag() {
  const bar = $("bar");
  bar.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return;   // 按钮不参与拖拽
    dragAt = { x: e.screenX, y: e.screenY };
    bar.setPointerCapture(e.pointerId);
  });
  bar.addEventListener("pointermove", (e) => {
    if (!dragAt) return;
    const dx = e.screenX - dragAt.x;
    const dy = e.screenY - dragAt.y;
    dragAt = { x: e.screenX, y: e.screenY };
    window.pywebview?.api?.move_by(dx, dy);
  });
  const stop = () => { dragAt = null; };
  bar.addEventListener("pointerup", stop);
  bar.addEventListener("pointercancel", stop);
}

/* ── 验收探针（?probe=1）────────────────────────────
   量的是**画布像素**：图层有没有 404、有没有真的画上去。 */
async function probe() {
  if (!rig) throw new Error("rig 没加载");
  rig.stop();                       // 停掉 rAF，量的才是这一帧
  rig.draw();
  const c = $("stage");
  const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
  let ink = 0;
  for (let i = 3; i < d.length; i += 4) if (d[i] > 8) ink++;
  const files = Object.keys(rig.img);
  const broken = files.filter((f) => !rig.img[f].naturalWidth);
  const res = { layers: files.length, broken, ink, errors };
  const ok = broken.length === 0 && ink > 10000 && errors.length === 0;
  document.title = `${ok ? "PET-OK" : "PET-FAIL"} ` + JSON.stringify(res);
  document.body.dataset.probe = document.title;
}

/* ── 启动 ──────────────────────────────────────────── */
async function boot() {
  $("input").addEventListener("input", (e) => {
    e.target.style.height = "auto";
    e.target.style.height = Math.min(e.target.scrollHeight, 72) + "px";
  });
  $("input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  });
  $("send").addEventListener("click", send);

  $("themeToggle").addEventListener("click", () => {
    setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark", true);
  });
  $("webToggle").addEventListener("click", () => setWeb($("webToggle").dataset.on !== "1", true));
  $("voiceToggle").addEventListener("click", () => setVoice($("voiceToggle").dataset.on !== "1", true));

  // 麦克风：setPointerCapture 保证手指/鼠标移出按钮也能收到 pointerup
  $("mic").addEventListener("pointerdown", (e) => {
    $("mic").setPointerCapture(e.pointerId);
    micDown(e);
  });
  $("mic").addEventListener("pointerup", micUp);
  $("mic").addEventListener("pointercancel", micUp);

  bindDrag();

  // 关闭按钮只在原生窗口里有意义 —— pywebview 注入 api 之后才露出来
  $("close").hidden = true;
  window.addEventListener("pywebviewready", () => { $("close").hidden = false; });
  $("close").addEventListener("click", () => window.pywebview?.api?.quit());

  rig = await createRig($("stage"), "/static/live2d/");
  rig.mouthSource = () => ttsLevel();   // 口型跟她的声音走
  rig.pointer = [0, 0];                 // 桌宠不跟鼠标：她看的是你，不是桌面某个点
  rig.start();

  try {
    const resp = await fetch("/api/session/start", { method: "POST" });
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    const s = await resp.json();
    lastBand = s.band || "";
    lastEvent = s.event || null;
    if (s.status) $("statusLine").textContent = s.status;
    if (s.theme) setTheme(s.theme, false);
    setWeb(s.web !== false, false);
    setVoice(s.voice !== false, false);
    if (s.asr && !s.asr.ok) {
      // 没装依赖 / 没麦克风：按钮置灰，但聊天照常
      $("mic").disabled = true;
      $("mic").title = s.asr.why || "语音不可用";
    }
    settle(600);
  } catch {
    $("conn").dataset.state = "off";
    $("statusLine").textContent = "连不上（run.py 起了吗？）";
  }

  if (qs.get("probe")) await probe();
  document.body.dataset.ready = "1";
}

boot().catch((e) => {
  document.title = "PET-FAIL " + e.message;
  document.body.dataset.probe = document.title;
  console.error(e);
});

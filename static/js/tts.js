/* 白星 · 她出声（TTS，edge-tts）
   ← 从 index.html 拆出来的一块：**合成、排程、播放全在这里**。改音色 / 语速 / 气口只翻这个文件。

   ★ 数据流：SSE 的 delta 文本 → ttsFeed 切句并合并 → ttsSay 入队 → ttsPump 按时间轴铺
   ★ 停：ttsPause 往队列里塞静音段；ttsReset 把这一轮的音频全部作废
   ★ 只依赖 dom.js —— 不碰聊天气泡、不碰立绘，所以它坏了也拖不住文字。
*/
import { $ } from "./dom.js";

/* ── 她出声（TTS，edge-tts）────────────────────────
   ★ 话是**边流边播**的，但**不再一句一段**：先立刻送一句（要快点出声），
     之后的短句**攒成一段**再合成 —— 一句一合成时，每段语调都重新起头，听着像念稿。
   ★ 播放用 **Web Audio 按时间轴铺**（不再是 <audio> 一个个排队）：
     每段解码成 AudioBuffer，接在"上一段结束的那一刻"精确开播，句间只留 90ms 气口。
     ★ 这是"停顿长"的根：<audio> 每段自带首尾静音、还要等下一段网络，两样叠起来就是长停顿。
   ★ 每段首尾的静音**剪掉**（edge-tts 每段都会垫零点几秒），尾巴只留 120ms。
   ★ `pause` 事件（她停住想）仍然排进队列当静音段 —— 不然声音会抢在文字前头。
   ★ 合成失败 = 这一段没声，**绝不拖住文字**。 */
let _ttsOn = true;
let _ttsBuf = "";          // 还没碰到句末标点的零头
let _ttsPending = "";      // 已切出的句子，攒够了才送（见 ttsFeed）
let _ttsSpoke = false;     // 这一轮送过没有：第一块要快，之后才合并
let _ttsSeq = 0;           // 轮次号：换一轮 / 按停 → 号一变，旧音频全部作废
const _ttsQueue = [];      // {kind:"audio", text, buffer:Promise} | {kind:"silence", seconds}
let _ttsRunning = false;
let _ttsHead = 0;          // 下一段的开播时刻（AudioContext 时间轴）
let _ttsCtx = null;
let _ttsGain = null;
const _ttsSources = new Set();     // 已经排上时间轴的音源（按停时要逐个掐掉）
const _ttsCache = new Map();       // 文字 → Promise<AudioBuffer|null>
let _ttsAnalyser = null;           // 读音量给桌宠的口型用
let _ttsWave = null;               // 复用的时域缓冲

const _TTS_GAP = 0.09;         // 句间气口（秒）：0 会黏成一句，太大又回到一顿一顿
const _TTS_TAIL = 0.12;        // 尾巴保留的气口（秒）
const _TTS_MERGE_CHARS = 45;   // 攒到这么多字就送一段
const _TTS_CACHE_MAX = 24;     // 解出来的 AudioBuffer 不便宜，别无限存

function setVoice(on, persist) {
  const btn = $("voiceToggle");
  _ttsOn = on;
  btn.dataset.on = on ? "1" : "0";
  btn.textContent = on ? "声" : "静";
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.title = on ? "她会说话（点一下静音）" : "已静音：她只打字（点一下开口）";
  if (!on) ttsReset();
  if (persist) {
    fetch("/api/voice", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: on }),
    }).catch(() => {});
  }
}

/* AudioContext 懒创建：浏览器要求"用户手势之后"才能出声，所以第一次用的时候建 */
function ttsCtx() {
  if (!_ttsCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    _ttsCtx = new AC();
    _ttsGain = _ttsCtx.createGain();
    _ttsGain.connect(_ttsCtx.destination);
    // ★ 分析器只读不发声，所以**不用**再接 destination —— 接到 gain 后面就行。
    //   主界面用不到它，但多挂一条线不花钱；桌宠拿它驱动口型。
    _ttsAnalyser = _ttsCtx.createAnalyser();
    _ttsAnalyser.fftSize = 512;
    _ttsGain.connect(_ttsAnalyser);
  }
  if (_ttsCtx.state === "suspended") _ttsCtx.resume().catch(() => {});
  return _ttsCtx;
}

/* 此刻的音量（0–1）—— 给桌宠的口型驱动用。
   ★ 没在播时 getByteTimeDomainData 全是 128（静音），自然返回 0，不用额外判断。
   ★ 没建过 AudioContext 时也返回 0：还没说过话，本来就不该张嘴。 */
function ttsLevel() {
  if (!_ttsAnalyser) return 0;
  if (!_ttsWave || _ttsWave.length !== _ttsAnalyser.fftSize) {
    _ttsWave = new Uint8Array(_ttsAnalyser.fftSize);
  }
  _ttsAnalyser.getByteTimeDomainData(_ttsWave);
  let sum = 0;
  for (let i = 0; i < _ttsWave.length; i++) {
    const v = (_ttsWave[i] - 128) / 128;
    sum += v * v;
  }
  return Math.min(1, Math.sqrt(sum / _ttsWave.length) * 5.5);
}

/* 剪掉首尾静音。★ 不剪的话，一句 2 秒的话能听出 3 秒的间隔。 */
function ttsTrim(buf) {
  const data = buf.getChannelData(0);
  const TH = 0.006;
  let start = 0;
  let end = data.length - 1;
  while (start < data.length && Math.abs(data[start]) < TH) start++;
  while (end > start && Math.abs(data[end]) < TH) end--;
  if (end <= start) return buf;              // 整段静音（理论上不会）
  const stop = Math.min(data.length, end + Math.floor(buf.sampleRate * _TTS_TAIL));
  if (start === 0 && stop === data.length) return buf;
  const out = ttsCtx().createBuffer(buf.numberOfChannels, stop - start, buf.sampleRate);
  for (let ch = 0; ch < buf.numberOfChannels; ch++) {
    out.copyToChannel(buf.getChannelData(ch).subarray(start, stop), ch);
  }
  return out;
}

/* 合成一段 → AudioBuffer。★ **一入队就开始跑**（预取）：等前一段播完，这段早好了。 */
function ttsFetch(text) {
  if (_ttsCache.has(text)) return _ttsCache.get(text);
  const job = (async () => {
    const resp = await fetch("/api/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    const raw = await resp.arrayBuffer();
    if (!raw.byteLength) return null;        // 204 / 空音频
    return ttsTrim(await ttsCtx().decodeAudioData(raw));
  })();
  _ttsCache.set(text, job);
  job.catch(() => { _ttsCache.delete(text); });   // 失败别把坏结果记一辈子
  while (_ttsCache.size > _TTS_CACHE_MAX) {
    const oldest = _ttsCache.keys().next().value;
    if (oldest === text) break;
    _ttsCache.delete(oldest);
  }
  return job;
}

/* 换一轮 / 按停：没送出的、排上时间轴的，一起作废 */
function ttsReset() {
  _ttsSeq++;
  _ttsBuf = "";
  _ttsPending = "";
  _ttsSpoke = false;
  _ttsQueue.length = 0;
  _ttsRunning = false;
  _ttsHead = 0;
  for (const src of _ttsSources) {
    try { src.stop(); } catch (_) { /* 已经播完了 */ }
  }
  _ttsSources.clear();
}

/* 纯标点的"句子"不合成 —— 出来是一段静音 mp3，白跑一趟 */
const _TTS_ONLY_PUNCT = /^[\s。，、！？!?…；;：:—\-～~（）()"「」『』]+$/;
const _TTS_END = /[。！？!?…；;\n]/;
const _TTS_END_ALL = /[。！？!?…；;\n]/g;

function ttsFeed(text) {
  if (!_ttsOn || !text) return;
  _ttsBuf += text;
  let i;
  while ((i = _ttsBuf.search(_TTS_END)) >= 0) {
    _ttsPending += _ttsBuf.slice(0, i + 1);
    _ttsBuf = _ttsBuf.slice(i + 1);
    const ends = (_ttsPending.match(_TTS_END_ALL) || []).length;
    if (!_ttsSpoke || _ttsPending.trim().length >= _TTS_MERGE_CHARS || ends >= 2) {
      ttsSendPending();
    }
  }
  if (_ttsBuf.length >= 60) {          // 一直没有句末标点，也别一直憋着
    _ttsPending += _ttsBuf;
    _ttsBuf = "";
    ttsSendPending();
  }
}

function ttsSendPending() {
  if (!_ttsPending) return;
  const text = _ttsPending;
  _ttsPending = "";
  ttsSay(text);
}

/* 收尾：零头也说出来（她那句可能没有句末标点） */
function ttsFlush() {
  if (_ttsBuf) { _ttsPending += _ttsBuf; _ttsBuf = ""; }
  ttsSendPending();
}

function ttsSay(text) {
  const clean = text.trim();
  if (!_ttsOn || !clean || _TTS_ONLY_PUNCT.test(clean)) return;
  _ttsSpoke = true;
  _ttsQueue.push({ kind: "audio", text: clean, buffer: ttsFetch(clean) });
  ttsPump();
}

function ttsPause(seconds) {
  if (!_ttsOn || !(seconds > 0)) return;
  ttsSendPending();                    // 停顿前先把攒的话送走，别和静音搅在一起
  _ttsQueue.push({ kind: "silence", seconds });
  ttsPump();
}

/* 排程：不等播完再排下一段，而是**按时间轴往后铺** —— 上一段结束的那一刻，
   下一段正好开始。这就是"无缝"的全部秘密。 */
async function ttsPump() {
  if (_ttsRunning) return;
  _ttsRunning = true;
  const seq = _ttsSeq;
  while (_ttsQueue.length) {
    const item = _ttsQueue[0];
    try {
      if (item.kind === "silence") {
        _ttsQueue.shift();
        const ctx = ttsCtx();
        _ttsHead = Math.max(ctx.currentTime, _ttsHead) + item.seconds;
        continue;
      }
      const buf = await item.buffer;     // 预取过了，通常已经在手
      if (seq !== _ttsSeq) return;       // 这一轮作废
      _ttsQueue.shift();
      if (!buf) continue;
      const ctx = ttsCtx();
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.connect(_ttsGain);
      const start = Math.max(ctx.currentTime + 0.02, _ttsHead);
      src.start(start);
      _ttsHead = start + buf.duration + _TTS_GAP;
      _ttsSources.add(src);
      src.onended = () => _ttsSources.delete(src);
    } catch (err) {
      console.warn("TTS 失败：", err);   // 没声可以，别拖累文字
      _ttsQueue.shift();
    }
  }
  if (seq === _ttsSeq) _ttsRunning = false;
}
/* 只把"外面要用的"放出去。内部状态（队列、缓存、时间轴游标）一律不外露 ——
   外面想改播放行为只能走这五个函数，于是"谁能改它"一眼就有答案。 */
export { setVoice, ttsFeed, ttsFlush, ttsPause, ttsReset, ttsLevel };

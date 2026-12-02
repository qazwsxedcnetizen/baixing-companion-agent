/* 白星 · 她出声（TTS，edge-tts）
   ← 从 index.html 拆出来的一块：**合成、排程、播放全在这里**。改音色 / 语速 / 气口只翻这个文件。

   ★ 数据流：SSE 的 delta 文本 → ttsFeed 切句并合并 → ttsSay 入队 → ttsPump 按时间轴铺
   ★ 停：ttsPause 往队列里塞静音段；ttsReset 把这一轮的音频全部作废
   ★ 只依赖 dom.js —— 不碰聊天气泡、不碰立绘，所以它坏了也拖不住文字。
*/
import { canStreamMp3, playFirst } from "./first-audio.js";
import { $ } from "/static/js/dom.js";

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
let failedText = "", failedDelivery = "", pendingDelivery = "";
let turnAudio=new AbortController(), firstTimer=0, liveClause=null;
let lipSample=null, workletNode=null, spectrum=null;
let _ttsHead = 0;          // 下一段的开播时刻（AudioContext 时间轴）
let _ttsCtx = null;
let _ttsGain = null;
const _ttsSources = new Map();     // 已经排上时间轴的音源（按停时要逐个掐掉）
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
    _ttsCtx.audioWorklet?.addModule(new URL('./lip-worklet.js',import.meta.url)).then(()=>{
      workletNode=new AudioWorkletNode(_ttsCtx,'baixing-lips');
      workletNode.port.onmessage=e=>{lipSample=e.data;};
      _ttsGain.connect(workletNode);workletNode.connect(_ttsCtx.destination);
    }).catch(()=>{});
    _ttsGain.connect(_ttsAnalyser);
  }
  if (_ttsCtx.state === "suspended") _ttsCtx.resume().catch(() => {});
  return _ttsCtx;
}

/* 此刻的音量（0–1）—— 给桌宠的口型驱动用。
   ★ 没在播时 getByteTimeDomainData 全是 128（静音），自然返回 0，不用额外判断。
   ★ 没建过 AudioContext 时也返回 0：还没说过话，本来就不该张嘴。 */
function ttsLevel() {
  return voiceShape().level;
}
export function prepareVoice(){
  if(_ttsOn){try{ttsCtx();}catch(error){console.warn('音频输出不可用',error);}}
}
const quiet={level:0,form:0};
export function voiceShape(){
  if(!_ttsAnalyser||_ttsCtx.state!=='running')return quiet;
  if(lipSample&&_ttsCtx.currentTime-lipSample.time<.14)return lipSample;
  if (!_ttsWave || _ttsWave.length !== _ttsAnalyser.fftSize) {
    _ttsWave = new Uint8Array(_ttsAnalyser.fftSize);
  }
  _ttsAnalyser.getByteTimeDomainData(_ttsWave);
  let sum = 0;
  for (let i = 0; i < _ttsWave.length; i++) {
    const v = (_ttsWave[i] - 128) / 128;
    sum += v * v;
  }
  const level=Math.min(1,Math.max(0,(Math.sqrt(sum/_ttsWave.length)-.005)*6.8));
  if(level<.02)return quiet;
  spectrum??=new Uint8Array(_ttsAnalyser.frequencyBinCount);
  _ttsAnalyser.getByteFrequencyData(spectrum);
  let low=0,high=0;const step=_ttsCtx.sampleRate/_ttsAnalyser.fftSize;
  for(let i=1;i<spectrum.length&&i*step<3300;i++){
    if(i*step<1200)low+=spectrum[i]**2;else high+=spectrum[i]**2;
  }
  return {level,form:Math.max(-1,Math.min(1,(high-low*.44)/(high+low*.44+1)*1.4))};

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

function requestAudio(text,signal){
  return fetch('/api/tts',{method:'POST',headers:{'Content-Type':'application/json'},
    signal:AbortSignal.any([signal,AbortSignal.timeout(20000)]),body:JSON.stringify({text})})
    .then(resp=>{if(!resp.ok)throw Error('HTTP '+resp.status);return resp;});
}
async function decode(response){
  const raw=await response.arrayBuffer();
  return raw.byteLength?ttsTrim(await ttsCtx().decodeAudioData(raw)):null;
}
function ttsFetch(text,signal) {
  if (_ttsCache.has(text)) return Promise.resolve(_ttsCache.get(text));
  return requestAudio(text,signal).then(decode).then(buf=>{
    if(buf&&!signal.aborted){
      _ttsCache.set(text,buf);
      while(_ttsCache.size>_TTS_CACHE_MAX)_ttsCache.delete(_ttsCache.keys().next().value);
    }
    return buf;
  });
}

/* 换一轮 / 按停：没送出的、排上时间轴的，一起作废 */
function ttsReset() {
  _ttsSeq++;
  clearTimeout(firstTimer);firstTimer=0;
  turnAudio.abort();turnAudio=new AbortController();liveClause=null;lipSample=null;
  failedText="";failedDelivery="";pendingDelivery="";
  _ttsBuf = "";
  _ttsPending = "";
  _ttsSpoke = false;
  _ttsQueue.length = 0;
  _ttsRunning = false;
  _ttsHead = 0;
  for (const src of _ttsSources.keys()) {
    try { src.stop(); } catch (_) { /* 已经播完了 */ }
  }
  _ttsSources.clear();
}

/* 纯标点的"句子"不合成 —— 出来是一段静音 mp3，白跑一趟 */
const _TTS_ONLY_PUNCT = /^[\s。，、！？!?…；;：:—\-～~（）()"「」『』]+$/;
const _TTS_END = /[。！？!?…；;\n]/;
const _TTS_END_ALL = /[。！？!?…；;\n]/g;

function ttsFeed(text,delivery="") {
  if (!_ttsOn || !text) return;
  if(delivery!==pendingDelivery){
    ttsFlush();pendingDelivery=delivery;
  }
  _ttsBuf += text;
  if(!_ttsSpoke){
    const clause=_ttsBuf.match(/^.{4,}?[，,、：:](?=[^\d]|$)/u);
    if(clause&&!_TTS_END.test(clause[0])){
      _ttsPending+=clause[0];_ttsBuf=_ttsBuf.slice(clause[0].length);ttsSendPending();
    }else if(!firstTimer&&_ttsBuf.trim().length>=8){
      firstTimer=setTimeout(()=>{
        firstTimer=0;
        if(!_ttsSpoke&&_ttsBuf.trim().length>=8){
          const boundary=_ttsBuf.match(/^.{7,25}?(?:\s+|[，、：,:])/u);
          const end=boundary?.[0].length??(/[\u3400-\u9fff]$/u.test(_ttsBuf)?_ttsBuf.length:0);
          if(end){_ttsPending+=_ttsBuf.slice(0,end);_ttsBuf=_ttsBuf.slice(end);ttsSendPending();}
        }
      },280);
    }
  }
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
  clearTimeout(firstTimer);firstTimer=0;
  const first=!_ttsSpoke&&!_ttsCache.has(clean);
  _ttsSpoke = true;
  const signal=turnAudio.signal,buffer=first?requestAudio(clean,signal):ttsFetch(clean,signal);
  buffer.catch(()=>{}); // Prefetch may fail before this item reaches the playback head.
  _ttsQueue.push({kind:"audio",text:clean,delivery:pendingDelivery,buffer,first,signal});
  ttsPump();
}

function ttsPause(seconds) {
  if (!_ttsOn || !(seconds > 0)) return;
  ttsFlush();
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
      let buf=await item.buffer;
      if(seq!==_ttsSeq)return;
      if(item.first){
        if(canStreamMp3(buf)&&_ttsHead<=ttsCtx().currentTime){
          const fallback=await playFirst(buf,ttsCtx(),_ttsGain,item.signal,audio=>{
            if(seq===_ttsSeq)liveClause=audio?{audio,text:item.text,delivery:item.delivery}:null;
          });
          if(seq!==_ttsSeq)return;
          if(!fallback){_ttsQueue.shift();_ttsHead=ttsCtx().currentTime+_TTS_GAP;continue;}
          buf=fallback;
        }
        buf=await decode(buf);
      }
      if (seq !== _ttsSeq) return;       // 这一轮作废
      _ttsQueue.shift();
      if (!buf) {failedDelivery=item.delivery;failedText=item.text;continue;}
      const ctx = ttsCtx();
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.connect(_ttsGain);
      const start = Math.max(ctx.currentTime + 0.02, _ttsHead);
      src.start(start);
      failedText="";
      _ttsHead = start + buf.duration + _TTS_GAP;
      const clauses=item.text.match(/[^。！？!?；;，,\n]+[。！？!?；;，,\n]*/g)||[item.text];
      let offset=0;
      const total=clauses.join("").length || 1;
      _ttsSources.set(src,clauses.map(text=>{
        const time=start+buf.duration*offset/total;
        offset+=text.length;
        return {text,delivery:item.delivery,start:time,end:start+buf.duration*offset/total};
      }));
      src.onended = () => _ttsSources.delete(src);
    } catch (err) {
      if(seq!==_ttsSeq)return;
      failedDelivery=item.delivery;failedText=item.text||"";
      console.warn("TTS 失败：",err);
      if(_ttsQueue[0]===item)_ttsQueue.shift();
    }
  }
  if (seq === _ttsSeq) _ttsRunning = false;
}
/* 只把"外面要用的"放出去。内部状态（队列、缓存、时间轴游标）一律不外露 ——
   外面想改播放行为只能走这五个函数，于是"谁能改它"一眼就有答案。 */
export { setVoice, ttsFeed, ttsFlush, ttsPause, ttsReset, ttsLevel };

export function voicePending() { return _ttsRunning || _ttsSources.size > 0; }

// TTS supplies one buffer per chunk. Its audio clock is exact; within a merged
// chunk, clause boundaries are estimated by character count.
function playing(){
  if(!_ttsCtx||_ttsCtx.state!=="running")return null;
  if(liveClause?.audio.active())return liveClause;
  const now=_ttsCtx.currentTime;
  for(const clauses of _ttsSources.values()){
    const active=clauses.find(c=>c.start<=now&&now<c.end);
    if(active)return active;
  }
  return null;
}
export function spokenClause(){return playing()?.text||"";}
export function visualSpeech(){
  return playing()||(!voicePending()&&failedText?{text:failedText,delivery:failedDelivery}:null);
}
export function visualClause(){return visualSpeech()?.text||"";}

/* The first MP3 clause can play while the response body is still arriving. */
import { playMp3Frames } from './mp3-stream.js';
export function canStreamMp3(response) {
  return response.body && /^audio\/(?:mpeg|mp3)\b/i.test(response.headers.get('Content-Type')||'') &&
    (window.AudioDecoder||window.MediaSource?.isTypeSupported('audio/mpeg'));
}
function once(target,event,signal){
  return new Promise((resolve,reject)=>{
    const clear=()=>{target.removeEventListener(event,done);signal.removeEventListener('abort',abort);};
    const done=()=>{clear();resolve();};
    const abort=()=>{clear();reject(signal.reason);};
    target.addEventListener(event,done,{once:true});signal.addEventListener('abort',abort,{once:true});
    if(signal.aborted)abort();
  });
}
export async function playFirst(response,ctx,gain,turnSignal,setActive){
  const recovery=response.clone();
  if(window.AudioDecoder){
    try{
      await playMp3Frames(response,ctx,gain,turnSignal,setActive);
      recovery.body.cancel().catch(()=>{});return null;
    }catch(error){
      if(turnSignal.aborted||error.playbackStarted){recovery.body.cancel().catch(()=>{});throw error;}
      return recovery;
    }
  }
  const reader=response.body.getReader();
  const local=new AbortController(),signal=AbortSignal.any([local.signal,turnSignal]);
  const media=new MediaSource(),audio=new Audio(),url=URL.createObjectURL(media);
  const node=ctx.createMediaElementSource(audio);node.connect(gain);
  const fail=()=>local.abort(Error('MP3 streaming playback failed'));
  audio.addEventListener('error',fail);
  let started=false,finished=false;
  const playing=()=>{started=true;setActive({active:()=>!audio.paused&&!audio.ended&&audio.currentTime>0});};
  audio.addEventListener('playing',playing);
  const cancel=()=>{reader.cancel().catch(()=>{});audio.pause();};
  signal.addEventListener('abort',cancel,{once:true});
  try{
    const opened=once(media,'sourceopen',signal);
    audio.preload='auto';audio.src=url;
    await opened;
    const sb=media.addSourceBuffer('audio/mpeg');sb.addEventListener('error',fail);
    let received=false;
    while(!signal.aborted){
      const {done,value}=await reader.read();if(done)break;
      if(!value.length)continue;
      const updated=once(sb,'updateend',signal);sb.appendBuffer(value);await updated;
      if(!received){received=true;audio.play().catch(fail);}
    }
    signal.throwIfAborted();
    if(!received)throw Error('空语音');
    const ended=once(audio,'ended',signal);
    media.endOfStream();await ended;finished=true;
    return null;
  }catch(error){
    if(turnSignal.aborted)throw error;
    // A decoder that rejects this stream before playback gets ordinary buffered decoding.
    if(!started&&audio.currentTime===0)return recovery;
    throw error;
  }finally{
    if(started||finished||turnSignal.aborted)recovery.body?.cancel().catch(()=>{});
    setActive(null);signal.removeEventListener('abort',cancel);audio.removeEventListener('error',fail);
    audio.removeEventListener('playing',playing);audio.pause();node.disconnect();audio.removeAttribute('src');
    audio.load();URL.revokeObjectURL(url);reader.cancel().catch(()=>{});reader.releaseLock();
  }
}

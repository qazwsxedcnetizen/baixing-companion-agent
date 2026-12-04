/* Edge TTS sends MPEG Layer III frames. Keep the decoder alive across arbitrary
   HTTP chunks so the MP3 bit reservoir and the Web Audio timeline stay continuous. */
const rates=[44100,48000,32000];
const v1=[0,32,40,48,56,64,80,96,112,128,160,192,224,256,320];
const v2=[0,8,16,24,32,40,48,56,64,80,96,112,128,144,160];
function header(b,i){
  if(b[i]!==255||(b[i+1]&224)!==224)return null;
  const version=(b[i+1]>>3)&3,layer=(b[i+1]>>1)&3,rate=(b[i+2]>>2)&3,index=b[i+2]>>4;
  if(version===1||layer!==1||rate===3||!index||index===15)return null;
  const sampleRate=rates[rate]/(version===3?1:version===2?2:4);
  const length=Math.floor((version===3?144:72)*(version===3?v1:v2)[index]*1000/sampleRate)+((b[i+2]>>1)&1);
  return {sampleRate,length,channels:b[i+3]>>6===3?1:2,samples:version===3?1152:576};
}
export async function playMp3Frames(response,ctx,gain,turnSignal,setActive){
  const local=new AbortController(),signal=AbortSignal.any([turnSignal,local.signal]);
  const reader=response.body.getReader(),sources=new Set();
  let decoder,carry=new Uint8Array(),stamp=0,start=0,head=0,totalFrames=0,exhausted=false,complete;
  const ended=new Promise(resolve=>{complete=resolve;});
  const clock={active:()=>ctx.state==='running'&&ctx.currentTime>=start&&ctx.currentTime<head};
  const cancel=()=>{reader.cancel().catch(()=>{});complete();};
  signal.addEventListener('abort',cancel,{once:true});
  const output=frame=>{
    try{
      if(signal.aborted)return;
      const pcm=ctx.createBuffer(frame.numberOfChannels,frame.numberOfFrames,frame.sampleRate);
      for(let ch=0;ch<frame.numberOfChannels;ch++)frame.copyTo(pcm.getChannelData(ch),{planeIndex:ch,format:'f32-planar'});
      const src=ctx.createBufferSource();src.buffer=pcm;src.connect(gain);sources.add(src);
      const when=head>=ctx.currentTime+.003?head:ctx.currentTime+.024;
      if(!start){start=when;setActive(clock);}
      head=when+pcm.duration;
      src.onended=()=>{src.disconnect();sources.delete(src);if(exhausted&&!sources.size)complete();};
      src.start(when);
    }catch(err){local.abort(err);}finally{frame.close();}
  };
  try{
    let firstBytes=true;
    while(!signal.aborted){
      const {done,value}=await reader.read();if(done)break;
      const bytes=new Uint8Array(carry.length+value.length);bytes.set(carry);bytes.set(value,carry.length);let i=0;
      if(firstBytes&&bytes.length<10){carry=bytes;continue;}
      if(firstBytes&&bytes[0]===73&&bytes[1]===68&&bytes[2]===51){
        const tag=10+((bytes[6]&127)*2097152+(bytes[7]&127)*16384+(bytes[8]&127)*128+(bytes[9]&127))+((bytes[5]&16)?10:0);
        if(tag>bytes.length){carry=bytes;continue;}i=tag;
      }
      firstBytes=false;
      while(i+4<=bytes.length&&!signal.aborted){
        const f=header(bytes,i);if(!f){i++;continue;}
        if(i+f.length>bytes.length)break;
        if(!decoder){
          const config={codec:'mp3',sampleRate:f.sampleRate,numberOfChannels:f.channels};
          if(!(await AudioDecoder.isConfigSupported(config)).supported)throw Error('当前解码器不支持 MP3');
          decoder=new AudioDecoder({output,error:err=>local.abort(err)});decoder.configure(config);
        }
        decoder.decode(new EncodedAudioChunk({type:'key',timestamp:Math.round(stamp),data:bytes.subarray(i,i+f.length)}));
        stamp+=f.samples*1e6/f.sampleRate;totalFrames++;i+=f.length;
      }
      carry=bytes.slice(i);
    }
    signal.throwIfAborted();if(!totalFrames)throw Error('未收到有效 MP3 帧');
    await decoder.flush();signal.throwIfAborted();exhausted=true;
    if(sources.size)await ended;
    signal.throwIfAborted();
  }catch(error){
    // Once audio has reached the listener, replaying the entire clause would duplicate it.
    if(start&&ctx.currentTime>=start)error.playbackStarted=true;
    throw error;
  }finally{
    signal.removeEventListener('abort',cancel);setActive(null);
    for(const s of sources){try{s.stop();}catch{}s.disconnect();}sources.clear();
    if(decoder&&decoder.state!=='closed')decoder.close();
    reader.cancel().catch(()=>{});reader.releaseLock();
  }
}

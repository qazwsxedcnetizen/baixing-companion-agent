/* A conversation stays in one shot. Inputs are scoped to the current turn. */
(() => {
  const eventTone={user_low:'concern',warmth_received:'warm',brushed_off:'reserved',mentioned_other:'reserved'};
  function words(text){
    return (text||'').replace(/[“「『"][^”」』"]*[”」』"]/g,'').replace(/\s+/g,'');
  }
  function tone(text){
    const s=words(text).replace(/(?:没有|并不|不再|没那么|不是很|不)[太很]?(?:累|难过|伤心|焦虑|紧张)/g,'');
    if(/不开心|不高兴|难过|很累|好累|太累|有点累|累坏|好烦|压力好大|没通过|面试没过|考试没过|被拒了|失落|伤心|抱抱|辛苦了|陪着你|我陪你|慢慢说|不用硬撑|不用勉强|别难过/.test(s))return 'concern';
    if(/谢谢|多谢|真好|真棒|恭喜|替你高兴|太好了|好开心|很开心|好消息|通过了|通过(?:面试|考试|答辩)了|拿到.{0,4}(?:录取|offer)|好多了/i.test(s))return 'warm';
    return '';
  }
  const reunion=s=>/好久不见|久违了|我回来啦|我回来了|又见到你了/.test(s);
  const wave=s=>/挥(?:一挥|挥|一下|下|个)?手|招(?:招|个)?手/.test(s);
  function forbidden(s){return /(?:不想|不要|不用|别|不必|不方便|不能|不会).{0,6}(?:挥|招手)|(?:举例|翻译|这个词|这句话|是什么意思|怎么说)/.test(s);}
  // A silent reply still articulates by character and pauses at punctuation.
  function textTrack(){
    let cues=[],cursor=0,end=0;
    function append(text,now,delivery){
      while(cursor<cues.length&&now>=cues[cursor].end)cursor++;
      if(cursor){cues=cues.slice(cursor);cursor=0;}
      if(!cues.length||end<now){cues=[];end=now;}
      const chars=Array.from(text);
      const unit=Math.max(.055,Math.min(.145,(2.4-Math.max(0,end-now))/Math.max(1,chars.length)));
      for(const char of chars){
        const pause=/[\s，。！？、；：,.!?;:…]/u.test(char),round=/[我说书读过多不哭哦又路如屋无五]/u.test(char);
        const wide=/[你一里谢谢喜起见天一起心听]/u.test(char);
        const dur=unit*(pause?1.5:1);
        cues.push({delivery,start:end,end:end+dur,pause,form:round?-.81:wide?.65:-.04,level:/[嗯么闭不怕]/u.test(char)?.32:.69});end+=dur;
      }
      return end;
    }
    function sample(now){
      while(cursor<cues.length&&now>=cues[cursor].end)cursor++;
      const c=cues[cursor];if(!c||c.pause||now<c.start)return {level:0,form:0,delivery:c?.delivery};
      const u=(now-c.start)/(c.end-c.start);
      return {level:c.level*Math.sin(Math.PI*u)**.68,form:c.form,delivery:c.delivery};
    }
    return {append,sample};
  }
  function create(){
    const moods={repair:'apologetic',comfort:'concern',delight:'warm',greeting:'warm',ponder:'curious',affirm:'attentive',reserve:'reserved',plain:'neutral'};
    let mouth=textTrack(),shownDelivery='',replyIntent='',userIntent='';
    function infer(line){
      const s=words(line);
      if(/我.{0,3}(?:听岔|听错|记岔|记反|弄反|会错意|搞混)|我(?:说|认)错了/.test(s))return 'repair';
      if(/我琢磨|让我想想|我拿不准|我有点好奇/.test(s))return 'ponder';
      if(/原来如此|原来你是说|这么一说我就懂了/.test(s))return 'affirm';
      const mood=tone(s);return mood==='warm'?'delight':mood==='concern'?'comfort':'';
    }
    let turn=0,userTone='',request=false,explicitWave=false,event='',tail='',current='',lastSay='',replyTone='',replyGreets=false;
    let remembered='',holdUntil=0;
    function begin(text=''){
      mouth=textTrack();turn++;userTone=tone(text);replyIntent='';shownDelivery='';
      userIntent=/你(?:听错|记错|搞错|听岔)|你误会/.test(words(text))?'repair':infer(text);
      const s=words(text);
      explicitWave=!forbidden(s)&&wave(s);
      request=!forbidden(s)&&(reunion(s)||explicitWave||/^(?:白星[，,、]?)?(?:你好|嗨|早上好|晚上好)[呀啊。！!，,]*$/.test(s));
      event='';tail='';current='';lastSay='';replyTone='';replyGreets=false;remembered='';holdUntil=0;
    }
    function append(text,now=performance.now()/1000,delivery=""){
      const joined=(tail+text).slice(-640);
      const parts=joined.split(/(?<=[。！？!?\n])/u);
      tail=/[。！？!?\n]$/.test(joined)?'':parts.at(-1);
      current=parts.filter(p=>p.trim()).at(-1)||current;
      shownDelivery=delivery;return mouth.append(text,now,delivery);
    }
    function sample({phase,level,form,spoken,band,now,delivery}){
      // null selects streamed text (muted); an empty audio clause is silence.
      const say=phase==='responding'?(spoken===null?current:spoken||''):'';
      if(say!==lastSay){
        lastSay=say;replyTone=tone(say);replyIntent=infer(say);
        const s=words(say);
        replyGreets=request && !forbidden(s) && (wave(s)||reunion(s)||/欢迎回来|回来了呀|你回来啦|见到你|欢迎你|嗨|你好呀/.test(s)||(explicitWave&&/好呀|好啊|当然|可以呀/.test(s)));
      }
      if(replyTone){remembered=replyTone;holdUntil=now+2.2;}
      const held=now<holdUntil?remembered:'';
      const inferred=replyTone||held||eventTone[event]||userTone||(band==='低'?'reserved':'neutral');
      const lips=phase==='responding'&&spoken===null&&level===undefined?mouth.sample(now):{level,form};
      const hint=spoken===null?(lips.delivery??shownDelivery):delivery;
      let beat='plain';
      if(say){
        beat=Object.hasOwn(moods,hint)?hint:
          replyGreets?'greeting':replyIntent||userIntent||(inferred==='reserved'?'reserve':'plain');
        if(beat==='greeting'&&(!request||forbidden(words(say))))beat='plain';
        if((userTone==='concern'||event==='user_low')&&beat==='delight'&&!hint)beat='comfort';
      }
      const expression=beat!=='plain'||hint==='plain'?moods[beat]:
        (userTone==='concern'||event==='user_low')&&inferred==='warm'?'concern':inferred;
      return {turn,phase,level:lips.level||0,form:lips.form||0,expression:phase==='idle'?'neutral':expression,attending:userIntent,beat,explicitPlain:hint==='plain',explicitWave,
        greeting:beat==='greeting',accent:phase==='responding'&&Boolean(say)&&Boolean(replyTone)};

    }
    return {begin,append,appraise(value){if(value in eventTone || value==='nothing')event=value;},sample};
  }
  window.BaixingConversation={create};
})();

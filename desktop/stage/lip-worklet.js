/* Audio thread: short-time energy and two spectral contrasts for jaw and lip width. */
class BaixingLips extends AudioWorkletProcessor {
  constructor(){
    super();
    this.cut=[470,1450,3300].map(hz=>1-Math.exp(-2*Math.PI*hz/sampleRate));
    this.low=this.mid=this.high=0;
    this.total=this.body=this.bright=this.n=0;
  }
  process(inputs){
    const samples=inputs[0][0];
    if(!samples)return true;
    const [a,b,c]=this.cut;
    for(let i=0;i<samples.length;i++){
      const x=samples[i];
      this.low+=a*(x-this.low);this.mid+=b*(x-this.mid);this.high+=c*(x-this.high);
      this.total+=x*x;this.body+=(this.mid-this.low)**2;this.bright+=(this.high-this.mid)**2;
    }
    this.n+=samples.length;
    if(this.n>=sampleRate*.014){
      const rms=Math.sqrt(this.total/this.n);
      const level=Math.min(1,Math.max(0,(rms-.005)*6.8));
      const contrast=(this.bright-0.35*this.body)/(this.bright+0.35*this.body+1e-8);
      this.port.postMessage({level,form:level>.035?Math.min(1,Math.max(-1,contrast*1.65)):0,time:currentTime});
      this.total=this.body=this.bright=this.n=0;
    }
    return true;
  }
}
registerProcessor('baixing-lips',BaixingLips);

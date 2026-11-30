/* 白星 · 极简 2D 绑定（canvas 2D，零依赖）
 *
 * 为什么不是真 Live2D：`.cmo3 → .moc3` 只有 Cubism Editor 能导（GUI，没有命令行，
 * 格式也不公开）。这一版用豆包交付的 19 个运行时图层自己搭：
 *   眨眼（眼皮层盖上去）/ 口型（张嘴层随音量纵向拉伸）/ 呼吸 / 头微转 / 视线 / 发丝摆。
 * 以后真拿到 moc3，**换掉渲染层就行，参数驱动这一段（情绪→表情）可以原样复用**。
 *
 * 图层来源与"右眼是镜像补的"这件事，见 `gen_rig.py` 头注释。
 *
 * 坐标：所有图都是 1024×1024 整幅，画的时候只需要按组施加变换。
 */

const RAD = Math.PI / 180;

/** 表情预设：全部只动参数，不换图 —— 这也是 Live2D 的做法。
 *  tilt 是整头歪（正 = 朝她自己的左肩，画面右）；gaze 是 [-1,1] 的相对偏移。 */
export const EXPRESSIONS = {
  calm:     { lid: 0.00, browRaise: 0.0, browTilt: 0.0,  gaze: [0, 0],       tilt: 0.0,  blush: 0.00, mouth: 0.00 },
  smile:    { lid: 0.12, browRaise: -0.1, browTilt: 0.15, gaze: [0, 0.05],   tilt: 0.1,  blush: 0.08, mouth: 0.00 },
  happy:    { lid: 0.45, browRaise: 0.5, browTilt: 0.2,  gaze: [0, 0],       tilt: 0.25, blush: 0.20, mouth: 0.00 },
  shy:      { lid: 0.30, browRaise: -0.2, browTilt: -0.5, gaze: [-0.5, 0.35], tilt: 0.35, blush: 0.40, mouth: 0.00 },
  worry:    { lid: 0.05, browRaise: -0.2, browTilt: -0.9, gaze: [0.2, 0.1],  tilt: -0.2, blush: 0.00, mouth: 0.00, mouthForm: 0.85 },
  sad:      { lid: 0.45, browRaise: -0.3, browTilt: -0.8, gaze: [0, 0.5],    tilt: -0.35, blush: 0.00, mouth: 0.00, mouthForm: 1.0 },
  puzzled:  { lid: 0.00, browRaise: 0.2, browTilt: 0.6,  gaze: [0.6, -0.1],  tilt: 0.6,  blush: 0.00, mouth: 0.00 },
  surprise: { lid: 0.00, browRaise: 0.9, browTilt: 0.2,  gaze: [0, 0],       tilt: 0.0,  blush: 0.00, mouth: 0.22 },
  sleepy:   { lid: 0.72, browRaise: -0.1, browTilt: 0.0, gaze: [0, 0.3],     tilt: -0.3, blush: 0.00, mouth: 0.00 },
  think:    { lid: 0.10, browRaise: 0.1, browTilt: 0.3,  gaze: [-0.7, -0.4], tilt: -0.5, blush: 0.00, mouth: 0.00 },
  hush:     { lid: 0.20, browRaise: 0.3, browTilt: 0.0,  gaze: [0, 0],       tilt: 0.15, blush: 0.00, mouth: 0.05 },
  warm:     { lid: 0.25, browRaise: 0.1, browTilt: 0.3,  gaze: [0, 0.1],     tilt: 0.15, blush: 0.15, mouth: 0.00 },
};

const ZERO = { lid: 0, browRaise: 0, browTilt: 0, gaze: [0, 0], tilt: 0, blush: 0, mouth: 0, mouthForm: 0 };

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const im = new Image();
    im.onload = () => resolve(im);
    im.onerror = () => reject(new Error("图层加载失败: " + src));
    im.src = src;
  });
}

/** 指数平滑：dt 秒内向 target 靠近，tau 越大越慢。 */
const ease = (cur, target, tau, dt) => cur + (target - cur) * (1 - Math.exp(-dt / tau));
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

export class Rig {
  constructor(canvas, rigJson, images) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.rig = rigJson;
    this.img = images;
    this.size = rigJson.canvas;          // 1024

    // 目标值 / 当前值 —— 所有表情都是"改目标，让它自己滑过去"
    this.target = { ...ZERO, gaze: [0, 0] };
    this.cur = { ...ZERO, gaze: [0, 0] };

    // 眨眼
    this.blink = 0;                      // 0 睁 1 闭
    this.blinkPhase = "idle";
    this.blinkT = 0;
    this.nextBlink = 2.4 + Math.random() * 2.5;
    this.autoBlink = true;

    // 口型：外部（TTS 音量）写进 mouthIn，内部做快起慢落。
    // 也可以挂 mouthSource() 每帧现取 —— 页面里就是这么用的（还要管手动滑块）。
    this.mouthIn = 0;
    this.mouthSource = null;
    this.mouth = 0;

    // 鼠标视差
    this.pointer = [0, 0];
    this.follow = true;

    this.t = 0;
    this.frames = 0;
    this.raf = 0;
    this._last = 0;
    this.eyes = {};
    for (const side of ["l", "r"]) {
      const e = rigJson.eyes[side];
      this.eyes[side] = {
        base: images[e.base], iris: images[e.iris], mask: images[e.mask], lid: images[e.lid],
        bbox: e.bbox,           // [x0,y0,x1,y1]
        irisBox: e.iris_bbox,
      };
    }
  }

  setExpression(name, ms = 420) {
    const p = EXPRESSIONS[name] || EXPRESSIONS.calm;
    this.target = { ...p, gaze: [...p.gaze] };
    this.expr = name;
    this.exprMs = ms;
  }

  /** 外部每帧喂 0..1 的音量（TTS 用 RMS）。 */
  setMouth(v) { this.mouthIn = clamp(v, 0, 1); }

  setGaze(x, y) { this.target.gaze = [clamp(x, -1, 1), clamp(y, -1, 1)]; }

  blinkNow() {
    if (this.blinkPhase !== "idle") return;
    this.blinkPhase = "down"; this.blinkT = 0;
  }

  start() {
    if (this.raf) return;
    this._last = performance.now();
    const loop = (now) => {
      const dt = Math.min(0.05, (now - this._last) / 1000);
      this._last = now;
      this.step(dt);
      this.draw();
      this.frames++;
      this.raf = requestAnimationFrame(loop);
    };
    this.raf = requestAnimationFrame(loop);
  }

  stop() { cancelAnimationFrame(this.raf); this.raf = 0; }

  step(dt) {
    this.t += dt;

    // 眨眼状态机：下 70ms / 停 30ms / 上 90ms
    if (this.autoBlink && this.blinkPhase === "idle") {
      this.nextBlink -= dt;
      if (this.nextBlink <= 0) this.blinkNow();
    }
    if (this.blinkPhase !== "idle") {
      this.blinkT += dt;
      if (this.blinkPhase === "down") {
        this.blink = clamp(this.blinkT / 0.07, 0, 1);
        if (this.blinkT >= 0.07) { this.blinkPhase = "hold"; this.blinkT = 0; }
      } else if (this.blinkPhase === "hold") {
        this.blink = 1;
        if (this.blinkT >= 0.03) { this.blinkPhase = "up"; this.blinkT = 0; }
      } else {
        this.blink = 1 - clamp(this.blinkT / 0.09, 0, 1);
        if (this.blinkT >= 0.09) {
          this.blinkPhase = "idle"; this.blink = 0; this.blinkT = 0;
          this.nextBlink = 2.4 + Math.random() * 2.8;
        }
      }
    }

    // 口型：张嘴快（40ms），收回慢（120ms）—— 和真人说话的包络一致
    const mIn = this.mouthSource ? this.mouthSource() : this.mouthIn;
    const tau = mIn > this.mouth ? 0.04 : 0.12;
    this.mouth = ease(this.mouth, clamp(mIn, 0, 1), tau, dt);

    // 表情参数滑过去（400ms 左右）
    const tau2 = 0.16;
    for (const k of ["lid", "browRaise", "browTilt", "tilt", "blush", "mouthForm"]) {
      this.cur[k] = ease(this.cur[k], this.target[k], tau2, dt);
    }
    const gx = this.target.gaze[0] + (this.follow ? this.pointer[0] * 0.55 : 0);
    const gy = this.target.gaze[1] + (this.follow ? this.pointer[1] * 0.35 : 0);
    this.cur.gaze[0] = ease(this.cur.gaze[0], clamp(gx, -1, 1), tau2, dt);
    this.cur.gaze[1] = ease(this.cur.gaze[1], clamp(gy, -1, 1), tau2, dt);
  }

  draw() {
    const ctx = this.ctx;
    const S = this.size;
    const k = this.canvas.width / S;      // 画布像素 / 源坐标
    const r = this.rig;
    const c = this.cur;
    const t = this.t;

    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);

    const breath = Math.sin(t * 2 * Math.PI / 6.4);          // 6.4s 一次
    const sway = Math.sin(t * 2 * Math.PI / 9.3) * 0.6 + c.tilt * 0.4;

    // ── 身体组：呼吸（从底边起）+ 极轻微左右摆 ──
    ctx.setTransform(k, 0, 0, k, 0, 0);
    ctx.translate(S / 2, S);
    ctx.scale(1 + 0.004 * breath, 1 + 0.006 * breath);
    ctx.rotate(sway * 0.35 * RAD);
    ctx.translate(-S / 2, -S);

    const body = ["hair_back", "body"];
    for (const id of body) {
      const L = r.layers.find((x) => x.id === id);
      if (id === "hair_back") {
        // 后发跟着身体摆、但有个滞后 —— 用一个更慢的正弦
        const lag = Math.sin((t - 0.35) * 2 * Math.PI / 9.3) * 0.9;
        ctx.save();
        ctx.translate(510, 900);
        ctx.rotate(lag * 0.5 * RAD);
        ctx.translate(-510, -900);
        ctx.drawImage(this.img[L.file], 0, 0, S, S);
        ctx.restore();
      } else {
        ctx.drawImage(this.img[L.file], 0, 0, S, S);
      }
    }

    // ── 头组：绕脖根转（歪头）+ 微平移 ──
    const [px, py] = r.pivot_head;
    ctx.save();
    ctx.translate(px, py);
    ctx.rotate((c.tilt * 5.5) * RAD);
    ctx.translate(-px, -py);
    // 头跟着鼠标挪一点点（±4px）；眼睛另算，见下面的 gaze
    ctx.translate(this.follow ? this.pointer[0] * 4 : 0, this.follow ? this.pointer[1] * 2 : 0);

    for (const id of ["head", "ear_l", "ear_r", "nose"]) {
      const L = r.layers.find((x) => x.id === id);
      ctx.drawImage(this.img[L.file], 0, 0, S, S);
    }

    // 腮红（程序画的柔光，不占图层）—— 只在需要时出现
    if (c.blush > 0.01) {
      for (const cx of [408, 620]) {
        const g = ctx.createRadialGradient(cx, 400, 4, cx, 400, 62);
        g.addColorStop(0, `rgba(255,132,142,${0.30 * c.blush})`);
        g.addColorStop(1, "rgba(255,132,142,0)");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.ellipse(cx, 400, 62, 42, 0, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // 眼睛：底 → 虹膜（按遮罩裁） → 眼皮盖
    const lidAlpha = Math.max(this.blink, clamp(c.lid, 0, 1));
    for (const side of ["l", "r"]) {
      const e = this.eyes[side];
      ctx.drawImage(e.base, 0, 0, S, S);

      // 虹膜在眼内移动：画到小画布上，用 mask 裁剪，再贴回来
      const [x0, y0, x1, y1] = e.bbox;
      const iw = x1 - x0, ih = y1 - y0;
      const buf = this._buf || (this._buf = document.createElement("canvas"));
      if (buf.width < 256) { buf.width = 256; buf.height = 200; }
      const bctx = buf.getContext("2d");
      bctx.setTransform(1, 0, 0, 1, 0, 0);
      bctx.clearRect(0, 0, buf.width, buf.height);
      bctx.drawImage(e.iris, -x0 + c.gaze[0] * 7, -y0 + c.gaze[1] * 3, S, S);
      bctx.globalCompositeOperation = "destination-in";
      bctx.drawImage(e.mask, -x0, -y0, S, S);
      bctx.globalCompositeOperation = "source-over";
      ctx.drawImage(buf, 0, 0, iw, ih, x0, y0, iw, ih);

      if (lidAlpha > 0.01) {
        // ★ 眼皮**按高度裁**往下放，不是整层淡入。
        //   淡入会露出眼皮下面的眼珠（30% 透明度 = 白内障）。裁切时露出来的是
        //   眼皮自己的皮肤，边缘正好落在闭合时的睫毛线上，像真的垂下来。
        //   lidAlpha ≥ 0.92 直接整层画 —— 眨眼最后那一下必须是干净的。
        const [, ey0, , ey1] = e.bbox;
        if (lidAlpha >= 0.92) {
          ctx.drawImage(e.lid, 0, 0, S, S);
        } else {
          ctx.save();
          ctx.beginPath();
          ctx.rect(0, 0, S, ey0 + (ey1 - ey0) * (lidAlpha * 1.15));
          ctx.clip();
          ctx.drawImage(e.lid, 0, 0, S, S);
          ctx.restore();
        }
      }
    }

    // 眉毛：左右对称旋转（担心里侧的眉头要抬起来）
    for (const side of ["l", "r"]) {
      const b = r.brows[side];
      const [bx0, by0, bx1, by1] = b.bbox;
      const cx = (bx0 + bx1) / 2, cy = (by0 + by1) / 2;
      const dir = side === "l" ? 1 : -1;
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(dir * c.browTilt * 9 * RAD);
      ctx.translate(-cx, -cy);
      ctx.translate(0, -c.browRaise * 6);
      ctx.drawImage(this.img[b.file], 0, 0, S, S);
      ctx.restore();
    }

    // 嘴：闭嘴层常在；张嘴层按音量纵向拉伸（锚在嘴的上沿）
    // mouthForm < 0 时把闭嘴层**上下翻转**画 —— 素材只有一条含笑线，翻过来就是往下撇的嘴角，
    // 用来表达"悲伤/担心"。翻转是硬切换，所以中间会有几帧两层叠着，靠 400ms 的过渡糊过去。
    const mo = this.img[r.mouth.closed];
    const form = c.mouthForm || 0;
    const [mbx0, mby0, mbx2, mby2] = r.mouth.bbox;
    if (form > 0.01) {
      ctx.save();
      ctx.globalAlpha = 1 - form;
      ctx.drawImage(mo, 0, 0, S, S);
      ctx.globalAlpha = form;
      ctx.translate((mbx0 + mbx2) / 2, (mby0 + mby2) / 2);
      ctx.scale(1, -1);
      ctx.translate(-(mbx0 + mbx2) / 2, -(mby0 + mby2) / 2);
      ctx.drawImage(mo, 0, 0, S, S);
      ctx.restore();
    } else {
      ctx.drawImage(mo, 0, 0, S, S);
    }
    const openAmt = clamp(this.mouth, 0, 1);
    if (openAmt > 0.01) {
      const [, my0, , my1] = r.mouth.open_bbox;
      const mc = (my0 + my1) / 2;
      ctx.save();
      ctx.globalAlpha = Math.min(1, openAmt * 2.4);
      ctx.translate(0, mc);
      ctx.scale(1, 0.25 + 0.95 * openAmt);
      ctx.translate(0, -mc);
      ctx.drawImage(this.img[r.mouth.open], 0, 0, S, S);
      ctx.restore();
    }

    // 前发：压在一切之上，带一点点滞后摆动
    const hf = r.hair_front;
    ctx.save();
    ctx.translate(hf.pivot[0], hf.pivot[1]);
    ctx.rotate((c.tilt * 1.1 + Math.sin((t - 0.2) * 2 * Math.PI / 9.3) * 0.25) * RAD);
    ctx.translate(-hf.pivot[0], -hf.pivot[1]);
    ctx.drawImage(this.img[hf.file], 0, 0, S, S);
    ctx.restore();

    ctx.restore();   // 头组
  }
}

/** 读 `rig.json` + 全部图层，返回可直接 start() 的 Rig。 */
export async function createRig(canvas, base = "") {
  const rigJson = await (await fetch(base + "rig.json")).json();
  const files = new Set();
  for (const L of rigJson.layers) files.add(L.file);
  for (const side of ["l", "r"]) {
    const e = rigJson.eyes[side];
    files.add(e.base); files.add(e.iris); files.add(e.mask); files.add(e.lid);
    files.add(rigJson.brows[side].file);
  }
  files.add(rigJson.mouth.open); files.add(rigJson.mouth.closed);
  files.add(rigJson.hair_front.file);

  const list = [...files];
  const loaded = await Promise.all(list.map((f) => loadImage(base + f)));
  const images = {};
  list.forEach((f, i) => { images[f] = loaded[i]; });
  return new Rig(canvas, rigJson, images);
}

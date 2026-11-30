"""白星 · 语音输入 —— 本地转写（faster-whisper + sounddevice）

★ 为什么要它：桌宠上打字别扭，"按住说话"更像在跟人讲话。

★ 为什么录音在**服务端**而不是浏览器：
  pywebview 用的是 WebView2，`getUserMedia` 要不要弹权限框、能不能过，
  取决于 WebView2 的权限回调 —— 不可控。`sounddevice` 直接录，绕开整件事，
  浏览器模式（`--browser`）也能用。

★ 为什么是"按住说话"而不是一直听：
  一直听要唤醒词，费 CPU、费隐私，误触发率还高。按住说话是确定的：
  按下开始、松开结束，转完填进输入框（**不自动发送**，你还能改）。

★ 两个依赖都**懒加载**：没装 / 没麦克风时，聊天必须照常能用 ——
  前端把麦克风按钮置灰，路由回 503 并带一句人话原因。

★ 模型放 D 盘（`config.ASR_MODEL_DIR`），不进仓库 ——
  C 盘只剩约 8GB，small 模型约 480MB，不能往里塞。

用法（`server.py` 的两个路由调这里）：

    asr.begin()   # 按下
    asr.end()     # 松开 → 文字（空串 = 没说 / 太短）
"""

from __future__ import annotations

import threading
import time
from typing import Any

import numpy as np

import config

# 录音状态用一把锁；转写另用一把 ——
# 模型不是线程安全的，而且两段同时转会互相抢 CPU，都变慢。
_rec_lock = threading.Lock()
_asr_lock = threading.Lock()

_stream: Any = None              # sounddevice.InputStream | None
_chunks: list[np.ndarray] = []   # 回调里攒下来的音频块
_started_at: float = 0.0
_model: Any = None               # WhisperModel | None（懒加载）


def available() -> tuple[bool, str]:
    """麦克风现在能不能用。返回 (ok, 原因)；ok=False 时原因是一句人话。

    前端开页面时拿它决定按钮是能按还是灰的。**只查依赖和设备，不加载模型** ——
    加载模型要下几百 MB，不能因为打开页面就触发。
    """
    try:
        import faster_whisper  # noqa: F401  —— 只验存在
    except Exception:
        return False, "没装 faster-whisper（pip install faster-whisper）"
    try:
        import sounddevice as sd
    except Exception:
        return False, "没装 sounddevice（pip install sounddevice）"
    try:
        sd.query_devices(kind="input")
    except Exception as exc:  # 没有输入设备 / 被系统隐私设置禁用
        return False, f"打不开麦克风：{exc}"
    return True, ""


def _load_model() -> Any:
    """第一次真正用的时候才加载（首次会下载模型，可能要几十秒）。"""
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        config.ASR_MODEL_DIR.mkdir(parents=True, exist_ok=True)
        _model = WhisperModel(
            config.ASR_MODEL,
            device="cpu",          # 4GB 显存的卡跑 CPU int8 更省心，也不和聊天抢显存
            compute_type="int8",
            download_root=str(config.ASR_MODEL_DIR),
        )
    return _model


def begin() -> None:
    """按下：开始录。重复调用是**空操作**（指针抖动不会开出两条流）。"""
    global _stream, _chunks, _started_at
    with _rec_lock:
        if _stream is not None:
            return

        import sounddevice as sd

        _chunks = []
        _started_at = time.monotonic()

        def _on_audio(indata: np.ndarray, frames: int, t: Any, status: Any) -> None:
            # 丢帧 / 溢出不致命 —— whisper 对中间缺一小段不敏感，别为此中断录音
            _chunks.append(indata.copy())

        stream = sd.InputStream(
            samplerate=config.ASR_SAMPLE_RATE,
            channels=1,
            dtype="float32",
            callback=_on_audio,
        )
        stream.start()
        _stream = stream


def end() -> str:
    """松开：停流、转写。返回文字；空串 = 没听清 / 太短 / 本来就没在录。"""
    global _stream
    with _rec_lock:
        stream, _stream = _stream, None
        chunks = _chunks

    if stream is None:
        return ""
    try:
        stream.stop()
        stream.close()
    except Exception:
        pass  # 设备被拔掉时 stop 会抛 —— 已经录到的还是可以转

    if not chunks:
        return ""
    audio = np.concatenate(chunks, axis=0).reshape(-1)
    limit = int(config.ASR_MAX_SECONDS * config.ASR_SAMPLE_RATE)
    if audio.size > limit:
        audio = audio[:limit]
    # ★ 太短直接不送模型：whisper 对 0.2 秒的空白会**幻觉**出一句「谢谢你」。
    #   这不是玄学，是它的训练数据里短音频几乎都跟着这类客套话。
    if audio.size < int(0.3 * config.ASR_SAMPLE_RATE):
        return ""

    with _asr_lock:
        model = _load_model()
        # segments 是生成器 —— 真正的推理发生在下面这行 join 迭代的时候
        segments, _info = model.transcribe(
            audio,
            language=config.ASR_LANGUAGE,
            vad_filter=True,       # 掐掉首尾和中间的长静音，短句更准
            beam_size=1,           # 交互场景要的是快，不是最后一分准确率
        )
        return "".join(seg.text for seg in segments).strip()


def cancel() -> None:
    """放弃这一段：停流、**不转写**。指针被系统抢走时用，免得白跑一次推理。"""
    global _stream
    with _rec_lock:
        stream, _stream = _stream, None
    if stream is not None:
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass

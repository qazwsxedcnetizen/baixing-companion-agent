"""桌宠窗口（static/pet.html + js/pet.js + asr.py）的静态检查。

专抓**不报错、但静默失效**的那一类：

  ① 页面挂点被改名 → JS 里 `$("bubble")` 拿到 null，整段逻辑悄悄不跑
  ② `import` 的名字对方没 export → **整个模块图不加载**，页面看着还在其实全死
  ③ `rgba(var(--X), α)` 里 X 不是逗号分隔 → 那条声明被浏览器**直接丢弃**
  ④ ASR 依赖写在模块顶层 → 没装 faster-whisper 时**连服务都起不来**
     （这是本项目的老规矩：AI/重依赖必须可缺省）

跑法（Git Bash，在 companion/ 下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_pet.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_COMPANION = _HERE.parent
_HTML = _COMPANION / "static" / "pet.html"
_JS_DIR = _COMPANION / "static" / "js"
_SERVER = _COMPANION / "server.py"
_ASR = _COMPANION / "asr.py"
_RUN = _COMPANION / "run.py"

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


check("pet.html 存在", _HTML.is_file(), True)
text = _HTML.read_text(encoding="utf-8") if _HTML.is_file() else ""
js_path = _JS_DIR / "pet.js"
js_text = js_path.read_text(encoding="utf-8") if js_path.is_file() else ""


print("\n── ① 页面的挂点都在 ────────────────────────────")
# 少一个 = JS 里拿到 null，那一段逻辑静默不跑（不报错）
for anchor in ("bar", "conn", "stage", "bubble", "input", "send", "mic",
               "voiceToggle", "webToggle", "themeToggle", "close", "statusLine"):
    check(f'id="{anchor}"', f'id="{anchor}"' in text, True)
check("用 module 方式引入 pet.js", 'type="module"' in text and "pet.js" in text, True)
check("画布是 720×720（2× 高清）", 'width="720" height="720"' in text, True)


print("\n── ② ★ import 的名字对方真的 export 了 ─────────")
# 名字对不上 = 浏览器整个模块图不加载，页面看着还在，其实全是死的。
_MISSING: list[str] = []
for _m in re.finditer(r'import\s*\{([^}]*)\}\s*from\s*"([^"]+)"', js_text):
    _names = [n.strip() for n in _m.group(1).split(",") if n.strip()]
    _target = (_JS_DIR / _m.group(2)).resolve()
    _body = _target.read_text(encoding="utf-8") if _target.is_file() else ""
    _exports = set(re.findall(r"export\s+(?:async\s+)?(?:function|const|class)\s+([\w$]+)", _body))
    for _exp in re.finditer(r"export\s*\{([^}]*)\}", _body):
        _exports |= {n.strip().split(" as ")[-1] for n in _exp.group(1).split(",") if n.strip()}
    _MISSING += [f"{n} ← {_target.name}" for n in _names if n not in _exports]
check("import 的名字都在对方文件里 export 了", sorted(_MISSING), [])
check("pet.js 用到的模块文件都在", sorted(
    f.name for f in [(_JS_DIR / m.group(1)).resolve()
                     for m in re.finditer(r'from\s*"([^"]+)"', js_text)] if not f.is_file()
), [])


print("\n── ③ rgba(var(--X), α) 里的 X 必须逗号分隔 ─────")
# 和主界面同一类坑：空格分隔展开成 `rgba(26 23 20, 1)` = 非法，整条声明被丢弃。
_VARS: dict[str, str] = {
    name: value.strip() for name, value in re.findall(r"--([\w-]+):\s*([^;]+);", text)
}
_bad = [
    f"--{name}: {_VARS.get(name, '(未定义)')}"
    for name in re.findall(r"rgba\(\s*var\(--([\w-]+)\)\s*,", text)
    if "," not in _VARS.get(name, "")
]
check("没有空格分隔的变量被塞进 rgba()", _bad, [])


print("\n── ④ ★ ASR 依赖必须是懒加载 ────────────────────")
# 装在顶层的话，没 pip install faster-whisper 的人**连服务都起不来** ——
# 而已有约定是「重依赖可缺省，只有用到时才报」。
_asr_text = _ASR.read_text(encoding="utf-8") if _ASR.is_file() else ""
check("asr.py 存在", _ASR.is_file(), True)
check("顶层没有 import sounddevice", re.search(r"^import sounddevice", _asr_text, re.M) is None, True)
check("顶层没有 from faster_whisper", re.search(r"^from faster_whisper", _asr_text, re.M) is None, True)
check("sounddevice 在函数里 import", re.search(r"^\s+import sounddevice", _asr_text, re.M) is not None, True)
check("faster_whisper 在函数里 import", re.search(r"^\s+from faster_whisper", _asr_text, re.M) is not None, True)


print("\n── ⑤ 后端路由与前端对接 ────────────────────────")
_server_text = _SERVER.read_text(encoding="utf-8") if _SERVER.is_file() else ""
check("server.py 有 /api/asr/begin", '"/api/asr/begin"' in _server_text, True)
check("server.py 有 /api/asr/end", '"/api/asr/end"' in _server_text, True)
check("转写丢进了线程池（to_thread）", "to_thread(asr.end)" in _server_text, True)
check("session/start 回了 asr 状态", '"asr": {"ok"' in _server_text, True)
check("前端调了 begin", '"/api/asr/begin"' in js_text, True)
check("前端调了 end", '"/api/asr/end"' in js_text, True)
_tts_text = (_JS_DIR / "tts.js").read_text(encoding="utf-8")
check("tts.js 导出了 ttsLevel", re.search(r"export\s*\{[^}]*\bttsLevel\b", _tts_text) is not None, True)
check("pet.js 用 ttsLevel 驱动口型", "mouthSource" in js_text and "ttsLevel" in js_text, True)


print("\n── ⑥ 启动方式 ──────────────────────────────────")
_run_text = _RUN.read_text(encoding="utf-8") if _RUN.is_file() else ""
check("run.py 认 --full", '"--full"' in _run_text, True)
check("默认页面是 pet.html", "static/pet.html" in _run_text, True)
check("桌宠窗口无边框", "frameless=True" in _run_text, True)
check("桌宠窗口置顶", "on_top=True" in _run_text, True)
check("拖拽走 PetApi", "js_api=PetApi()" in _run_text, True)
check("没有用 easy_drag=True（会抢输入框选字）", "easy_drag=True" in _run_text, False)

print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)

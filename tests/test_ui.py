"""index.html 的静态检查 —— 专抓**不报错、但静默失效**的 CSS 写法。

起因（2026-10-12 踩的坑）：氛围条**凭空消失**，页面不报任何错、控制台也干净。
根因是这一对写法：

    --ink: 26 23 20;                    /* 空格分隔（CSS4 写法） */
    background: rgba(var(--ink), 1);    /* 展开 → rgba(26 23 20, 1) —— **非法** */

`rgba()` 要**逗号分隔**才能把变量拼进去。非法的那条声明被浏览器**直接丢弃**，
无声无息。CSS 没有编译期，所以只能靠这个测试守着。

跑法（Git Bash，在 companion/ 目录下）：
    PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u tests/test_ui.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_HTML = Path(__file__).resolve().parent.parent / "static" / "index.html"
_JS_DIR = _HTML.parent / "js"
text = _HTML.read_text(encoding="utf-8")
# ★ 2026-10-27 把 TTS / 立绘 / SSE 拆进了 static/js/。
#   壳（HTML + 内联模块）和模块要**拼起来查** —— 不然守了半天的东西换个文件就漏了。
_js = {p.name: p.read_text(encoding="utf-8") for p in sorted(_JS_DIR.glob("*.js"))}
_all = text + "\n" + "\n".join(_js.values())

ok = 0
fail = 0


def check(label: str, got, want) -> None:
    global ok, fail
    good = got == want
    print(f"{'✅' if good else '❌'} {label}: got={got!r} want={want!r}")
    ok, fail = ok + good, fail + (not good)


# 自定义属性的定义（:root 和 body[data-band] 里的都算）
_VARS: dict[str, str] = {
    name: value.strip() for name, value in re.findall(r"--([\w-]+):\s*([^;]+);", text)
}

print("── ① rgba(var(--X), α) 里的 X 必须**逗号分隔** ──")
# 只有逗号分隔，`rgba(var(--X), α)` 才展开成合法的 `rgba(26, 23, 20, α)`
_bad = [
    f"--{name}: {_VARS.get(name, '(未定义)')}"
    for name in re.findall(r"rgba\(\s*var\(--([\w-]+)\)\s*,", text)
    if "," not in _VARS.get(name, "")
]
check("没有空格分隔的变量被塞进 rgba()", _bad, [])

print("\n── ② 氛围条只过渡 opacity（渐变不可插值）────────")
# ★ 另一个踩过的坑：`transition: background` 配 `linear-gradient` —— 渐变之间**不可插值**，
#   浏览器会硬切。浓淡必须走 opacity。
_mood_rule = re.search(r"\.mood-bar\s*\{(.*?)\}", text, re.S)
check("找得到 .mood-bar 规则", _mood_rule is not None, True)
if _mood_rule:
    rule = _mood_rule.group(1)
    check("没有对 background 做 transition", "transition: background" in rule, False)
    check("过渡的是 opacity", "transition: opacity" in rule, True)

print("\n── ③ 空气泡不占位（她先来个停顿时不该出现空盒子）──")
check(".bubble:empty 被隐藏", re.search(r"\.bubble:empty\s*\{[^}]*display:\s*none", text) is not None, True)

print("\n── ④ 关键 DOM 挂点都在 ────────────────────────")
for anchor in ("moodBar", "statusLine", "lastSeen", "input", "send", "log", "scroller",
               "wash", "themeToggle"):
    check(f'id="{anchor}"', f'id="{anchor}"' in text, True)

print("\n── ⑤ ★ 深色主题：变量一个都不能漏 ──────────────")
# 漏一个的后果：那处在夜间主题下**不跟随**，变成浅底上的浅字（看不见）。
# 这种错和"氛围条消失"是同一类 —— 不报错、只是难看。
_light_block = re.search(r":root\s*\{(.*?)\n  \}", text, re.S)
_dark_block = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\n  \}', text, re.S)
check("找得到 :root", _light_block is not None, True)
check("找得到深色块", _dark_block is not None, True)
if _light_block and _dark_block:
    light_vars = set(re.findall(r"--([\w-]+):", _light_block.group(1)))
    dark_vars = set(re.findall(r"--([\w-]+):", _dark_block.group(1)))
    check("深色块没漏掉任何变量", sorted(light_vars - dark_vars), [])
    check("深色块没多出不相干的变量", sorted(dark_vars - light_vars), [])

check("首帧就定主题（避免闪白）", "dataset.theme" in text.split("<style>")[0] or
      "documentElement.dataset.theme" in text, True)

print("\n── ⑥ ★ 状态图：规则引用的 slug 必须都是真图 ────────")
# 起因（2026-10-14）：25 张里只有 2 张在转 —— 因为规则太挑，不是绑错了。
# 规则表改成数据之后，最容易犯的错是**写错一个 slug**（`calm-read` 写成 `calm_read`）：
# 不报错、那张图**永远不显示**，跟氛围条那次是同一类静默失效。
_declared = set(re.findall(r'\{\s*slug:\s*"([\w-]+)"', _all))
_ruled: set[str] = set()
for _m in re.finditer(r"slugs:\s*\[([^\]]*)\]", _all):
    _ruled |= set(re.findall(r'"([\w-]+)"', _m.group(1)))
check("PORTRAITS 表读到了", len(_declared) > 20, True)
check("规则里引用的 slug 全都登记在 PORTRAITS", sorted(_ruled - _declared), [])
check("兜底规则（hit: () => true）有且只有一条", _all.count("hit: () => true"), 1)

print("\n── ⑦ ★ 状态图：登记的表 ⬌ static/portraits 里的文件 ──")
# 两个方向都查：登记了没文件（切过去是空白）、有文件没登记（白做了）。
# 这与"人物图改名 / 转 WebP 时漏一张"是同一个坑。
_pdir = _HTML.parent / "portraits"
check("portraits 目录存在", _pdir.is_dir(), True)
if _pdir.is_dir():
    _files = {p.stem for p in _pdir.glob("*.webp")}
    check("每张登记过的图都有 .webp 文件", sorted(_declared - _files), [])
    check("没有没登记进 PORTRAITS 的图文件", sorted(_files - _declared), [])

print("\n── ⑧ 图鉴页（?portraits=1）挂点齐 ─────────────")
for _anchor in ('id="pfBoard"', 'id="pfGrid"'):
    check(_anchor, _anchor in text, True)
check("图鉴页默认隐藏", re.search(r'id="pfBoard"\s+hidden', text) is not None, True)
check("用 ?portraits 打开", 'has("portraits")' in _all, True)

print("\n── ⑨ 引用的 CSS 变量都定义过（没写错名）────────")
# 只查**没带 fallback** 的那批：带 fallback 的（var(--x, 默认)）漏了不致命。
# ⚠️ 必须**先剥掉注释**再查 —— `.sky` 那段注释里就写着 `rgb(var(--sky-top))`
#    当反例，不剥的话它自己会把检查搞红（第一版就这么红的）。
_code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
_used_nofb = set(re.findall(r"var\(--([\w-]+)\s*\)", _code))
check("没有引用未定义的变量", sorted(_used_nofb - set(_VARS)), [])

print("\n── ⑩ ★ 她出声（TTS）：按钮在、而且**真接上了** ──")
# 这类功能最常见的坏法不是写错，而是**写了没接**：切句函数在、却没人调用它。
for _anchor in ('id="voiceToggle"', 'function setVoice(', 'function ttsFeed(',
                'function ttsPump(', 'function ttsReset('):
    check(_anchor, _anchor in _all, True)
check("开页面会读服务端的 voice", "setVoice(s.voice !== false" in _all, True)
check("字流接进切句", "ttsFeed(data.text)" in _all, True)
check("停顿接进静音段", "ttsPause(data.seconds)" in _all, True)
check("收尾把零头也说了", "ttsFlush()" in _all, True)
check("按停会把声音掐掉", "ttsReset();\n  _activeCtl.abort();" in _all, True)
check("新的一轮作废旧音频", "ttsReset();                                   // 上一轮的音频" in _all, True)
# ★ 纯标点的"句子"不该送去合成（出来是一段静音 mp3，白跑一趟）
check("有纯标点过滤", "_TTS_ONLY_PUNCT.test(clean)" in _all, True)

print("\n── ⑪ ★ 模块接线：拆出去的东西**真的挂上**了 ──────")
# 拆文件最典型的坏法：文件建了、函数搬了，但 index.html 没引 / 引的名字对不上 ——
# 页面一片静默地不工作（和氛围条、rain 那次同一类）。所以两头都要查。
check("js 目录在", _JS_DIR.is_dir(), True)
for _f in ("dom.js", "tts.js", "portrait.js", "sse.js"):
    check(f"js/{_f} 存在", _f in _js, True)
check("壳用的是 module 脚本", '<script type="module">' in text, True)
# 每个 import 进来的名字，目标文件里必须真的导出了（拼错一个名字 = 整个页面不跑）
_MISSING: list[str] = []
for _m in re.finditer(r'import\s*\{([^}]*)\}\s*from\s*"([^"]+)"', text):
    _names = [n.strip() for n in _m.group(1).split(",") if n.strip()]
    _target = _m.group(2).rsplit("/", 1)[-1]
    _body = _js.get(_target, "")
    # ★ 符号里可以带 `$`（dom.js 导出的就是 `$`）—— 只写 \w+ 会把它漏掉
    _exports = set(re.findall(r"export\s+(?:function|const)\s+([\w$]+)", _body))
    for _exp in re.finditer(r"export\s*\{([^}]*)\}", _body):
        _exports |= {n.strip().split(" as ")[-1] for n in _exp.group(1).split(",") if n.strip()}
    _MISSING += [f"{n} ← {_target}" for n in _names if n not in _exports]
check("import 的名字都在对方文件里 export 了", sorted(_MISSING), [])
# 壳里不许残留**只属于模块内部**的符号（拆的时候最容易漏一两行）
_LEAKED = [s for s in ("_ttsOn", "_ttsQueue", "_pfKey", "PORTRAIT_KEYS", "parseSSEBlock")
           if s in text]
check("壳里没有残留模块内部符号", sorted(_LEAKED), [])

print("\n── ⑫ ★ 绑定预览：rig.json 里的每个图层**必须在盘上** ──")
# 素材是 `gen_rig.py` 生成的，rig.json 又手写在同一个脚本里 ——
# 最容易出的错是"改了文件名、忘了重新生成"，页面则是一片空白（不会报错，图 404 而已）。
_RIG_DIR = Path(__file__).resolve().parent.parent / "static" / "live2d"
_RIG_JSON = _RIG_DIR / "rig.json"
if _RIG_JSON.exists():
    _rig = json.loads(_RIG_JSON.read_text(encoding="utf-8"))
    _want: list[str] = [L["file"] for L in _rig["layers"]]
    for _side in ("l", "r"):
        _e = _rig["eyes"][_side]
        _want += [_e["base"], _e["iris"], _e["mask"], _e["lid"], _rig["brows"][_side]["file"]]
    _want += [_rig["mouth"]["open"], _rig["mouth"]["closed"], _rig["hair_front"]["file"]]
    check("rig.json 有图层", len(_want) >= 19, True)
    check("rig.json 引用的文件全在", sorted({f for f in _want if not (_RIG_DIR / f).exists()}), [])
    check("rig.json 里左右眼都齐", sorted(_rig.get("eyes", {})), ["l", "r"])
    check("canvas 尺寸与图层一致", _rig["canvas"], 1024)
else:
    check("rig.json 存在（没生成就跑 gen_rig.py）", _RIG_JSON.exists(), True)

print(f"\n{'=' * 44}\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)

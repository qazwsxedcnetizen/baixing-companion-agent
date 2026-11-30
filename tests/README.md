# companion/tests

白星的**回归测试**。不是 pytest（本仓库没装 pytest），就是普通脚本 —— 全绿退出码 0。

## 怎么跑

在 `companion/` 目录下：

```bash
# 一次跑全部
for t in tests/test_*.py; do
  printf "%-16s " "$(basename $t)"
  PYTHONUTF8=1 PYTHONIOENCODING=utf-8 /d/conda-envs/langchain1.2/python.exe -u "$t" | tail -1
done
```

| 脚本 | 测什么 | 碰 API？ |
|---|---|---|
| `test_mood.py` | 心情：数值 / 轮内回归 / 跨会话衰减 / absent 去重 | 否 |
| `test_prompt.py` | prompt 拼接：事件段的开关、心情三档、体积 | 否 |
| `test_pause.py` | 停顿标记的流式解析（**跨 chunk 切分**、半角容错、flush） | 否 |
| `test_status.py` | 「一句话状态」字幕：三档 × 全部事件 | 否 |
| `test_sse.py` | 服务端 SSE 接线（假模型 + ASGITransport）；★ **标记不许泄漏进正文** | 否 |
| `test_tool_loop.py` | 工具闭环：模型发 tool_call → 执行 → **ToolMessage 回填** → 第二轮流式；没有 key 时礼貌失败；★ DeepSeek 返回优先取 `summary` | 否 |
| `test_turn.py` | 回合的**超时护栏**：★ 她被晾住时要**放弃并作废这一轮**（不许干等、不许落库），且不许误伤"慢但活着" | 否 |
| `test_ui.py` | `index.html` + `static/js/*.js` 静态检查：★ CSS 变量拼进 `rgba()` 必须**逗号分隔**（否则整条声明被静默丢弃）；TTS 的**接线**（切句真的接进了字流、按停真的掐声音）；★ **模块接线**（import 的名字对方真的 export 了、壳里没残留模块内部符号） | 否 |
| `test_pet.py` | 桌宠窗口静态检查：页面挂点齐不齐、★ **import 的名字对方真的 export 了**、★ **ASR 依赖必须是懒加载**（否则没装就起不来）、ASR 路由与前端真接上了、`run.py` 的桌宠窗口参数 | 否 |
| `test_voice.py` | TTS：空文字不合成、只吐 audio 块、★ 短句走缓存而长句不走、合成挂住会被超时掐断 | 否 |
| `test_appraise.py` | 事件自评：解析容错 + 超时/异常兜底；再真调 DeepSeek 看分类准不准 | **是** |

PowerShell 版（单个）：

```powershell
cd D:\kkkk\PythonProject\companion
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"
D:\conda-envs\langchain1.2\python.exe -u tests\test_mood.py
```

## 什么时候该跑

- **改了 `persona.md` / prompt / `config.py` 的事件表之后** → 跑 `test_appraise.py`。
  理由：分类器**不是确定性的**（`temperature=0` 也会抖），人设一改就可能带偏它。
  2026-10-12 就是靠它抓到「嗯 / 哦 / 不知道」三个同类输入给了三种答案（prompt 自相矛盾）。
- **改了回合逻辑（`turn.py`）/ 前端接线（`server.py`）之后** → 跑 `test_sse.py`。
- **改了工具（`tools.py`）/ 工具循环之后** → 跑 `test_tool_loop.py`（不碰 API，假搜索）。
- **改了 `index.html` 或 `static/js/` 下任何一个文件之后** → 跑 `test_ui.py`。
  ⚠️ **ES module 拆开之后有一条新的静默失效**：`import { a }` 里的名字在对方文件里
  没 export（改名漏改 / 拼错），浏览器会**整个模块图不加载** —— 页面看着还在，其实全是死的，
  控制台才有一行 `does not provide an export named`。第 ⑪ 节就是守这个的。
  CSS 没有编译期，写错了**不报错、直接丢弃声明** —— 氛围条曾经就这么凭空消失过。改完顺手用 Edge 无头模式截一张图看一眼：
  `msedge --headless=new --screenshot=out.png --window-size=1120,760 http://127.0.0.1:8001/`
- **改了桌宠（`pet.html` / `js/pet.js` / `asr.py` / `run.py` 的窗口参数）之后** → 跑 `test_pet.py`。
  ⚠️ 它守的两条都是**静默失效**：import 名字对不上 = 整个模块图不加载；
  `asr.py` 顶层写了 `import sounddevice` = 没装依赖的人**连服务都起不来**（重依赖必须可缺省）。
  改完用无头浏览器量一眼：`msedge --headless=new --dump-dom "http://127.0.0.1:8001/static/pet.html?probe=1" | grep PET-`
  —— 期望 `PET-OK`，`broken` 为空、`ink` 大于 10000。
- **改了声音（`voice.py` / TTS 接线 / 音色）之后** → 跑 `test_voice.py` + `test_ui.py`。
  ★ 想验"浏览器里真能播"别用无头截图：`--virtual-time-budget` 下 Chrome **不跑真实媒体解码**，
  探针只会超时。能自动验的是 mp3 帧链完整（`mp3check.py` 那套），"有没有声"得人听。
- ⚠️ **出现 ⚠️ 先再跑一轮看稳不稳，别急着改 prompt** —— 单次采样噪声大。

## 约定

- 每个脚本自带 `ok / fail` 计数，失败退出码 1（方便以后接 CI）
- **碰 API 的部分和不碰的分开写**：前者贵、会抖；后者便宜、确定。只有 `test_appraise.py` 的后半段碰 API
- 测试库写在系统临时目录，不往源码树里丢文件
- `test_sse.py` 用 `httpx.ASGITransport` **在进程内**打 app，不用起 uvicorn；
  假模型 / 假自评通过 `server.create_app(model=…, appraiser=…, memory=…)` 注入

"""停顿标记的流式解析器（v0.3）

她把「（停）」/「（停久）」写在话中间 —— 那是**写给画面的一条指令**，不是文字
（定义见 persona.md 第 2 节：**只有这两档，不写变体**）。

这个模块只干一件事：把流式返回的文本**边收边摘**，把标记变成显式的 `pause` 事件，
同时把净文本留出来落库。为什么要"边收边摘"而不是等全文 ——

  ★ **一个标记可能被切在两个 chunk 里**（`"（停"` + `"）"`）。
    所以见到「（」不能立刻吐出去，得先留着，等看清它到底是不是标记的开头。
    末尾只保留"**可能是标记前缀**"的那几个字符，其余立刻吐 —— 否则「（」会永远卡住。

  ★ **标记常常独占一行**（她把它当舞台提示写：`那就别撑着。\n\n（停）\n\n我在。`）。
    所以摘掉标记时，**它两边的空白要一起收走** —— 否则会留下 `\n\n\n\n`，
    在气泡里撑出三个空行（实测踩过）。收走之后留**一个**换行，当作那口气的落点。

它不知道"停顿该多长"，那由 config.PAUSE_SECONDS 决定（★ 时长写在后端，前端只管执行）。
"""

from __future__ import annotations

from collections.abc import Iterator

# 标记 → 档位名。★ 全角是规范；半角是**容错** —— 模型偶发写半角，别让它漏进正文。
#   （容错放在服务端，模型看不见，所以不存在"教它乱写"的问题。）
_MARKS: dict[str, str] = {
    "（停）": "short",
    "（停久）": "long",
    "(停)": "short",
    "(停久)": "long",
}

# A delivery tag changes the metadata on subsequent text deltas. Nothing extra
# is spoken or stored, and existing plain-text clients can ignore that field.
_DELIVERY = {
    "认错": "repair", "关切": "comfort", "欣喜": "delight", "招呼": "greeting",
    "斟酌": "ponder", "会意": "affirm", "收敛": "reserve", "平叙": "plain",
}
_CUE_START = ("〔意:", "〔意：")
_PREFIXES = (*_MARKS, *_CUE_START)
_MAX_MARK = max(map(len, _PREFIXES))

# 档位 → **规范写法**（全角）。CLI 要原样把标记打出来，靠它还原；前端不需要。
_CANONICAL: dict[str, str] = {"short": "（停）", "long": "（停久）"}

assert set(_CANONICAL.values()) <= set(_MARKS), "规范标记必须都在 _MARKS 里"


def mark_of(kind: str) -> str:
    """档位 → 规范的全角标记。"""
    return _CANONICAL.get(kind, "")


class PauseParser:
    """流式摘标记。用法：

        parser = PauseParser(config.PAUSE_SECONDS)
        async for piece in ...:
            for kind, data in parser.feed(piece):   # kind ∈ {"delta", "pause"}
                ...推给前端...
        for kind, data in parser.flush():           # 收尾（吐出残留文本）
            ...
        memory.add("assistant", parser.reply)       # 落库的是**不含标记**的全文
    """

    def __init__(self, seconds: dict[str, float]) -> None:
        self._delivery = ""
        self._in_cue = False
        self._cue_name = ""
        self._seconds = seconds
        self._buf = ""
        self._reply = ""
        # 尾随空白**先攒住**：后面可能来个标记，那些空白是"给标记留的位置"，得跟它一起走
        self._pending = ""
        self._drop_ws = False  # 刚摘完标记 → 紧跟的空白也吃掉（可能跨 chunk）
        self._pending_break = False  # 攒着"那口气的落点"（一个换行），等下个字来了再吐
        self._started = False  # 整条回复开头的空白不要（气泡顶上会先空一截）

    @property
    def reply(self) -> str:
        """不含标记的全文（要存进数据库的就是它）。"""
        return self._reply

    def feed(self, piece: str) -> Iterator[tuple[str, dict]]:
        """吃进一段新文本，吐出这次的 delta / pause。"""
        self._buf += piece
        while True:
            if self._in_cue:
                pending = self._cue_name + self._buf
                name, end, rest = pending.partition("〕")
                if end and len(name) <= 16 and not any(c in name for c in "。！？\n"):
                    self._delivery = _DELIVERY.get(name.strip(), "")
                    self._buf = rest
                elif not end and len(name) <= 16 and not any(c in name for c in "。！？\n"):
                    self._cue_name = name
                    self._buf = ""
                    break
                else:
                    # A missing delimiter must not consume the following spoken sentence.
                    known = next((k for k in _DELIVERY if pending.startswith(k)), "")
                    self._delivery = _DELIVERY.get(known, "")
                    self._buf = pending[len(known):]
                self._in_cue = False
                self._cue_name = ""
                continue
            hit = self._earliest_mark()
            if hit is None:
                break
            index, mark = hit
            head = self._buf[:index]
            self._buf = self._buf[index + len(mark) :]

            yield from self._emit(head)
            if mark in _CUE_START:
                self._in_cue = True
                continue
            # ★ 标记两边的空白一起收走（`\n\n（停）\n\n` 摘完不能变成 `\n\n\n\n`）；
            #   真有换行的话，留**一个**当那口气的落点。
            had_break = "\n" in self._pending
            self._pending = ""
            if had_break and self._reply:
                self._pending_break = True
            self._drop_ws = True  # 标记后面紧跟的空白也吃掉（可能跨 chunk）
            yield self._pause(mark)

        # 吐掉"确定不是标记开头"的部分，只留可能是前缀的尾巴
        keep = self._prefix_len()
        if len(self._buf) > keep:
            yield from self._emit(self._buf[: len(self._buf) - keep])
            self._buf = self._buf[len(self._buf) - keep :]

    def flush(self) -> Iterator[tuple[str, dict]]:
        """流结束时调用：把残留的尾巴当作普通文本吐出去。

        （比如模型话说到一半就被截断，尾部留了个「（」—— 它只是普通括号。）
        """
        if self._in_cue:
            known = next((k for k in _DELIVERY if self._cue_name.startswith(k)), "")
            if known:
                self._delivery = _DELIVERY[known]
                yield from self._emit(self._cue_name[len(known):])
        elif self._buf != "〔意":
            yield from self._emit(self._buf)
        self._buf = ""
        self._pending = ""  # 结尾攒着的空白**故意不吐** —— 气泡底下不该拖一条空行
        self._pending_break = False

    # ── 内部 ────────────────────────────────────────────

    def _emit(self, text: str) -> Iterator[tuple[str, dict]]:
        """吐文本。★ **尾随空白先攒住** —— 后面可能来个标记，那些空白得跟它一起走（见 feed）。

        顺带做三件事：吃掉标记后的空白 / 去掉整条回复开头的空白 / 补上"那口气的落点"。
        """
        if self._drop_ws:
            text = text.lstrip()
            if not text:
                return  # 还全是空白 —— 继续吃（可能跨 chunk）
            self._drop_ws = False

        self._pending += text
        settled = self._pending.rstrip()
        if not settled:
            return  # 攒着的全是空白，等后面有字再说
        self._pending = self._pending[len(settled) :]

        if not self._started:
            settled = settled.lstrip()
            if not settled:
                return
            self._started = True

        if self._pending_break:
            self._pending_break = False
            yield self._delta("\n")
        yield self._delta(settled)

    def _delta(self, text: str) -> tuple[str, dict]:
        self._reply += text
        data = {"text": text}
        if self._delivery:
            data["delivery"] = self._delivery
        return ("delta", data)

    def _pause(self, mark: str) -> tuple[str, dict]:
        kind = _MARKS[mark]
        return ("pause", {"kind": kind, "seconds": self._seconds.get(kind, 0.0)})

    def _earliest_mark(self) -> tuple[int, str] | None:
        """缓冲区里**最早出现**的完整标记；没有则 None。"""
        best: tuple[int, str] | None = None
        for mark in _PREFIXES:
            index = self._buf.find(mark)
            if index != -1 and (best is None or index < best[0]):
                best = (index, mark)
        return best

    def _prefix_len(self) -> int:
        """缓冲区末尾有多少个字符"可能是某个标记的开头"，必须留着等下一块。"""
        limit = min(_MAX_MARK - 1, len(self._buf))
        for length in range(limit, 0, -1):
            tail = self._buf[-length:]
            if any(mark.startswith(tail) for mark in _PREFIXES):
                return length
        return 0

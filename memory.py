"""白星的记忆库 —— SQLite 持久化（v0.2）

设计要点：
  - **单会话**：白星只有和你这一条时间线，不分 session（那才是"陪伴"的语义）
  - **存全量，只读最近 N 轮**：读多少由 config.MAX_PAIRS_HISTORY 决定。
    存全量是给 v0.5 的向量检索备料 —— 那时候她能"想起"三个月前你说过的话
  - **「上次说话」从库里推**：最后一条 user 消息的时间，不用单独存字段
  - **state 表**：存跨重启的标量状态（通用 key-value）。v0.3 先用它存心情，
    v0.4 的 token 记账、v0.6 的「上次活跃」也能复用 —— 所以做成通用的，不为心情特化

数据库文件：companion/memory.db（已在 .gitignore 里，不会被提交）
"""

from __future__ import annotations

import sqlite3
from threading import RLock
from functools import wraps
from datetime import datetime
from pathlib import Path

import config

Message = dict[str, str]

_SCHEMA: str = """
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_messages_role_id ON messages(role, id);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY, content TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def serialized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            try:
                return method(self, *args, **kwargs)
            except sqlite3.DatabaseError:
                self.conn.rollback()
                raise
    return call


class Memory:
    """白星的记忆库。用完记得 close()。"""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path: Path = db_path or config.MEMORY_DB
        self.conn: sqlite3.Connection = sqlite3.connect(self.db_path, check_same_thread=False)
        self._lock = RLock()
        # WAL：写不阻塞读 —— CLI 和网页（v0.3 起）可能同时开着写同一个库。
        # busy_timeout：万一还是撞上了，等 5 秒再报错，别立刻抛 "database is locked"。
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    @serialized
    def close(self) -> None:
        self.conn.close()

    # ── 读 ──────────────────────────────────────────────

    def recent(self, max_pairs: int) -> list[Message]:
        """最近 max_pairs 轮对话（1 轮 = user + assistant，所以取 max_pairs*2 条）。"""
        return [
            {"role": m["role"], "content": m["content"]}
            for m in self.recent_with_time(max_pairs)
        ]

    @serialized
    def recent_with_time(self, max_pairs: int) -> list[Message]:
        """同 `recent()`，但**多带 `created_at`** —— 前端要靠它按天分组。

        ★ 为什么不直接给 `recent()` 加字段：它的返回值会**原样喂给模型**，
          多一个 key 可能被 LangChain 拒掉（它只认 role / content）。
          所以分成两个方法：喂模型的干净，给前端看的带时间。
        """
        rows = self.conn.execute(
            "SELECT role, content, created_at FROM messages ORDER BY id DESC LIMIT ?",
            (max_pairs * 2,),
        ).fetchall()
        return [
            {"role": role, "content": content, "created_at": created_at}
            for role, content, created_at in reversed(rows)
        ]

    @serialized
    def last_spoke_at(self) -> datetime | None:
        """你上一次开口的时间（最后一条 user 消息）。从来没有过则返回 None。"""
        row = self.conn.execute(
            "SELECT created_at FROM messages WHERE role = 'user' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    @serialized
    def count(self) -> int:
        """库里一共存了多少条消息。"""
        return int(self.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])

    # ── 状态（通用 key-value，见模块 docstring）──────────

    @serialized
    def get_state(self, key: str) -> str | None:
        """读一个状态值；没有则返回 None。"""
        row = self.conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    @serialized
    def set_state(self, key: str, value: str) -> None:
        """写一个状态值（存在则覆盖）。"""
        self.conn.execute(
            "INSERT INTO state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    # ── 写 ──────────────────────────────────────────────

    @serialized
    def add(self, role: str, content: str) -> None:
        """追加一条消息。role 只用 "user" / "assistant"。"""
        self.conn.execute(
            "INSERT INTO messages (role, content, created_at) VALUES (?, ?, ?)",
            (role, content, datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()

    @serialized
    def remember(self, content: str):
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO notes(content) VALUES (?)", (content,))
        return self.conn.execute("SELECT id FROM notes WHERE content=?", (content,)).fetchone()[0]

    @serialized
    def notes(self):
        return self.conn.execute("SELECT id, content FROM notes ORDER BY id DESC").fetchall()

    @serialized
    def forget(self, note_id):
        with self.conn:
            return self.conn.execute("DELETE FROM notes WHERE id=?", (note_id,)).rowcount == 1

    def recall(self, query):
        """在用户明确保存的笔记中按中文双字重合召回，最多两条。"""
        def grams(text):
            text = text.casefold().strip()
            return set(zip(text, text[1:]))
        tokens = grams(query)
        ranked = sorted(((len(tokens & grams(s)), i, s) for i, s in self.notes()), reverse=True)
        return [s for score, _, s in ranked[:2] if score > 0]

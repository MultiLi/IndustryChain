"""数据访问层：仓外数据的**唯一**读写入口。

## 为什么需要它

数据移出代码仓后，"路径在哪"和"能不能写"这两件事不再由目录结构隐式保证。
本模块把两者收进一处：

1. **写守卫**：每个写入口都过 `config.assert_writable()`，
   prod 策展区（`data/` `docs/` 等）默认只读。
2. **路径单一**：能力代码拿到的永远是 `config` 的路径常量，
   不自行拼 `Path("data") / "x.sqlite"`——那样会写到代码仓里。
3. **SQLite 连接统一**：结构化的升级/核验数据都在 SQLite 里，连接只能经
   `open_db(path, write=False/True)` 打开：读连接是 `mode=ro`，写连接先过守卫。

## 约束

`tools/arch_check.py` 会拦住 `ic/` 下绕过本模块的写操作与直接
`sqlite3.connect`。新增写入口时**加到这里**，不要在能力里就地写文件或连库。

## 读不受守卫限制

读多少都行。守卫只防写——因为失效模式是覆盖，不是读取。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from . import config

__all__ = [
    "append_jsonl",
    "exists",
    "list_files",
    "open_db",
    "read_bytes",
    "read_json",
    "read_text",
    "remove",
    "write_bytes",
    "write_json",
    "write_text",
]


# ---------- 读 ----------

def list_files(root: Path, pattern: str = "*") -> list[Path]:
    """列出目录下的文件，按相对路径排序。目录不存在返回空列表。

    排序是契约的一部分：调用方拿它生成产物，顺序飘了重跑就会产出不同内容，
    幂等性校验会红，而"数据没变产物却变了"是最难查的一类问题。
    """
    if not root.is_dir():
        return []
    return sorted(
        (p for p in root.glob(pattern) if p.is_file()),
        key=lambda p: p.relative_to(root).as_posix(),
    )


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------- 写 ----------

def _prepare(path: Path) -> None:
    """写前守卫 + 建父目录。"""
    config.assert_writable(path)
    path.parent.mkdir(parents=True, exist_ok=True)


def write_text(path: Path, text: str) -> None:
    _prepare(path)
    path.write_text(text, encoding="utf-8")


def write_bytes(path: Path, data: bytes) -> None:
    _prepare(path)
    path.write_bytes(data)


def write_json(path: Path, payload: Any) -> None:
    """写 JSON。紧凑分隔符：产物是给前端读的，不是给人读的。"""
    write_text(path, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    """追加一行 JSON。run log 是 append-only 凭证，绝不重写。

    用 `open(..., "a")` 而非 read+write：并发执行能力时不会互相覆盖。
    """
    _prepare(path)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def remove(path: Path) -> None:
    """删除文件。派生库重建会用到——它必须先删掉才能重建。"""
    config.assert_writable(path)
    path.unlink(missing_ok=True)


# ---------- SQLite ----------

def open_db(path: Path, write: bool = False) -> sqlite3.Connection:
    """打开 SQLite 连接（唯一入口）。

    - `write=False`：`mode=ro` 只读连接；库不存在时抛 FileNotFoundError。
    - `write=True`：先过 prod 只读守卫并建父目录；写事务由调用方 `with con:` 提交。
    """
    if write:
        _prepare(path)
        con = sqlite3.connect(str(path))
    else:
        if not path.is_file():
            raise FileNotFoundError(str(path))
        con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout = 5000")
    return con


def exists(path: Path) -> bool:
    return path.exists()


def ensure_layout() -> None:
    """建数据目录骨架。委托 config，本模块只做转发以保持单一入口。"""
    config.ensure_layout()


# 让 arch_check 能识别"经由 store 的写"——它按调用点判断，不看本模块内部。
STORE_WRITERS = frozenset({
    "write_text", "write_bytes", "write_json",
    "append_jsonl", "remove", "ensure_layout", "open_db",
})

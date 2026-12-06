# -*- coding: utf-8 -*-
"""backend/tests/conftest.py —— 08 租废闸命名夹具。

提供题目点名的两个夹具：
* ``lease_void_ok``：到期清件已同票完成的一致世界（闸绿、废徽、租废条三元组齐）；
* ``lease_void_leak``：到期仍活且无条的漏清世界（闸红，错码「租约过期未清」）。

夹具数据来自 /workspace/fixtures/lease_void_*.json（可用环境变量 预置目录 覆盖），
每个夹具独立 tmp 库，互不污染。
"""

from __future__ import annotations

import pathlib
import sys

import pytest

_BACKEND = pathlib.Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.modules.下载租约过期清 import lease_void_gate as 闸  # noqa: E402


class 租废世界:
    """夹具句柄：持有连接与库路径，暴露常用核验/扫废动作。"""

    def __init__(self, con, 库路径: pathlib.Path, 名字: str, 装载结果: dict):
        self.con = con
        self.库路径 = 库路径
        self.名字 = 名字
        self.装载结果 = 装载结果

    def 核对(self, now: float | None = None) -> dict:
        return 闸.核对闸(self.con, now=now)

    def 严格过闸(self, now: float | None = None) -> dict:
        return 闸.过闸(self.con, now=now)

    def 扫废(self, now: float | None = None) -> dict:
        return 闸.扫废(self.con, now=now)

    def 清残(self, now: float | None = None) -> dict:
        return 闸.清残(self.con, now=now)

    def 租废条(self, 件号: str | None = None) -> list[dict]:
        return 闸.读租废条(self.con, 件号)

    def 世代(self) -> dict:
        return 闸.导出租约世代(self.con)

    def 关闭(self) -> None:
        self.con.close()


def _造世界(tmp_path: pathlib.Path, 名字: str) -> 租废世界:
    db = tmp_path / f"{名字}.db"
    con = 闸.打开库(db)
    回 = 闸.装载夹具(con, 名字)
    return 租废世界(con, db, 名字, 回)


@pytest.fixture
def lease_void_ok(tmp_path: pathlib.Path) -> 租废世界:
    w = _造世界(tmp_path, "lease_void_ok")
    yield w
    w.关闭()


@pytest.fixture
def lease_void_leak(tmp_path: pathlib.Path) -> 租废世界:
    w = _造世界(tmp_path, "lease_void_leak")
    yield w
    w.关闭()

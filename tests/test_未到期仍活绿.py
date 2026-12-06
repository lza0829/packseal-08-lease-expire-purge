# -*- coding: utf-8 -*-
"""test_未到期仍活绿.py —— 08 租约到期清件 · 未到期正例必须绿。

联调链路第一拍：短租约注入后，租约钟未到，暂存匣件必须保持「活」，
扫废不得动它、不得凭空造租废条；装核对件列显示 未到期绿。

可独立运行：``python3 test_未到期仍活绿.py``；也可被 pytest 收集。
本文件只用标准库 + lease_void_gate，不依赖 fastapi/pytest。
"""

from __future__ import annotations

import pathlib
import sys
import tempfile


def _接入后端() -> None:
    f = pathlib.Path(__file__).resolve()
    for d in (f.parent, *f.parents):
        if (d / "app" / "modules" / "下载租约过期清" / "lease_void_gate.py").exists():
            sys.path.insert(0, str(d))
            return
        if (d / "backend" / "app" / "modules" / "下载租约过期清" / "lease_void_gate.py").exists():
            sys.path.insert(0, str(d / "backend"))
            return
    raise RuntimeError("找不到 backend/app/modules/下载租约过期清/lease_void_gate.py")


_接入后端()

from app.modules.下载租约过期清 import lease_void_gate as 闸  # noqa: E402


def _新库():
    d = pathlib.Path(tempfile.mkdtemp(prefix="test_未到期仍活_"))
    return 闸.打开库(d / "未到期.db"), d


def test_未到期租约扫废不动件仍活() -> None:
    con, _d = _新库()
    try:
        件 = 闸.造暂存件(con, "包甲", 件号="匣-0001")
        钟 = 1_000_000.0
        约 = 闸.注入短租约(con, 件号=件["件号"], 租期秒=3600.0, now=钟)
        assert 约["租约号"] == "租约-0001" or 约["租约号"].startswith("租约-")
        assert 约["到期秒"] == 钟 + 3600.0

        # 到期前 10 秒核对：必须绿，徽标活，无条。
        核 = 闸.核对闸(con, now=钟 + 10.0)
        assert 核["闸位"] == "通过", 核
        行 = next(r for r in 核["件列"] if r["件号"] == "匣-0001")
        assert 行["活废态"] == "活", 行
        assert 行["匣态"] == "在"
        assert 行["租废条有无"] == "无"
        assert 行["条号"] == ""
        assert 行["租约号"] == 约["租约号"]
        assert 行["闸判"] == 闸.判_未到期

        # 严格过闸不抛错。
        闸.过闸(con, now=钟 + 10.0)

        # 扫废：未到期桶收一件，清成桶必须空。
        报 = 闸.扫废(con, now=钟 + 10.0)
        assert 报["汇总"]["未到期"] == 1, 报["汇总"]
        assert 报["汇总"]["清成"] == 0
        assert 报["汇总"]["异常"] == 0
        assert 报["未到期"][0]["件号"] == "匣-0001"

        # 权威态仍是在；租废簿仍空；回滚楔没有租废票痕。
        匣 = con.execute("SELECT 态 FROM 暂存匣 WHERE 件号='匣-0001'").fetchone()
        assert 匣["态"] == "在"
        assert con.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"] == 0
        assert con.execute("SELECT COUNT(*) c FROM 回滚楔 WHERE 结果 LIKE '%租废%'").fetchone()["c"] == 0

        # 到期前一瞬间再核仍绿。
        核2 = 闸.核对闸(con, now=钟 + 3599.9)
        assert 核2["闸位"] == "通过"
        assert 核2["件列"][0]["活废态"] == "活"
    finally:
        con.close()


def test_真实短租约刚注入未到点仍活() -> None:
    """真实时钟对照：注入一张 30 秒短租约，立刻扫废不得清件。"""
    import time

    con, _d = _新库()
    try:
        件 = 闸.造暂存件(con, "包乙")
        约 = 闸.注入短租约(con, 件号=件["件号"], 租期秒=30.0)
        assert 约["到期秒"] > time.time()
        报 = 闸.扫废(con)  # 用真实时钟
        assert 报["汇总"]["清成"] == 0, 报["汇总"]
        assert 报["汇总"]["未到期"] == 1
        匣 = con.execute("SELECT 态 FROM 暂存匣 WHERE 件号=?", (件["件号"],)).fetchone()
        assert 匣["态"] == "在"
        assert con.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"] == 0
        核 = 闸.核对闸(con)
        assert 核["闸位"] == "通过"
        assert 核["件列"][0]["活废态"] == "活"
    finally:
        con.close()


def test_lease_void_ok夹具本身为绿() -> None:
    """lease_void_ok 夹具：已清世界必须判绿且废徽。"""
    con, _d = _新库()
    try:
        闸.装载夹具(con, "lease_void_ok", now=2_000_000.0)
        核 = 闸.核对闸(con, now=2_000_000.0)
        assert 核["闸位"] == "通过", 核["违规"]
        行 = 核["件列"][0]
        assert 行["件号"] == "匣-0001"
        assert 行["租约号"] == "租约-0001"
        assert 行["条号"] == "租废-0001"
        assert 行["租废条有无"] == "有"
        assert 行["活废态"] == "废"  # 废件禁止画成活
        闸.过闸(con, now=2_000_000.0)
    finally:
        con.close()


def _跑全部() -> int:
    fns = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    败 = 0
    for 名, fn in fns:
        try:
            fn()
            print(f"[PASS] {名}")
        except Exception as e:  # noqa: BLE001
            败 += 1
            print(f"[FAIL] {名}: {type(e).__name__}: {e}")
    print(f"== test_未到期仍活绿：{len(fns) - 败}/{len(fns)} 通过 ==")
    return 1 if 败 else 0


if __name__ == "__main__":
    sys.exit(_跑全部())

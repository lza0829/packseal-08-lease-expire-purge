# -*- coding: utf-8 -*-
"""test_租废半写清残.py —— 08 故障恢复：半截租废拉起后禁假活。

两种半写残态都必须被同票清残收成一致：
* R1 条先写、件未钉废（租废簿有条，暂存匣仍在）：前滚把件钉废，沿用原条号，
  不重复写条；重新拉起（新连接）后徽标必须是「废」。
* R2 件已钉废、条缺失（暂存匣废，租废簿无条）：按三元组补条。

可独立运行：``python3 test_租废半写清残.py``；也可被 pytest 收集。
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
    raise RuntimeError("找不到 backend")


_接入后端()

from app.modules.下载租约过期清 import lease_void_gate as 闸  # noqa: E402


def _新库():
    d = pathlib.Path(tempfile.mkdtemp(prefix="test_租废半写_"))
    return 闸.打开库(d / "半写.db"), d


def test_R1条先写件未废_拉起后前滚禁假活() -> None:
    con, d = _新库()
    钟 = 5_000_000.0
    try:
        # leak 世界：到期 -10s、件在、无条。
        闸.装载夹具(con, "lease_void_leak", now=钟)

        # 故障注入：模拟朴素两步写在中间崩掉——条已落，废件钉未做。
        con.execute(
            "INSERT INTO 租废簿(条号,件号,租约号,世代,时,到期秒) VALUES(?,?,?,?,?,?)",
            ("租废-9001", "匣-0001", "租约-0001", 1, "2026-01-01T00:00:00", 钟 - 10),
        )

        # 半写态被闸识别为残（不是干净绿），此时权威态仍读暂存匣=活（不伪造）。
        核前 = 闸.核对闸(con, now=钟 + 1.0)
        assert 核前["闸位"] == "红"
        行前 = next(r for r in 核前["件列"] if r["件号"] == "匣-0001")
        assert 行前["错码"] == 闸.判_半写残, 行前
        assert 行前["租废条有无"] == "有" and 行前["条号"] == "租废-9001"
        assert 行前["活废态"] == "活"  # 主写通道尚未翻，徽标如实

        # 「拉起」：关连接、用新连接重开同一把库（等价进程重启后读盘）。
        con.close()
        con = 闸.打开库(d / "半写.db")
        核拉起 = 闸.核对闸(con, now=钟 + 1.0)
        assert 核拉起["闸位"] == "红"  # 残态不会因重启自愈成假绿

        # 清残：同票前滚钉废，沿用已存在的条号。
        报 = 闸.清残(con, now=钟 + 2.0)
        assert 报["ok"] is True, 报
        assert 报["汇总"]["半写补齐"] == 1, 报["汇总"]
        补 = 报["半写补齐"][0]
        assert 补["结局"] == 闸.判_半写补齐
        assert 补["条号"] == "租废-9001"
        assert 补["活废态"] == "废"

        # 不重复写条：仍只有这一条，且三元组正确。
        条们 = 闸.读租废条(con, "匣-0001")
        assert len(条们) == 1, 条们
        assert 条们[0]["条号"] == "租废-9001"
        assert 条们[0]["租约号"] == "租约-0001"
        匣 = con.execute("SELECT 态 FROM 暂存匣 WHERE 件号='匣-0001'").fetchone()
        assert 匣["态"] == "废"

        # 再次拉起后必须是绿 + 废徽（禁假活的最终落点）。
        con.close()
        con = 闸.打开库(d / "半写.db")
        核后 = 闸.核对闸(con, now=钟 + 3.0)
        assert 核后["闸位"] == "通过", 核后["违规"]
        行后 = 核后["件列"][0]
        assert 行后["活废态"] == "废" and 行后["匣态"] == "废"
        assert 行后["条号"] == "租废-9001"
        assert 闸.过闸(con, now=钟 + 3.0) == 核后
    finally:
        try:
            con.close()
        except Exception:
            pass


def test_R2件已废无条_清残补条() -> None:
    con, _d = _新库()
    钟 = 6_000_000.0
    try:
        闸.装载夹具(con, "lease_void_leak", now=钟)
        # 故障注入：废件已钉，但租废条缺失（另一半）。
        con.execute("UPDATE 暂存匣 SET 态='废' WHERE 件号='匣-0001'")

        核前 = 闸.核对闸(con, now=钟 + 1.0)
        assert 核前["闸位"] == "红"
        行前 = 核前["件列"][0]
        assert 行前["活废态"] == "废"
        assert 行前["租废条有无"] == "无"
        assert 行前["错码"] == 闸.判_缺条, 行前

        报 = 闸.清残(con, now=钟 + 2.0)
        assert 报["汇总"]["缺条补条"] == 1, 报["汇总"]
        补 = 报["缺条补条"][0]
        assert 补["件号"] == "匣-0001"
        assert 补["租约号"] == "租约-0001"
        assert 补["条号"].startswith("租废-")

        核后 = 闸.核对闸(con, now=钟 + 3.0)
        assert 核后["闸位"] == "通过", 核后["违规"]
        行后 = 核后["件列"][0]
        assert 行后["活废态"] == "废"
        assert 行后["租废条有无"] == "有"
        assert 行后["条号"] == 补["条号"]

        条 = 闸.读租废条(con, "匣-0001")
        assert len(条) == 1
        assert (条[0]["件号"], 条[0]["租约号"], 条[0]["条号"]) == (
            "匣-0001", "租约-0001", 补["条号"],
        )
    finally:
        con.close()


def test_正常同票扫废不产生半写残() -> None:
    """对照：gate 自己的同票事务路径不会留下任何残态。"""
    con, _d = _新库()
    try:
        闸.装载夹具(con, "lease_void_leak", now=7_000_000.0)
        报 = 闸.扫废(con, now=7_000_001.0)
        assert 报["汇总"] == {"清成": 1, "幂等已清": 0, "半写补齐": 0,
                            "缺条补条": 0, "未到期": 0, "异常": 0}, 报["汇总"]
        核 = 闸.核对闸(con, now=7_000_002.0)
        assert 核["闸位"] == "通过"
        assert con.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"] == 1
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
    print(f"== test_租废半写清残：{len(fns) - 败}/{len(fns)} 通过 ==")
    return 1 if 败 else 0


if __name__ == "__main__":
    sys.exit(_跑全部())

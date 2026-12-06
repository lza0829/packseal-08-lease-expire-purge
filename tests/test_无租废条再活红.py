# -*- coding: utf-8 -*-
"""test_无租废条再活红.py —— 08 红线：到期仍活且无租废条，必须红、错码钉死。

* lease_void_leak 夹具：租约过期、件仍活、租废簿无条 → 核对闸红，
  严格过闸抛 ``租废闸错误`` 且 ``错码 == '租约过期未清'``；
* 只读核对不得自行清件（红态必须由扫废/清残来收口）；
* 邻件的租废票按 (件号, 租约号) 严格键匹配，抬不进本件——
  即使邻件已有合法租废条，本件照样红，且本件行条号为空。

可独立运行：``python3 test_无租废条再活红.py``；也可被 pytest 收集。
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
    d = pathlib.Path(tempfile.mkdtemp(prefix="test_无条再活红_"))
    return 闸.打开库(d / "无条红.db"), d


def test_无租废条到期仍活_判红且错码钉死() -> None:
    con, _d = _新库()
    try:
        钟 = 8_000_000.0
        w = 闸.装载夹具(con, "lease_void_leak", now=钟)
        assert w["夹具"] == "lease_void_leak"

        核 = 闸.核对闸(con, now=钟)  # 夹具偏移 -10s，钟点即已到期
        assert 核["闸位"] == "红", 核
        assert 核["错码"] == "租约过期未清"
        assert 闸.错码_租约过期未清 == "租约过期未清"

        行 = next(r for r in 核["件列"] if r["件号"] == "匣-0001")
        assert 行["件号"] == "匣-0001"
        assert 行["租约号"] == "租约-0001"
        assert 行["租废条有无"] == "无"
        assert 行["条号"] == ""
        assert 行["活废态"] == "活"  # 红世界里它确实还活
        assert 行["闸判"] == "租约过期未清"

        # 严格过闸：败方错码钉死。
        try:
            闸.过闸(con, now=钟)
        except 闸.租废闸错误 as e:
            assert e.错码 == "租约过期未清"
            assert "匣-0001" in str(e)
        else:
            raise AssertionError("无条仍活必须让过闸失败闭")

        # 核对是只读：红之后件仍在、条仍无（不能偷看一眼就把世界改绿）。
        assert con.execute("SELECT 态 FROM 暂存匣 WHERE 件号='匣-0001'").fetchone()["态"] == "在"
        assert con.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"] == 0

        # 红线收口必须走扫废：一扫即绿，证明红因正是「未清」而非别的。
        报 = 闸.扫废(con, now=钟 + 1.0)
        assert 报["汇总"]["清成"] == 1, 报["汇总"]
        核后 = 闸.核对闸(con, now=钟 + 2.0)
        assert 核后["闸位"] == "通过"
        assert 核后["件列"][0]["活废态"] == "废"
        assert 核后["件列"][0]["租废条有无"] == "有"
    finally:
        con.close()


def test_邻件租废票抬不进本件() -> None:
    con, _d = _新库()
    try:
        钟 = 9_000_000.0
        # 本件 匣-0001：到期仍活无条（红）。
        # 邻件 匣-0002：已到期且同票清完，持有自己的合法租废条 租废-0002。
        场景 = {
            "夹具": "邻件对照",
            "件": [
                {"件号": "匣-0001", "包号": "包甲", "态": "在"},
                {"件号": "匣-0002", "包号": "包乙", "态": "废"},
            ],
            "租约": [
                {"租约号": "租约-0001", "件号": "匣-0001", "包号": "包甲",
                 "世代": 1, "租期秒": 10, "到期偏移秒": -5},
                {"租约号": "租约-0002", "件号": "匣-0002", "包号": "包乙",
                 "世代": 1, "租期秒": 10, "到期偏移秒": -5, "态": "已清"},
            ],
            "租废条": [
                {"条号": "租废-0002", "件号": "匣-0002", "租约号": "租约-0002", "世代": 1},
            ],
        }
        闸.装载夹具(con, 场景, now=钟)

        核 = 闸.核对闸(con, now=钟)
        assert 核["闸位"] == "红"  # 本件泄漏使整闸红，不被邻件绿掩盖

        本 = next(r for r in 核["件列"] if r["件号"] == "匣-0001")
        邻 = next(r for r in 核["件列"] if r["件号"] == "匣-0002")

        # 邻件票不得抬进本件：本件仍然无条、仍活、错码钉死。
        assert 本["租约号"] == "租约-0001"
        assert 本["租废条有无"] == "无"
        assert 本["条号"] == ""
        assert 本["活废态"] == "活"
        assert 本["错码"] == "租约过期未清"

        # 邻件自己的三元组完好且绿。
        assert 邻["租约号"] == "租约-0002"
        assert 邻["条号"] == "租废-0002"
        assert 邻["租废条有无"] == "有"
        assert 邻["活废态"] == "废"
        assert 邻["错码"] is None

        # 直接按本件读条也只能读到本件的（空），按全局读才见邻条。
        assert 闸.读租废条(con, "匣-0001") == []
        全局 = 闸.读租废条(con)
        assert len(全局) == 1 and 全局[0]["件号"] == "匣-0002"

        # 扫废只清本件，绝不触碰邻件的条号。
        报 = 闸.扫废(con, now=钟 + 1.0)
        assert 报["汇总"]["清成"] == 1
        assert 报["清成"][0]["件号"] == "匣-0001"
        assert 报["清成"][0]["条号"].startswith("租废-")
        条后 = {s["条号"]: s for s in 闸.读租废条(con)}
        assert "租废-0002" in 条后 and 条后["租废-0002"]["件号"] == "匣-0002"
        assert len(条后) == 2  # 邻条原样 + 本件新条
    finally:
        con.close()


def test_错码字符串钉死不随实现改名() -> None:
    assert 闸.错码_租约过期未清 == "租约过期未清"
    assert 闸.租废前缀 == "租废"
    # 红世界经严格闸抛出的异常，其错码属性就是钉死串。
    con, _d = _新库()
    try:
        闸.装载lease_void_leak(con, now=1234567.0)
        try:
            闸.过闸(con, now=1234567.0)
        except 闸.租废闸错误 as e:
            assert e.错码 == "租约过期未清"
        else:
            raise AssertionError("应抛错")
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
    print(f"== test_无租废条再活红：{len(fns) - 败}/{len(fns)} 通过 ==")
    return 1 if 败 else 0


if __name__ == "__main__":
    sys.exit(_跑全部())

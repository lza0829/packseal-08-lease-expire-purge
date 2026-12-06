# -*- coding: utf-8 -*-
"""test_到期清件绿.py —— 08 主链路：注入短租约 → 等到废 → 扫废同票清件 → 核租废条。

断言：
* 到期前闸红，错码钉死「租约过期未清」；
* 到期后扫废，暂存匣件 在→废（唯一权威主写），租废簿同票落条；
* 租废条可核三元组（件号、租约号、条号），条号前缀「租废」；
* 重新开连接（拉起）后仍绿，件徽同源为「废」，不假日活；
* 租约世代可导出 JSON；点验08水位翻绿，清场归零可回翻为 0；
* service 层（API 背后的同一函数）装核对件列同样露出四要素。

可独立运行：``python3 test_到期清件绿.py``；也可被 pytest 收集。
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import time


def _接入后端() -> pathlib.Path:
    f = pathlib.Path(__file__).resolve()
    for d in (f.parent, *f.parents):
        if (d / "app" / "modules" / "下载租约过期清" / "lease_void_gate.py").exists():
            sys.path.insert(0, str(d))
            return d
        if (d / "backend" / "app" / "modules" / "下载租约过期清" / "lease_void_gate.py").exists():
            sys.path.insert(0, str(d / "backend"))
            return d / "backend"
    raise RuntimeError("找不到 backend")


后端 = _接入后端()

from app.modules.下载租约过期清 import lease_void_gate as 闸  # noqa: E402


def _新库() -> tuple[object, pathlib.Path]:
    d = pathlib.Path(tempfile.mkdtemp(prefix="test_到期清件绿_"))
    return 闸.打开库(d / "到期清件.db"), d


def _等到到期(到期秒: float, 上限秒: float = 10.0) -> None:
    deadline = time.time() + 上限秒
    while time.time() < 到期秒 + 0.05 and time.time() < deadline:
        time.sleep(0.05)


def test_注入短租约等到废后到期清件绿() -> None:
    con, d = _新库()
    try:
        件 = 闸.造暂存件(con, "包甲")
        # 真实短租约 1 秒：注入 → 等到废（题目规定动作）。
        约 = 闸.注入短租约(con, 件号=件["件号"], 租期秒=1.0)
        assert 约["件号"] == 件["件号"]
        assert 约["租期秒"] == 1.0
        _等到到期(约["到期秒"])

        # 时钟已过：只读闸必须先报红，且败方错码钉死。
        红 = 闸.核对闸(con)
        assert 红["闸位"] == "红", 红
        assert 红["错码"] == 闸.错码_租约过期未清 == "租约过期未清"
        漏行 = next(r for r in 红["件列"] if r["件号"] == 件["件号"])
        assert 漏行["活废态"] == "活" and 漏行["租废条有无"] == "无"

        # 扫废：同票齐成。
        报 = 闸.扫废(con)
        assert 报["ok"] is True, 报
        assert 报["汇总"]["清成"] == 1, 报["汇总"]
        assert 报["汇总"]["异常"] == 0
        清 = 报["清成"][0]
        assert 清["件号"] == 件["件号"]
        assert 清["租约号"] == 约["租约号"]
        assert 清["条号"].startswith(闸.租废前缀 + "-"), 清["条号"]
        assert 清["结局"] == 闸.判_清成

        # 读租废条：三元组可核。
        条们 = 闸.读租废条(con, 件["件号"])
        assert len(条们) == 1, 条们
        条 = 条们[0]
        assert 条["件号"] == 件["件号"]
        assert 条["租约号"] == 约["租约号"]
        assert 条["条号"] == 清["条号"]
        assert 条["条号"].startswith("租废-")

        # 权威态：暂存匣钉废；徽标同源。
        匣 = con.execute("SELECT 态 FROM 暂存匣 WHERE 件号=?", (件["件号"],)).fetchone()
        assert 匣["态"] == "废"

        # 扫第二遍幂等：不双写、不造第二条。
        报2 = 闸.扫废(con)
        assert 报2["汇总"]["清成"] == 0
        assert 报2["汇总"]["幂等已清"] == 1
        assert con.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"] == 1

        # 拉起（新连接）后核对仍绿，废徽不复活。
        con.close()
        con2 = 闸.打开库(d / "到期清件.db")
        try:
            绿 = 闸.核对闸(con2)
            assert 绿["闸位"] == "通过", 绿["违规"]
            行 = next(r for r in 绿["件列"] if r["件号"] == 件["件号"])
            assert 行["活废态"] == "废"
            assert 行["匣态"] == "废"
            assert 行["租废条有无"] == "有"
            assert 行["条号"] == 清["条号"]
            assert 闸.读水位(con2) == "绿"

            # 导出租约世代落盘并回读。
            世代 = 闸.导出租约世代(con2)
            assert 世代["世代数"] == 1
            g0 = 世代["世代"][0]
            assert (g0["件号"], g0["租约号"], g0["条号"], g0["活废态"]) == (
                件["件号"], 约["租约号"], 清["条号"], "废",
            )
            出 = 闸.写世代文件(con2, d / "租约世代.json")
            回读 = json.loads(出.read_text(encoding="utf-8"))
            assert 回读["世代"][0]["条号"] == 清["条号"]
        finally:
            con2.close()
    finally:
        try:
            con.close()
        except Exception:
            pass


def test_service装核对露出租废条且清场可回翻() -> None:
    """走 service 层（routers 背后同一批函数）验证装核对四要素与 08 水位回翻。"""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="test_08_service_"))
    旧环境 = os.environ.get("数据目录")
    os.environ["数据目录"] = str(tmp)
    try:
        import app.db as dbmod
        旧DATA = dbmod.DATA
        dbmod.DATA = tmp
        try:
            from app import seed, service

            seed.初始化库()
            con = 闸.打开库(tmp / "packseal.db")
            件 = 闸.造暂存件(con, "包甲")
            con.close()

            注 = service.租约注入(件号=件["件号"], 租期秒=1.0)
            assert 注["ok"] is True, 注
            _等到到期(注["到期秒"])

            扫 = service.租约扫废()
            assert 扫["ok"] is True and 扫["汇总"]["清成"] == 1, 扫

            核 = service.装核对()
            assert 核["租废闸位"] == "通过", 核.get("租废违规")
            行 = next(r for r in 核["件列"] if r["件号"] == 件["件号"])
            assert 行["件号"] == 件["件号"]
            assert 行["租约号"] == 注["租约号"]
            assert 行["租废条有无"] == "有"
            assert 行["条号"].startswith("租废-")
            assert 行["活废态"] == "废"
            assert 核["点验08水位"] == "绿"

            条 = service.租废条列表()
            assert 条["ok"] and len(条["行"]) == 1
            世 = service.租约世代()
            assert 世["世代数"] == 1 and 世["世代"][0]["租约号"] == 注["租约号"]

            # 清场归零：租约/租废清空，08 水位回翻为 0（可再跑一轮）。
            零 = service.清场归零()
            assert 零["ok"] and 零["点验08水位"] == "0"
            con3 = 闸.打开库(tmp / "packseal.db")
            try:
                assert con3.execute("SELECT COUNT(*) c FROM 租约簿").fetchone()["c"] == 0
                assert con3.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"] == 0
                assert 闸.读水位(con3) == "0"
            finally:
                con3.close()
        finally:
            dbmod.DATA = 旧DATA
    finally:
        if 旧环境 is None:
            os.environ.pop("数据目录", None)
        else:
            os.environ["数据目录"] = 旧环境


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
    print(f"== test_到期清件绿：{len(fns) - 败}/{len(fns)} 通过 ==")
    return 1 if 败 else 0


if __name__ == "__main__":
    sys.exit(_跑全部())

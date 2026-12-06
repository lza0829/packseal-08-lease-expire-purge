#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/租废条半写.py —— 08 租废闸 · 租废条半写故障注入与清残演练。

模拟朴素「先写租废条、再钉废件」两步票在中间崩溃留下的半截残态，验证：
* R1 条已落、件仍活：重启拉起后**不许假活/假绿**——闸识别为「租废半写残」；
  ``清残`` 在同一票内前滚把暂存匣件钉废、沿用原条号（不双写），再拉起即绿、废徽。
* R2 件已钉废、条缺失：``清残`` 按（件号,租约号）补写租废条，三元组可核。
* 每次关键节点都用**子进程重新打开同一把库**模拟进程拉起，而不是只在同连接里看。

退出码：全部断言通过 0，否则 1。仅依赖标准库 + backend 内 lease_void_gate。

用法：
    python3 scripts/租废条半写.py
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile


def _接入后端() -> pathlib.Path:
    f = pathlib.Path(__file__).resolve()
    for d in (f.parent, *f.parents):
        if (d / "app" / "modules" / "下载租约过期清" / "lease_void_gate.py").exists():
            sys.path.insert(0, str(d))
            return d
        if (d / "backend" / "app" / "modules" / "下载租约过期清" / "lease_void_gate.py").exists():
            sys.path.insert(0, str(d / "backend"))
            return d / "backend"
    raise RuntimeError("找不到 backend/app/modules/下载租约过期清/lease_void_gate.py")


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
except Exception:
    pass

后端 = _接入后端()

from app.modules.下载租约过期清 import lease_void_gate as 闸  # noqa: E402


class 断言簿:
    def __init__(self) -> None:
        self.项: list[tuple[str, bool, str]] = []

    def 查(self, 名: str, 条件: bool, 详情: str = "") -> None:
        self.项.append((名, bool(条件), 详情))
        print(f"  [{'通过' if 条件 else '失败'}] {名}" + (f" —— {详情}" if 详情 and not 条件 else ""))

    def 全过(self) -> bool:
        return all(ok for _, ok, _ in self.项)


_重启核验码 = r"""
import sys, os, json
sys.path.insert(0, os.environ["PACKSEAL_BACKEND"])
from app.modules.下载租约过期清 import lease_void_gate as g
con = g.打开库(sys.argv[1])
核 = g.核对闸(con)
列 = [{"件号": r["件号"], "租约号": r["租约号"], "条号": r["条号"],
       "租废条有无": r["租废条有无"], "活废态": r["活废态"],
       "错码": r["错码"], "闸判": r["闸判"]} for r in 核["件列"]]
print("RESTART_JSON=" + json.dumps({"闸位": 核["闸位"], "错码": 核["错码"], "件列": 列}, ensure_ascii=False))
con.close()
"""


def _子进程拉起核验(db: pathlib.Path, 簿: 断言簿, 标签: str) -> dict:
    env = dict(os.environ)
    env["PACKSEAL_BACKEND"] = str(后端)
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run(
        [sys.executable, "-c", _重启核验码, str(db)],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=30,
    )
    if p.returncode != 0:
        簿.查(f"{标签}·子进程拉起成功", False, p.stderr[-500:])
        return {}
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESTART_JSON=")), "")
    if not line:
        簿.查(f"{标签}·子进程产出核验 JSON", False, p.stdout[-500:])
        return {}
    data = json.loads(line[len("RESTART_JSON="):])
    簿.查(f"{标签}·子进程重新开库核验完成", True, json.dumps(data, ensure_ascii=False))
    print(f"  [{标签} 拉起核验] {json.dumps(data, ensure_ascii=False)}")
    return data


def _演练R1(簿: 断言簿) -> None:
    print("\n== 演练 R1：租废条先写、废件未钉（半截票），拉起 → 清残前滚 ==")
    目录 = pathlib.Path(tempfile.mkdtemp(prefix="租废条半写-R1-"))
    db = 目录 / "半写R1.db"
    钟 = 5_000_000.0

    con = 闸.打开库(db)
    闸.装载夹具(con, "lease_void_leak", now=钟)
    # 故障注入：直接落一条租废条（模拟旧实现两步写的第一步已提交），不动暂存匣。
    con.execute(
        "INSERT INTO 租废簿(条号,件号,租约号,世代,时,到期秒) VALUES(?,?,?,?,?,?)",
        ("租废-9001", "匣-0001", "租约-0001", 1, "2026-01-01T00:00:00", 钟 - 10),
    )
    con.close()
    print(f"  已注入半写残态：{db}（条 租废-9001 已在，匣-0001 仍 在）")

    拉起前 = _子进程拉起核验(db, 簿, "清残前")
    if 拉起前:
        行 = next((r for r in 拉起前["件列"] if r["件号"] == "匣-0001"), {})
        簿.查("拉起后残态判红（禁假绿）", 拉起前.get("闸位") == "红", str(拉起前))
        簿.查("残态错码为「租废半写残」", 行.get("错码") == "租废半写残", str(行))
        簿.查("拉起后件徽如实仍为活（主写未翻，不伪造废）", 行.get("活废态") == "活", str(行))

    con = 闸.打开库(db)
    try:
        报 = 闸.清残(con, now=钟 + 2.0)
        簿.查("清残 ok", 报["ok"] is True, str(报.get("异常")))
        簿.查("R1 命中半写补齐 1 件", 报["汇总"]["半写补齐"] == 1, str(报["汇总"]))
        补 = 报["半写补齐"][0] if 报["半写补齐"] else {}
        簿.查("前滚沿用原条号 租废-9001（不双写）", 补.get("条号") == "租废-9001", str(补))
        条们 = 闸.读租废条(con, "匣-0001")
        簿.查("租废簿仍只有一条", len(条们) == 1, str(条们))
        匣 = con.execute("SELECT 态 FROM 暂存匣 WHERE 件号='匣-0001'").fetchone()
        簿.查("暂存匣已钉废", 匣["态"] == "废", dict(匣))
        核 = 闸.核对闸(con, now=钟 + 3.0)
        簿.查("清残后同连接闸核通过", 核["闸位"] == "通过", str(核["违规"]))
    finally:
        con.close()

    拉起后 = _子进程拉起核验(db, 簿, "清残后")
    if 拉起后:
        行 = next((r for r in 拉起后["件列"] if r["件号"] == "匣-0001"), {})
        簿.查("再次拉起后闸绿（半截租废禁假活的最终落点）", 拉起后.get("闸位") == "通过", str(拉起后))
        簿.查("拉起后件徽为废（废件不画活）", 行.get("活废态") == "废" and 行.get("条号") == "租废-9001", str(行))


def _演练R2(簿: 断言簿) -> None:
    print("\n== 演练 R2：废件已钉、租废条缺失，清残补条 ==")
    目录 = pathlib.Path(tempfile.mkdtemp(prefix="租废条半写-R2-"))
    db = 目录 / "半写R2.db"
    钟 = 6_000_000.0

    con = 闸.打开库(db)
    闸.装载夹具(con, "lease_void_leak", now=钟)
    con.execute("UPDATE 暂存匣 SET 态='废' WHERE 件号='匣-0001'")  # 另一半
    核前 = 闸.核对闸(con, now=钟 + 1.0)
    簿.查("R2 注入后判「租废条缺失」红", 核前["闸位"] == "红" and 核前["错码"] == "租废条缺失",
          str(核前["错码"]))
    报 = 闸.清残(con, now=钟 + 2.0)
    簿.查("R2 命中缺条补条 1 件", 报["汇总"]["缺条补条"] == 1, str(报["汇总"]))
    补 = 报["缺条补条"][0] if 报["缺条补条"] else {}
    簿.查("补写条号前缀为租废且三元组正确",
          str(补.get("条号", "")).startswith("租废-") and 补.get("件号") == "匣-0001"
          and 补.get("租约号") == "租约-0001", str(补))
    核后 = 闸.核对闸(con, now=钟 + 3.0)
    簿.查("补条后闸绿", 核后["闸位"] == "通过", str(核后["违规"]))
    条 = 闸.读租废条(con, "匣-0001")
    簿.查("补条可核 (件号,租约号,条号)", len(条) == 1
          and (条[0]["件号"], 条[0]["租约号"], 条[0]["条号"]) == ("匣-0001", "租约-0001", 补["条号"]),
          str(条))
    con.close()


def _演练同票(簿: 断言簿) -> None:
    print("\n== 演练 C：gate 同票正路不存在半写残 ==")
    目录 = pathlib.Path(tempfile.mkdtemp(prefix="租废条半写-同票-"))
    db = 目录 / "同票.db"
    con = 闸.打开库(db)
    try:
        闸.装载夹具(con, "lease_void_leak", now=7_000_000.0)
        报 = 闸.扫废(con, now=7_000_001.0)
        簿.查("一次扫废即清成且无残桶", 报["汇总"]["清成"] == 1 and 报["汇总"]["异常"] == 0
              and 报["汇总"]["半写补齐"] == 0 and 报["汇总"]["缺条补条"] == 0, str(报["汇总"]))
        簿.查("库内恰一条租废条", con.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"] == 1)
    finally:
        con.close()


def main() -> int:
    print("=" * 72)
    print("Packseal 08 · 租废条半写故障注入与清残（lease_void_gate）")
    print(f"backend = {后端}；python = {sys.executable}")
    print("=" * 72)
    簿 = 断言簿()
    _演练R1(簿)
    _演练R2(簿)
    _演练同票(簿)
    print("\n" + "=" * 72)
    if 簿.全过():
        print(f"[半写清残通过] {len(簿.项)} 项断言全绿：半截拉起不假日活，残态齐成齐败收口。")
        return 0
    败 = [名 for 名, ok, _ in 簿.项 if not ok]
    print(f"[半写清残失败] {len(败)} 项未过：{败}")
    return 1


if __name__ == "__main__":
    sys.exit(main())

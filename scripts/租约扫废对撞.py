#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/租约扫废对撞.py —— 08 租废闸 · 真双线程扫废对撞演练。

做法（真实线程 + 真实 sqlite 文件，不是 mock）：
1. 用 lease_void_leak 世界铺好「租约已过期、件仍活、无租废条」的对撞靶库；
2. 屏障放行 N 个线程，每个线程开**独立连接**同时对同一件跑 ``扫废``；
3. 断言失败闭不变量：
   - 所有线程都不逃异常；
   - 恰好一个线程拿到 ``清成``（CAS claim 赢家），其余读到他票已清（幂等收尾）；
   - 租废簿对 (件号,租约号) 至多一条；暂存匣件最终为「废」；
   - 闸核通过，三元组（件号/租约号/条号）一致；
4. 另起一把红库钉死败方错码 ``租约过期未清``；
5. 邻件租废票隔离复核：邻件有条也不能把本件抬绿。

退出码：全部断言通过 0，否则 1。仅依赖标准库 + backend 内 lease_void_gate。

用法：
    python3 scripts/租约扫废对撞.py                 # 默认双线程
    python3 scripts/租约扫废对撞.py --threads 4
"""

from __future__ import annotations

import argparse
import pathlib
import sys
import tempfile
import threading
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


def _对撞一轮(threads: int, 簿: 断言簿) -> None:
    目录 = pathlib.Path(tempfile.mkdtemp(prefix="租约扫废对撞-"))
    db = 目录 / "对撞.db"
    print(f"\n== 对撞轮：{threads} 线程，库 {db} ==")

    主控 = 闸.打开库(db)
    闸.装载夹具(主控, "lease_void_leak")  # 到期偏移 -10s，装载即过期
    主控.close()

    屏障 = threading.Barrier(threads)
    锁 = threading.Lock()
    战果: list[dict] = []
    异常: list[dict] = []

    def 工人(tid: int) -> None:
        con = None
        try:
            con = 闸.打开库(db)  # 每线程独立连接
            屏障.wait(timeout=15)
            t0 = time.time()
            报 = 闸.扫废(con)
            with 锁:
                战果.append({"tid": tid, "耗时": round(time.time() - t0, 4), "报告": 报})
        except Exception as e:  # noqa: BLE001 —— 对撞中任何逃逸都记为失败
            with 锁:
                异常.append({"tid": tid, "类型": type(e).__name__, "信息": str(e)})
        finally:
            if con is not None:
                con.close()

    线程们 = [threading.Thread(target=工人, args=(i,), name=f"扫废对撞-{i}") for i in range(threads)]
    t_start = time.time()
    for t in 线程们:
        t.start()
    for t in 线程们:
        t.join(timeout=30)
    print(f"  线程全部回收，墙钟 {time.time() - t_start:.3f}s；战果 {len(战果)}，异常 {len(异常)}")

    簿.查("所有扫废线程无逃逸异常", not 异常, str(异常[:2]))
    簿.查("每个线程都拿到结构化报告", len(战果) == threads, f"{len(战果)}/{threads}")

    清成者 = [r for r in 战果 if r["报告"]["汇总"]["清成"] == 1]
    幂等者 = [r for r in 战果 if r["报告"]["汇总"]["幂等已清"] == 1]
    簿.查("恰有一个赢家拿到清成票", len(清成者) == 1,
          f"清成线程={[r['tid'] for r in 清成者]}")
    簿.查("其余线程幂等读到他票已清", len(幂等者) == threads - 1,
          f"幂等线程={[r['tid'] for r in 幂等者]}")
    簿.查("所有报告 ok=True（无异常桶）", all(r["报告"]["ok"] for r in 战果),
          str([r["报告"]["异常"] for r in 战果 if not r["报告"]["ok"]]))

    终 = 闸.打开库(db)
    try:
        件 = 终.execute("SELECT 件号,态 FROM 暂存匣 WHERE 件号='匣-0001'").fetchone()
        条数 = 终.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"]
        条 = 终.execute("SELECT 条号,件号,租约号 FROM 租废簿").fetchone()
        核 = 闸.核对闸(终)
        簿.查("对撞后暂存匣件钉为废（失败闭的终态）", 件 is not None and 件["态"] == "废",
              dict(件) if 件 else "无件")
        簿.查("租废簿同件同约至多一条（无双写）", 条数 == 1, f"条数={条数}")
        簿.查("租废条三元组钉死 (匣-0001/租约-0001/租废-*)",
              条 is not None and 条["件号"] == "匣-0001" and 条["租约号"] == "租约-0001"
              and str(条["条号"]).startswith("租废-"),
              dict(条) if 条 else "无条")
        簿.查("终态闸核通过（活废态与租约号对得上）", 核["闸位"] == "通过", str(核["违规"]))
        行 = next(r for r in 核["件列"] if r["件号"] == "匣-0001")
        簿.查("件徽同源为废，未被画成活", 行["活废态"] == "废" and 行["条号"] == 条["条号"], str(行))
        簿.查("08 水位翻绿", 闸.读水位(终) == "绿", str(闸.读水位(终)))
        print(f"  赢家条号：{条['条号'] if 条 else None}；各线程汇总：")
        for r in sorted(战果, key=lambda x: x["tid"]):
            print(f"    - tid={r['tid']} 耗时={r['耗时']}s 汇总={r['报告']['汇总']}")
    finally:
        终.close()


def _钉死败方错码(簿: 断言簿) -> None:
    print("\n== 败方错码钉死 ==")
    目录 = pathlib.Path(tempfile.mkdtemp(prefix="租废对撞-错码-"))
    con = 闸.打开库(目录 / "红库.db")
    try:
        闸.装载夹具(con, "lease_void_leak")
        try:
            闸.过闸(con)
        except 闸.租废闸错误 as e:
            簿.查("到期仍活败方错码钉死为「租约过期未清」", e.错码 == "租约过期未清",
                  f"实际错码={e.错码!r}")
        else:
            簿.查("到期仍活败方错码钉死为「租约过期未清」", False, "过闸未抛错")
        核 = 闸.核对闸(con)
        簿.查("红库核对错码字段同为钉死串", 核["错码"] == "租约过期未清", str(核["错码"]))
    finally:
        con.close()


def _邻件票隔离(簿: 断言簿) -> None:
    print("\n== 邻件租废票隔离 ==")
    目录 = pathlib.Path(tempfile.mkdtemp(prefix="租废对撞-邻件-"))
    con = 闸.打开库(目录 / "邻件.db")
    try:
        场景 = {
            "夹具": "对撞邻件",
            "件": [
                {"件号": "匣-0001", "包号": "包甲", "态": "在"},
                {"件号": "匣-0002", "包号": "包乙", "态": "废"},
            ],
            "租约": [
                {"租约号": "租约-0001", "件号": "匣-0001", "世代": 1, "到期偏移秒": -5},
                {"租约号": "租约-0002", "件号": "匣-0002", "世代": 1, "到期偏移秒": -5, "态": "已清"},
            ],
            "租废条": [
                {"条号": "租废-0002", "件号": "匣-0002", "租约号": "租约-0002", "世代": 1},
            ],
        }
        闸.装载夹具(con, 场景)
        核 = 闸.核对闸(con)
        本 = next(r for r in 核["件列"] if r["件号"] == "匣-0001")
        簿.查("邻件有合法租废条，本件仍判红", 核["闸位"] == "红" and 本["错码"] == "租约过期未清",
              f"闸位={核['闸位']} 本行={本}")
        簿.查("邻件票抬不进本件（本件条号空）", 本["租废条有无"] == "无" and 本["条号"] == "", str(本))
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="租约扫废真双线程对撞")
    p.add_argument("--threads", type=int, default=2, help="并发扫废线程数（默认 2）")
    args = p.parse_args(argv)

    print("=" * 72)
    print("Packseal 08 · 租约扫废对撞（lease_void_gate）")
    print(f"backend = {后端}")
    print("=" * 72)

    簿 = 断言簿()
    _对撞一轮(max(2, args.threads), 簿)
    _钉死败方错码(簿)
    _邻件票隔离(簿)

    print("\n" + "=" * 72)
    if 簿.全过():
        print(f"[对撞通过] {len(簿.项)} 项断言全绿：双线程扫废齐成齐败、失败闭、错码钉死。")
        return 0
    败 = [名 for 名, ok, _ in 簿.项 if not ok]
    print(f"[对撞失败] {len(败)} 项未过：{败}")
    return 1


if __name__ == "__main__":
    sys.exit(main())

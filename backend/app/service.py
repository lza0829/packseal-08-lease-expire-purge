from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

from app.db import connect, rows
from app.modules.下载租约过期清 import lease_void_gate as 租废闸


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _next(con, prefix: str) -> str:
    n = int(con.execute("SELECT 值 FROM 元 WHERE 键='序号'").fetchone()["值"]) + 1
    con.execute("UPDATE 元 SET 值=? WHERE 键='序号'", (str(n),))
    return f"{prefix}-{n:04d}"


def _digest(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def 情概况() -> dict:
    con = connect()
    g = {
        "求解齐": con.execute("SELECT COUNT(*) c FROM 求解簿 WHERE 态='齐'").fetchone()["c"],
        "暂存在": con.execute("SELECT COUNT(*) c FROM 暂存匣 WHERE 态='在'").fetchone()["c"],
        "解包中": con.execute("SELECT COUNT(*) c FROM 解包阶 WHERE 态='解'").fetchone()["c"],
        "装册活": con.execute("SELECT COUNT(*) c FROM 装册本 WHERE 态='活'").fetchone()["c"],
        "文件挂": con.execute("SELECT COUNT(*) c FROM 文件账 WHERE 态='挂'").fetchone()["c"],
        "半截脏": con.execute("SELECT 值 FROM 元 WHERE 键='半截脏'").fetchone()["值"] == "1",
        "租约数": con.execute("SELECT COUNT(*) c FROM 租约簿").fetchone()["c"],
        "租废条": con.execute("SELECT COUNT(*) c FROM 租废簿").fetchone()["c"],
    }
    con.close()
    return g


def 列表(名: str) -> list[dict]:
    table = {
        "求解簿": "求解簿",
        "暂存匣": "暂存匣",
        "解包阶": "解包阶",
        "装册本": "装册本",
        "文件账": "文件账",
        "回滚楔": "回滚楔",
        "租约簿": "租约簿",
        "租废簿": "租废簿",
    }.get(名)
    if not table:
        return []
    con = connect()
    out = rows(con, f"SELECT * FROM {table} ORDER BY 1")
    con.close()
    return out


def 装核对() -> dict:
    g = 情概况()
    半截 = g["半截脏"]
    齐 = (not 半截) and g["求解齐"] > 0 and g["暂存在"] > 0 and g["装册活"] > 0 and g["文件挂"] > 0
    闸 = 租约核对()
    # 08 租废闸红（到期仍活无条等）时，装核对整体不得判通过——装核对列同屏可核。
    总齐 = 齐 and 闸["闸位"] == "通过"
    return {
        "核对位": "通过" if 总齐 else "未齐",
        "求解齐": g["求解齐"],
        "暂存在": g["暂存在"],
        "装册活": g["装册活"],
        "文件挂": g["文件挂"],
        "半截脏": 半截,
        "租废闸位": 闸["闸位"],
        "租废违规": 闸["违规"],
        "件列": 闸["件列"],
        "点验08水位": 闸.get("水位"),
    }


def 清场归零() -> dict:
    con = connect()
    for t in ("求解簿", "暂存匣", "解包阶", "装册本", "文件账", "回滚楔", "租约簿", "租废簿"):
        con.execute(f"DELETE FROM {t}")
    con.execute("UPDATE 元 SET 值='0' WHERE 键='半截脏'")
    con.execute("UPDATE 元 SET 值='0' WHERE 键='序号'")
    con.execute(
        "INSERT INTO 元(键,值) VALUES('点验08水位','0') "
        "ON CONFLICT(键) DO UPDATE SET 值='0'"
    )
    con.execute("INSERT OR IGNORE INTO 元(键,值) VALUES('短租约秒','2')")
    con.commit()
    con.close()
    return {"ok": True, "装册活": 0, "文件挂": 0, "点验08水位": "0"}


def 求解一撮(目标包: str = "包甲") -> dict:
    con = connect()
    packs = json.loads(con.execute("SELECT 值 FROM 元 WHERE 键='预置包'").fetchone()["值"])
    by = {p["包号"]: p for p in packs}
    if 目标包 not in by:
        con.close()
        return {"ok": False, "错码": "无此包"}
    seen, stack = [], [目标包]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.append(cur)
        for d in by[cur].get("依赖", []):
            stack.append(d)
    摘要 = _digest("|".join(sorted(seen)))
    求解号 = _next(con, "求")
    con.execute(
        "INSERT INTO 求解簿(求解号,目标包,闭包摘要,态) VALUES(?,?,?,?)",
        (求解号, 目标包, 摘要, "齐"),
    )
    con.commit()
    行 = rows(con, "SELECT * FROM 求解簿 WHERE 求解号=?", (求解号,))
    con.close()
    return {"ok": True, "求解号": 求解号, "闭包": seen, "行": 行}


def 落入暂存() -> dict:
    con = connect()
    q = con.execute("SELECT * FROM 求解簿 WHERE 态='齐' ORDER BY 求解号 DESC LIMIT 1").fetchone()
    if not q:
        con.close()
        return {"ok": False, "错码": "无齐求解"}
    packs = json.loads(con.execute("SELECT 值 FROM 元 WHERE 键='预置包'").fetchone()["值"])
    by = {p["包号"]: p for p in packs}
    目标 = q["目标包"]
    seen, stack = [], [目标]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.append(cur)
        for d in by[cur].get("依赖", []):
            stack.append(d)
    出 = []
    for 包号 in seen:
        件号 = _next(con, "匣")
        摘要 = _digest(f"{包号}:{by[包号]['版本']}")
        con.execute(
            "INSERT INTO 暂存匣(件号,包号,摘要,态) VALUES(?,?,?,?)",
            (件号, 包号, 摘要, "在"),
        )
        出.append({"件号": 件号, "包号": 包号})
    con.commit()
    con.close()
    return {"ok": True, "行": 出}


def 推进解包() -> dict:
    con = connect()
    items = rows(con, "SELECT * FROM 暂存匣 WHERE 态='在' ORDER BY 件号")
    if not items:
        con.close()
        return {"ok": False, "错码": "无暂存件"}
    阶们 = []
    for it in items:
        阶号 = _next(con, "阶")
        con.execute(
            "INSERT INTO 解包阶(阶号,包号,进度,态) VALUES(?,?,?,?)",
            (阶号, it["包号"], 100, "齐"),
        )
        阶们.append(阶号)
    con.commit()
    con.close()
    return {"ok": True, "阶号": 阶们, "进度": 100}


def 提交装册() -> dict:
    con = connect()
    q = con.execute("SELECT * FROM 求解簿 WHERE 态='齐' ORDER BY 求解号 DESC LIMIT 1").fetchone()
    items = rows(con, "SELECT * FROM 暂存匣 WHERE 态='在'")
    stages = rows(con, "SELECT * FROM 解包阶 WHERE 态='齐'")
    if not q or not items or not stages:
        con.close()
        return {"ok": False, "错码": "装链未齐"}
    packs = json.loads(con.execute("SELECT 值 FROM 元 WHERE 键='预置包'").fetchone()["值"])
    by = {p["包号"]: p for p in packs}
    册 = []
    账 = []
    for it in items:
        册行号 = _next(con, "册")
        ver = by[it["包号"]]["版本"]
        con.execute(
            "INSERT INTO 装册本(册行号,包号,版本,态) VALUES(?,?,?,?)",
            (册行号, it["包号"], ver, "活"),
        )
        账行号 = _next(con, "账")
        path = _digest(f"/opt/{it['包号']}/{ver}")
        con.execute(
            "INSERT INTO 文件账(账行号,路径摘要,包号,态) VALUES(?,?,?,?)",
            (账行号, path, it["包号"], "挂"),
        )
        册.append(册行号)
        账.append(账行号)
    楔号 = _next(con, "楔")
    con.execute(
        "INSERT INTO 回滚楔(楔号,求解号,结果,时) VALUES(?,?,?,?)",
        (楔号, q["求解号"], "提交成", _now()),
    )
    con.execute("UPDATE 元 SET 值='0' WHERE 键='半截脏'")
    con.commit()
    con.close()
    return {"ok": True, "册行": 册, "账行": 账, "楔号": 楔号}


def 半截提交() -> dict:
    con = connect()
    con.execute("UPDATE 元 SET 值='1' WHERE 键='半截脏'")
    q = con.execute("SELECT 求解号 FROM 求解簿 WHERE 态='齐' ORDER BY 求解号 DESC LIMIT 1").fetchone()
    楔号 = _next(con, "楔")
    con.execute(
        "INSERT INTO 回滚楔(楔号,求解号,结果,时) VALUES(?,?,?,?)",
        (楔号, q["求解号"] if q else "无", "半截回滚", _now()),
    )
    con.commit()
    con.close()
    return {"ok": True, "半截脏": True, "楔号": 楔号}


# ---------------------------------------------------------------------------
# 08 下载租约过期清（租废闸）服务面
# ---------------------------------------------------------------------------

def 租约注入(件号: str | None = None, 租期秒: float | None = None) -> dict:
    """注入一张短租约；缺省挂最新在匣件，租期缺省取 元.短租约秒（seed=2s）。"""
    con = 租废闸.打开库()
    try:
        回 = 租废闸.注入短租约(con, 件号=件号, 租期秒=租期秒)
        return {"ok": True, **回}
    except 租废闸.租废闸错误 as e:
        return {"ok": False, "错码": e.错码, "信息": str(e)}
    finally:
        con.close()


def 租约扫废() -> dict:
    """到期扫废：同票钉废 + 写租废条；多线程对撞由 gate 的 IMMEDIATE+CAS 失败闭。"""
    con = 租废闸.打开库()
    try:
        报告 = 租废闸.扫废(con)
        return {"ok": 报告["ok"], **报告}
    finally:
        con.close()


def 租废清残() -> dict:
    """半写清残：把「条先写件未废 / 件已废条缺失」收成一致态。"""
    con = 租废闸.打开库()
    try:
        报告 = 租废闸.清残(con)
        return {"ok": 报告["ok"], **报告}
    finally:
        con.close()


def 租废条列表(件号: str | None = None) -> dict:
    con = 租废闸.打开库()
    try:
        return {"ok": True, "行": 租废闸.读租废条(con, 件号)}
    finally:
        con.close()


def 租约世代() -> dict:
    """导出租约世代（件号/世代/租约号/到期/租废条/活废态）。"""
    con = 租废闸.打开库()
    try:
        return {"ok": True, **租废闸.导出租约世代(con)}
    finally:
        con.close()


def 租约核对() -> dict:
    """装核对件列的租废闸视角：件号、租废条有无、租约号、活废态。"""
    con = 租废闸.打开库()
    try:
        核 = 租废闸.核对闸(con)
        核["水位"] = 租废闸.读水位(con)
        return {"ok": True, **核}
    finally:
        con.close()

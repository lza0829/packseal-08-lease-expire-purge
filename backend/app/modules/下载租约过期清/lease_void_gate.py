"""租废闸 lease_void_gate —— 装封 Packseal · 08「下载租约过期清」工程袋核心。

权威通道（全袋只留这一条）
--------------------------
活废态的唯一权威是「暂存匣.态」：``在`` = 活，``废`` = 废。
租约到期扫废时，在**同一个写事务票**里完成两件事（齐成齐败）：

1. 用条件 CAS 把暂存匣件由 ``在`` 钉成 ``废``（暂存匣主写）；
2. 向独立「租废簿」写入一条租废条，钉死三元组（件号 / 租约号 / 条号）。

租废簿只是租废条凭证账（按 (件号, 租约号) 持条），**不是第二套活废态**；
装情笺件徽、装核对件列一律读暂存匣同源态，绝不按租废条反推活废。

钉死约定
--------
* 错码 ``租约过期未清``：租约已过到期钟、对应暂存件仍活、且没有匹配租废条。
* 租废条号前缀 ``租废``（形如 ``租废-0001``）；租约号前缀 ``租约``。
* 邻件的租废票按 (件号, 租约号) 严格键匹配，抬不进本件。
* 真双线程对撞：每个线程独立连接，``BEGIN IMMEDIATE`` 串行化 + CAS，
  同一件至多一条租废条；抢不到 claim 的一方读到他票已清，幂等收尾，失败闭。

本模块只依赖 Python 标准库，可被后端 app、tests、scripts 与系统 python 直接导入。
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

# ---------------------------------------------------------------------------
# 钉死常量
# ---------------------------------------------------------------------------

错码_租约过期未清 = "租约过期未清"
ERR_LEASE_EXPIRED_UNPURGED = 错码_租约过期未清  # 英文别名，便于外部调用

租废前缀 = "租废"
LEASE_VOID_PREFIX = 租废前缀
租约前缀 = "租约"
LEASE_PREFIX = 租约前缀

匣态_在 = "在"   # 暂存件：活
匣态_废 = "废"   # 暂存件：废

活态 = "活"
废态 = "废"

# 闸判词（同屏与前端徽标共用）
判_未到期 = "未到期绿"
判_清成 = "到期清件绿"
判_已清 = "已清绿"
判_半写补齐 = "半写补齐绿"
判_缺条补条 = "缺条补条绿"
判_无租约 = "无租约"
判_泄漏 = 错码_租约过期未清
判_半写残 = "租废半写残"
判_缺条 = "租废条缺失"
判_无件 = "租约挂空件"

水位键 = "点验08水位"

# 08 工程袋自己的 DDL。对底座既有表（暂存匣/回滚楔/元）用 IF NOT EXISTS 对齐。
DDL = """
CREATE TABLE IF NOT EXISTS 元(
  键 TEXT PRIMARY KEY,
  值 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 暂存匣(
  件号 TEXT PRIMARY KEY,
  包号 TEXT NOT NULL DEFAULT '',
  摘要 TEXT NOT NULL DEFAULT '',
  态 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 租约簿(
  租约号 TEXT PRIMARY KEY,
  件号 TEXT NOT NULL,
  包号 TEXT NOT NULL DEFAULT '',
  世代 INTEGER NOT NULL DEFAULT 1,
  起秒 REAL NOT NULL DEFAULT 0,
  到期秒 REAL NOT NULL DEFAULT 0,
  租期秒 REAL NOT NULL DEFAULT 0,
  注入时 TEXT NOT NULL DEFAULT '',
  态 TEXT NOT NULL DEFAULT '在约'
);
CREATE TABLE IF NOT EXISTS 租废簿(
  条号 TEXT PRIMARY KEY,
  件号 TEXT NOT NULL,
  租约号 TEXT NOT NULL,
  世代 INTEGER NOT NULL DEFAULT 1,
  时 TEXT NOT NULL DEFAULT '',
  到期秒 REAL NOT NULL DEFAULT 0,
  UNIQUE(件号, 租约号)
);
CREATE INDEX IF NOT EXISTS idx_租约簿_件 ON 租约簿(件号);
CREATE INDEX IF NOT EXISTS idx_租废簿_件 ON 租废簿(件号);
CREATE TABLE IF NOT EXISTS 回滚楔(
  楔号 TEXT PRIMARY KEY,
  求解号 TEXT NOT NULL DEFAULT '',
  结果 TEXT NOT NULL,
  时 TEXT NOT NULL
);
"""


class 租废闸错误(Exception):
    """租废闸失败闭异常；``错码`` 是钉死的对外错码。"""

    def __init__(self, 信息: str, 错码: str = 错码_租约过期未清, 详情: dict | None = None):
        super().__init__(信息)
        self.错码 = 错码
        self.详情 = 详情 or {}


# 英文别名
LeaseVoidGateError = 租废闸错误


# ---------------------------------------------------------------------------
# 路径 / 连接 / schema
# ---------------------------------------------------------------------------

def 后端目录() -> Path:
    """.../backend —— 本文件位于 backend/app/modules/下载租约过期清/。"""
    return Path(__file__).resolve().parents[3]


def 仓库目录() -> Path:
    return Path(__file__).resolve().parents[4]


def 默认库路径() -> Path:
    """与 app.db 同一把库：环境变量 ``数据目录`` 优先，否则 backend/data/packseal.db。"""
    数据目录 = os.environ.get("数据目录")
    if 数据目录:
        return Path(数据目录) / "packseal.db"
    return 后端目录() / "data" / "packseal.db"


def 夹具目录() -> Path:
    return Path(os.environ.get("预置目录", str(仓库目录() / "fixtures")))


def 打开库(path: str | os.PathLike | None = None) -> sqlite3.Connection:
    """打开一把租废闸专用连接（autocommit，事务由本模块显式控制）。"""
    db = Path(path) if path is not None else 默认库路径()
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db), isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=8000")
    初始化库(con)
    return con


连接 = 打开库


def 初始化库(con: sqlite3.Connection) -> None:
    con.executescript(DDL)
    con.execute("INSERT OR IGNORE INTO 元(键,值) VALUES('序号','0')")
    con.execute("INSERT OR IGNORE INTO 元(键,值) VALUES('短租约秒','2')")
    con.execute("INSERT OR IGNORE INTO 元(键,值) VALUES(?, '0')", (水位键,))
    con.commit()


def 记录水位(con: sqlite3.Connection, 水位: str) -> None:
    con.execute(
        "INSERT INTO 元(键,值) VALUES(?,?) "
        "ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
        (水位键, str(水位)),
    )
    con.commit()


def 读水位(con: sqlite3.Connection) -> str | None:
    row = con.execute("SELECT 值 FROM 元 WHERE 键=?", (水位键,)).fetchone()
    return row["值"] if row else None


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _时戳(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(float(ts)))


def _取号(con: sqlite3.Connection, 前缀: str) -> str:
    """全局序号取号（与底座 service._next 同一条 元.序号 序列）。须在写事务内调用。"""
    row = con.execute("SELECT 值 FROM 元 WHERE 键='序号'").fetchone()
    n = int(row["值"]) if row else 0
    n += 1
    con.execute(
        "INSERT INTO 元(键,值) VALUES('序号',?) "
        "ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
        (str(n),),
    )
    return f"{前缀}-{n:04d}"


@contextmanager
def _写票(con: sqlite3.Connection):
    """同票事务：BEGIN IMMEDIATE 抢到写锁再读再写，齐成齐败、对撞串行。"""
    try:
        con.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as e:  # 兼容调用方遗留事务
        if "within a transaction" not in str(e).lower():
            raise
        con.commit()
        con.execute("BEGIN IMMEDIATE")
    try:
        yield
        con.commit()
    except Exception:
        con.rollback()
        raise


def _写楔(con: sqlite3.Connection, 件号: str, 租约号: str, 条号: str, 结果词: str, now: float) -> str:
    """在回滚楔留一张租废票痕，让回滚楔面也能翻到租废条三元组。"""
    楔号 = _取号(con, "楔")
    con.execute(
        "INSERT INTO 回滚楔(楔号,求解号,结果,时) VALUES(?,?,?,?)",
        (楔号, "", f"{结果词} 件={件号} 租约={租约号} 条={条号}", _时戳(now)),
    )
    return 楔号


def _dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def 活废态Of(匣态: str | None) -> str:
    """唯一徽标映射：只认暂存匣权威态；未知值给中性「?」，绝不把废画成活。"""
    if 匣态 == 匣态_在:
        return 活态
    if 匣态 == 匣态_废:
        return 废态
    return "?"


# ---------------------------------------------------------------------------
# 造件 / 注入短租约
# ---------------------------------------------------------------------------

def 造暂存件(
    con: sqlite3.Connection,
    包号: str = "包甲",
    件号: str | None = None,
    态: str = 匣态_在,
    摘要: str = "",
) -> dict:
    """测试/联调造一件暂存匣件（主写通道就是这张表）。"""
    with _写票(con):
        if 件号 is None:
            件号 = _取号(con, "匣")
        con.execute(
            "INSERT INTO 暂存匣(件号,包号,摘要,态) VALUES(?,?,?,?)",
            (件号, 包号, 摘要 or f"{包号}:fixture", 态),
        )
    return {"件号": 件号, "包号": 包号, "态": 态}


def 注入租约(
    con: sqlite3.Connection,
    件号: str,
    租期秒: float = 2.0,
    now: float | None = None,
    租约号: str | None = None,
    包号: str | None = None,
) -> dict:
    """给一件暂存件挂一张下载租约（短租约）。"""
    now = time.time() if now is None else float(now)
    租期秒 = float(租期秒)
    with _写票(con):
        item = con.execute("SELECT * FROM 暂存匣 WHERE 件号=?", (件号,)).fetchone()
        if item is None:
            raise 租废闸错误(f"注入租约失败：无此暂存件 {件号}", 错码="无此暂存件")
        包号 = 包号 or item["包号"] or ""
        世代行 = con.execute("SELECT COALESCE(MAX(世代),0) AS m FROM 租约簿 WHERE 件号=?", (件号,)).fetchone()
        世代 = int(世代行["m"]) + 1
        if 租约号 is None:
            租约号 = _取号(con, 租约前缀)
        到期秒 = now + 租期秒
        con.execute(
            "INSERT INTO 租约簿(租约号,件号,包号,世代,起秒,到期秒,租期秒,注入时,态) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (租约号, 件号, 包号, 世代, now, 到期秒, 租期秒, _时戳(now), "在约"),
        )
    return {
        "租约号": 租约号,
        "件号": 件号,
        "包号": 包号,
        "世代": 世代,
        "起秒": now,
        "到期秒": 到期秒,
        "租期秒": 租期秒,
        "注入时": _时戳(now),
        "态": "在约",
    }


def 注入短租约(
    con: sqlite3.Connection,
    件号: str | None = None,
    租期秒: float | None = None,
    now: float | None = None,
) -> dict:
    """短租约注入入口：不指定件号则挂到最新一件「在」匣件；租期缺省读元.短租约秒（默认 2s）。"""
    if 租期秒 is None:
        row = con.execute("SELECT 值 FROM 元 WHERE 键='短租约秒'").fetchone()
        租期秒 = float(row["值"]) if row else 2.0
    if 件号 is None:
        row = con.execute(
            "SELECT 件号 FROM 暂存匣 WHERE 态=? ORDER BY 件号 DESC LIMIT 1", (匣态_在,)
        ).fetchone()
        if row is None:
            raise 租废闸错误("注入短租约失败：暂存匣无在件", 错码="无在匣件")
        件号 = row["件号"]
    return 注入租约(con, 件号, 租期秒=租期秒, now=now)


# ---------------------------------------------------------------------------
# 夹具装载（lease_void_ok / lease_void_leak）
# ---------------------------------------------------------------------------

def _解析夹具路径(夹具: str, 夹具目录路径: Path | None) -> Path:
    p = Path(夹具)
    if p.suffix == ".json" and p.exists():
        return p
    d = Path(夹具目录路径) if 夹具目录路径 else 夹具目录()
    cand = d / f"{夹具}.json"
    if cand.exists():
        return cand
    if p.exists():
        return p
    raise FileNotFoundError(f"找不到租废夹具：{夹具}（{cand}）")


def 装载夹具(
    con: sqlite3.Connection,
    夹具: str | dict | Path,
    now: float | None = None,
    夹具目录路径: str | Path | None = None,
) -> dict:
    """把 lease_void_ok / lease_void_leak 之类的声明式场景装进库（单票）。

    JSON 结构：{"件":[...], "租约":[...], "租废条":[...]}；
    租约可用 ``到期偏移秒``（相对装载钟）或绝对 ``到期秒``。
    """
    if isinstance(夹具, dict):
        spec = 夹具
        名字 = spec.get("夹具", "inline")
    else:
        path = _解析夹具路径(str(夹具), Path(夹具目录路径) if 夹具目录路径 else None)
        名字 = path.stem
        spec = json.loads(path.read_text(encoding="utf-8"))
    clock = time.time() if now is None else float(now)
    最大序号 = 0

    def 跟踪号(v: str) -> None:
        nonlocal 最大序号
        if "-" in v:
            tail = v.rsplit("-", 1)[-1]
            if tail.isdigit():
                最大序号 = max(最大序号, int(tail))

    with _写票(con):
        for it in spec.get("件", []):
            跟踪号(it["件号"])
            con.execute(
                "INSERT INTO 暂存匣(件号,包号,摘要,态) VALUES(?,?,?,?)",
                (it["件号"], it.get("包号", ""), it.get("摘要", f"fixture:{名字}"), it.get("态", 匣态_在)),
            )
        for lz in spec.get("租约", []):
            跟踪号(lz["租约号"])
            租期 = float(lz.get("租期秒", 10))
            if "到期秒" in lz:
                到期 = float(lz["到期秒"])
            else:
                到期 = clock + float(lz.get("到期偏移秒", -租期))
            起 = float(lz.get("起秒", 到期 - 租期))
            con.execute(
                "INSERT INTO 租约簿(租约号,件号,包号,世代,起秒,到期秒,租期秒,注入时,态) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    lz["租约号"], lz["件号"], lz.get("包号", ""), int(lz.get("世代", 1)),
                    起, 到期, 租期, lz.get("注入时", _时戳(起)), lz.get("态", "在约"),
                ),
            )
        for sl in spec.get("租废条", []):
            跟踪号(sl["条号"])
            con.execute(
                "INSERT INTO 租废簿(条号,件号,租约号,世代,时,到期秒) VALUES(?,?,?,?,?,?)",
                (
                    sl["条号"], sl["件号"], sl["租约号"], int(sl.get("世代", 1)),
                    sl.get("时", _时戳(clock)), float(sl.get("到期秒", clock)),
                ),
            )
        if 最大序号:
            con.execute(
                "INSERT INTO 元(键,值) VALUES('序号',?) "
                "ON CONFLICT(键) DO UPDATE SET 值=MAX(CAST(值 AS INTEGER), excluded.值)",
                (str(最大序号),),
            )
    return {"夹具": 名字, "钟": clock, "规格": spec}


装载lease_void_ok = lambda con, now=None: 装载夹具(con, "lease_void_ok", now=now)  # noqa: E731
装载lease_void_leak = lambda con, now=None: 装载夹具(con, "lease_void_leak", now=now)  # noqa: E731


# ---------------------------------------------------------------------------
# 扫废：同票清件 / 半写清残
# ---------------------------------------------------------------------------

def _处置一件(con: sqlite3.Connection, 租约行: sqlite3.Row, now: float) -> dict:
    租约号 = 租约行["租约号"]
    件号 = 租约行["件号"]
    世代 = int(租约行["世代"] or 1)
    到期秒 = float(租约行["到期秒"])
    已到期 = 到期秒 <= now

    with _写票(con):
        item = con.execute("SELECT 件号,包号,态 FROM 暂存匣 WHERE 件号=?", (件号,)).fetchone()
        if item is None:
            # 租约挂空件：绝不能去碰别的件（邻件票抬不进本件的另一面）。
            return {"件号": 件号, "租约号": 租约号, "世代": 世代, "结局": 判_无件,
                    "错码": "无此暂存件"}
        slip = con.execute(
            "SELECT 条号 FROM 租废簿 WHERE 件号=? AND 租约号=?", (件号, 租约号)
        ).fetchone()

        if not 已到期:
            return {"件号": 件号, "租约号": 租约号, "世代": 世代, "结局": 判_未到期,
                    "活废态": 活废态Of(item["态"]), "条号": slip["条号"] if slip else ""}

        if item["态"] == 匣态_废:
            if slip is not None:
                return {"件号": 件号, "租约号": 租约号, "世代": 世代, "条号": slip["条号"],
                        "结局": 判_已清, "活废态": 废态}
            # 残 R2：暂存匣已钉废（权威态已落），租废条缺失 → 同票补条。
            条号 = _取号(con, 租废前缀)
            con.execute(
                "INSERT INTO 租废簿(条号,件号,租约号,世代,时,到期秒) VALUES(?,?,?,?,?,?)",
                (条号, 件号, 租约号, 世代, _时戳(now), 到期秒),
            )
            _写楔(con, 件号, 租约号, 条号, "租废缺条补写", now)
            con.execute("UPDATE 租约簿 SET 态='已清' WHERE 租约号=?", (租约号,))
            return {"件号": 件号, "租约号": 租约号, "世代": 世代, "条号": 条号,
                    "结局": 判_缺条补条, "活废态": 废态}

        # item 态 == 在
        if slip is not None:
            # 残 R1：租废条已落、废件钉未做（半截票拉起）→ 前滚钉废，禁假活。
            cur = con.execute(
                "UPDATE 暂存匣 SET 态=? WHERE 件号=? AND 态=?",
                (匣态_废, 件号, 匣态_在),
            )
            if cur.rowcount != 1:
                raise 租废闸错误(
                    f"半写补齐 claim 失败：{件号}", 错码="扫废对撞失败闭"
                )
            _写楔(con, 件号, 租约号, slip["条号"], "租废半写前滚", now)
            con.execute("UPDATE 租约簿 SET 态='已清' WHERE 租约号=?", (租约号,))
            return {"件号": 件号, "租约号": 租约号, "世代": 世代, "条号": slip["条号"],
                    "结局": 判_半写补齐, "活废态": 废态}

        # 正路：到期 + 仍活 + 无条 → 同票 CAS 钉废 + 写租废条 + 回滚楔痕。
        cur = con.execute(
            "UPDATE 暂存匣 SET 态=? WHERE 件号=? AND 态=?",
            (匣态_废, 件号, 匣态_在),
        )
        if cur.rowcount != 1:
            # IMMEDIATE 串行下不应到达；到达即对撞落败，失败闭并钉死错码。
            raise 租废闸错误(
                f"到期仍活件 {件号} 的清件 claim 被他票抢走",
                错码=错码_租约过期未清,
            )
        条号 = _取号(con, 租废前缀)
        con.execute(
            "INSERT INTO 租废簿(条号,件号,租约号,世代,时,到期秒) VALUES(?,?,?,?,?,?)",
            (条号, 件号, 租约号, 世代, _时戳(now), 到期秒),
        )
        _写楔(con, 件号, 租约号, 条号, "租废同票清件", now)
        con.execute("UPDATE 租约簿 SET 态='已清' WHERE 租约号=?", (租约号,))
        return {"件号": 件号, "租约号": 租约号, "世代": 世代, "条号": 条号,
                "结局": 判_清成, "活废态": 废态}


_桶映射 = {
    判_清成: "清成",
    判_已清: "幂等已清",
    判_半写补齐: "半写补齐",
    判_缺条补条: "缺条补条",
    判_未到期: "未到期",
    判_无件: "异常",
}


def 扫废(con: sqlite3.Connection, now: float | None = None) -> dict:
    """扫一遍全部租约并同票清件/清残。返回分项报告；对撞时多线程各持连接调用也安全。"""
    clock = time.time() if now is None else float(now)
    报告: dict[str, Any] = {
        "ok": True,
        "扫时": _时戳(clock),
        "清成": [],
        "幂等已清": [],
        "半写补齐": [],
        "缺条补条": [],
        "未到期": [],
        "异常": [],
    }
    for r in con.execute("SELECT * FROM 租约簿 ORDER BY 租约号").fetchall():
        try:
            out = _处置一件(con, r, clock)
        except 租废闸错误 as e:
            报告["ok"] = False
            报告["异常"].append({"件号": r["件号"], "租约号": r["租约号"],
                                "错码": e.错码, "信息": str(e)})
            continue
        桶 = _桶映射.get(out["结局"], "异常")
        报告[桶].append(out)
        if 桶 == "异常" and out.get("错码"):
            报告["ok"] = False
    报告["汇总"] = {k: len(报告[k]) for k in ("清成", "幂等已清", "半写补齐", "缺条补条", "未到期", "异常")}
    记录水位(con, "红" if 报告["异常"] or not 报告["ok"] else "绿")
    return 报告


租约扫废 = 扫废
sweep_void = 扫废


def 清残(con: sqlite3.Connection, now: float | None = None) -> dict:
    """半写清残入口：复用同票处置，把 R1（有条未废）/R2（已废无条）收成一致态。"""
    报告 = 扫废(con, now=now)
    报告["清残"] = True
    return 报告


recover_residue = 清残


# ---------------------------------------------------------------------------
# 只读核对：装核对件列 / 过闸
# ---------------------------------------------------------------------------

def 件核对列(con: sqlite3.Connection, now: float | None = None) -> list[dict]:
    """装核对件列：每件一行，列 件号 / 租废条有无 / 租约号 / 活废态（+条号/闸判/错码）。

    活废态只取自暂存匣（同源主写）；租废条按 (件号, 最新租约号) 严格匹配，
    邻件票不可能落入本件行。
    """
    clock = time.time() if now is None else float(now)
    items = con.execute("SELECT * FROM 暂存匣 ORDER BY 件号").fetchall()
    leases = con.execute("SELECT * FROM 租约簿 ORDER BY 世代 ASC, 租约号 ASC").fetchall()
    slips = con.execute("SELECT * FROM 租废簿").fetchall()
    slip_by_key = {(s["件号"], s["租约号"]): s for s in slips}

    latest_lease: dict[str, sqlite3.Row] = {}
    lease_count: dict[str, int] = {}
    for lz in leases:
        latest_lease[lz["件号"]] = lz  # 已按世代升序，最后一条即最新世代
        lease_count[lz["件号"]] = lease_count.get(lz["件号"], 0) + 1

    列: list[dict] = []
    for it in items:
        件号 = it["件号"]
        行: dict[str, Any] = {
            "件号": 件号,
            "包号": it["包号"],
            "活废态": 活废态Of(it["态"]),
            "匣态": it["态"],
            "租约号": "",
            "世代": 0,
            "租约世代数": lease_count.get(件号, 0),
            "到期秒": None,
            "租约到期": False,
            "租废条有无": "无",
            "条号": "",
            "闸判": 判_无租约,
            "错码": None,
        }
        lz = latest_lease.get(件号)
        if lz is not None:
            到期 = float(lz["到期秒"])
            key = (件号, lz["租约号"])
            sl = slip_by_key.get(key)
            行.update({
                "租约号": lz["租约号"],
                "世代": int(lz["世代"] or 1),
                "到期秒": 到期,
                "租约到期": 到期 <= clock,
                "租废条有无": "有" if sl is not None else "无",
                "条号": sl["条号"] if sl is not None else "",
            })
            if 到期 > clock:
                行["闸判"] = 判_未到期
            elif it["态"] == 匣态_在 and sl is None:
                # 钉死的红：到期仍活、无条。
                行["闸判"] = 判_泄漏
                行["错码"] = 错码_租约过期未清
            elif it["态"] == 匣态_在 and sl is not None:
                行["闸判"] = 判_半写残
                行["错码"] = 判_半写残
            elif it["态"] == 匣态_废 and sl is None:
                行["闸判"] = 判_缺条
                行["错码"] = 判_缺条
            else:
                行["闸判"] = 判_清成 if lz["态"] == "已清" else 判_已清
        列.append(行)
    return 列


def 核对闸(con: sqlite3.Connection, now: float | None = None) -> dict:
    """只读闸核：返回 {闸位, 件列, 违规, 错码}。不做任何写修复。"""
    列 = 件核对列(con, now=now)
    违规 = [r for r in 列 if r.get("错码")]
    return {
        "闸位": "红" if 违规 else "通过",
        "件列": 列,
        "违规": 违规,
        "错码": 违规[0]["错码"] if 违规 else None,
    }


核对租约清件 = 核对闸
verify_gate = 核对闸


def 过闸(con: sqlite3.Connection, now: float | None = None) -> dict:
    """严格过闸：有任何违规即抛 ``租废闸错误``（败方错码钉死为首个违规码）。"""
    核 = 核对闸(con, now=now)
    if 核["违规"]:
        首 = 核["违规"][0]
        raise 租废闸错误(
            f"租约闸未过：件 {首['件号']} 租约 {首['租约号']} {首['闸判']}",
            错码=首["错码"] or 错码_租约过期未清,
            详情=核,
        )
    return 核


assert_green = 过闸


# ---------------------------------------------------------------------------
# 读租废条 / 导出租约世代
# ---------------------------------------------------------------------------

def 读租废条(con: sqlite3.Connection, 件号: str | None = None) -> list[dict]:
    if 件号 is None:
        rows = con.execute(
            "SELECT s.*, l.租约号 AS 租约号_簿, l.到期秒 AS 租约到期秒 "
            "FROM 租废簿 s LEFT JOIN 租约簿 l ON l.租约号=s.租约号 "
            "ORDER BY s.条号"
        ).fetchall()
    else:
        rows = con.execute(
            "SELECT s.*, l.到期秒 AS 租约到期秒 FROM 租废簿 s "
            "LEFT JOIN 租约簿 l ON l.租约号=s.租约号 WHERE s.件号=? ORDER BY s.条号",
            (件号,),
        ).fetchall()
    out = [_dict(r) for r in rows]
    for r in out:
        # 租废簿自身已冗余租约号；join 别名仅作补充。
        r.pop("租约号_簿", None)
    return out


list_void_slips = 读租废条


def 导出租约世代(con: sqlite3.Connection) -> dict:
    """导出租约世代：每件按世代列出 租约号/租期/到期/态 与同源租废条、活废态。"""
    rows = con.execute(
        """
        SELECT l.件号 AS 件号, l.包号 AS 包号, l.世代 AS 世代, l.租约号 AS 租约号,
               l.起秒 AS 起秒, l.到期秒 AS 到期秒, l.租期秒 AS 租期秒,
               l.注入时 AS 注入时, l.态 AS 租约态,
               s.条号 AS 条号, s.时 AS 废条时,
               i.态 AS 匣态
        FROM 租约簿 l
        LEFT JOIN 租废簿 s ON s.件号=l.件号 AND s.租约号=l.租约号
        LEFT JOIN 暂存匣 i ON i.件号=l.件号
        ORDER BY l.件号, l.世代, l.租约号
        """
    ).fetchall()
    世代 = []
    for r in rows:
        d = _dict(r)
        d["活废态"] = 活废态Of(d.get("匣态"))
        世代.append(d)
    return {"导出时": _时戳(time.time()), "世代数": len(世代), "世代": 世代}


export_generations = 导出租约世代


def 写世代文件(con: sqlite3.Connection, path: str | os.PathLike) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = 导出租约世代(con)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 命令行小入口（便于直接点验）
# ---------------------------------------------------------------------------

def _main(argv: list[str] | None = None) -> int:
    import argparse

    sys_stdout = __import__("sys").stdout
    try:
        sys_stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

    p = argparse.ArgumentParser(description="租废闸 lease_void_gate")
    p.add_argument("--库", default=None, help="sqlite 路径（缺省用 app 数据目录）")
    p.add_argument("--核对", action="store_true", help="只读核对并打印件列")
    p.add_argument("--扫废", action="store_true", help="执行扫废清件")
    p.add_argument("--导出世代", default=None, help="把租约世代导出为 JSON 文件")
    args = p.parse_args(argv)

    con = 打开库(args.库)
    try:
        if args.扫废:
            print(json.dumps(扫废(con), ensure_ascii=False, indent=2))
        if args.核对 or not args.扫废:
            print(json.dumps(核对闸(con), ensure_ascii=False, indent=2))
        if args.导出世代:
            out = 写世代文件(con, args.导出世代)
            print(f"世代已导出：{out}")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())

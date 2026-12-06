#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/点验08联调.py —— 08 点验位 · 真实 HTTP 联调驱动器（可选工程脚本）。

按工单顺序对**正在运行的装封 API**（默认 http://127.0.0.1:12920）走一遍：

  清场归零 → 底座五拍（求解/入匣/解包/装册）
  → 未到期仍活绿（60s 对照租约，扫废只入「未到期」桶）
  → 注入 1s 短租约、等到废 → /api/租约核对 红码「租约过期未清」、装核对未齐
  → /api/租约扫废 同票清件绿，租约号与租废条号同屏、三元组可核
  → 半写 R1 故障注入（条 租废-9101 先落、件仍在）→ 核对判「租废半写残」、徽仍活
  → /api/租废清残 前滚钉废并沿用原条号 → 重核绿、废徽
  → lease_void_leak 命名夹具独立红库：无条再活红、过闸钉死错码、扫废转绿
  → 导出租约世代到 backend/data/租约世代.json，写点验记录 点验08联调记录.json

用法：
    # 先在 /workspace/backend 起服务：
    /workspace/.venv/bin/python -m uvicorn app.main:app --port 12920
    python3 scripts/点验08联调.py
    PACKSEAL_BASE=http://127.0.0.1:12920 python3 scripts/点验08联调.py

退出码：全部断言通过 0，否则 1。仅依赖标准库 + backend 内 lease_void_gate。
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request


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
仓库 = 后端.parent

from app.modules.下载租约过期清 import lease_void_gate as 闸  # noqa: E402

BASE = os.environ.get("PACKSEAL_BASE", "http://127.0.0.1:12920").rstrip("/")
钉死错码 = 闸.错码_租约过期未清


class 断言簿:
    def __init__(self) -> None:
        self.项: list[tuple[str, bool, str]] = []

    def 查(self, 名: str, 条件: bool, 详情: object = "") -> bool:
        self.项.append((名, bool(条件), "" if 条件 else str(详情)))
        print(f"  [{'通过' if 条件 else '失败'}] {名}" + (f" —— {详情}" if 详情 and not 条件 else ""))
        return bool(条件)

    def 全过(self) -> bool:
        return all(ok for _, ok, _ in self.项)


def http(method: str, path: str, body: dict | None = None, timeout: float = 20.0):
    # 路径里的中文（/api/情概况 等）必须先百分号编码，urllib 默认按 ascii 编码 URL。
    u = urllib.parse.urlsplit(BASE + path)
    url = urllib.parse.urlunsplit((
        u.scheme, u.netloc, urllib.parse.quote(u.path, safe="/"), u.query, u.fragment,
    ))
    data = None
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"_raw": raw}


def 等到(到期秒: float, 余量: float = 0.35) -> None:
    dt = float(到期秒) - time.time() + 余量
    if dt > 0:
        time.sleep(dt)


def 找行(核: dict, 件号: str) -> dict:
    return next(r for r in 核["件列"] if r["件号"] == 件号)


def main() -> int:
    print("=" * 76)
    print("Packseal 08 · 点验08 真实 HTTP 联调（未到期活 → 到期清件绿 → 半写清残 → 无条再活红）")
    print(f"BASE={BASE}；backend={后端}；python={sys.executable}")
    print("=" * 76)

    簿 = 断言簿()
    记录: dict = {"基址": BASE, "开始": time.strftime("%Y-%m-%dT%H:%M:%S"), "步骤": {}}

    # 0. 健康检查
    try:
        st, 概 = http("GET", "/api/情概况")
        簿.查("API 在线（/api/情概况 200）", st == 200 and "租废条" in 概, f"status={st} body={概}")
    except Exception as e:  # noqa: BLE001
        print(f"[连不上 {BASE}] {e}\n请先在 {后端} 启动：python -m uvicorn app.main:app --port 12920")
        return 2

    # 1. 清场归零，水位回翻 0
    st, 零 = http("POST", "/api/清场归零")
    簿.查("清场归零 ok 且 点验08水位=0",
          st == 200 and 零.get("ok") is True and 零.get("点验08水位") == "0", 零)
    记录["步骤"]["清场归零"] = 零

    # 2. 底座五拍
    _, 撮 = http("POST", "/api/求解一撮", {"目标包": "包甲"})
    簿.查("求解一撮齐闭包", 撮.get("ok") is True and bool(撮.get("闭包")), 撮)
    _, 入 = http("POST", "/api/落入暂存")
    簿.查("落入暂存 2 件", 入.get("ok") is True and len(入.get("行", [])) == 2, 入)
    目标 = 入["行"][0]["件号"]
    邻件 = 入["行"][1]["件号"]
    _, 解 = http("POST", "/api/推进解包")
    簿.查("推进解包 ok", 解.get("ok") is True, 解)
    _, 册 = http("POST", "/api/提交装册")
    簿.查("提交装册 ok", 册.get("ok") is True and bool(册.get("楔号")), 册)
    记录["步骤"]["底座"] = {"目标件": 目标, "邻件": 邻件, "楔号": 册.get("楔号")}

    # 3. 未到期仍活对照（60s，足够覆盖整个演练）
    _, 注未 = http("POST", "/api/租约注入", {"件号": 邻件, "租期秒": 60})
    簿.查("未到期对照租约注入", 注未.get("ok") is True and str(注未.get("租约号", "")).startswith("租约-"), 注未)
    未约 = 注未.get("租约号")
    _, 扫未 = http("POST", "/api/租约扫废")
    簿.查("未到期扫废零清成、只入未到期桶",
          扫未.get("ok") and 扫未["汇总"] == {"清成": 0, "幂等已清": 0, "半写补齐": 0,
                                      "缺条补条": 0, "未到期": 1, "异常": 0},
          扫未.get("汇总"))
    _, 核未 = http("GET", "/api/租约核对")
    行未 = 找行(核未, 邻件)
    簿.查("未到期件：闸判未到期绿/徽活/无条",
          核未["闸位"] == "通过" and 行未["闸判"] == "未到期绿"
          and 行未["活废态"] == "活" and 行未["租废条有无"] == "无" and 行未["条号"] == "",
          行未)
    记录["步骤"]["未到期仍活"] = {"件号": 邻件, "租约号": 未约, "租废条号": None, "活废态": "活", "闸判": 行未["闸判"]}

    # 4. 到期清件绿（真实 1s 短租约 + 真实等待）
    _, 注短 = http("POST", "/api/租约注入", {"件号": 目标, "租期秒": 1})
    簿.查("1 秒短租约注入", 注短.get("ok") is True and 注短.get("件号") == 目标, 注短)
    短约 = 注短["租约号"]
    等到(注短["到期秒"])
    _, 红 = http("GET", "/api/租约核对")
    行红 = 找行(红, 目标)
    簿.查("到期未清红：闸位红且错码钉死",
          红["闸位"] == "红" and 红.get("错码") == 钉死错码 and 行红.get("错码") == 钉死错码,
          {"闸位": 红.get("闸位"), "错码": 红.get("错码"), "行": 行红})
    簿.查("红行仍画活且无租废条（无条却仍活即错）",
          行红["活废态"] == "活" and 行红["匣态"] == "在" and 行红["租废条有无"] == "无", 行红)
    _, 装红 = http("GET", "/api/装核对")
    簿.查("装核对并入租废闸：租废闸位红、总核对位未齐",
          装红.get("租废闸位") == "红" and 装红.get("核对位") == "未齐",
          {"租废闸位": 装红.get("租废闸位"), "核对位": 装红.get("核对位")})

    _, 扫 = http("POST", "/api/租约扫废")
    簿.查("扫废报告 ok 且清成 1 件", 扫.get("ok") is True and 扫["汇总"]["清成"] == 1, 扫.get("汇总"))
    清成 = 扫["清成"][0]
    条号 = 清成.get("条号", "")
    簿.查("清成票三元组（件号/租约号/条号）且条号前缀租废",
          清成.get("件号") == 目标 and 清成.get("租约号") == 短约
          and str(条号).startswith("租废-"), 清成)

    _, 绿 = http("GET", "/api/租约核对")
    行绿 = 找行(绿, 目标)
    簿.查("扫废后闸绿：件徽废/有条/租约号与租废号同屏",
          绿["闸位"] == "通过" and 行绿["活废态"] == "废" and 行绿["匣态"] == "废"
          and 行绿["租约号"] == 短约 and 行绿["租废条有无"] == "有" and 行绿["条号"] == 条号,
          行绿)
    _, 装绿 = http("GET", "/api/装核对")
    簿.查("装核对转：租废闸通过且底座五拍齐 → 总核对位通过",
          装绿.get("租废闸位") == "通过" and 装绿.get("核对位") == "通过",
          {"租废闸位": 装绿.get("租废闸位"), "核对位": 装绿.get("核对位")})
    _, 条查 = http("GET", "/api/租废条?" + urllib.parse.urlencode({"件号": 目标}))
    簿.查("读租废条接口核到唯一三元组",
          条查.get("ok") and len(条查.get("行", [])) == 1
          and (条查["行"][0]["件号"], 条查["行"][0]["租约号"], 条查["行"][0]["条号"]) == (目标, 短约, 条号),
          条查)
    _, 楔 = http("GET", "/api/列表/回滚楔")
    簿.查("回滚楔面先露租废条痕（含条号）",
          any("租废" in str(w.get("结果", "")) and 条号 in str(w.get("结果", "")) for w in 楔),
          [w.get("结果") for w in 楔][:5])
    记录["步骤"]["到期清件绿"] = {
        "件号": 目标, "租约号": 短约, "租废条号": 条号, "活废态": "废",
        "红错码": 钉死错码, "装核对位_红": 装红.get("核对位"), "装核对位_绿": 装绿.get("核对位"),
    }

    # 5. 半写 R1：条先落、件仍活 → 清残前滚沿用原条号
    库 = 闸.默认库路径()
    con = 闸.打开库(库)
    try:
        新件 = 闸.造暂存件(con, "包乙", 摘要="点验08联调-半写R1")["件号"]
    finally:
        con.close()
    _, 注残 = http("POST", "/api/租约注入", {"件号": 新件, "租期秒": 1})
    簿.查("半写演练件短租约注入", 注残.get("ok") is True and 注残.get("件号") == 新件, 注残)
    残约 = 注残["租约号"]
    等到(注残["到期秒"])

    con = 闸.打开库(库)
    try:
        con.execute(
            "INSERT INTO 租废簿(条号,件号,租约号,世代,时,到期秒) VALUES(?,?,?,?,?,?)",
            ("租废-9101", 新件, 残约, 1, time.strftime("%Y-%m-%dT%H:%M:%S"), float(注残["到期秒"])),
        )  # autocommit：模拟旧两步票第一步已提交、进程崩溃
    finally:
        con.close()
    _, 残红 = http("GET", "/api/租约核对")
    行残 = 找行(残红, 新件)
    簿.查("半写残态判红「租废半写残」且件徽如实仍活（禁假活）",
          残红["闸位"] == "红" and 行残.get("错码") == "租废半写残"
          and 行残["闸判"] == "租废半写残" and 行残["活废态"] == "活"
          and 行残["条号"] == "租废-9101", 行残)

    _, 清残 = http("POST", "/api/租废清残")
    簿.查("清残 ok 且半写补齐 1 件", 清残.get("ok") is True and 清残["汇总"]["半写补齐"] == 1, 清残.get("汇总"))
    补 = next((x for x in 清残.get("半写补齐", []) if x.get("件号") == 新件), {})
    簿.查("前滚沿用原条号 租废-9101（不双写）并钉废",
          补.get("条号") == "租废-9101" and str(补.get("结局", "")).startswith("半写补齐"), 补)

    _, 残绿 = http("GET", "/api/租约核对")
    行残绿 = 找行(残绿, 新件)
    簿.查("清残后重核绿：废徽 + 原条号",
          残绿["闸位"] == "通过" and 行残绿["活废态"] == "废" and 行残绿["条号"] == "租废-9101", 行残绿)
    con = 闸.打开库(库)  # 重新开连接，等价拉起核验
    try:
        重核 = 闸.核对闸(con)
        重行 = next(r for r in 重核["件列"] if r["件号"] == 新件)
        簿.查("重开连接（拉起）核验仍绿且废", 重核["闸位"] == "通过" and 重行["活废态"] == "废", 重行)
        世代路径 = 闸.写世代文件(con, 仓库 / "backend" / "data" / "租约世代.json")
        水位 = 闸.读水位(con)
    finally:
        con.close()
    簿.查("租约世代已导出 backend/data/租约世代.json", 世代路径.exists(), str(世代路径))
    簿.查("点验08水位为绿", 水位 == "绿", f"水位={水位}")
    记录["步骤"]["半写清残R1"] = {"件号": 新件, "租约号": 残约, "沿用条号": "租废-9101",
                              "残判": "租废半写残", "终态": "通过/废"}
    记录["产物"] = {"租约世代": str(世代路径), "点验水位": 水位}

    # 6. 无条再活红：命名夹具 lease_void_leak 独立红库
    红目录 = pathlib.Path(tempfile.mkdtemp(prefix="点验08无条红-"))
    红库 = 红目录 / "lease_void_leak.db"
    con = 闸.打开库(红库)
    try:
        闸.装载夹具(con, "lease_void_leak")
        核漏 = 闸.核对闸(con)
        漏行 = 核漏["件列"][0]
        簿.查("lease_void_leak 夹具：红 + 钉死错码 + 无条活",
              核漏["闸位"] == "红" and 核漏["错码"] == 钉死错码
              and (漏行["件号"], 漏行["租约号"]) == ("匣-0001", "租约-0001")
              and 漏行["租废条有无"] == "无" and 漏行["活废态"] == "活", 漏行)
        抛码 = None
        try:
            闸.过闸(con)
        except 闸.租废闸错误 as e:
            抛码 = e.错码
        簿.查("过闸抛租废闸错误且错码钉死", 抛码 == 钉死错码, f"抛码={抛码}")
        漏扫 = 闸.扫废(con)
        簿.查("红库扫废转绿：清成 1、条号前缀租废",
              漏扫["ok"] and 漏扫["汇总"]["清成"] == 1
              and str(漏扫["清成"][0]["条号"]).startswith("租废-"), 漏扫["汇总"])
        核漏后 = 闸.核对闸(con)
        簿.查("红库扫废后闸绿、匣-0001 废", 核漏后["闸位"] == "通过"
              and 核漏后["件列"][0]["活废态"] == "废", 核漏后)
    finally:
        con.close()
    记录["步骤"]["无条再活红"] = {"夹具": "lease_void_leak", "库": str(红库),
                              "红错码": 钉死错码, "扫废后": "通过/废"}

    记录["断言"] = [{"名": n, "过": ok, "详情": d} for n, ok, d in 簿.项]
    记录["结束"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    记录["全过"] = 簿.全过()
    记录路径 = 仓库 / "点验08联调记录.json"
    记录路径.write_text(json.dumps(记录, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n联调记录已写：{记录路径}")

    print("\n" + "=" * 76)
    if 簿.全过():
        print(f"[点验08联调通过] {len(簿.项)} 项断言全绿：未到期活 → 到期清件绿 → 半写清残 → 无条再活红 全链路成立。")
        return 0
    败 = [n for n, ok, _ in 簿.项 if not ok]
    print(f"[点验08联调失败] {len(败)} 项未过：{败}")
    return 1


if __name__ == "__main__":
    sys.exit(main())

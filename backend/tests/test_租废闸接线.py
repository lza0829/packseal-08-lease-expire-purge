# -*- coding: utf-8 -*-
"""test_租废闸接线.py —— 08 工程接线补充验证（pytest + FastAPI TestClient）。

四件点名测试文件聚焦 lease_void_gate 本身；本文件验证：
* conftest 里的命名夹具 lease_void_ok / lease_void_leak 可直接注入；
* 真实 HTTP 路由 + service + gate + sqlite 全链路：
  底座五拍之后注入短租约 → 等到废 → /api/租约核对 红码 → /api/租约扫废 转绿
  → /api/装核对 件列四要素与总核对位；租废条/世代/列表/回滚楔均露出租废条；
* HTTP 红库（lease_void_leak 装入应用库）经装核对带出钉死错码，扫废后转绿。
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.modules.下载租约过期清 import lease_void_gate as 闸


def _等到(到期秒: float, 上限: float = 10.0) -> None:
    end = time.time() + 上限
    while time.time() < 到期秒 + 0.1 and time.time() < end:
        time.sleep(0.05)


def test_命名夹具lease_void_ok(lease_void_ok) -> None:
    核 = lease_void_ok.核对()
    assert 核["闸位"] == "通过", 核["违规"]
    行 = 核["件列"][0]
    assert (行["件号"], 行["租约号"], 行["条号"], 行["活废态"]) == (
        "匣-0001", "租约-0001", "租废-0001", "废",
    )


def test_命名夹具lease_void_leak(lease_void_leak) -> None:
    核 = lease_void_leak.核对()
    assert 核["闸位"] == "红"
    assert 核["错码"] == "租约过期未清"
    with pytest.raises(闸.租废闸错误) as ei:
        lease_void_leak.严格过闸()
    assert ei.value.错码 == "租约过期未清"
    # 夹具世界尚未扫废：无条仍活。
    assert lease_void_leak.租废条() == []


def test_HTTP全链路_短租约到期清件_装核对同屏(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("数据目录", str(tmp_path))
    import app.db as dbmod
    monkeypatch.setattr(dbmod, "DATA", tmp_path)

    from app.main import app

    with TestClient(app) as client:
        assert client.post("/api/清场归零").json()["ok"] is True
        assert client.post("/api/求解一撮", json={"目标包": "包甲"}).json()["ok"] is True
        入 = client.post("/api/落入暂存").json()
        assert 入["ok"] and len(入["行"]) == 2
        assert client.post("/api/推进解包").json()["ok"] is True
        assert client.post("/api/提交装册").json()["ok"] is True

        目标件 = 入["行"][0]["件号"]  # 包甲那件
        注 = client.post("/api/租约注入", json={"件号": 目标件, "租期秒": 1}).json()
        assert 注["ok"] is True, 注
        assert 注["租约号"].startswith("租约-")
        assert 注["件号"] == 目标件

        _等到(注["到期秒"])

        红 = client.get("/api/租约核对").json()
        assert 红["闸位"] == "红"
        红行 = next(r for r in 红["件列"] if r["件号"] == 目标件)
        assert 红行["错码"] == "租约过期未清"
        assert 红行["租废条有无"] == "无" and 红行["活废态"] == "活"

        扫 = client.post("/api/租约扫废").json()
        assert 扫["ok"] is True and 扫["汇总"]["清成"] == 1, 扫
        条号 = 扫["清成"][0]["条号"]
        assert 条号.startswith("租废-")

        核 = client.get("/api/装核对").json()
        assert 核["租废闸位"] == "通过", 核.get("租废违规")
        行 = next(r for r in 核["件列"] if r["件号"] == 目标件)
        assert 行["件号"] == 目标件
        assert 行["租约号"] == 注["租约号"]
        assert 行["租废条有无"] == "有"
        assert 行["条号"] == 条号
        assert 行["活废态"] == "废"  # 活废徽同源暂存匣，废件不画活
        # 另一件（包乙）未挂租约仍在，底座五拍齐 → 总核对位仍通过。
        assert 核["核对位"] == "通过", 核

        条 = client.get(f"/api/租废条?件号={目标件}").json()
        assert len(条["行"]) == 1 and 条["行"][0]["条号"] == 条号

        世 = client.get("/api/租约世代").json()
        assert 世["世代数"] == 1
        assert 世["世代"][0]["租约号"] == 注["租约号"]
        assert 世["世代"][0]["条号"] == 条号

        簿 = client.get("/api/列表/租废簿").json()
        assert any(r["条号"] == 条号 and r["件号"] == 目标件 for r in 簿)
        约簿 = client.get("/api/列表/租约簿").json()
        assert any(r["租约号"] == 注["租约号"] for r in 约簿)

        楔 = client.get("/api/列表/回滚楔").json()
        assert any("租废" in (w.get("结果") or "") and 条号 in (w.get("结果") or "") for w in 楔), 楔

        # 清场归零把 08 水位回翻为 0，租约/租废清空。
        零 = client.post("/api/清场归零").json()
        assert 零["ok"] and 零["点验08水位"] == "0"
        assert client.get("/api/列表/租废簿").json() == []
        assert client.get("/api/列表/租约簿").json() == []


def test_HTTP_leak红码经装核对_扫废转绿(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("数据目录", str(tmp_path))
    import app.db as dbmod
    monkeypatch.setattr(dbmod, "DATA", tmp_path)

    from app.main import app

    with TestClient(app) as client:
        # 启动 seed 已建表；把 lease_void_leak 世界装进同一把应用库。
        con = 闸.打开库(tmp_path / "packseal.db")
        try:
            闸.装载夹具(con, "lease_void_leak")
        finally:
            con.close()

        核 = client.get("/api/装核对").json()
        assert 核["租废闸位"] == "红"
        assert 核["核对位"] == "未齐"  # 租废闸红并入总核对
        违 = 核["租废违规"]
        assert 违 and 违[0]["错码"] == "租约过期未清"
        assert 核["件列"][0]["件号"] == "匣-0001"

        扫 = client.post("/api/租约扫废").json()
        assert 扫["ok"] and 扫["汇总"]["清成"] == 1
        核后 = client.get("/api/装核对").json()
        assert 核后["租废闸位"] == "通过"
        assert 核后["件列"][0]["活废态"] == "废"
        assert 核后["件列"][0]["租废条有无"] == "有"

# 装封 Packseal

依赖求解 → 下载暂存 → 解包分期 → 提交/回滚装册 → 文件账与装册对拍。

- 前端 http://127.0.0.1:7920
- 接口 http://127.0.0.1:12920

## 08 · 下载租约过期清 / 租废闸（lease_void_gate）

下载租约时钟已过、暂存匣件仍活时，租废闸必须**到期必清件**：扫废与废件在**同一个写事务票**里齐成齐败——条件 CAS 把 `暂存匣.态` 由 `在` 钉为 `废`（暂存匣是活废态的**唯一权威通道、主写**），同时向 `租废簿` 写一条租废条，钉死三元组（件号 / 租约号 / 条号）。装情笺件徽、装核对件列、暂存匣、回滚楔一律读暂存匣同源态，租废号与租约号同屏；活废徽只认 `在→活 / 废→废`，**禁止把废件画成活**。

钉死约定：

- 败方错码：`租约过期未清`（租约到期 + 件仍活 + 无匹配租废条）。
- 租废条号前缀：`租废-`（形如 `租废-0001`）；租约号前缀：`租约-`。
- 租废条按 `(件号, 租约号)` 严格键匹配，邻件租废票抬不进本件。
- 半写残可清残：R1 条已落件仍活 → 前滚钉废并**沿用原条号**（不双写）；R2 件已废条缺失 → 同票补条。半截拉起后只读核对仍判红，不假日活。
- 真双线程对撞：每线程独立连接 + `BEGIN IMMEDIATE` + CAS rowcount，恰好一个清成赢家，其余幂等读到他票已清；租废簿同件同约至多一条。
- 点验 08 水位存于 `元.点验08水位`（`绿` / `红` / `0`），`POST /api/清场归零` 可回翻为 `0` 并清空租约/租废账。

关键文件：

- 工程袋（stdlib-only，可被 app/tests/scripts/系统 python 直接导入）：`backend/app/modules/下载租约过期清/lease_void_gate.py`
- 命名夹具：`fixtures/lease_void_ok.json`（已清一致世界）、`fixtures/lease_void_leak.json`（到期仍活无条红库）；pytest 夹具同名 `lease_void_ok` / `lease_void_leak`（`backend/tests/conftest.py`）。
- seed 短租约：`元.短租约秒` 默认 `'2'`，`闸.注入短租约` / `POST /api/租约注入` 可触发。
- 后端接线：`backend/app/service.py`（`租约注入/租约扫废/租废清残/租废条列表/租约世代/租约核对`，`装核对` 并入闸位与件列）、`backend/app/routers.py`（`/api/租约*`）、`backend/app/seed.py`（租约簿/租废簿 DDL）。
- 前端：`frontend/src/App.jsx`（装情笺件徽板、租约簿/租废簿页、租废闸控制台、装核对件核表、严格 `活废徽`）、`frontend/src/styles.css`。
- 四件点名测试（`backend/tests/` 与根 `tests/` 各一份同文副本，均可 pytest 或直接 `python3` 运行）：
  `test_到期清件绿.py`、`test_未到期仍活绿.py`、`test_租废半写清残.py`、`test_无租废条再活红.py`。
- 两脚本（`scripts/` 与 `backend/scripts/` 各一份）：`scripts/租约扫废对撞.py`（真双线程，`--threads 4` 可加压）、`scripts/租废条半写.py`（半写注入 + 子进程重新拉起核验）。
- 可选真实 HTTP 联调驱动器：`scripts/点验08联调.py`（对运行中的服务走完整四幕并导出 `backend/data/租约世代.json` 与 `点验08联调记录.json`）。

## 跑四测两脚本

```bash
# 系统 python3 即可（闸与四测/两脚本仅用标准库，自带 backend 引导）
python3 tests/test_到期清件绿.py
python3 tests/test_未到期仍活绿.py
python3 tests/test_租废半写清残.py
python3 tests/test_无租废条再活红.py
python3 scripts/租约扫废对撞.py
python3 scripts/租废条半写.py

# 或用仓库虚拟环境跑全量 pytest（含 FastAPI 接线与命名夹具）
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
cd backend && ../.venv/bin/python -m pytest tests/ -v
cd /workspace && .venv/bin/python -m pytest -q          # 根 pytest.ini 同时收 tests/ 与 backend/tests/
```

## 起服务与联调

```bash
cd backend && ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 12920
# 另开终端：
python3 scripts/点验08联调.py
# 手工端点：
curl "http://127.0.0.1:12920/api/租约核对"
curl "http://127.0.0.1:12920/api/装核对"
curl "http://127.0.0.1:12920/api/租约世代"
curl "http://127.0.0.1:12920/api/租废条?件号=匣-0001"
```

环境变量：`数据目录`（默认 `backend/data`，库文件 `packseal.db`）、`预置目录`（默认 `/workspace/fixtures`）。Docker 内分别为 `/data`、`/fixtures`。

## 前端

```bash
cd frontend
npm install --registry=https://registry.npmmirror.com
npm run build      # 产物 dist/
npm run dev        # http://127.0.0.1:7920 ，/api 代理到 12920
```

## 点验 08 水位回翻

- 闸核全绿（含扫废/清残收口）后 `元.点验08水位='绿'`；出现违规或异常为 `红`。
- 回翻：`curl -X POST http://127.0.0.1:12920/api/清场归零`（水位归 `0`，业务八表清空，短租约秒保留 `2`）；或直接对库执行 `UPDATE 元 SET 值='0' WHERE 键='点验08水位'`。
- 最近一次点验记录见 `点验08水位.json` 与 `点验08联调记录.json`（仓库根），租约世代导出见 `backend/data/租约世代.json`。

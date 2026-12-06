from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app import service

api = APIRouter(prefix="/api")


class 求解体(BaseModel):
    目标包: str = Field(default="包甲")


class 租约注入体(BaseModel):
    件号: str | None = None
    租期秒: float | None = None


@api.get("/情概况")
def 情概况():
    return service.情概况()


@api.get("/列表/{name}")
def 列表(name: str):
    return service.列表(name)


@api.get("/装核对")
def 装核对():
    return service.装核对()


@api.post("/清场归零")
def 清场归零():
    return service.清场归零()


@api.post("/求解一撮")
def 求解一撮(body: 求解体):
    return service.求解一撮(body.目标包)


@api.post("/落入暂存")
def 落入暂存():
    return service.落入暂存()


@api.post("/推进解包")
def 推进解包():
    return service.推进解包()


@api.post("/提交装册")
def 提交装册():
    return service.提交装册()


@api.post("/半截提交")
def 半截提交():
    return service.半截提交()


# ---------------------------------------------------------------------------
# 08 下载租约过期清（租废闸）
# ---------------------------------------------------------------------------


@api.post("/租约注入")
def 租约注入(body: 租约注入体):
    return service.租约注入(body.件号, body.租期秒)


@api.post("/租约扫废")
def 租约扫废():
    return service.租约扫废()


@api.post("/租废清残")
def 租废清残():
    return service.租废清残()


@api.get("/租废条")
def 租废条(件号: str | None = None):
    return service.租废条列表(件号)


@api.get("/租约世代")
def 租约世代():
    return service.租约世代()


@api.get("/租约核对")
def 租约核对():
    return service.租约核对()

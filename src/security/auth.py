import os
import asyncio
from langgraph_sdk import Auth
from langgraph_sdk.auth.types import StudioUser
from supabase import create_client, Client
from typing import Optional, Any

supabase_url = os.environ.get("SUPABASE_URL")
supabase_key = os.environ.get("SUPABASE_KEY")
supabase: Optional[Client] = None

if supabase_url and supabase_key:
    supabase = create_client(supabase_url, supabase_key)

# "Auth" 对象是 LangGraph 用来标记身份验证函数的容器
auth = Auth()


# `authenticate` 装饰器指示 LangGraph 将此函数用作每个请求的中间件
# 用于判断请求是否获准
@auth.authenticate
async def get_current_user(authorization: str | None) -> Auth.types.MinimalUserDict:
    """使用 Supabase 检查用户的 JWT 令牌是否有效。"""
    # 确保存在 authorization 标头
    if not authorization:
        raise Auth.exceptions.HTTPException(
            status_code=401, detail="Authorization header missing"
        )

    # 解析 authorization 标头
    try:
        scheme, token = authorization.split()
        assert scheme.lower() == "bearer"
    except (ValueError, AssertionError):
        raise Auth.exceptions.HTTPException(
            status_code=401, detail="Invalid authorization header format"
        )

    # 确保 Supabase 客户端已初始化
    if not supabase:
        raise Auth.exceptions.HTTPException(
            status_code=500, detail="Supabase client not initialized"
        )

    try:
        # 使用 asyncio.to_thread 调用 Supabase 验证 JWT 令牌，以避免阻塞
        # 在单独的线程中解码并验证 JWT 令牌
        async def verify_token() -> dict[str, Any]:
            response = await asyncio.to_thread(supabase.auth.get_user, token)
            return response

        response = await verify_token()
        user = response.user

        if not user:
            raise Auth.exceptions.HTTPException(
                status_code=401, detail="Invalid token or user not found"
            )

        # 如果令牌有效，则返回用户信息
        return {
            "identity": user.id,
        }
    except Exception as e:
        # 处理 Supabase 返回的错误
        raise Auth.exceptions.HTTPException(
            status_code=401, detail=f"Authentication error: {str(e)}"
        )


@auth.on.threads.create
@auth.on.threads.create_run
async def on_thread_create(
    ctx: Auth.types.AuthContext,
    value: Auth.types.on.threads.create.value,
):
    """创建线程时添加所有者信息。

    此处理程序在创建新线程时运行，并执行以下两项操作：
    1. 为新建线程设置元数据以跟踪其所有者
    2. 返回筛选条件，确保只有创建者可以访问该线程
    """

    if isinstance(ctx.user, StudioUser):
        return

    # 为正在创建的线程添加所有者元数据
    # 此元数据会随线程保存并持续保留
    metadata = value.setdefault("metadata", {})
    metadata["owner"] = ctx.user.identity


@auth.on.threads.read
@auth.on.threads.delete
@auth.on.threads.update
@auth.on.threads.search
async def on_thread_read(
    ctx: Auth.types.AuthContext,
    value: Auth.types.on.threads.read.value,
):
    """仅允许用户读取自己的线程。

    此处理程序在读取操作时运行。线程已经存在，因此无需设置
    元数据；只需返回筛选条件，确保用户只能看到自己的线程。
    """
    if isinstance(ctx.user, StudioUser):
        return

    return {"owner": ctx.user.identity}


@auth.on.assistants.create
async def on_assistants_create(
    ctx: Auth.types.AuthContext,
    value: Auth.types.on.assistants.create.value,
):
    if isinstance(ctx.user, StudioUser):
        return

    # 为正在创建的助手添加所有者元数据
    # 此元数据会随助手保存并持续保留
    metadata = value.setdefault("metadata", {})
    metadata["owner"] = ctx.user.identity


@auth.on.assistants.read
@auth.on.assistants.delete
@auth.on.assistants.update
@auth.on.assistants.search
async def on_assistants_read(
    ctx: Auth.types.AuthContext,
    value: Auth.types.on.assistants.read.value,
):
    """仅允许用户读取自己的助手。

    此处理程序在读取操作时运行。助手已经存在，因此无需设置
    元数据；只需返回筛选条件，确保用户只能看到自己的助手。
    """

    if isinstance(ctx.user, StudioUser):
        return

    return {"owner": ctx.user.identity}


@auth.on.store()
async def authorize_store(ctx: Auth.types.AuthContext, value: dict):
    if isinstance(ctx.user, StudioUser):
        return

    # 每个存储项的 "namespace" 字段是一个元组，可将其理解为该项所在的目录。
    namespace: tuple = value["namespace"]
    assert namespace[0] == ctx.user.identity, "Not authorized"
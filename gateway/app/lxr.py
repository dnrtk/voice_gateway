"""LXR(Dify 互換 API)への中継。

ブラウザから直接呼ぶと、CORS で止められるうえに API キーが画面側に載ってしまう。
そのため、frontend/lxr.js が使う2つの呼び出しだけをここで中継し、キーはここで付ける。
"""

import os
from collections.abc import AsyncIterator

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

LXR_URL = os.environ.get("LXR_URL", "").rstrip("/")
LXR_KEY = os.environ.get("LXR_KEY", "")

router = APIRouter(prefix="/lxr")


@router.post("/chat-messages")
async def chat_messages(request: Request) -> StreamingResponse:
    return await relay(request, "/chat-messages")


@router.post("/chat-messages/{task_id}/stop")
async def stop(request: Request, task_id: str) -> StreamingResponse:
    if not task_id.replace("-", "").isalnum():
        raise HTTPException(status_code=422, detail="task_id が正しくありません")
    return await relay(request, f"/chat-messages/{task_id}/stop")


async def relay(request: Request, path: str) -> StreamingResponse:
    if not LXR_URL:
        raise HTTPException(status_code=503, detail="LXR_URL が設定されていません(.env)")
    client: httpx.AsyncClient = request.app.state.http
    upstream_request = client.build_request(
        "POST",
        f"{LXR_URL}{path}",
        content=await request.body(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {LXR_KEY}"},
        timeout=httpx.Timeout(120.0, connect=5.0),
    )
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail="LXR に接続できません") from error

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()

    return StreamingResponse(
        body(), status_code=upstream.status_code, media_type=upstream.headers.get("content-type")
    )

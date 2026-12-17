"""各 Adapter が共通で使う HTTP 呼び出し。失敗はすべて EngineError にそろえる。"""

from typing import Any

import httpx

from app.adapters.base import EngineError


async def post(client: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
    try:
        response = await client.post(url, **kwargs)
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        raise EngineError(f"HTTP {error.response.status_code}") from error
    except httpx.HTTPError as error:
        raise EngineError(type(error).__name__) from error
    return response


async def is_ok(client: httpx.AsyncClient, url: str) -> bool:
    try:
        return (await client.get(url, timeout=3.0)).is_success
    except httpx.HTTPError:
        return False

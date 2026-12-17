"""Kokoro-82M(英語TTS)。engines/kokoro/server.py を呼ぶ。"""

import httpx

from app.adapters.base import EngineError
from app.adapters.http import is_ok, post


class KokoroAdapter:
    name = "kokoro"

    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self.client = client
        self.base_url = base_url

    async def synthesize(self, text: str, voice: str, speed: float) -> bytes:
        audio = await post(
            self.client, f"{self.base_url}/synthesize", json={"text": text, "voice": voice, "speed": speed}
        )
        if not audio.content:
            raise EngineError("empty audio")
        return audio.content

    async def health(self) -> bool:
        return await is_ok(self.client, f"{self.base_url}/health")

"""AivisSpeech Engine(日本語TTS)。VOICEVOX 互換の audio_query → synthesis の2段階で合成する。"""

import httpx

from app.adapters.base import EngineError
from app.adapters.http import is_ok, post


class AivisAdapter:
    name = "aivis"

    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self.client = client
        self.base_url = base_url

    async def synthesize(self, text: str, voice: str, speed: float) -> bytes:
        """voice は話者スタイルの ID(数字)。"""
        query_response = await post(
            self.client, f"{self.base_url}/audio_query", params={"text": text, "speaker": voice}
        )
        query = query_response.json()
        query["speedScale"] = speed
        audio = await post(self.client, f"{self.base_url}/synthesis", params={"speaker": voice}, json=query)
        if not audio.content:
            raise EngineError("empty audio")
        return audio.content

    async def health(self) -> bool:
        return await is_ok(self.client, f"{self.base_url}/version")

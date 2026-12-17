"""AivisSpeech Engine(日本語TTS)。VOICEVOX 互換の audio_query → synthesis の2段階で合成する。"""

import time

import httpx

from app.adapters.base import EngineError
from app.adapters.http import is_ok, post
from app.log import log_event


class AivisAdapter:
    def __init__(self, client: httpx.AsyncClient, base_url: str, name: str = "aivis") -> None:
        self.name = name
        self.client = client
        self.base_url = base_url

    async def synthesize(self, text: str, voice: str, speed: float) -> bytes:
        """voice は話者スタイルの ID(数字)。"""
        started = time.perf_counter()
        query_response = await post(
            self.client, f"{self.base_url}/audio_query", params={"text": text, "speaker": voice}
        )
        query = query_response.json()
        query["speedScale"] = speed
        audio = await post(self.client, f"{self.base_url}/synthesis", params={"speaker": voice}, json=query)
        if not audio.content:
            raise EngineError("empty audio")
        # CPU / GPU の使い分け(TTS_GPU_THRESHOLD_CHARS)を調整するための記録
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        log_event("synthesized", engine=self.name, chars=len(text), elapsed_ms=elapsed_ms)
        return audio.content

    async def health(self) -> bool:
        return await is_ok(self.client, f"{self.base_url}/version")

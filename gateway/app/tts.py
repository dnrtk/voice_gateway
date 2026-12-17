"""読み上げの本体: 声を決める → キャッシュを見る → 合成する → だめなら代替エンジンで合成する。"""

import asyncio
from dataclasses import dataclass

from app.adapters.base import EngineError, TTSAdapter
from app.cache import AudioCache
from app.config import RoutingConfig, Voice
from app.log import log_event
from app.router import RouteRequest, choose_fallback, choose_voice

WARM_UP_TEXT = {
    "aivis": "ただいま、音声の準備をしております。もう少しで終わりますので、このままお待ちください。",
    "kokoro": "We are getting the voice ready. Please wait a moment.",
}
WARM_UP_TRIES = 60  # 5秒おきに、最長5分待つ


@dataclass(frozen=True)
class Speech:
    audio: bytes
    voice: Voice
    cache_hit: bool
    fallback_from: str | None = None  # 代替したときだけ、本来使うはずだったエンジン名


async def warm_up(adapter: TTSAdapter, engine: str, config: RoutingConfig) -> None:
    """エンジンが起動するのを待ち、使う声を一度ずつ合成しておく(最初の1回だけ極端に遅いため)。"""
    for _ in range(WARM_UP_TRIES):
        if await adapter.health():
            break
        await asyncio.sleep(5)
    voices = {v.voice for voices in config.personas.values() for v in voices.values() if v.engine == engine}
    for voice in sorted(voices):
        for _ in range(3):  # 起動直後は他のエンジンの読み込みと重なり、時間切れになることがある
            try:
                await adapter.synthesize(WARM_UP_TEXT[engine], voice, 1.0)
                log_event("warmed_up", engine=adapter.name, voice=voice)
                break
            except EngineError as error:
                log_event("engine_error", engine=adapter.name, error=str(error), fallback=None)


class TTSService:
    def __init__(self, config: RoutingConfig, adapters: dict[str, TTSAdapter], cache: AudioCache) -> None:
        self.config = config
        self.adapters = adapters
        self.cache = cache

    async def speak(self, text: str, persona: str, request: RouteRequest, save: bool = True) -> Speech:
        """save=False なら、合成した音声をキャッシュに保存しない(保存済みのものは使う)。"""
        voice = choose_voice(self.config, persona, request)
        try:
            return await self._synthesize(text, voice, save)
        except EngineError as error:
            substitute = choose_fallback(self.config, persona, voice.engine)
            log_event(
                "engine_error",
                engine=voice.engine,
                error=str(error),
                fallback=substitute.engine if substitute else None,
            )
            if substitute is None:
                raise
        speech = await self._synthesize(text, substitute, save)
        return Speech(speech.audio, speech.voice, speech.cache_hit, fallback_from=voice.engine)

    async def _synthesize(self, text: str, voice: Voice, save: bool) -> Speech:
        cached = self.cache.get(voice, text)
        if cached is not None:
            return Speech(cached, voice, cache_hit=True)
        audio = await self.adapters[voice.engine].synthesize(text, voice.voice, voice.speed)
        if save:
            self.cache.put(voice, text, audio)
        return Speech(audio, voice, cache_hit=False)

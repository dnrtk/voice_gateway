"""読み上げの本体: 声を決める → キャッシュを見る → 合成する → だめなら代替エンジンで合成する。"""

from dataclasses import dataclass

from app.adapters.base import EngineError, TTSAdapter
from app.cache import AudioCache
from app.config import RoutingConfig, Voice
from app.log import log_event
from app.router import RouteRequest, choose_fallback, choose_voice


@dataclass(frozen=True)
class Speech:
    audio: bytes
    voice: Voice
    cache_hit: bool
    fallback_from: str | None = None  # 代替したときだけ、本来使うはずだったエンジン名


class TTSService:
    def __init__(self, config: RoutingConfig, adapters: dict[str, TTSAdapter], cache: AudioCache) -> None:
        self.config = config
        self.adapters = adapters
        self.cache = cache

    async def speak(self, text: str, persona: str, request: RouteRequest) -> Speech:
        voice = choose_voice(self.config, persona, request)
        try:
            return await self._synthesize(text, voice)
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
        speech = await self._synthesize(text, substitute)
        return Speech(speech.audio, speech.voice, speech.cache_hit, fallback_from=voice.engine)

    async def prepare(self, phrases: dict[str, list[str]]) -> None:
        """よく使う文を先に合成しておく。失敗しても、あとで普通に合成されるだけなので続ける。"""
        for persona in self.config.personas:
            for lang, texts in phrases.items():
                voice = choose_voice(self.config, persona, RouteRequest(lang=lang, style="normal"))
                failed = 0
                for text in texts:
                    try:
                        await self._synthesize(text, voice)
                    except EngineError:
                        failed += 1
                log_event("prepared", persona=persona, lang=lang, count=len(texts), failed=failed)

    async def _synthesize(self, text: str, voice: Voice) -> Speech:
        cached = self.cache.get(voice, text)
        if cached is not None:
            return Speech(cached, voice, cache_hit=True)
        audio = await self.adapters[voice.engine].synthesize(text, voice.voice, voice.speed)
        self.cache.put(voice, text, audio)
        return Speech(audio, voice, cache_hit=False)

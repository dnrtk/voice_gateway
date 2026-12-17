"""音声サーバの入口。外部に公開するのはこのサーバだけ。

POST /v1/stt   音声 → 本文と言語
POST /v1/tts   本文 → 音声
POST /v1/stt/file, /v1/tts/file   長い録音や文章の変換(files.py)
GET  /healthz  各エンジンの疎通
GET  /docs     API の説明と試し打ちの画面(FastAPI の標準機能)

特定の用途に依存するもの(画面、LLM の呼び出し、文言など)は、ここには置かず、呼び出し側で持つ。
"""

import asyncio
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app import files
from app.adapters.aivis import AivisAdapter
from app.adapters.base import EngineError, STTAdapter, TTSAdapter
from app.adapters.device_selector import DeviceSelector
from app.adapters.kokoro import KokoroAdapter
from app.adapters.qwen_asr import LANGUAGE_NAMES, QwenASRAdapter
from app.audio import SAMPLE_RATE, AudioDecodeError, to_wav, to_wav_16k_mono
from app.cache import AudioCache
from app.config import RoutingConfig, STTConfig, Terms, load_routing
from app.log import log_event
from app.router import RouteRequest, guess_lang
from app.tts import TTSService, warm_up

CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "/config"))
CACHE_DIR = Path(os.environ.get("CACHE_DIR", "/cache"))
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ENGINE_TIMEOUT = httpx.Timeout(30.0, connect=2.0)


class TTSSettings(BaseModel):
    """読み上げの設定のうち、.env で決めるもの。"""

    device: Literal["cpu", "gpu", "auto"]  # 日本語の合成に使う装置
    gpu_threshold_chars: int = Field(ge=0)
    cache_max_mb: int = Field(ge=0)


def load_tts_settings() -> TTSSettings:
    return TTSSettings.model_validate(
        {
            "device": os.environ.get("TTS_DEVICE", "cpu"),
            "gpu_threshold_chars": os.environ.get("TTS_GPU_THRESHOLD_CHARS", "10"),
            "cache_max_mb": os.environ.get("TTS_CACHE_MAX_MB", "500"),
        }
    )


async def warm_up_stt(stt: STTAdapter, allowed_langs: list[str]) -> None:
    """無音を1秒、認識させておく(最初の1回だけ極端に遅いため)。"""
    silence = to_wav(bytes(SAMPLE_RATE * 2))
    try:
        await stt.transcribe(await to_wav_16k_mono(silence), allowed_langs, None, [])
        log_event("warmed_up", engine=stt.name)
    except (AudioDecodeError, EngineError) as error:
        log_event("stt", engine=stt.name, error=str(error))


async def prepare(config: RoutingConfig, stt: STTAdapter, engines: list[TTSAdapter]) -> None:
    """起動後に裏で行う、各エンジンの慣らし。"""
    await warm_up_stt(stt, config.stt.allowed_langs)
    for engine in engines:
        await warm_up(engine, engine.name.removesuffix("-gpu"), config)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with httpx.AsyncClient(timeout=ENGINE_TIMEOUT) as client:
        # エンジンを増やすときは、Adapter を書いて tts_by_name と engines に足す
        aivis: TTSAdapter = AivisAdapter(client, os.environ.get("AIVIS_URL", "http://aivis:10101"))
        kokoro = KokoroAdapter(client, os.environ.get("KOKORO_URL", "http://kokoro:8000"))
        tts_by_name: dict[str, TTSAdapter] = {"aivis": aivis, "kokoro": kokoro}
        engines: list[TTSAdapter] = [aivis, kokoro]  # 疎通の確認と慣らしの対象

        settings = load_tts_settings()
        if settings.device != "cpu":
            gpu_url = os.environ.get("AIVIS_GPU_URL", "http://aivis-gpu:10101")
            aivis_gpu = AivisAdapter(client, gpu_url, name="aivis-gpu")
            threshold = settings.gpu_threshold_chars if settings.device == "auto" else 0
            tts_by_name["aivis"] = DeviceSelector(aivis, aivis_gpu, threshold)
            engines.append(aivis_gpu)
        stt: STTAdapter = QwenASRAdapter(client, os.environ.get("STT_URL", "http://stt-qwen:8000"))

        config = load_routing(CONFIG_DIR / "routing.yaml")
        config.check_engines(set(tts_by_name), set(LANGUAGE_NAMES))

        app.state.config = config
        app.state.stt = stt
        app.state.tts_engines = engines
        app.state.tts = TTSService(
            config, tts_by_name, AudioCache(CACHE_DIR, settings.cache_max_mb * 1024 * 1024)
        )
        prepare_task = asyncio.create_task(prepare(config, stt, engines))
        yield
        prepare_task.cancel()


app = FastAPI(title="voice-gateway", lifespan=lifespan)
app.include_router(files.router)


class STTResponse(BaseModel):
    text: str
    lang: str
    lang_confidence: float
    engine: str
    elapsed_ms: int


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    lang: str | None = None
    persona: str = "default"
    style: str = "normal"
    format: Literal["wav"] = "wav"


def elapsed_ms_since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


@app.post("/v1/stt")
async def speech_to_text(
    request: Request,
    audio: Annotated[UploadFile, File()],
    lang_hint: Annotated[str | None, Form()] = None,
    terms: Annotated[Terms, Form()] = [],  # noqa: B006
) -> STTResponse:
    """音声を文字にし、話された言語を判定する。無音や雑音のときは text が空になる。

    - audio: wav / webm など(最大 10MB・60秒)
    - lang_hint: 会話の言語が分かっているとき。どちらの言語とも取れる発話で、こちらを優先する
    - terms: 聞き取りやすくしたい用語。複数あるときは項目を繰り返す。routing.yaml の stt.terms に足して使う
    """
    started = time.perf_counter()
    stt: STTAdapter = request.app.state.stt
    config: STTConfig = request.app.state.config.stt
    data = await audio.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="音声が大きすぎます")
    try:
        wav = await to_wav_16k_mono(data)
        result = await stt.transcribe(wav, config.allowed_langs, lang_hint, config.merge_terms(terms))
    except AudioDecodeError as error:
        raise HTTPException(status_code=400, detail="音声を読み取れません") from error
    except EngineError as error:
        log_event("stt", engine=stt.name, elapsed_ms=elapsed_ms_since(started), error=str(error))
        raise HTTPException(status_code=503, detail="音声認識が応答しません") from error

    elapsed_ms = elapsed_ms_since(started)
    log_event(
        "stt",
        engine=stt.name,
        lang=result.lang,
        lang_confidence=result.lang_confidence,
        elapsed_ms=elapsed_ms,
    )
    return STTResponse(
        text=result.text,
        lang=result.lang,
        lang_confidence=result.lang_confidence,
        engine=stt.name,
        elapsed_ms=elapsed_ms,
    )


@app.post("/v1/tts", response_class=Response, responses={200: {"content": {"audio/wav": {}}}})
async def text_to_speech(request: Request, body: TTSRequest) -> Response:
    """文章を読み上げた wav を返す。エンジンと声は routing.yaml のルールで決まる。

    - lang: ja / en。省略すると、かながあれば ja、なければ en とみなす
    - persona: routing.yaml の personas の名前
    - style: routing.yaml のルールの条件に使う、自由な名前

    同じ声・同じ文の2回目以降は、保存してある音声を返す(X-Cache: HIT)。
    """
    started = time.perf_counter()
    service: TTSService = request.app.state.tts
    if body.persona not in service.config.personas:
        raise HTTPException(status_code=422, detail=f"知らない persona です: {body.persona}")
    text = " ".join(body.text.split())  # 改行や連続する空白をまとめる
    if not text:
        raise HTTPException(status_code=422, detail="text が空です")
    lang = body.lang or guess_lang(text)
    try:
        speech = await service.speak(text, body.persona, RouteRequest(lang=lang, style=body.style))
    except EngineError as error:
        log_event("tts", lang=lang, elapsed_ms=elapsed_ms_since(started), error=str(error))
        raise HTTPException(status_code=503, detail="音声合成が応答しません") from error

    cache = "HIT" if speech.cache_hit else "MISS"
    log_event(
        "tts",
        engine=speech.voice.engine,
        voice=speech.voice.voice,
        lang=lang,
        elapsed_ms=elapsed_ms_since(started),
        cache=cache,
        fallback_from=speech.fallback_from,
    )
    headers = {"X-TTS-Engine": speech.voice.engine, "X-TTS-Voice": speech.voice.voice, "X-Cache": cache}
    if speech.fallback_from:
        headers["X-TTS-Fallback-From"] = speech.fallback_from
    return Response(speech.audio, media_type="audio/wav", headers=headers)


@app.get("/healthz")
async def healthz(request: Request) -> dict[str, object]:
    """エンジンが止まっていても gateway 自体は動いているので、HTTP としては常に 200 を返す。"""
    adapters: list[TTSAdapter | STTAdapter] = [*request.app.state.tts_engines, request.app.state.stt]
    results = await asyncio.gather(*(adapter.health() for adapter in adapters))
    engines = {adapter.name: "ok" if ok else "down" for adapter, ok in zip(adapters, results, strict=True)}
    return {"status": "ok" if all(results) else "degraded", "engines": engines}


@app.get("/", include_in_schema=False)
async def index() -> RedirectResponse:
    return RedirectResponse("/docs")

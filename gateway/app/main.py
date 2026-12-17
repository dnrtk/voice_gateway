"""音声の受け口。外部に公開するのはこのサーバだけ。

POST /v1/stt   音声 → 本文と言語
POST /v1/tts   本文 → 音声
GET  /healthz  各エンジンの疎通
そのほか、画面(frontend/)の配信と、LXR への中継(lxr.py)を行う。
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
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import lxr
from app.adapters.aivis import AivisAdapter
from app.adapters.base import EngineError, STTAdapter, TTSAdapter
from app.adapters.kokoro import KokoroAdapter
from app.adapters.qwen_asr import LANGUAGE_NAMES, QwenASRAdapter
from app.audio import AudioDecodeError, to_wav_16k_mono
from app.cache import AudioCache
from app.config import load_phrases, load_routing
from app.log import log_event
from app.router import RouteRequest, guess_lang
from app.tts import TTSService

CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "/config"))
CACHE_DIR = Path(os.environ.get("CACHE_DIR", "/cache"))
FRONTEND_DIR = Path(os.environ.get("FRONTEND_DIR", "/frontend"))
VENDOR_DIR = Path(os.environ.get("VENDOR_DIR", "/vendor"))
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ENGINE_TIMEOUT = httpx.Timeout(30.0, connect=2.0)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with httpx.AsyncClient(timeout=ENGINE_TIMEOUT) as client:
        # エンジンを増やすときは、Adapter を書いてここに1行足す
        tts_adapters: list[TTSAdapter] = [
            AivisAdapter(client, os.environ.get("AIVIS_URL", "http://aivis:10101")),
            KokoroAdapter(client, os.environ.get("KOKORO_URL", "http://kokoro:8000")),
        ]
        stt: STTAdapter = QwenASRAdapter(client, os.environ.get("STT_URL", "http://stt-qwen:8000"))

        config = load_routing(CONFIG_DIR / "routing.yaml")
        config.check_engines({adapter.name for adapter in tts_adapters}, set(LANGUAGE_NAMES))
        phrases = load_phrases(CONFIG_DIR / "phrases.yaml")

        app.state.http = client
        app.state.config = config
        app.state.stt = stt
        app.state.tts_adapters = tts_adapters
        app.state.tts = TTSService(
            config, {adapter.name: adapter for adapter in tts_adapters}, AudioCache(CACHE_DIR)
        )
        prepare_task = asyncio.create_task(app.state.tts.prepare(phrases))
        yield
        prepare_task.cancel()


app = FastAPI(title="voice-gateway", lifespan=lifespan)
app.include_router(lxr.router)


class STTResponse(BaseModel):
    text: str
    lang: str
    lang_confidence: float
    engine: str
    elapsed_ms: int


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    lang: str | None = None
    persona: str = "concierge"
    style: str = "normal"
    format: Literal["wav"] = "wav"


def elapsed_ms_since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


@app.post("/v1/stt")
async def speech_to_text(
    request: Request,
    audio: Annotated[UploadFile, File()],
    lang_hint: Annotated[str | None, Form()] = None,
) -> STTResponse:
    started = time.perf_counter()
    stt: STTAdapter = request.app.state.stt
    data = await audio.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="音声が大きすぎます")
    try:
        wav = await to_wav_16k_mono(data)
        result = await stt.transcribe(wav, request.app.state.config.stt.allowed_langs, lang_hint)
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


@app.post("/v1/tts")
async def text_to_speech(request: Request, body: TTSRequest) -> Response:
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
    adapters: list[TTSAdapter | STTAdapter] = [*request.app.state.tts_adapters, request.app.state.stt]
    results = await asyncio.gather(*(adapter.health() for adapter in adapters))
    engines = {adapter.name: "ok" if ok else "down" for adapter, ok in zip(adapters, results, strict=True)}
    return {"status": "ok" if all(results) else "degraded", "engines": engines}


# check_dir=False: 画面のフォルダがなくても API だけで動く
app.mount("/vendor", StaticFiles(directory=VENDOR_DIR, check_dir=False))
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True, check_dir=False))

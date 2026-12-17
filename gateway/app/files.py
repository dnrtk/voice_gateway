"""ファイルの変換。リアルタイムの /v1/stt と /v1/tts では扱えない、長いものを受け付ける。

POST /v1/stt/file   録音・動画 → 文字起こし(txt / srt / vtt / jsonl)
POST /v1/tts/file   長い文章   → 音声ファイル(mp3 / wav)

どちらも短く区切って順に処理し、できた分から返す。サーバに結果は残さず、接続が切れたら処理をやめる。
1区切りごとにエンジンを手放すので、処理中でもリアルタイムのリクエストは間に割り込める。
"""

import json
import re
import tempfile
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.adapters.base import EngineError, STTAdapter
from app.audio import (
    FILE_SAMPLE_RATE,
    AudioDecodeError,
    encode_mp3,
    read_audio_file,
    to_pcm,
    to_wav,
    wav_header,
)
from app.config import STTConfig, Terms
from app.log import log_event
from app.router import RouteRequest, guess_lang
from app.segments import FRAME_BYTES, Segment, SileroVAD, split_speech
from app.tts import TTSService

MAX_UPLOAD_BYTES = 1024 * 1024 * 1024
TRIES = 3  # 混み合って時間切れになることがあるので、1区切りにつきこの回数まで試す
COPY_BYTES = 1024 * 1024

MAX_PIECE_CHARS = 100  # 読み上げる1区切りの長さの上限
SENTENCE = re.compile(r".+?(?:[。！？!?]+[」』）)\"”]*|\.(?=\s)|$)")
SENTENCE_PAUSE_SEC = 0.2
LINE_PAUSE_SEC = 0.6

TranscriptFormat = Literal["txt", "srt", "vtt", "jsonl"]
TRANSCRIPT_MEDIA_TYPES = {
    "txt": "text/plain",
    "srt": "application/x-subrip",
    "vtt": "text/vtt",
    "jsonl": "application/x-ndjson",
}

router = APIRouter()


class TTSFileRequest(BaseModel):
    text: str = Field(min_length=1, max_length=50_000)
    lang: str | None = None
    persona: str = "default"
    style: str = "normal"
    format: Literal["mp3", "wav"] = "mp3"


# ---------- 録音 → 文字 ----------


@router.post(
    "/v1/stt/file",
    response_class=StreamingResponse,
    responses={200: {"content": {media_type: {} for media_type in TRANSCRIPT_MEDIA_TYPES.values()}}},
)
async def transcribe_file(
    request: Request,
    audio: Annotated[UploadFile, File()],
    format: Annotated[TranscriptFormat, Form()] = "txt",
    lang_hint: Annotated[str | None, Form()] = None,
    terms: Annotated[Terms, Form()] = [],  # noqa: B006
) -> StreamingResponse:
    """録音や動画を文字に起こす。話している区間ごとに、できた分から順に返す。

    - audio: wav / mp3 / m4a / mp4 / webm / ogg / flac など(最大 1GB。長さの制限なし)
    - format: txt(本文だけ) / srt・vtt(字幕) / jsonl(1行に1区間。開始・終了の秒数と言語つき)
    - lang_hint, terms: /v1/stt と同じ
    """
    stt: STTAdapter = request.app.state.stt
    config: STTConfig = request.app.state.config.stt
    all_terms = config.merge_terms(terms)
    header = b"WEBVTT\n\n" if format == "vtt" else b""
    path = await save_upload(audio)

    async def lines() -> AsyncGenerator[bytes]:
        started = time.perf_counter()
        count = 0
        status = "interrupted"
        try:
            async with (
                aclosing(read_audio_file(path, FRAME_BYTES * 32)) as blocks,
                aclosing(split_speech(blocks, SileroVAD())) as segments,
            ):
                async for segment in segments:
                    wav = to_wav(segment.samples)
                    result = await retry(stt.transcribe, wav, config.allowed_langs, lang_hint, all_terms)
                    if result.text:
                        count += 1
                        if count == 1:
                            yield header
                        yield format_segment(format, count, segment, result.lang, result.text).encode()
            if count == 0:
                yield header
            status = "ok"
        finally:
            path.unlink(missing_ok=True)
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            log_event("stt_file", engine=stt.name, segments=count, elapsed_ms=elapsed_ms, status=status)

    return await stream(lines(), TRANSCRIPT_MEDIA_TYPES[format], f"transcript.{format}")


async def save_upload(upload: UploadFile) -> Path:
    """ffmpeg が前後に行き来しながら読めるよう、一時ファイルに置く(m4a などに必要)。処理が終わったら消す。"""
    if upload.size is not None and upload.size > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="ファイルが大きすぎます")
    with tempfile.NamedTemporaryFile(prefix="upload-", delete=False) as file:
        path = Path(file.name)
        try:
            while block := await upload.read(COPY_BYTES):
                file.write(block)
        except BaseException:  # 送信の途中で接続が切れたときも、書きかけを残さない
            file.close()
            path.unlink(missing_ok=True)
            raise
    return path


def format_segment(format: TranscriptFormat, number: int, segment: Segment, lang: str, text: str) -> str:
    if format == "txt":
        return f"{text}\n"
    if format == "jsonl":
        record = {"start": segment.start, "end": segment.end, "lang": lang, "text": text}
        return json.dumps(record, ensure_ascii=False) + "\n"
    mark = "," if format == "srt" else "."
    times = f"{timestamp(segment.start, mark)} --> {timestamp(segment.end, mark)}"
    return f"{number}\n{times}\n{text}\n\n"


def timestamp(seconds: float, mark: str) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02}{mark}{ms % 1000:03}"


# ---------- 文章 → 音声ファイル ----------


@router.post(
    "/v1/tts/file",
    response_class=StreamingResponse,
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}}},
)
async def speak_file(request: Request, body: TTSFileRequest) -> StreamingResponse:
    """長い文章を読み上げた音声ファイルを作る。

    - text: 50,000 文字まで。改行のところでは、少し長めに間を空ける
    - format: mp3 はできた分から順に届く。wav は全部の合成が終わってから届く
    - lang, persona, style: /v1/tts と同じ。lang は文章全体で1つ
    """
    service: TTSService = request.app.state.tts
    if body.persona not in service.config.personas:
        raise HTTPException(status_code=422, detail=f"知らない persona です: {body.persona}")
    pieces = split_text(body.text)
    if not pieces:
        raise HTTPException(status_code=422, detail="読み上げる文字がありません")
    route = RouteRequest(lang=body.lang or guess_lang(body.text), style=body.style)

    async def samples() -> AsyncGenerator[bytes]:
        started = time.perf_counter()
        status = "interrupted"
        try:
            for text, pause_sec in pieces:
                # 長い文章の1文ずつで定型文のキャッシュを押し出さないよう、保存はしない
                speech = await retry(service.speak, text, body.persona, route, save=False)
                yield await to_pcm(speech.audio, FILE_SAMPLE_RATE)
                yield bytes(round(pause_sec * FILE_SAMPLE_RATE) * 2)
            status = "ok"
        finally:
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            log_event("tts_file", lang=route.lang, pieces=len(pieces), elapsed_ms=elapsed_ms, status=status)

    if body.format == "mp3":
        return await stream(encode_mp3(samples()), "audio/mpeg", "speech.mp3")
    return await stream(collect_wav(samples()), "audio/wav", "speech.wav")


def split_text(text: str) -> list[tuple[str, float]]:
    """文章を、読み上げる区切りと、そのあとに空ける間(秒)に分ける。"""
    pieces: list[tuple[str, float]] = []
    for line in text.splitlines():
        sentences = [
            part for sentence in SENTENCE.findall(line.strip()) for part in shorten(sentence.strip())
        ]
        speakable = [part for part in sentences if re.search(r"\w", part)]  # 記号だけの行などは読めない
        pieces += [(part, SENTENCE_PAUSE_SEC) for part in speakable[:-1]]
        pieces += [(part, LINE_PAUSE_SEC) for part in speakable[-1:]]
    return pieces


def shorten(sentence: str) -> list[str]:
    """長すぎる文を、読点や空白のところで切る。"""
    parts = []
    while len(sentence) > MAX_PIECE_CHARS:
        head = sentence[:MAX_PIECE_CHARS]
        cut = max(head.rfind(mark) for mark in "、，, 　") + 1 or MAX_PIECE_CHARS
        parts.append(sentence[:cut].strip())
        sentence = sentence[cut:].strip()
    return [part for part in [*parts, sentence] if part]


async def collect_wav(samples: AsyncGenerator[bytes]) -> AsyncGenerator[bytes]:
    """wav は先頭に全体の長さを書くので、一時ファイルにためてから返す。"""
    with tempfile.TemporaryFile() as file:
        async with aclosing(samples):
            async for block in samples:
                file.write(block)
        size = file.tell()
        file.seek(0)
        yield wav_header(size, FILE_SAMPLE_RATE)
        while block := file.read(COPY_BYTES):
            yield block


# ---------- 共通 ----------


async def retry[**P, T](call: Callable[P, Awaitable[T]], *args: P.args, **kwargs: P.kwargs) -> T:
    for _ in range(TRIES - 1):
        try:
            return await call(*args, **kwargs)
        except EngineError:
            continue
    return await call(*args, **kwargs)


async def stream(blocks: AsyncGenerator[bytes], media_type: str, filename: str) -> StreamingResponse:
    """最初の1つができてから応答を始める。それより前の失敗は、通常のエラーとして返せる。

    途中で失敗したときは接続を切る。呼び出し側では、ダウンロードの失敗として分かる。
    """
    try:
        first = await anext(blocks, b"")
    except AudioDecodeError as error:
        raise HTTPException(status_code=400, detail="音声を読み取れません") from error
    except EngineError as error:
        raise HTTPException(status_code=503, detail="音声エンジンが応答しません") from error

    async def body() -> AsyncGenerator[bytes]:
        async with aclosing(blocks):  # 接続が切れたら、残りの処理もすぐにやめる
            yield first
            async for block in blocks:
                yield block

    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return StreamingResponse(body(), media_type=media_type, headers=headers)

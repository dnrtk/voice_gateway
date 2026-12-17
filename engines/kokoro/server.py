"""Kokoro-82M を CPU で動かす HTTP サーバ(英語専用)。

POST /synthesize  {"text", "voice", "speed"} を受け取り、wav を返す
GET  /health      モデルの読み込みが終わっていれば ok

声(voice)の名前は先頭の1文字が a = アメリカ英語、b = イギリス英語。例: af_heart, bm_george
本文はログに出さない(来場者のプライバシー配慮)。
"""

import io
import os
import threading
from pathlib import Path

import numpy as np
import soundfile
import torch
from fastapi import FastAPI, HTTPException, Response
from kokoro import KModel, KPipeline
from pydantic import BaseModel, Field

REPO_ID = "hexgrad/Kokoro-82M"
MODEL_DIR = Path(os.environ.get("MODEL_DIR", "/models"))
CPU_THREADS = int(os.environ.get("CPU_THREADS", "8"))
SAMPLE_RATE = 24000

torch.set_num_threads(CPU_THREADS)
model = KModel(
    repo_id=REPO_ID,
    config=str(MODEL_DIR / "config.json"),
    model=str(MODEL_DIR / "kokoro-v1_0.pth"),
).eval()
pipelines = {accent: KPipeline(lang_code=accent, repo_id=REPO_ID, model=model) for accent in ("a", "b")}
voice_files = {path.stem: path for path in (MODEL_DIR / "voices").glob("*.pt")}
synthesis_lock = threading.Lock()  # CPU を取り合うと両方遅くなるので、1件ずつ処理する

app = FastAPI(title="kokoro")


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


@app.post("/synthesize")
def synthesize(request: SynthesizeRequest) -> Response:
    voice_file = voice_files.get(request.voice)
    if voice_file is None:
        raise HTTPException(status_code=422, detail=f"知らない声です: {request.voice}")
    pipeline = pipelines[request.voice[0]]
    with synthesis_lock, torch.inference_mode():
        results = pipeline(request.text, voice=str(voice_file), speed=request.speed)
        chunks = [result.audio.numpy() for result in results if result.audio is not None]
    if not chunks:
        raise HTTPException(status_code=422, detail="読み上げられる文字がありません")
    buffer = io.BytesIO()
    soundfile.write(buffer, np.concatenate(chunks), SAMPLE_RATE, format="WAV", subtype="PCM_16")
    return Response(buffer.getvalue(), media_type="audio/wav")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}  # モデルの読み込みが終わるまでサーバ自体が起動しない

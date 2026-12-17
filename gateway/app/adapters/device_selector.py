"""同じ声を CPU と GPU のどちらのエンジンで合成するかを、文の長さで選ぶ。

TTS_DEVICE(.env)で決まる:
  cpu   常に CPU(このクラスは使わない)
  gpu   常に GPU
  auto  文字数が TTS_GPU_THRESHOLD_CHARS を超えたら GPU、それ以下は CPU
GPU が使えないときは、どの設定でも CPU で合成する。
"""

import time

from app.adapters.base import EngineError, TTSAdapter
from app.log import log_event

GPU_RETRY_SEC = 30.0  # GPU が失敗したら、この間は試さない(毎回タイムアウトを待つのを防ぐ)


class DeviceSelector:
    def __init__(self, cpu: TTSAdapter, gpu: TTSAdapter, gpu_threshold_chars: int) -> None:
        self.name = cpu.name
        self.cpu = cpu
        self.gpu = gpu
        self.gpu_threshold_chars = gpu_threshold_chars
        self.gpu_retry_at = 0.0

    async def synthesize(self, text: str, voice: str, speed: float) -> bytes:
        if len(text) > self.gpu_threshold_chars and time.monotonic() >= self.gpu_retry_at:
            try:
                return await self.gpu.synthesize(text, voice, speed)
            except EngineError as error:
                self.gpu_retry_at = time.monotonic() + GPU_RETRY_SEC
                log_event("engine_error", engine=self.gpu.name, error=str(error), fallback=self.cpu.name)
        return await self.cpu.synthesize(text, voice, speed)

    async def health(self) -> bool:
        return await self.cpu.health()

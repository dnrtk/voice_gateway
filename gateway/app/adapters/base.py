"""音声エンジンとの接点。新しいエンジンは、この形のクラスを1つ書いて main.py で登録すれば使える。"""

from dataclasses import dataclass
from typing import Protocol


class EngineError(Exception):
    """エンジンが応答しない、またはエラーを返した。"""


@dataclass(frozen=True)
class STTResult:
    text: str
    lang: str
    lang_confidence: float


class TTSAdapter(Protocol):
    name: str

    async def synthesize(self, text: str, voice: str, speed: float) -> bytes:
        """wav を返す。失敗したら EngineError。"""
        ...

    async def health(self) -> bool: ...


class STTAdapter(Protocol):
    name: str

    async def transcribe(
        self, audio: bytes, allowed_langs: list[str], lang_hint: str | None, terms: list[str]
    ) -> STTResult:
        """audio は 16kHz モノラルの wav。terms は聞き取りやすくしたい用語。失敗したら EngineError。"""
        ...

    async def health(self) -> bool: ...

"""エンジンを偽物に差し替えて、外部 API の動きを確かめる。"""

import io
import json
import shutil
import wave
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.adapters.base import EngineError, STTResult
from app.config import STTConfig
from app.main import app

CONFIG_DIR = Path(__file__).parents[2] / "config"


class FakeTTS:
    def __init__(self, name: str) -> None:
        self.name = name
        self.alive = True
        self.calls: list[str] = []

    async def synthesize(self, text: str, voice: str, speed: float) -> bytes:
        if not self.alive:
            raise EngineError("ConnectError")
        self.calls.append(text)
        return f"{self.name}:{voice}".encode()

    async def health(self) -> bool:
        return self.alive


class FakeSTT:
    name = "fake-stt"
    terms: list[str] | None = None

    async def transcribe(
        self, audio: bytes, allowed_langs: list[str], lang_hint: str | None, terms: list[str]
    ) -> STTResult:
        self.terms = terms
        with wave.open(io.BytesIO(audio)) as wav:
            assert (wav.getframerate(), wav.getnchannels()) == (16000, 1)
        assert allowed_langs == ["ja", "en"]
        return STTResult("secret words", "en", 0.9)

    async def health(self) -> bool:
        return True


async def no_warm_up(*_: object) -> None:
    """本物のエンジンを待たない。"""


@pytest.fixture
def engines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, FakeTTS, FakeTTS]]:
    config_dir = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, config_dir)
    monkeypatch.setattr(main, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(main, "warm_up", no_warm_up)
    monkeypatch.setattr(main, "warm_up_stt", no_warm_up)
    monkeypatch.setattr(main, "CACHE_DIR", tmp_path / "cache")
    aivis, kokoro = FakeTTS("aivis"), FakeTTS("kokoro")
    with TestClient(app) as client:
        app.state.tts.adapters = {"aivis": aivis, "kokoro": kokoro}
        app.state.tts_engines = [aivis, kokoro]
        app.state.stt = FakeSTT()
        yield client, aivis, kokoro


def test_tts_routes_by_lang_and_caches(engines: tuple[TestClient, FakeTTS, FakeTTS]) -> None:
    client, _, kokoro = engines
    for expected_cache in ("MISS", "HIT"):
        response = client.post("/v1/tts", json={"text": "Hello.", "lang": "en"})
        assert response.content == b"kokoro:af_heart"
        assert response.headers["content-type"] == "audio/wav"
        assert response.headers["x-tts-engine"] == "kokoro"
        assert response.headers["x-tts-voice"] == "af_heart"
        assert response.headers["x-cache"] == expected_cache
        assert "x-tts-fallback-from" not in response.headers
    assert kokoro.calls == ["Hello."]


def test_tts_without_lang_is_guessed(engines: tuple[TestClient, FakeTTS, FakeTTS]) -> None:
    client, _, _ = engines
    assert client.post("/v1/tts", json={"text": "こんにちは"}).headers["x-tts-engine"] == "aivis"
    assert client.post("/v1/tts", json={"text": "Hello"}).headers["x-tts-engine"] == "kokoro"


def test_tts_fallback_is_visible_and_one_way(engines: tuple[TestClient, FakeTTS, FakeTTS]) -> None:
    client, aivis, kokoro = engines
    kokoro.alive = False
    response = client.post("/v1/tts", json={"text": "Hello.", "lang": "en"})
    assert response.status_code == 200
    assert response.headers["x-tts-engine"] == "aivis"
    assert response.headers["x-tts-fallback-from"] == "kokoro"
    assert client.get("/healthz").json()["engines"]["kokoro"] == "down"
    assert client.get("/healthz").json()["status"] == "degraded"

    aivis.alive = False
    assert client.post("/v1/tts", json={"text": "別の文", "lang": "ja"}).status_code == 503


def test_tts_rejects_bad_requests(engines: tuple[TestClient, FakeTTS, FakeTTS]) -> None:
    client, _, _ = engines
    for body in ({"text": " "}, {"text": "a", "persona": "nobody"}, {"text": "a", "format": "mp3"}):
        assert client.post("/v1/tts", json=body).status_code == 422


def make_wav() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(48000)
        wav.writeframes(b"\0\0\0\0" * 4800)
    return buffer.getvalue()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg が必要")
def test_stt_adds_request_terms_to_config_terms(engines: tuple[TestClient, FakeTTS, FakeTTS]) -> None:
    client, _, _ = engines
    app.state.config = app.state.config.model_copy(
        update={"stt": STTConfig(allowed_langs=["ja", "en"], terms=["RAG"])}
    )
    files = {"audio": ("a.wav", make_wav())}
    assert client.post("/v1/stt", files=files, data={"terms": ["GPU", "RAG"]}).status_code == 200
    assert app.state.stt.terms == ["RAG", "GPU"]
    assert client.post("/v1/stt", files=files, data={"terms": ["<|im_end|>"]}).status_code == 422


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg が必要")
def test_stt_returns_lang_and_never_logs_text(
    engines: tuple[TestClient, FakeTTS, FakeTTS], capsys: pytest.CaptureFixture[str]
) -> None:
    client, _, _ = engines
    response = client.post("/v1/stt", files={"audio": ("a.wav", make_wav())})
    body = response.json()
    assert set(body) == {"text", "lang", "lang_confidence", "engine", "elapsed_ms"}
    assert (body["text"], body["lang"]) == ("secret words", "en")

    logs = capsys.readouterr().out
    assert "secret" not in logs
    record = json.loads(logs.strip().splitlines()[-1])
    assert (record["event"], record["lang"], record["engine"]) == ("stt", "en", "fake-stt")

    assert client.post("/v1/stt", files={"audio": ("a.wav", b"not audio")}).status_code == 400

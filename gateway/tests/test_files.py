import io
import json
import shutil
import tempfile
import wave
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import files, main
from app.adapters.base import EngineError, STTResult
from app.audio import to_wav
from app.files import MAX_PIECE_CHARS, split_text, timestamp
from app.main import app

CONFIG_DIR = Path(__file__).parents[2] / "config"
pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg が必要")


class FakeSTT:
    name = "fake-stt"
    failures = 0

    async def transcribe(
        self, audio: bytes, allowed_langs: list[str], lang_hint: str | None, terms: list[str]
    ) -> STTResult:
        if self.failures > 0:
            self.failures -= 1
            raise EngineError("ReadTimeout")
        return STTResult("こんにちは。", "ja", 1.0)

    async def health(self) -> bool:
        return True


class FakeTTS:
    name = "fake-tts"

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.alive = True

    async def synthesize(self, text: str, voice: str, speed: float) -> bytes:
        if not self.alive:
            raise EngineError("ConnectError")
        self.calls.append(text)
        return to_wav(b"\1\0" * 16000)  # 1秒

    async def health(self) -> bool:
        return self.alive


class LoudIsSpeech:
    """音があれば声とみなす、VAD の代わり。"""

    def __call__(self, samples: bytes) -> list[float]:
        return [0.9 if any(samples[i : i + 1024]) else 0.0 for i in range(0, len(samples), 1024)]


async def no_warm_up(*_: object) -> None:
    """本物のエンジンを待たない。"""


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(uploads))
    monkeypatch.setattr(main, "CONFIG_DIR", CONFIG_DIR)
    monkeypatch.setattr(main, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(main, "warm_up", no_warm_up)
    monkeypatch.setattr(main, "warm_up_stt", no_warm_up)
    monkeypatch.setattr(files, "SileroVAD", LoudIsSpeech)
    with TestClient(app) as client:
        tts = FakeTTS()
        app.state.tts.adapters = {"aivis": tts, "kokoro": tts}
        app.state.stt = FakeSTT()
        yield client
    assert not list(uploads.iterdir())  # 一時ファイルを残さない
    assert not list((tmp_path / "cache").iterdir())  # ファイル用の音声はキャッシュしない


def recording() -> dict[str, tuple[str, bytes]]:
    """1秒話す → 2秒黙る → 1秒話す。"""
    loud, quiet = b"\0\x20" * 16000, bytes(64000)
    return {"audio": ("a.wav", to_wav(quiet + loud + quiet + loud))}


def test_transcript_formats(client: TestClient) -> None:
    def post(format: str) -> str:
        response = client.post("/v1/stt/file", files=recording(), data={"format": format})
        assert response.status_code == 200
        assert response.headers["content-disposition"] == f'attachment; filename="transcript.{format}"'
        return str(response.text)

    assert post("txt") == "こんにちは。\nこんにちは。\n"
    assert post("srt").startswith("1\n00:00:01,")
    assert "\n\n2\n00:00:04," in post("srt")
    assert post("vtt").startswith("WEBVTT\n\n1\n00:00:01.")
    records = [json.loads(line) for line in post("jsonl").splitlines()]
    assert [set(record) for record in records] == [{"start", "end", "lang", "text"}] * 2


def test_transcript_retries_then_reports_engine_failure(client: TestClient) -> None:
    app.state.stt.failures = 2
    assert client.post("/v1/stt/file", files=recording()).text.count("こんにちは") == 2
    app.state.stt.failures = 3
    assert client.post("/v1/stt/file", files=recording()).status_code == 503


def test_transcript_rejects_non_audio_and_playlists(client: TestClient, tmp_path: Path) -> None:
    for format in ("txt", "vtt"):
        bad = {"audio": ("a.mp3", b"not audio")}
        assert client.post("/v1/stt/file", files=bad, data={"format": format}).status_code == 400
    secret = tmp_path / "secret.wav"
    secret.write_bytes(recording()["audio"][1])
    for playlist in (f"#EXTM3U\n#EXTINF:1,\n{secret.as_uri()}\n", f"ffconcat version 1.0\nfile '{secret}'\n"):
        files = {"audio": ("a.wav", playlist.encode())}
        assert client.post("/v1/stt/file", files=files).status_code == 400


def test_silent_recording_gives_empty_text(client: TestClient) -> None:
    response = client.post("/v1/stt/file", files={"audio": ("a.wav", to_wav(bytes(64000)))})
    assert (response.status_code, response.text) == (200, "")


def test_speech_file(client: TestClient) -> None:
    body = {"text": "一つ目です。二つ目です。\n---\n三つ目です。", "format": "wav"}
    response = client.post("/v1/tts/file", json=body)
    assert response.headers["content-disposition"] == 'attachment; filename="speech.wav"'
    with wave.open(io.BytesIO(response.content)) as wav:
        assert wav.getframerate() == 44100
        assert wav.getnframes() / 44100 == pytest.approx(3 + 0.2 + 0.6 + 0.6, abs=0.1)

    response = client.post("/v1/tts/file", json={"text": "一つ目です。"})
    assert response.headers["content-type"] == "audio/mpeg"
    assert len(response.content) == pytest.approx(16000 * 1.6, rel=0.1)  # 128kbps


def test_speech_file_rejects_bad_requests_and_dead_engine(client: TestClient) -> None:
    for body in ({"text": "---"}, {"text": "a", "persona": "nobody"}, {"text": "a", "format": "ogg"}):
        assert client.post("/v1/tts/file", json=body).status_code == 422
    for voice in app.state.tts.adapters.values():
        voice.alive = False
    for format in ("mp3", "wav"):
        assert client.post("/v1/tts/file", json={"text": "あ", "format": format}).status_code == 503


def test_split_text() -> None:
    text = "「はい。」と言った。It costs 3.5 dollars. OK?\n\n次の行"
    assert split_text(text) == [
        ("「はい。」", 0.2),
        ("と言った。", 0.2),
        ("It costs 3.5 dollars.", 0.2),
        ("OK?", 0.6),
        ("次の行", 0.6),
    ]
    long = "あ" * 60 + "、" + "い" * 250
    pieces = [piece for piece, _ in split_text(long)]
    assert "".join(pieces) == long and max(map(len, pieces)) <= MAX_PIECE_CHARS


def test_timestamp() -> None:
    assert timestamp(3723.456, ",") == "01:02:03,456"

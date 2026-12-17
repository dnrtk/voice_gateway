import os
from pathlib import Path

from app.cache import AudioCache
from app.config import Voice

VOICE = Voice(engine="aivis", voice="1")


def put(cache: AudioCache, text: str, used_at: int) -> None:
    cache.put(VOICE, text, b"x" * 10)
    os.utime(cache._path(VOICE, text), (used_at, used_at))


def test_least_recently_used_is_removed_when_over_limit(tmp_path: Path) -> None:
    cache = AudioCache(tmp_path, max_bytes=20)
    put(cache, "a", used_at=1)
    put(cache, "b", used_at=2)
    assert cache.get(VOICE, "a")  # 使ったので、b より新しくなる
    cache.put(VOICE, "c", b"x" * 10)
    assert cache.get(VOICE, "b") is None
    assert cache.get(VOICE, "a") and cache.get(VOICE, "c")


def test_lowered_limit_and_unfinished_files_are_cleaned_at_startup(tmp_path: Path) -> None:
    cache = AudioCache(tmp_path, max_bytes=100)
    put(cache, "a", used_at=1)
    put(cache, "b", used_at=2)
    (tmp_path / "x.tmp").write_bytes(b"x")
    cache = AudioCache(tmp_path, max_bytes=10)
    assert cache.get(VOICE, "a") is None and cache.get(VOICE, "b")
    assert not list(tmp_path.glob("*.tmp"))


def test_zero_keeps_nothing(tmp_path: Path) -> None:
    AudioCache(tmp_path, max_bytes=100).put(VOICE, "a", b"x")
    cache = AudioCache(tmp_path, max_bytes=0)
    cache.put(VOICE, "b", b"x")
    assert not list(tmp_path.iterdir())

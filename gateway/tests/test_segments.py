import asyncio
from collections.abc import AsyncIterator
from itertools import pairwise

import pytest

from app.segments import FRAME_BYTES, MAX_FRAMES, MIN_SPEECH, PADDING, Segment, split_speech


def split(scores: list[float]) -> list[Segment]:
    """フレームごとの「声らしさ」を直接与えて、切り分けの結果を得る。"""

    async def blocks() -> AsyncIterator[bytes]:
        for start in range(0, len(scores), 7):
            yield b"".join(i.to_bytes(2, "little") * 512 for i in range(start, min(start + 7, len(scores))))

    def score(block: bytes) -> list[float]:
        return [scores[int.from_bytes(block[i : i + 2], "little")] for i in range(0, len(block), FRAME_BYTES)]

    async def run() -> list[Segment]:
        return [segment async for segment in split_speech(blocks(), score)]

    return asyncio.run(run())


def seconds(frames: int) -> float:
    return round(frames * 0.032, 2)


def test_silence_has_no_segments_and_short_noise_is_dropped() -> None:
    assert split([0.0] * 100) == []
    assert split([0.0] * 50 + [0.9] * (MIN_SPEECH - 1) + [0.0] * 50) == []


def test_long_pause_splits_and_times_point_to_speech() -> None:
    first, second = split([0.0] * 50 + [0.9] * 40 + [0.0] * 60 + [0.9] * 40)
    assert (first.start, first.end) == (seconds(50 - PADDING), seconds(90))
    assert (second.start, second.end) == (seconds(150 - PADDING), seconds(190))


def test_short_pause_splits_only_after_enough_speech() -> None:
    assert len(split([0.9] * 60 + [0.0] * 15 + [0.9] * 60)) == 1
    assert len(split([0.9] * 160 + [0.0] * 15 + [0.9] * 60)) == 2


@pytest.mark.parametrize("length", [MAX_FRAMES + 100, MAX_FRAMES * 3])
def test_endless_speech_is_cut_without_losing_anything(length: int) -> None:
    scores = [0.9] * length
    scores[400] = 0.5  # いちばん声らしくないところ
    segments = split(scores)
    assert segments[0].end == seconds(401)
    assert all(len(s.samples) <= MAX_FRAMES * FRAME_BYTES for s in segments)
    assert sum(len(s.samples) for s in segments) == length * FRAME_BYTES
    assert all(a.end == b.start for a, b in pairwise(segments))

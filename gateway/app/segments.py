"""長い録音を、人が話している区間ごとに切り分ける。

認識エンジンに一度に渡せるのは短い音声だけなので、なるべく間(ま)の空いたところで切る。
話しているかどうかの判定には Silero VAD(MIT)を使う。
"""

import asyncio
import os
from collections import deque
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from dataclasses import dataclass
from functools import cache

import numpy as np
import onnxruntime
from numpy.typing import NDArray

from app.audio import SAMPLE_RATE

VAD_MODEL = os.environ.get("VAD_MODEL", "/models/silero_vad.onnx")
FRAME = 512  # Silero VAD が一度に見る長さ(サンプル数)。16kHz で 32 ミリ秒
FRAME_BYTES = FRAME * 2
FRAME_SEC = FRAME / SAMPLE_RATE

SPEECH_START = 0.5  # 「声らしさ」(0〜1)がこれ以上なら話し始め
SPEECH_KEEP = 0.35  # 話している途中は、これ以上なら続いているとみなす
PADDING = 10  # 話し始めの頭が欠けないよう、手前に足すフレーム数(約0.3秒)
MIN_SPEECH = 8  # 声がこれより短い区間(約0.25秒)は、物音とみなして捨てる
SHORT_PAUSE = 13  # 約0.4秒。区間が ENOUGH より長くなっていれば、この間で切る
LONG_PAUSE = 31  # 約1秒。区間が短くても切る
ENOUGH = 156  # 約5秒
MAX_FRAMES = 625  # 20秒。間がなくても、ここまでに切る

FrameScorer = Callable[[bytes], list[float]]


@dataclass(frozen=True)
class Segment:
    start: float  # 録音の先頭からの秒数
    end: float
    samples: bytes  # 16bit・16kHz・モノラル


@cache
def load_vad() -> onnxruntime.InferenceSession:
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    return onnxruntime.InferenceSession(VAD_MODEL, options, providers=["CPUExecutionProvider"])


class SileroVAD:
    """フレームごとの「声らしさ」を返す。前のフレームの状態を引き継ぐので、録音1本につき1つ作る。"""

    def __init__(self) -> None:
        self.session = load_vad()
        self.state: NDArray[np.float32] = np.zeros((2, 1, 128), dtype=np.float32)
        self.context: NDArray[np.float32] = np.zeros(
            64, dtype=np.float32
        )  # 直前のフレームの末尾。モデルの仕様で先頭に付ける

    def __call__(self, samples: bytes) -> list[float]:
        audio = np.frombuffer(samples, dtype="<i2").astype(np.float32) / np.float32(32768)
        scores = []
        for frame in audio.reshape(-1, FRAME):
            window = np.concatenate([self.context, frame])[None, :]
            inputs = {"input": window, "state": self.state, "sr": np.array(SAMPLE_RATE, dtype=np.int64)}
            score, self.state = self.session.run(None, inputs)
            self.context = frame[-64:]
            scores.append(float(score[0, 0]))
        return scores


async def split_speech(blocks: AsyncIterator[bytes], score: FrameScorer) -> AsyncGenerator[Segment]:
    """blocks は 16bit・16kHz・モノラルの波形。長さは FRAME_BYTES の倍数にそろえておくこと。"""
    before: deque[bytes] = deque(maxlen=PADDING)  # 話していない間の、直近のフレーム
    frames: list[bytes] = []  # 切り出し中の区間
    scores: list[float] = []
    pause = 0  # 区間の末尾で、声が途切れているフレーム数
    position = 0  # 次に読むフレームの番号

    def make(count: int, silence: int) -> Segment | None:
        if sum(value >= SPEECH_KEEP for value in scores[:count]) < MIN_SPEECH:
            return None
        start = position - len(frames)
        end = start + count - silence
        return Segment(round(start * FRAME_SEC, 2), round(end * FRAME_SEC, 2), b"".join(frames[:count]))

    async for block in blocks:
        block_scores = await asyncio.to_thread(score, block)  # 他のリクエストを待たせないよう、別スレッドで
        for index, value in enumerate(block_scores):
            frame = block[index * FRAME_BYTES : (index + 1) * FRAME_BYTES]
            position += 1
            if not frames:
                if value < SPEECH_START:
                    before.append(frame)
                    continue
                frames, scores = [*before, frame], [0.0] * len(before) + [value]
                before.clear()
                pause = 0
                continue

            frames.append(frame)
            scores.append(value)
            pause = 0 if value >= SPEECH_KEEP else pause + 1
            if pause >= LONG_PAUSE or (pause >= SHORT_PAUSE and len(frames) >= ENOUGH):
                count, silence = len(frames), pause
            elif len(frames) >= MAX_FRAMES:
                # 間がないまま長くなった。後ろ半分で、いちばん声らしくないところで切る
                half = len(scores) // 2
                count, silence = half + int(np.argmin(scores[half:])) + 1, 0
            else:
                continue
            if segment := make(count, silence):
                yield segment
            frames, scores = frames[count:], scores[count:]

    if frames and (segment := make(len(frames), pause)):
        yield segment

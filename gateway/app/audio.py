"""受け取った音声を、認識エンジンが読める形(16kHz モノラルの wav)にそろえる。"""

import asyncio
import io
import wave

SAMPLE_RATE = 16000
MAX_AUDIO_SEC = 60


class AudioDecodeError(Exception):
    """音声として読み取れない。"""


async def to_wav_16k_mono(data: bytes) -> bytes:
    """wav / webm などを変換する。ディスクには書かない。"""
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "quiet",
        "-protocol_whitelist", "pipe",  # 細工したファイルから他のファイルや URL を読ませない
        "-i", "pipe:0", "-t", str(MAX_AUDIO_SEC),
        "-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    samples, _ = await process.communicate(data)
    if process.returncode != 0 or not samples:
        raise AudioDecodeError

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(samples)
    return buffer.getvalue()

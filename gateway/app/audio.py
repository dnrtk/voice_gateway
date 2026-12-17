"""音声の形式の変換(ffmpeg を使う)。"""

import asyncio
import struct
from asyncio.subprocess import PIPE, Process
from collections.abc import AsyncGenerator
from contextlib import aclosing, suppress
from pathlib import Path

SAMPLE_RATE = 16000  # 認識エンジンに渡す音声
FILE_SAMPLE_RATE = 44100  # 読み上げたファイルの音声
MAX_AUDIO_SEC = 60
# ファイルとして受け付ける形式。再生リストのように、他のファイルや URL を読みに行く形式を除くため
FILE_FORMATS = "wav,w64,mp3,mov,matroska,ogg,flac,aac,amr,aiff,caf,asf,avi"

# 音量をそろえる。声の小さい録音は、話していないとみなされて文が抜けるため(強さは実測で選んだ)
LEVELING = "dynaudnorm=m=100:f=250:g=15"


class AudioDecodeError(Exception):
    """音声として読み取れない。"""


async def to_wav_16k_mono(data: bytes) -> bytes:
    """wav / webm などを変換する。ディスクには書かない。"""
    return to_wav(await to_pcm(data, SAMPLE_RATE, "-t", str(MAX_AUDIO_SEC)))


async def to_pcm(data: bytes, sample_rate: int, *options: str) -> bytes:
    """16bit・モノラルの波形にする。"""
    process = await start_ffmpeg(
        "-protocol_whitelist", "pipe",  # 細工したファイルから他のファイルや URL を読ませない
        "-i", "pipe:0", *options,
        "-f", "s16le", "-ac", "1", "-ar", str(sample_rate), "pipe:1",
    )  # fmt: skip
    samples, _ = await process.communicate(data)
    if process.returncode != 0 or not samples:
        raise AudioDecodeError
    return samples


def to_wav(samples: bytes) -> bytes:
    """16bit・16kHz・モノラルの波形に wav のヘッダを付ける。"""
    return wav_header(len(samples), SAMPLE_RATE) + samples


def wav_header(size: int, sample_rate: int) -> bytes:
    """16bit・モノラルの波形が size バイト続く wav の、先頭に付けるヘッダ。"""
    pcm, channels, sample_bytes = 1, 1, 2
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + size, b"WAVE",
        b"fmt ", 16, pcm, channels, sample_rate, sample_rate * sample_bytes, sample_bytes, sample_bytes * 8,
        b"data", size,
    )  # fmt: skip


async def read_audio_file(path: Path, block_bytes: int) -> AsyncGenerator[bytes]:
    """録音や動画の音声を、16bit・16kHz・モノラルの波形にして、block_bytes ずつ返す(端数は無音で埋める)。"""
    process = await start_ffmpeg(
        "-protocol_whitelist", "file", "-format_whitelist", FILE_FORMATS,
        "-i", str(path), "-vn", "-af", LEVELING,
        "-f", "s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1",
    )  # fmt: skip
    assert process.stdout is not None
    empty = True
    try:
        while True:
            try:
                block = await process.stdout.readexactly(block_bytes)
            except asyncio.IncompleteReadError as end:
                block = end.partial
            if not block:
                break
            empty = False
            yield block.ljust(block_bytes, b"\0")
        if await process.wait() != 0 or empty:
            raise AudioDecodeError
    finally:
        await stop(process)


async def encode_mp3(samples: AsyncGenerator[bytes]) -> AsyncGenerator[bytes]:
    """16bit・モノラルの波形を受け取りながら、mp3 にして返す。"""
    first = await anext(samples)  # ffmpeg は音声より先にヘッダを出すので、合成できると分かってから始める
    process = await start_ffmpeg(
        "-f", "s16le", "-ac", "1", "-ar", str(FILE_SAMPLE_RATE), "-i", "pipe:0",
        "-b:a", "128k", "-write_xing", "0", "-flush_packets", "1", "-f", "mp3", "pipe:1",
    )  # fmt: skip
    assert process.stdin is not None and process.stdout is not None
    stdin = process.stdin

    async def feed() -> None:
        try:
            async with aclosing(samples):
                stdin.write(first)
                async for block in samples:
                    stdin.write(block)
                    await stdin.drain()
        finally:
            stdin.close()

    feeding = asyncio.create_task(feed())
    try:
        while block := await process.stdout.read(16384):
            yield block
        await feeding  # 合成が途中で失敗していたら、ここで例外になる
    finally:
        feeding.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await feeding
        await stop(process)


async def start_ffmpeg(*arguments: str) -> Process:
    return await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-v", "quiet", *arguments, stdin=PIPE, stdout=PIPE
    )


async def stop(process: Process) -> None:
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
        await process.wait()

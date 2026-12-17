"""合成した音声のファイルキャッシュ。

合計サイズが上限を超えたら、最後に使われたのが古いものから消す。上限が 0 なら何も保存しない。
ファイル名はハッシュなので文章は読み取れないが、音声を再生すれば内容は分かる。
"""

import hashlib
import json
import os
import uuid
from pathlib import Path

from app.config import Voice


class AudioCache:
    def __init__(self, directory: Path, max_bytes: int) -> None:
        self.directory = directory
        self.max_bytes = max_bytes
        directory.mkdir(parents=True, exist_ok=True)
        for unfinished in directory.glob("*.tmp"):
            unfinished.unlink()
        self._trim()  # 前回より上限を下げたときのため

    def _path(self, voice: Voice, text: str) -> Path:
        key = json.dumps([voice.engine, voice.voice, voice.speed, text], ensure_ascii=False)
        return self.directory / f"{hashlib.sha256(key.encode()).hexdigest()}.wav"

    def get(self, voice: Voice, text: str) -> bytes | None:
        path = self._path(voice, text)
        try:
            audio = path.read_bytes()
        except FileNotFoundError:
            return None
        os.utime(path)  # 更新日時を「最後に使った日時」として使う
        return audio

    def put(self, voice: Voice, text: str, audio: bytes) -> None:
        """書きかけのファイルを読まれないよう、別名で書いてから置き換える。"""
        if self.max_bytes == 0:
            return
        path = self._path(voice, text)
        temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        temporary.write_bytes(audio)
        os.replace(temporary, path)
        self._trim()

    def _trim(self) -> None:
        files = [(path, path.stat()) for path in self.directory.glob("*.wav")]
        total = sum(stat.st_size for _, stat in files)
        for path, stat in sorted(files, key=lambda file: file[1].st_mtime_ns):
            if total <= self.max_bytes:
                break
            path.unlink()
            total -= stat.st_size

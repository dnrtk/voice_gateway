"""合成した音声のファイルキャッシュ。ファイル名はハッシュなので、本文は残らない。"""

import hashlib
import json
import os
import uuid
from pathlib import Path

from app.config import Voice


class AudioCache:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)

    def _path(self, voice: Voice, text: str) -> Path:
        key = json.dumps([voice.engine, voice.voice, voice.speed, text], ensure_ascii=False)
        return self.directory / f"{hashlib.sha256(key.encode()).hexdigest()}.wav"

    def get(self, voice: Voice, text: str) -> bytes | None:
        try:
            return self._path(voice, text).read_bytes()
        except FileNotFoundError:
            return None

    def put(self, voice: Voice, text: str, audio: bytes) -> None:
        """書きかけのファイルを読まれないよう、別名で書いてから置き換える。"""
        path = self._path(voice, text)
        temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        temporary.write_bytes(audio)
        os.replace(temporary, path)

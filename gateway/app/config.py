"""config/ の設定ファイルの読み込みと検証。間違いがあれば起動時に止める。"""

from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

PERSONA_PREFIX = "persona."

# 聞き取りやすくしたい用語。認識モデルの制御記号(<|im_end|> など)を差し込まれないよう、< と > は受け付けない
Term = Annotated[str, Field(min_length=1, max_length=30, pattern=r"^[^<>\r\n]+$")]
Terms = Annotated[list[Term], Field(max_length=100)]


class Strict(BaseModel):
    """知らないキーがあったらエラーにする。"""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Voice(Strict):
    engine: str
    voice: str
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


class Conditions(Strict):
    """ルールの条件。条件を増やすときは、ここと router.py の RouteRequest に同じ名前の項目を足す。"""

    lang: str | None = None
    style: str | None = None

    @model_validator(mode="after")
    def check_not_empty(self) -> "Conditions":
        if not self.model_fields_set:
            raise ValueError("when に条件がありません")
        return self


class Rule(Strict):
    """「when + use」か「default」のどちらか。"""

    when: Conditions | None = None
    use: str | None = None
    default: str | None = None

    @model_validator(mode="after")
    def check_shape(self) -> "Rule":
        is_conditional = self.when is not None and self.use is not None and self.default is None
        is_default = self.when is None and self.use is None and self.default is not None
        if not (is_conditional or is_default):
            raise ValueError("ルールは「when と use」または「default」のどちらかで書いてください")
        if not self.target.startswith(PERSONA_PREFIX):
            raise ValueError(f"use / default は persona.xx の形で書いてください: {self.target}")
        return self

    @property
    def target(self) -> str:
        return self.use or self.default or ""

    @property
    def voice_key(self) -> str:
        """persona.ja なら ja。"""
        return self.target.removeprefix(PERSONA_PREFIX)


class STTConfig(Strict):
    allowed_langs: list[str] = Field(min_length=1)
    terms: Terms = []

    def merge_terms(self, terms: list[str]) -> list[str]:
        """設定の用語に、リクエストで渡された用語を足す(重複は除く)。"""
        return list(dict.fromkeys([*self.terms, *terms]))


class RoutingConfig(Strict):
    stt: STTConfig
    personas: dict[str, dict[str, Voice]] = Field(min_length=1)
    rules: list[Rule] = Field(min_length=1)
    fallback: dict[str, str | None] = {}

    @model_validator(mode="after")
    def check_references(self) -> "RoutingConfig":
        if self.rules[-1].default is None or any(rule.default is not None for rule in self.rules[:-1]):
            raise ValueError("default のルールは、最後に1つだけ書いてください")
        for name, voices in self.personas.items():
            for rule in self.rules:
                if rule.voice_key not in voices:
                    raise ValueError(f"personas.{name} に {rule.voice_key} の声がありません")
            for voice in voices.values():
                substitute = self.fallback.get(voice.engine)
                if substitute and not any(other.engine == substitute for other in voices.values()):
                    raise ValueError(
                        f"personas.{name}: {voice.engine} の代替 {substitute} を使う声がありません"
                    )
        return self

    def check_engines(self, tts_engines: set[str], stt_langs: set[str]) -> None:
        """設定に出てくるエンジン名と言語が、実際に使えるものかを確かめる。"""
        used = {voice.engine for voices in self.personas.values() for voice in voices.values()}
        used |= set(self.fallback) | {name for name in self.fallback.values() if name}
        if unknown := used - tts_engines:
            raise ValueError(f"知らないエンジンです: {sorted(unknown)}(使えるもの: {sorted(tts_engines)})")
        if unknown := set(self.stt.allowed_langs) - stt_langs:
            raise ValueError(f"stt.allowed_langs に未対応の言語があります: {sorted(unknown)}")


def load_routing(path: Path) -> RoutingConfig:
    return RoutingConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))

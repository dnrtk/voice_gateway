"""設定ファイルのルールに従って、どのエンジン・どの声で読み上げるかを決める。"""

import re
from dataclasses import dataclass

from app.config import Conditions, RoutingConfig, Voice

KANA = re.compile(r"[぀-ヿｦ-ﾟ]")


@dataclass(frozen=True)
class RouteRequest:
    """ルールの条件と照らし合わせる項目。名前は config.py の Conditions とそろえる。"""

    lang: str
    style: str


def guess_lang(text: str) -> str:
    """lang が指定されなかったときだけ使う保険。かながあれば ja、なければ en。"""
    return "ja" if KANA.search(text) else "en"


def choose_voice(config: RoutingConfig, persona: str, request: RouteRequest) -> Voice:
    voices = config.personas[persona]
    for rule in config.rules:
        if rule.when is None or matches(rule.when, request):
            return voices[rule.voice_key]
    raise AssertionError("default のルールが必ず当たるので、ここには来ない")


def matches(conditions: Conditions, request: RouteRequest) -> bool:
    """書かれている条件がすべて一致したら当たり。"""
    expected = conditions.model_dump(exclude_unset=True)
    return all(getattr(request, key) == value for key, value in expected.items())


def choose_fallback(config: RoutingConfig, persona: str, failed_engine: str) -> Voice | None:
    """代替エンジンの声。同じ persona の中で、そのエンジンを使っている声を借りる。"""
    substitute = config.fallback.get(failed_engine)
    for voice in config.personas[persona].values():
        if voice.engine == substitute:
            return voice
    return None

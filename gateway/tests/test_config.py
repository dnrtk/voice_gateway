from pathlib import Path
from typing import Any

import pytest
import yaml

from app.config import RoutingConfig, load_phrases, load_routing
from app.router import RouteRequest, choose_fallback, choose_voice, guess_lang

CONFIG_DIR = Path(__file__).parents[2] / "config"
ENGINES = {"aivis", "kokoro"}
LANGS = {"ja", "en"}


def base() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((CONFIG_DIR / "routing.yaml").read_text(encoding="utf-8"))
    return data


def test_shipped_config_is_valid() -> None:
    load_routing(CONFIG_DIR / "routing.yaml").check_engines(ENGINES, LANGS)
    assert set(load_phrases(CONFIG_DIR / "phrases.yaml")) == LANGS


def test_routes_by_lang_and_falls_to_default() -> None:
    config = RoutingConfig.model_validate(base())
    engines = {
        lang: choose_voice(config, "concierge", RouteRequest(lang, "normal")).engine
        for lang in ("ja", "en", "fr")
    }
    assert engines == {"ja": "aivis", "en": "kokoro", "fr": "aivis"}


def test_first_matching_rule_wins_and_all_conditions_must_match() -> None:
    data = base()
    data["personas"]["concierge"]["ja_soft"] = {"engine": "aivis", "voice": "888753762"}
    data["rules"].insert(0, {"when": {"lang": "ja", "style": "soft"}, "use": "persona.ja_soft"})
    config = RoutingConfig.model_validate(data)
    assert choose_voice(config, "concierge", RouteRequest("ja", "soft")).voice == "888753762"
    assert choose_voice(config, "concierge", RouteRequest("ja", "normal")).voice == "888753763"
    assert choose_voice(config, "concierge", RouteRequest("en", "soft")).engine == "kokoro"


def test_fallback_borrows_voice_from_same_persona() -> None:
    config = RoutingConfig.model_validate(base())
    substitute = choose_fallback(config, "concierge", "kokoro")
    assert substitute is not None and substitute.engine == "aivis"
    assert choose_fallback(config, "concierge", "aivis") is None


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["rules"][0]["when"].update(langage="ja"),  # 知らない条件
        lambda d: d["rules"][0].update(when={}),
        lambda d: d["rules"][0].update(use="persona.zh"),  # 存在しない声
        lambda d: d["rules"].pop(),  # default がない
        lambda d: d["rules"].reverse(),  # default が最後でない
        lambda d: d["personas"]["concierge"].pop("en"),
        lambda d: d.update(unknown_section={}),
    ],
)
def test_mistakes_are_rejected(change: Any) -> None:
    data = base()
    change(data)
    with pytest.raises(ValueError):
        RoutingConfig.model_validate(data)


def test_unknown_engine_is_rejected() -> None:
    data = base()
    data["personas"]["concierge"]["en"]["engine"] = "nothing"
    with pytest.raises(ValueError, match="nothing"):
        RoutingConfig.model_validate(data).check_engines(ENGINES, LANGS)


@pytest.mark.parametrize(
    ("text", "lang"), [("こんにちは", "ja"), ("カタカナ", "ja"), ("Hello", "en"), ("123", "en")]
)
def test_guess_lang(text: str, lang: str) -> None:
    assert guess_lang(text) == lang

import math
from typing import Any

import pytest

from app.adapters.base import EngineError
from app.adapters.qwen_asr import build_request, parse_response


def response(content: str, probs: dict[str, float]) -> dict[str, Any]:
    top = [{"token": token, "logprob": math.log(p)} for token, p in probs.items()]
    return {"content": content, "completion_probabilities": [{"top_logprobs": top}]}


def test_confidence_compares_only_allowed_langs() -> None:
    """候補外(中国語)が最有力でも、ja と en の比で決まる。"""
    result = parse_response(
        response(" Japanese<asr_text>はい。", {" Chinese": 0.6, " Japanese": 0.3, " English": 0.1}),
        ["ja", "en"],
    )
    assert (result.text, result.lang, result.lang_confidence) == ("はい。", "ja", 0.75)


def test_confidence_is_zero_when_no_candidate_is_found() -> None:
    result = parse_response(response(" English<asr_text>Hm.", {" Chinese": 1.0}), ["ja", "en"])
    assert result.lang_confidence == 0.0


def test_no_speech_returns_empty_text() -> None:
    result = parse_response(
        response(" English<asr_text>The.", {" None": 0.99, " English": 0.01}), ["ja", "en"]
    )
    assert (result.text, result.lang_confidence) == ("", 0.0)


def test_endless_repetition_returns_empty_text() -> None:
    body = response(" Japanese<asr_text>太陽による太陽による", {" Japanese": 1.0}) | {"stop_type": "limit"}
    assert parse_response(body, ["ja", "en"]).text == ""


def test_broken_response_is_an_engine_error() -> None:
    with pytest.raises(EngineError):
        parse_response({"content": "???"}, ["ja", "en"])


def test_request_limits_langs_and_uses_hint_only_when_allowed() -> None:
    request = build_request(b"wav", "<marker>", ["ja", "en"], "en", [])
    assert '(" Japanese" | " English")' in request["grammar"]
    assert "<marker>" in request["prompt"]["prompt_string"]
    assert request["logit_bias"] == [[" English", 1.0]]
    assert "logit_bias" not in build_request(b"wav", "<marker>", ["ja", "en"], "fr", [])


def test_terms_are_passed_as_context() -> None:
    request = build_request(b"wav", "<marker>", ["ja", "en"], None, ["RAG", "社内データ"])
    assert request["prompt"]["prompt_string"].startswith("<|im_start|>system\nRAG、社内データ<|im_end|>\n")

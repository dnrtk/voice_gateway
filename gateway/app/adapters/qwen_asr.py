"""Qwen3-ASR-0.6B(音声認識 + 言語判定)。stt-qwen コンテナの llama-server を呼ぶ。

言語判定のしくみ:
  Qwen3-ASR は必ず「language Japanese<asr_text>本文」の形で出力する。
  「language」までをこちらで与え、次に来る言語名を grammar で候補(ja / en)だけに絞るので、
  他の言語と判定されることはなく、候補のうち確率が高い方に寄る。
  信頼度は、絞る前の確率(n_probs で取れる)を候補どうしで比べた割合。

用語:
  system の欄に用語を並べておくと、Qwen3-ASR はその言葉を聞き取りやすくなる。
"""

import base64
import math
from typing import Any

import httpx

from app.adapters.base import EngineError, STTResult
from app.adapters.http import is_ok, post

LANGUAGE_NAMES = {"ja": "Japanese", "en": "English"}
ASR_TEXT_TAG = "<asr_text>"
MAX_TEXT_TOKENS = 256
NO_SPEECH_THRESHOLD = 0.5  # 「None(発話なし)」の確率がこれを超えたら、本文を空で返す
HINT_BIAS = 1.0  # lang_hint の言語に足す重み。どちらとも言えないときだけ結果が変わる程度の強さ


class QwenASRAdapter:
    name = "qwen3-asr-0.6b"

    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self.client = client
        self.base_url = base_url

    async def transcribe(
        self, audio: bytes, allowed_langs: list[str], lang_hint: str | None, terms: list[str]
    ) -> STTResult:
        request = build_request(audio, await self._media_marker(), allowed_langs, lang_hint, terms)
        response = await post(self.client, f"{self.base_url}/completion", json=request)
        return parse_response(response.json(), allowed_langs)

    async def health(self) -> bool:
        return await is_ok(self.client, f"{self.base_url}/health")

    async def _media_marker(self) -> str:
        """プロンプトの中で音声の位置を示す目印。llama-server が起動のたびに変えるので、毎回聞く。"""
        try:
            response = await self.client.get(f"{self.base_url}/props", timeout=5.0)
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise EngineError(type(error).__name__) from error
        return str(response.json()["media_marker"])


def build_request(
    audio: bytes, media_marker: str, allowed_langs: list[str], lang_hint: str | None, terms: list[str]
) -> dict[str, Any]:
    names = " | ".join(f'" {LANGUAGE_NAMES[lang]}"' for lang in allowed_langs)
    request: dict[str, Any] = {
        "prompt": {
            "prompt_string": (
                f"<|im_start|>system\n{'、'.join(terms)}<|im_end|>\n"
                f"<|im_start|>user\n{media_marker}<|im_end|>\n"
                "<|im_start|>assistant\nlanguage"
            ),
            "multimodal_data": [base64.b64encode(audio).decode()],
        },
        "grammar": f'root ::= ({names}) "{ASR_TEXT_TAG}" [^\\x00]*',
        "temperature": 0,
        "n_predict": MAX_TEXT_TOKENS,
        "n_probs": 50,
        "cache_prompt": False,
    }
    if lang_hint in allowed_langs:
        request["logit_bias"] = [[f" {LANGUAGE_NAMES[lang_hint]}", HINT_BIAS]]
    return request


def parse_response(body: dict[str, Any], allowed_langs: list[str]) -> STTResult:
    try:
        language_name, text = body["content"].split(ASR_TEXT_TAG, 1)
        lang = {LANGUAGE_NAMES[key]: key for key in allowed_langs}[language_name.strip()]
        first_token = body["completion_probabilities"][0]["top_logprobs"]
    except (KeyError, IndexError, ValueError) as error:
        raise EngineError("unexpected response") from error

    probs = {item["token"]: math.exp(item["logprob"]) for item in first_token}
    if probs.get(" None", 0.0) > NO_SPEECH_THRESHOLD:
        return STTResult(text="", lang=lang, lang_confidence=0.0)
    if body.get("stop_type") == "limit":
        # 雑音が強いと、同じ言葉を上限まで繰り返すことがある。そのまま質問として送らないよう、本文を捨てる
        return STTResult(text="", lang=lang, lang_confidence=0.0)

    candidates = {key: probs.get(f" {LANGUAGE_NAMES[key]}", 0.0) for key in allowed_langs}
    total = sum(candidates.values())
    confidence = candidates[lang] / total if total > 0 else 0.0
    return STTResult(text=text.strip(), lang=lang, lang_confidence=round(confidence, 3))

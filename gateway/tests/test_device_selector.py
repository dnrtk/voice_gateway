import asyncio

import pytest

from app.adapters import device_selector
from app.adapters.base import EngineError
from app.adapters.device_selector import DeviceSelector


class FakeEngine:
    def __init__(self, name: str) -> None:
        self.name = name
        self.alive = True
        self.calls = 0

    async def synthesize(self, text: str, voice: str, speed: float) -> bytes:
        self.calls += 1
        if not self.alive:
            raise EngineError("ConnectError")
        return self.name.encode()

    async def health(self) -> bool:
        return self.alive


def speak(selector: DeviceSelector, text: str) -> str:
    return asyncio.run(selector.synthesize(text, "1", 1.0)).decode()


def test_auto_uses_gpu_only_above_threshold() -> None:
    selector = DeviceSelector(FakeEngine("cpu"), FakeEngine("gpu"), gpu_threshold_chars=10)
    assert speak(selector, "あ" * 10) == "cpu"
    assert speak(selector, "あ" * 11) == "gpu"


def test_gpu_mode_uses_gpu_for_everything() -> None:
    assert speak(DeviceSelector(FakeEngine("cpu"), FakeEngine("gpu"), gpu_threshold_chars=0), "あ") == "gpu"


def test_gpu_failure_falls_back_to_cpu_and_retries_later(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr("time.monotonic", lambda: now)
    gpu = FakeEngine("gpu")
    gpu.alive = False
    selector = DeviceSelector(FakeEngine("cpu"), gpu, gpu_threshold_chars=0)
    assert speak(selector, "あ") == "cpu"
    assert speak(selector, "あ") == "cpu"
    assert gpu.calls == 1  # 失敗した直後は GPU を試さない

    gpu.alive = True
    now += device_selector.GPU_RETRY_SEC
    assert speak(selector, "あ") == "gpu"

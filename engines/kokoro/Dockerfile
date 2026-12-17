# 英語TTS: Kokoro-82M(Apache 2.0)
# espeak-ng(GPL)は辞書にない単語の読みに使われる。他のサービスと混ざらないよう、このコンテナだけに入れる。
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-cache

# モデルと英語の声はビルド時に入れておく(会場がオフラインでも起動できる)
RUN hf download hexgrad/Kokoro-82M \
      --revision f3ff3571791e39611d31c381e3a41a3af07b4987 \
      --include config.json --include kokoro-v1_0.pth \
      --include "voices/a*.pt" --include "voices/b*.pt" \
      --local-dir /models
ENV HF_HUB_OFFLINE=1

COPY server.py ./
EXPOSE 8000
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]

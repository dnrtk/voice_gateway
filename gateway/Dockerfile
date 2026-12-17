# 画面側の VAD。CDN に頼らず gateway から配る(会場がオフラインでも動く)
#   @ricky0123/vad-web(ISC) / Silero VAD のモデル(MIT) / onnxruntime-web(MIT)
FROM node:24-slim AS vendor
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
RUN mkdir /vendor \
    && cp node_modules/@ricky0123/vad-web/dist/bundle.min.js \
          node_modules/@ricky0123/vad-web/dist/vad.worklet.bundle.min.js \
          node_modules/@ricky0123/vad-web/dist/silero_vad_v5.onnx \
          node_modules/onnxruntime-web/dist/ort.wasm.min.js \
          node_modules/onnxruntime-web/dist/ort-wasm-simd-threaded.mjs \
          node_modules/onnxruntime-web/dist/ort-wasm-simd-threaded.wasm \
          /vendor/

FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH="/srv/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY --from=vendor /vendor /vendor
COPY app ./app

EXPOSE 8000
# アクセスログは app/log.py の JSON ログで代える
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

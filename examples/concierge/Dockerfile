# VAD(発話区間の検出)の部品。CDN に頼らず自前で配る(オフラインでも動く)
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

FROM nginx:stable-alpine
COPY --from=vendor /vendor /srv/vendor
COPY nginx.conf.template /etc/nginx/templates/default.conf.template

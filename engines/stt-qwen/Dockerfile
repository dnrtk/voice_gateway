# 音声認識 + 言語判定: Qwen3-ASR-0.6B(Apache 2.0)の量子化版を llama.cpp(MIT)の llama-server で動かす。
# PyTorch 版は CPU では目安の速度ぎりぎりだったため、こちらを採用した(docs/ の実測結果を参照)。
# イメージは latest 相当のタグしか残らないので、ダイジェストで固定する(llama.cpp v1.2.0 / build 13368)。
FROM ghcr.io/ggml-org/llama.cpp:server@sha256:e3f7294ef852457f7eaebcd34bf021e26a5d3433d5f8f01183787debd3e109ca

# モデルはビルド時に入れておく(オフラインでも起動できる)
ADD --checksum=sha256:05c9e10cecb37f6fc0cac0e786195dba82f12c15021f0b8a09473dbf3b6f090d --chmod=644 \
    https://huggingface.co/ggml-org/Qwen3-ASR-0.6B-GGUF/resolve/b98bf4381df3b400b929dcaff0dc83b6dafe221b/Qwen3-ASR-0.6B-Q8_0.gguf \
    /models/qwen3-asr.gguf
ADD --checksum=sha256:3b5e371a03e7d14bc1b5a66f38ff3c5eec3a99b3f96deb72b3814da9adafb16d --chmod=644 \
    https://huggingface.co/ggml-org/Qwen3-ASR-0.6B-GGUF/resolve/b98bf4381df3b400b929dcaff0dc83b6dafe221b/mmproj-Qwen3-ASR-0.6B-Q8_0.gguf \
    /models/qwen3-asr-audio.gguf

EXPOSE 8000
# -np 1: 同時に処理するのは1件だけ(CPU を取り合うと両方遅くなる)
# --cache-ram 0: 過去の入力をメモリに溜めない(既定では最大 8GB まで増える。毎回違う音声なので再利用されない)
CMD ["-m", "/models/qwen3-asr.gguf", "--mmproj", "/models/qwen3-asr-audio.gguf", \
     "-np", "1", "-c", "4096", "--cache-ram", "0", "--host", "0.0.0.0", "--port", "8000"]

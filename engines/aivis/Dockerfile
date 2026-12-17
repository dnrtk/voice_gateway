# 日本語TTS: AivisSpeech Engine 公式の CPU 版(LGPL-3.0)
FROM ghcr.io/aivis-project/aivisspeech-engine:cpu-1.3.1@sha256:3e0bf157392e2ae05f8133c9dd03cd75254007fa94adb116695580ceec44fc10

# エンジンは一般ユーザー(user)で動く。ここでフォルダを作っておかないと、
# ボリュームが root の持ち物になり、書き込めずに起動に失敗する。
RUN mkdir -p /home/user/.local/share/AivisSpeech-Engine-Dev \
    && chown -R user:user /home/user/.local

COPY --chmod=755 start.sh /start.sh
ENTRYPOINT ["/start.sh"]

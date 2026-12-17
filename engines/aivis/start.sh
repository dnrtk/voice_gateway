#!/bin/bash
# AivisSpeech Engine は読み上げる本文をログに出す。利用者のプライバシー配慮として、
#   - 標準出力からは、本文が入る行(Text: と audio_query のアクセスログ)を取り除く
#   - ログファイル(Logs/)は compose.yaml でメモリ上(tmpfs)に置き、ディスクに残さない
#   - --disable_sentry で、外部へのエラー送信を止める
set -euo pipefail

exec gosu user .venv/bin/python ./run.py --host 0.0.0.0 --output_log_utf8 --disable_sentry \
    > >(grep --line-buffered -vE 'Text:|audio_query') 2>&1

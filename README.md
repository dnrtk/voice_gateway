# voice-gateway

展示会ブース用 AI コンシェルジュの音声基盤です。来場者の言語(日本語 / 英語)を判定し、その言語で答えを読み上げます。GPU は不要です。
実測値と実装時の判断は [docs/](docs/) にあります。

```
ブラウザ(VAD・アバター) ── gateway ─┬─ stt-qwen  Qwen3-ASR-0.6B   音声認識と言語判定
                                      ├─ aivis     AivisSpeech       日本語の読み上げ
                                      ├─ kokoro    Kokoro-82M        英語の読み上げ
                                      └─ LXR(外部)                 回答の生成
```

## 起動

1. `.env.example` を `.env` という名前でコピーし、LXR の URL と API キーを書く
2. `docker compose up`
3. Chrome で <http://localhost:8010/> を開き、「タッチして開始」を押す

初回だけ、イメージの作成とモデルの取得(合計で数 GB)に時間がかかります。2回目以降、音声エンジンはインターネットに接続しません。**会場に持ち込む前に、必ず一度起動しておいてください。**

マイクは、ブラウザの制約により `http://localhost` か HTTPS でしか使えません。ブラウザは gateway と同じ PC で開いてください。

`http://localhost:8010/?debug` で開くと、言語判定の信頼度と各処理の時間が画面に出ます。展示機での速度確認に使えます。

## 設定を変える

| 変えたいもの | ファイル | 反映方法 |
|---|---|---|
| 声、ルーティング、代替エンジン | `config/routing.yaml` | `docker compose restart gateway` |
| 事前に合成しておく文 | `config/phrases.yaml` | `docker compose restart gateway` |
| 画面の文言、LXR への回答ルール、VAD の感度 | `frontend/config.js` | ブラウザの再読み込み |
| LXR の接続先、ポート、スレッド数 | `.env` | `docker compose up -d` |

`routing.yaml` に書き間違いがあると、gateway は起動しません。理由は `docker compose logs gateway` に出ます。

## API

| | 内容 |
|---|---|
| `POST /v1/stt` | `audio`(wav / webm)、任意で `lang_hint` → `text`, `lang`, `lang_confidence`, `engine`, `elapsed_ms`。無音や雑音のときは `text` が空 |
| `POST /v1/tts` | `{text, lang, persona, style, format}` → wav。ヘッダ `X-TTS-Engine`, `X-TTS-Voice`, `X-Cache`。代替エンジンで合成したときだけ `X-TTS-Fallback-From` |
| `GET /healthz` | 全エンジンが動いていれば `status: ok`、どれかが止まっていれば `degraded` |

## ファイルの見取り図

| | 内容 |
|---|---|
| `gateway/app/main.py` | API の入口。まずここから |
| `gateway/app/tts.py` | 読み上げの流れ(声を決める → キャッシュ → 合成 → 代替) |
| `gateway/app/router.py`, `config.py` | ルールの評価と、設定ファイルの検証 |
| `gateway/app/adapters/` | エンジンごとの呼び出し。エンジンを増やすときは1ファイル足して `main.py` に登録する |
| `gateway/app/lxr.py` | LXR への中継(API キーをブラウザに出さないため) |
| `engines/` | 各エンジンのコンテナ |
| `frontend/` | 画面。`avatar.js` と `lxr.js` は expo-concierge から流用(`avatar.js` は無改変、`lxr.js` は名称の変更のみ) |

## テスト

```
cd gateway && uv run pytest && uv run mypy app tests && uv run ruff check .
node --test "frontend/tests/*.mjs"
```

## 運用メモ

- 音声と本文はログに残しません。合成した音声だけが、ハッシュ値のファイル名で `tts-cache` ボリュームに残ります。容量の上限はないので、会期後に `docker compose down` → `docker volume rm voice-gateway_tts-cache` で消してください
- 音声モデルやエンジンの版を変えたときも、同じ手順でキャッシュを消してください
- 使うモデルのライセンス: Qwen3-ASR(Apache 2.0)、Kokoro-82M(Apache 2.0)、まお・コハク(ACML 1.0)。Aivis のモデルを追加するときは ACML 1.0 か CC0 であることを確認してください

# voice-gateway

音声認識と読み上げを HTTP の API で提供する、日本語・英語対応の音声サーバです。すべて手元の PC で動き、音声を外部に送りません。GPU がなくても動きます。NVIDIA の GPU があれば、日本語の読み上げを速くできます。

- **聞き取り**: 音声を送ると、本文と、話された言語(日本語 / 英語)が返ります
- **読み上げ**: 文章を送ると、言語に合ったエンジンと声で読み上げた wav が返ります
- **ファイルの変換**: 長い録音や動画からテキスト・字幕を作る、長い文章から mp3・wav を作る

受付、議事録、読み上げツール、音声チャットなど、用途は問いません。画面や LLM の呼び出しは含まないので、使う側のアプリで用意します。実例として、次の2つの画面を置いています。

- [examples/concierge/](examples/concierge/): マイクで話しかけ、LLM の回答を声で聞く
- [examples/file-converter/](examples/file-converter/): 録音を文字に、文章を音声ファイルに変換する

```
あなたのアプリ ──HTTP── gateway ─┬─ stt-qwen  Qwen3-ASR-0.6B   音声認識と言語判定
                                  ├─ aivis     AivisSpeech       日本語の読み上げ
                                  └─ kokoro    Kokoro-82M        英語の読み上げ
```

## 起動

1. `.env.example` を `.env` という名前でコピーする
2. `docker compose up`

初回だけ、イメージの作成とモデルの取得(合計で数 GB)に時間がかかります。2回目以降はインターネットに接続しなくても動きます。オフラインの場所で使うときは、先に一度起動しておいてください。

## 使ってみる

ブラウザで <http://localhost:8010/docs> を開くと、API の説明を見ながらその場で試せます(この画面だけはインターネット接続が必要です)。コマンドなら次のとおりです。Git Bash、macOS、Linux 用の書き方です。

```bash
# 読み上げ: 文章 → hello.wav
curl http://127.0.0.1:8010/v1/tts -H "Content-Type: application/json" \
  -d '{"text": "Nice to meet you.", "lang": "en"}' -o hello.wav

# 聞き取り: hello.wav → 本文と言語
curl http://127.0.0.1:8010/v1/stt -F audio=@hello.wav
# {"text":"Nice to meet you.","lang":"en","lang_confidence":1.0,"engine":"qwen3-asr-0.6b","elapsed_ms":900}
```

```bash
# 録音 → 字幕ファイル
curl http://127.0.0.1:8010/v1/stt/file -F audio=@meeting.m4a -F format=srt -o meeting.srt

# 長い文章 → 音声ファイル
curl http://127.0.0.1:8010/v1/tts/file -H "Content-Type: application/json" \
  -d '{"text": "一つ目の文です。二つ目の文です。"}' -o speech.mp3
```

Windows で `localhost` を使うと、接続のたびに約2秒待たされることがあります。プログラムからは `127.0.0.1` で呼んでください。

## API

### `POST /v1/stt` 聞き取り

`multipart/form-data` で送ります。

| 項目 | 必須 | 内容 |
|---|---|---|
| `audio` | ○ | wav、webm など。10MB、60秒まで |
| `lang_hint` | | 会話の言語が分かっているとき(`ja` / `en`)。どちらとも取れる発話で、こちらを優先する |
| `terms` | | 聞き取りやすくしたい用語。複数あるときは項目を繰り返す(`-F terms=RAG -F terms=SharePoint`)。100語まで |

応答は `text`, `lang`, `lang_confidence`, `engine`, `elapsed_ms` の JSON です。無音や雑音のときは `text` が空になります。

### `POST /v1/tts` 読み上げ

JSON で送ります。応答は wav です。

| 項目 | 必須 | 内容 |
|---|---|---|
| `text` | ○ | 読み上げる文章。1000文字まで |
| `lang` | | `ja` / `en`。省略すると、かながあれば `ja`、なければ `en` とみなす |
| `persona` | | 声の名前。`config/routing.yaml` の `personas` から選ぶ。既定は `default` |
| `style` | | 声の選び分けに使う自由な名前。`routing.yaml` のルールで条件にできる。既定は `normal` |
| `format` | | `wav` のみ |

応答ヘッダに、使ったエンジン(`X-TTS-Engine`)、声(`X-TTS-Voice`)、保存済みの音声を使ったか(`X-Cache`)が入ります。エンジンが止まっていて代わりのエンジンで合成したときは、`X-TTS-Fallback-From` も付きます。

### `POST /v1/stt/file` 録音・動画から文字へ

`multipart/form-data` で送ります。話している区間ごとに、できた分から順に届きます。

| 項目 | 必須 | 内容 |
|---|---|---|
| `audio` | ○ | wav、mp3、m4a、mp4、webm、ogg、flac など。1GB まで。長さの制限なし |
| `format` | | `txt`(本文だけ。既定) / `srt`・`vtt`(字幕) / `jsonl`(1行に1区間。`start`, `end`, `lang`, `text`) |
| `lang_hint`, `terms` | | `/v1/stt` と同じ |

言語は区間ごとに判定します。誰が話したかの区別はしません。小さすぎる声や聞き取れなかった区間は、結果に出ません。

### `POST /v1/tts/file` 文章から音声ファイルへ

JSON で送ります。

| 項目 | 必須 | 内容 |
|---|---|---|
| `text` | ○ | 50,000文字まで。改行のところでは少し長めに間を空ける |
| `format` | | `mp3`(既定。できた分から届く) / `wav`(全部できてから届く) |
| `lang`, `persona`, `style` | | `/v1/tts` と同じ。`lang` は文章全体で1つ |

どちらのファイル変換も、接続を切るとサーバ側の処理が止まり、結果はサーバに残りません。途中でエンジンが止まると、接続が途中で切れます(ダウンロードの失敗になります)。処理中もリアルタイムの API は使えますが、順番待ちで数秒遅くなります。

### `GET /healthz` 状態の確認

全エンジンが動いていれば `status: ok`、どれかが止まっていれば `degraded` です。

### アプリに組み込むときのヒント

- **会話の言語は STT の `lang` で決めてください。** それを LLM への指示と TTS の `lang` に渡すと、相手の言語で返せます
- **長い文章は1文ずつ TTS に送ってください。** 全文の合成を待たずに再生を始められます
- **決まり文句は、起動時などに一度 TTS に送っておいてください。** 同じ声・同じ文の2回目以降は、保存済みの音声がすぐに返ります(`TTS_CACHE_MAX_MB` が `0` のときを除く)
- **ブラウザから使うときは、画面と同じ URL の下に `/v1/` を中継してください。** 別の URL から直接呼ぶと CORS で止められます。サンプルの `nginx.conf.template` がその例です

## 設定を変える

| 変えたいもの | ファイル | 反映方法 |
|---|---|---|
| 声、ルーティング、代替エンジン、共通の用語 | `config/routing.yaml` | `docker compose restart gateway` |
| ポート、スレッド数、読み上げの CPU / GPU、音声の保存量 | `.env` | `docker compose up -d` |

`routing.yaml` に書き間違いがあると、gateway は起動しません。理由は `docker compose logs gateway` に出ます。

アプリごとに声を変えたいときは、`personas` に名前を足し、API の `persona` で指定します。コードの変更は要りません。

### 聞き取りの精度を上げる

製品名や専門用語は、用語として渡すと聞き取りやすくなります。特定のアプリだけで使う用語は API の `terms` で、どのアプリでも使う用語は `routing.yaml` の `stt.terms` で渡します。両方あるときは合わせて使います。

- 短い単語で書きます。文や長い句を書くと、言っていないのに本文に混ざることがあります
- 同じ音の別の言葉になるときは、前後をつなげた形で書きます(例: 「車内」になる → `社内データ`)
- 使わない用語は入れないでください。雑音が強いと、別の言葉を用語と取り違えることがあります
- 効果を確かめたのは15語までです。増やすほど処理は遅くなります

雑音が強いと、用語に関係なく精度が落ちます。マイクはなるべく口元に近づけてください。

### 読み上げに GPU を使う

`.env` の `TTS_DEVICE` で切り替えます。対象は日本語(AivisSpeech)です。英語(Kokoro)は常に CPU で動きます。

| `TTS_DEVICE` | 動き |
|---|---|
| `cpu` | 常に CPU |
| `gpu` | 常に GPU |
| `auto` | 文字数が `TTS_GPU_THRESHOLD_CHARS`(既定 10)を超えたら GPU、それ以下は CPU |

- 文字数は、`/v1/tts` の1回の `text` ごとに数えます
- `gpu` と `auto` には NVIDIA の GPU と、約1GB の空き VRAM が必要です。初回は約11GB のイメージを取得します
- GPU が止まっているときは、自動で CPU に切り替わります
- `cpu` に戻すときは、`docker compose --profile "*" down` を実行してから `.env` を書き換えて起動してください
- しきい値は `docker compose logs gateway` の `synthesized` の行(`engine`, `chars`, `elapsed_ms`)を見て調整できます

## ファイルの見取り図

| | 内容 |
|---|---|
| `gateway/app/main.py` | API の入口。まずここから |
| `gateway/app/files.py` | ファイルの変換。長いものを区切って順に処理する |
| `gateway/app/segments.py` | 長い録音を、話している区間ごとに切り分ける |
| `gateway/app/tts.py` | 読み上げの流れ(声を決める → 保存済みを探す → 合成 → 代替) |
| `gateway/app/router.py`, `config.py` | ルールの評価と、設定ファイルの検証 |
| `gateway/app/adapters/` | エンジンごとの呼び出し。エンジンを増やすときは1ファイル足して `main.py` に登録する |
| `gateway/app/adapters/device_selector.py` | 日本語の合成で CPU と GPU を使い分ける |
| `engines/` | 各エンジンのコンテナ |
| `config/` | サーバの設定 |
| `examples/` | 使い方のサンプル。サーバの動作には不要 |
| `docs/` | 実測値と、実装時の判断の記録 |

## テスト

```bash
cd gateway && uv run pytest && uv run mypy app tests && uv run ruff check .
node --test "examples/concierge/tests/*.mjs"   # サンプルの分。リポジトリの一番上で実行
```

## 運用メモ

- 公開先はこの PC の中だけ(127.0.0.1)です。API に認証はないので、他の PC に公開するときは手前に認証を置いてください
- 受け取った音声と本文は、保存もログ出力もしません(大きなファイルは処理中だけ一時ファイルに置き、終わると消します)。`/v1/tts` で合成した音声だけを `tts-cache` ボリュームに保存します。ファイル名はハッシュ値ですが、再生すれば内容は分かります。機密を読み上げる用途では `.env` の `TTS_CACHE_MAX_MB` を `0` にして、保存を止めてください
- 保存量の上限は `TTS_CACHE_MAX_MB`(既定 500MB)です。超えたら、最後に使われたのが古い音声から消えます。すぐに全部消すときは `docker compose exec gateway sh -c 'rm -f /cache/*.wav'` です。音声モデルやエンジンの版を変えたときも消してください
- 使うモデルのライセンス: Qwen3-ASR(Apache 2.0)、Kokoro-82M(Apache 2.0)、まお・コハク(ACML 1.0)。いずれも商用利用できます。Aivis のモデルを追加するときは ACML 1.0 か CC0 であることを確認してください

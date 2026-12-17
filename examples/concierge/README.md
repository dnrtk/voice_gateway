# サンプル: 音声で会話するコンシェルジュ

voice-gateway の使い方を示すサンプルです。マイクに話しかけると、相手の言語(日本語 / 英語)で LLM の回答を読み上げます。
voice-gateway とは別のアプリで、公開 API(`/v1/stt` と `/v1/tts`)だけを使います。

```
マイク → 発話の切り出し(VAD) → /v1/stt → LXR(回答の生成) → 1文ずつ /v1/tts → 再生とアバター
```

回答の生成には LXR(Dify 互換 API)が必要です。

## 起動

1. リポジトリの一番上で `docker compose up -d` を実行し、voice-gateway を起動する
2. このフォルダの `.env.example` を `.env` という名前でコピーし、LXR の URL と API キーを書く
3. このフォルダで `docker compose up -d`
4. Chrome で <http://localhost:8011/> を開き、「タッチして開始」を押す

マイクは、ブラウザの制約により `http://localhost` か HTTPS でしか使えません。
<http://localhost:8011/?debug> で開くと、使っているマイク、言語判定の信頼度、各処理の時間が画面に出ます。

## どこを見ればよいか

| | 内容 |
|---|---|
| `web/voice/` | **voice-gateway を使う部分。ほかの画面にも流用できます** |
| ├ `microphone.js` | マイクを開き、発話の区間だけを切り出す |
| ├ `stt.js` | `/v1/stt` の呼び出し |
| ├ `speaker.js` | `/v1/tts` の呼び出しと、文の順番どおりの再生 |
| └ `text.js` | LLM の回答を、読み上げ用の文に切り分ける |
| `web/app.js` | 会話の流れ。言語の決め方と、上の部品のつなぎ方 |
| `web/config.js` | 文言、用語、回答ルール、使うマイク、VAD の感度、居眠りの時間。書き換えたらブラウザを再読み込み |
| `web/lxr.js`, `web/avatar.js` | LLM の呼び出しとアバター。どちらも差し替えられる部分 |
| `nginx.conf.template` | 画面の配信と、voice-gateway・LXR への中継(API キーをブラウザに出さないため) |

しばらく話しかけないと、アバターは居眠りを始めます。少しすると目を覚まして左右を見回し、また待ちます。居眠り中も聞いているので、そのまま話しかけてください。

別の LLM を使うときは、`web/lxr.js` と `nginx.conf.template` の `/lxr/` を置き換えます。

この画面は、音声と本文を保存しません。LXR 側に残る記録は、LXR の設定に従います。

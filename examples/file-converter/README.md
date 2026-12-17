# サンプル: 音声ファイルの変換

録音や動画を文字に起こす画面と、文章から音声ファイルを作る画面です。voice-gateway の `/v1/stt/file` と `/v1/tts/file` の使い方を示します。

1. リポジトリの一番上で `docker compose up -d` を実行し、voice-gateway を起動する
2. このフォルダで `docker compose up -d`
3. <http://localhost:8012/> を開く

API の呼び出しは `web/app.js` にあります。結果は少しずつ届くので、途中経過を見せながら受け取っています。「中止」を押すと接続が切れ、サーバ側の処理も止まります。
ポートを変えるときは、`FILE_CONVERTER_PORT` を環境変数か、このフォルダの `.env` で指定してください。

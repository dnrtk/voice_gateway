'use strict';
// voice-gateway のファイル変換 API を使う例。
//   音声 → 文字: POST /v1/stt/file   文字 → 音声: POST /v1/tts/file
// どちらも、できた分から少しずつ届くので、届いた分を見せながら最後まで受け取る。

// フォームの送信から、受信・中止・保存用リンクの表示までの共通部分
function setUp(form, { send, onData, onDone }) {
  const submit = form.querySelector('[type=submit]');
  const cancel = form.querySelector('.cancel');
  const link = form.querySelector('.buttons a');
  const status = form.querySelector('[role=status]');
  let controller;

  function show(message, isError = false) {
    status.textContent = message;
    status.classList.toggle('error', isError);
  }

  cancel.addEventListener('click', () => controller.abort());
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    controller = new AbortController();
    submit.disabled = true;
    cancel.disabled = false;
    link.hidden = true;
    URL.revokeObjectURL(link.href);
    show('処理しています…');
    const started = performance.now();
    try {
      const response = await send(new FormData(form), controller.signal);
      if (!response.ok) throw new Error(await errorMessage(response));
      const chunks = [];
      for await (const chunk of response.body) {
        chunks.push(chunk);
        onData(chunk, show);
      }
      const blob = new Blob(chunks, { type: response.headers.get('Content-Type') });
      link.href = URL.createObjectURL(blob);
      link.download = response.headers.get('Content-Disposition').match(/filename="(.+)"/)[1];
      link.textContent = `${link.download} を保存`;
      link.hidden = false;
      show(`完了しました(${Math.round((performance.now() - started) / 1000)}秒)`);
      onDone(link.href);
    } catch (error) {
      if (controller.signal.aborted) show('中止しました');
      else show(`失敗しました: ${error.message}`, true);
    } finally {
      submit.disabled = false;
      cancel.disabled = true;
    }
  });
}

async function errorMessage(response) {
  const body = await response.json().catch(() => ({}));
  return typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`;
}

// ---------- 音声 → 文字 ----------
const stt = document.getElementById('stt');
const result = stt.querySelector('.result');
let decoder;
setUp(stt, {
  send(input, signal) {
    result.value = '';
    decoder = new TextDecoder();
    const body = new FormData();
    body.append('audio', input.get('audio'));
    body.append('format', input.get('format'));
    for (const term of input.get('terms').split(/[、,]/)) {
      if (term.trim()) body.append('terms', term.trim());
    }
    return fetch('/v1/stt/file', { method: 'POST', body, signal });
  },
  onData(chunk) {
    result.value += decoder.decode(chunk, { stream: true });
    result.scrollTop = result.scrollHeight;
  },
  onDone() {
    if (!result.value.trim()) result.value = '(話し声が見つかりませんでした)';
  }
});

// ---------- 文字 → 音声 ----------
const tts = document.getElementById('tts');
const player = tts.querySelector('audio');
let received = 0;
tts.querySelector('.source').addEventListener('change', async (event) => {
  const [file] = event.target.files;
  if (file) tts.elements.text.value = await file.text();
});
setUp(tts, {
  send(input, signal) {
    received = 0;
    player.hidden = true;
    const body = { text: input.get('text'), format: input.get('format') };
    if (input.get('lang')) body.lang = input.get('lang');
    return fetch('/v1/tts/file', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal
    });
  },
  onData(chunk, show) {
    received += chunk.length;
    show(`処理しています… ${(received / 1024 / 1024).toFixed(1)}MB`);
  },
  onDone(url) {
    player.src = url;
    player.hidden = false;
  }
});

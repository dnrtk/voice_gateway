'use strict';
// 録った音声を /v1/stt に送り、本文と言語を受け取る。
(function (CX) {
  // samples は 16kHz モノラルの Float32Array。戻り値は { text, lang, lang_confidence, engine, elapsed_ms }
  async function recognize(samples, { langHint, terms, signal }) {
    const wav = vad.utils.encodeWAV(samples, 1, 16000, 1, 16);
    const form = new FormData();
    form.append('audio', new Blob([wav], { type: 'audio/wav' }), 'speech.wav');
    if (langHint) form.append('lang_hint', langHint);
    for (const term of terms) form.append('terms', term);
    const response = await fetch('/v1/stt', {
      method: 'POST',
      body: form,
      signal: AbortSignal.any([signal, AbortSignal.timeout(60000)])
    });
    if (!response.ok) throw new Error(`STT HTTP ${response.status}`);
    return response.json();
  }

  CX.recognize = recognize;
})((window.CX = window.CX || {}));

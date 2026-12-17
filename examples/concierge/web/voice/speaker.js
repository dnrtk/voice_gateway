'use strict';
// 読み上げの順番待ち。1文ずつ /v1/tts で合成し、届いた順ではなく追加した順に再生する。
// 再生中に次の文の合成を進めておくので、文と文の間が空きにくい。
(function (CX) {
  class Speaker {
    constructor({ persona, onChange, log }) {
      this.persona = persona;
      this.onChange = onChange; // 話し始め・話し終わりで呼ぶ
      this.log = log;
      this.context = new AudioContext();
      this.analyser = this.context.createAnalyser();
      this.analyser.fftSize = 1024;
      this.analyser.connect(this.context.destination);
      this.samples = new Float32Array(this.analyser.fftSize);
      this._reset();
    }

    _reset() {
      this.abort = new AbortController();
      this.synthesis = Promise.resolve(); // 合成は1文ずつ(同時に頼むと両方遅くなる)
      this.playback = Promise.resolve();
      this.pending = 0;
      this.source = null;
    }

    // ブラウザは、画面が一度操作されるまで音を鳴らせない。開始ボタンを押したときに呼ぶ
    async unlock() {
      await this.context.resume();
    }

    say(text, lang) {
      const { signal } = this.abort;
      this.pending++;
      const audio = this.synthesis.then(() => this._synthesize(text, lang, signal));
      this.synthesis = audio.catch(() => {});
      this.playback = this.playback
        .then(() => audio)
        .then((buffer) => this._play(buffer, signal))
        .catch((error) => {
          if (!signal.aborted) this.log(`読み上げ失敗: ${error.message}`); // この文は飛ばして次へ進む
        })
        .then(() => {
          if (signal.aborted) return;
          this.pending--;
          this.onChange();
        });
      this.onChange();
    }

    // よく使う文を先に合成させ、サーバに保存させておく。失敗しても、読み上げるときに合成されるだけなので無視する
    async prepare(texts, lang) {
      for (const text of texts) await this._request(text, lang, AbortSignal.timeout(60000)).catch(() => {});
    }

    _request(text, lang, signal) {
      return fetch('/v1/tts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, lang, persona: this.persona }),
        signal
      });
    }

    async _synthesize(text, lang, signal) {
      signal.throwIfAborted();
      const started = performance.now();
      const response = await this._request(text, lang, AbortSignal.any([signal, AbortSignal.timeout(60000)]));
      if (!response.ok) throw new Error(`TTS HTTP ${response.status}`);
      const buffer = await this.context.decodeAudioData(await response.arrayBuffer());
      const h = response.headers;
      const fallback = h.get('X-TTS-Fallback-From');
      this.log(
        `TTS ${h.get('X-TTS-Engine')}${fallback ? `(${fallback} の代替)` : ''} ${h.get('X-Cache')} ` +
          `${Math.round(performance.now() - started)}ms / 音声 ${buffer.duration.toFixed(1)}s`
      );
      return buffer;
    }

    _play(buffer, signal) {
      signal.throwIfAborted();
      return new Promise((resolve) => {
        const source = this.context.createBufferSource();
        source.buffer = buffer;
        source.connect(this.analyser);
        source.onended = () => {
          if (this.source === source) this.source = null;
          resolve();
        };
        this.source = source;
        source.start();
        this.onChange();
      });
    }

    stop() {
      this.abort.abort();
      if (this.source) this.source.stop();
      this._reset();
      this.onChange();
    }

    // 合成待ちも含めて、まだ話すことが残っているか
    isBusy() {
      return this.pending > 0;
    }

    isPlaying() {
      return this.source !== null;
    }

    // 音量(0〜1)。アバターの口の動きに使う
    level() {
      if (!this.source) return 0;
      this.analyser.getFloatTimeDomainData(this.samples);
      const sum = this.samples.reduce((total, v) => total + v * v, 0);
      return Math.min(1, Math.sqrt(sum / this.samples.length) * 5);
    }
  }

  CX.Speaker = Speaker;
})((window.CX = window.CX || {}));

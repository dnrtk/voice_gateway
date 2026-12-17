'use strict';
// マイクを開き、VAD で発話の区間だけを切り出す。
(function (CX) {
  const SILENT_PEAK = 0.0001; // これ以下は、音がまったく届いていないとみなす
  const SILENT_MS = 8000;

  class Microphone {
    // handlers:
    //   onSpeechStart()      話し始めた
    //   onSpeechEnd(samples) 話し終わった(16kHz モノラルの Float32Array)
    //   onMisfire()          話し始めたと思ったが、短すぎたので取り消す
    //   onLevel(level)       音量(0〜1)。約30ミリ秒ごと
    //   onSilent(silent)     音がまったく届いていない / 届いた
    constructor({ micName, vadOptions, handlers, log }) {
      this.micName = micName;
      this.vadOptions = vadOptions;
      this.handlers = handlers;
      this.log = log;
      this.heard = false; // 一度でも音が届いたか(届いた後の静けさは、雑音除去の効果と区別できないので疑わない)
      this.openedAt = 0;
      this.lastLogAt = 0;
      this.maxPeak = 0;
      this.maxSpeech = 0;
    }

    async start() {
      await vad.MicVAD.new({
        model: 'v5',
        baseAssetPath: '/vendor/',
        onnxWASMBasePath: '/vendor/',
        ...this.vadOptions,
        getStream: () => this._open(),
        onFrameProcessed: (probabilities, frame) => this._watch(probabilities, frame),
        onSpeechStart: this.handlers.onSpeechStart,
        onVADMisfire: this.handlers.onMisfire,
        onSpeechEnd: this.handlers.onSpeechEnd
      });
    }

    _request(deviceId) {
      return navigator.mediaDevices.getUserMedia({
        audio: { deviceId, channelCount: 1, echoCancellation: true, autoGainControl: true, noiseSuppression: true }
      });
    }

    // ブラウザ任せにすると、キャプチャ機器など別の入力が選ばれることがあるので、使うマイクを指定する
    async _open() {
      let stream = await this._request({ ideal: 'default' }); // default = Windows の既定のマイク
      // 機器の名前は、マイクの使用が許可されたあとでないと読めない
      const devices = await navigator.mediaDevices.enumerateDevices();
      const inputs = devices.filter((device) => device.kind === 'audioinput');
      this.log(`使えるマイク: ${inputs.map((device) => device.label).join(' / ')}`);
      if (this.micName) {
        const wanted = inputs.find((device) => device.label.includes(this.micName));
        if (wanted) {
          stream.getTracks().forEach((track) => track.stop());
          stream = await this._request({ exact: wanted.deviceId });
        } else {
          this.log(`「${this.micName}」が見つからないので、既定のマイクを使います`);
        }
      }
      const [track] = stream.getAudioTracks();
      this.log(`使うマイク: ${track.label || '名前なし'}`);
      track.addEventListener('ended', () => {
        this.log('マイクが切断されました');
        this.handlers.onSilent(true);
      });
      this.openedAt = performance.now();
      return stream;
    }

    _watch(probabilities, frame) {
      const now = performance.now();
      const peak = frame.reduce((max, v) => Math.max(max, Math.abs(v)), 0);
      this.handlers.onLevel(Math.min(1, peak * 3));

      if (!this.heard && peak > SILENT_PEAK) {
        this.heard = true;
        this.log('マイクから音が届いています');
        this.handlers.onSilent(false);
      } else if (!this.heard && now - this.openedAt > SILENT_MS) {
        this.handlers.onSilent(true);
      }

      this.maxPeak = Math.max(this.maxPeak, peak);
      this.maxSpeech = Math.max(this.maxSpeech, probabilities.isSpeech);
      if (now - this.lastLogAt > 3000) {
        this.log(`音量 ${this.maxPeak.toFixed(3)} / 声らしさ ${this.maxSpeech.toFixed(2)}`);
        this.lastLogAt = now;
        this.maxPeak = 0;
        this.maxSpeech = 0;
      }
    }
  }

  CX.Microphone = Microphone;
})((window.CX = window.CX || {}));

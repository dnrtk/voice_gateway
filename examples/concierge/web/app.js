'use strict';
// 画面の流れ:
//   マイク → VAD で発話区間を切り出す → /v1/stt → LXR → 1文ずつ /v1/tts → 再生とアバター
// voice-gateway を使う部分は voice/ にまとめてあり、ほかの画面にも流用できる。
//
// 会話の言語(session.lang)は STT の判定で決め、LXR への指示と TTS の両方に同じ値を渡す。
// 回答の文章から言語を推測することはしない。
(function () {
  const CX = window.CX;
  const config = window.CONCIERGE_CONFIG;
  const $ = (id) => document.getElementById(id);

  // ---------- 状態 ----------
  // start(開始前) / listening(待ち受け) / hearing(発話中) / thinking(認識〜回答待ち) / speaking(読み上げ中)
  let state = 'start';
  let session = newSession();
  let turn = null; // 進行中の1問1答。{ controller, taskId }
  let ignoreUtterance = false;
  let idleTimer = 0;
  let ackTimer = 0;
  let napTimer = 0;

  function newSession() {
    return { lang: null, conversationId: '', user: `concierge-${Date.now().toString(36)}` };
  }

  const texts = () => config.texts[session.lang || 'ja'];

  function setState(next) {
    const changed = next !== state;
    state = next;
    document.body.dataset.state = next;
    $('status').textContent = texts()[next] || '';
    $('stop').textContent = texts().stop;
    $('reset').textContent = texts().reset;
    $('stop').hidden = next !== 'speaking' && next !== 'thinking';
    $('reset').hidden = next === 'start' || !session.lang;
    if (!changed) return;
    clearTimeout(idleTimer);
    clearTimeout(napTimer);
    if (next === 'listening') {
      if (session.lang) idleTimer = setTimeout(reset, config.idleResetMs);
      stayAwake();
    }
  }

  // ?debug を付けて開くと、画面の右下に動作ログを出す
  const debug = new URLSearchParams(location.search).has('debug');
  $('debug').hidden = !debug;
  function log(message) {
    if (!debug) return;
    const lines = $('debug').textContent.split('\n').filter(Boolean);
    lines.push(`${new Date().toLocaleTimeString('ja-JP')} ${message}`);
    $('debug').textContent = lines.slice(-14).join('\n');
  }

  // ---------- 読み上げとアバター ----------
  const speaker = new CX.Speaker({ persona: config.persona, onChange: updateSpeaking, log });
  document.documentElement.style.setProperty('--accent', config.accent);
  const avatar = new CX.Avatar($('avatar'), { levelProvider: () => speaker.level() });

  function updateSpeaking() {
    if (speaker.isPlaying()) avatar.setState('speaking');
    else if (turn || speaker.isBusy()) avatar.setState('thinking');
    else if (state !== 'listening') avatar.setState('idle'); // 待ち受け中は、居眠りの途中かもしれないので触らない

    if (speaker.isPlaying() && state !== 'speaking') setState('speaking');
    if (!turn && !speaker.isBusy() && state !== 'start' && state !== 'hearing') setState('listening');
  }

  // ---------- 居眠り ----------
  // 待ち受けの間、普通の状態 → 居眠り → 目を覚ましてきょろきょろ → 普通の状態 … を繰り返す。
  // 話しかけられるなどして待ち受けが終わると、setState がタイマーを止める
  function stayAwake() {
    clearTimeout(napTimer);
    avatar.setState('idle');
    napTimer = setTimeout(sleep, config.nap.afterMs);
  }

  function sleep() {
    log('居眠りを始めました');
    avatar.setState('sleeping');
    napTimer = setTimeout(wake, config.nap.sleepMs);
  }

  function wake() {
    log('目を覚ましました');
    avatar.setState('waking');
    napTimer = setTimeout(stayAwake, CX.Avatar.WAKE_MS);
  }

  // ---------- マイク ----------
  const microphone = new CX.Microphone({
    micName: config.micName,
    vadOptions: config.vad,
    log,
    handlers: {
      onSpeechStart: () => {
        // 回答の準備中や読み上げ中の声は受け付けない(アバター自身の声を拾わないため)
        ignoreUtterance = state !== 'listening';
        if (ignoreUtterance) log('読み上げ中・準備中の声なので無視しました');
        else {
          setState('hearing');
          avatar.setState('idle'); // 居眠り中なら起こす
        }
      },
      onMisfire: () => {
        if (state === 'hearing') setState('listening');
      },
      onSpeechEnd: (samples) => {
        if (!ignoreUtterance && state === 'hearing') handleUtterance(samples);
      },
      onLevel: (level) => {
        $('mic-level').value = level;
      },
      onSilent: (silent) => {
        $('mic-warning').hidden = !silent;
      }
    }
  });

  // ---------- 1問1答 ----------
  async function handleUtterance(samples) {
    const current = { controller: new AbortController(), taskId: null };
    turn = current;
    setState('thinking');
    avatar.setState('thinking');
    try {
      const started = performance.now();
      const heard = await CX.recognize(samples, {
        langHint: session.lang,
        terms: config.terms,
        signal: current.controller.signal
      });
      log(
        `STT ${heard.lang} (${heard.lang_confidence}) ${Math.round(performance.now() - started)}ms` +
          ` / 音声 ${(samples.length / 16000).toFixed(1)}s`
      );
      if (turn !== current) return;
      if (heard.text) {
        if (!session.lang || heard.lang_confidence >= config.minLangConfidence) session.lang = heard.lang;
        setState('thinking'); // 言語が決まったので、表示の言語も合わせる
        $('question').textContent = heard.text;
        $('answer').textContent = '';
        await answer(heard.text, current);
      }
    } catch (error) {
      if (turn !== current) return; // 利用者が止めた
      log(`失敗: ${error.message}`);
      $('answer').textContent = texts().sorry;
      speaker.say(texts().sorry, session.lang || 'ja');
    } finally {
      if (turn === current) {
        clearTimeout(ackTimer);
        turn = null;
        updateSpeaking();
      }
    }
  }

  async function answer(question, current) {
    const { lang } = session;
    const splitter = new CX.SentenceSplitter();
    const started = performance.now();
    let raw = '';
    let spoken = false;

    ackTimer = setTimeout(() => speaker.say(texts().ack, lang), config.ackDelayMs);
    const update = (isFinal) => {
      const visible = CX.stripThinking(raw);
      $('answer').textContent = visible;
      for (const sentence of splitter.next(visible, isFinal)) {
        clearTimeout(ackTimer);
        if (!spoken) log(`最初の文まで ${Math.round(performance.now() - started)}ms`);
        spoken = true;
        speaker.say(sentence, lang);
      }
    };

    const events = CX.lxr.streamChat({
      baseUrl: '/lxr',
      query: `${question}\n\n${texts().answerRules.join('\n')}`,
      conversationId: session.conversationId,
      user: session.user,
      signal: current.controller.signal
    });
    for await (const event of events) {
      if (turn !== current) return;
      if (event.taskId) current.taskId = event.taskId;
      if (event.conversationId) session.conversationId = event.conversationId;
      if (event.type === 'error') throw new Error(event.message);
      if (event.type === 'delta') raw += event.text;
      if (event.type === 'replace') raw = event.text;
      if (event.type === 'delta' || event.type === 'replace') update(false);
    }
    if (turn !== current) return;
    update(true);
    if (!spoken) throw new Error('回答が空でした');
  }

  // 回答の途中でも、すぐに止めて待ち受けに戻る
  function stop() {
    const stopped = turn;
    turn = null;
    clearTimeout(ackTimer);
    if (stopped) {
      stopped.controller.abort();
      CX.lxr.stopTask({ baseUrl: '/lxr', taskId: stopped.taskId, user: session.user });
    }
    speaker.stop();
  }

  function reset() {
    stop();
    session = newSession();
    $('question').textContent = '';
    showGreeting();
    setState('listening');
  }

  function showGreeting() {
    $('answer').textContent = `${config.texts.ja.greeting}\n${config.texts.en.greeting}`;
  }

  // ---------- 開始 ----------
  $('brand').textContent = config.brandName;
  $('subtitle').textContent = config.subtitle;
  showGreeting();
  setState('start');
  // 決まり文句は先に合成させておく。サーバが音声を保存するので、本番では待たずに読み上げられる
  for (const lang of Object.keys(config.texts)) {
    const { greeting, ack, sorry } = config.texts[lang];
    speaker.prepare([greeting, ack, sorry], lang);
  }

  $('start').addEventListener('click', async () => {
    $('start').disabled = true;
    try {
      await speaker.unlock();
      await microphone.start();
      setState('listening');
      speaker.say(config.texts.ja.greeting, 'ja');
      speaker.say(config.texts.en.greeting, 'en');
    } catch (error) {
      $('start').disabled = false;
      $('status').textContent = `マイクを使えません / Microphone unavailable: ${error.message || error}`;
    }
  });
  $('stop').addEventListener('click', stop);
  $('reset').addEventListener('click', () => {
    reset();
    stayAwake();
  });
})();

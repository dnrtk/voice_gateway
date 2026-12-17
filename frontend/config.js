'use strict';
// 画面の設定。書き換えたらブラウザを再読み込みすれば反映される。
window.CONCIERGE_CONFIG = {
  persona: 'concierge', // config/routing.yaml の personas の名前
  brandName: 'Your Company',
  boothTitle: 'AI Platform Showcase',
  accent: '#0E7C86',

  // STT の言語判定の信頼度がこれより低いときは、それまでの会話の言語を続ける
  minLangConfidence: 0.6,
  // 質問してからこの時間内に回答の最初の文が届かなければ、つなぎの一言(ack)を言う
  ackDelayMs: 2500,
  // 誰も話さないままこの時間がたったら、会話を最初に戻す
  idleResetMs: 90000,
  // 発話区間の検出(VAD)。会場がうるさくて誤反応するときは positiveSpeechThreshold を上げる
  vad: {
    positiveSpeechThreshold: 0.6,
    negativeSpeechThreshold: 0.4,
    redemptionMs: 800, // これだけ黙ったら発話の終わりとみなす
    minSpeechMs: 250,
    preSpeechPadMs: 300
  },

  // 言語ごとの文言。greeting / ack / sorry は読み上げるので、config/phrases.yaml にも同じ文を書いておく
  texts: {
    ja: {
      greeting: 'ようこそ。気になることを、そのまま話しかけてください。',
      ack: '確認しますので、少々お待ちください。',
      sorry: '申し訳ありません。うまくお答えできませんでした。',
      listening: 'お話しください',
      hearing: '聞いています',
      thinking: '確認しています',
      speaking: 'お答えしています',
      stop: '読み上げを止める',
      reset: 'はじめに戻る',
      // 質問の末尾に付けて LXR に送る指示
      answerRules: [
        '【回答ルール】展示会ブースの来場者に、音声で案内する回答として、必ず日本語で答えてください。',
        '・です・ます調で丁寧に。最初の一文で結論を言う。',
        '・全体で2〜3文、100字程度までに収める。前置き・質問の繰り返し・締めの挨拶は書かない。',
        '・箇条書き、表、見出し、URL、脚注、絵文字、記号は使わない。読み上げてそのまま伝わる文にする。',
        '・分からないこと、確認が必要なことは推測せず「詳しくはブーススタッフにお尋ねください。」と答える。'
      ]
    },
    en: {
      greeting: 'Welcome. Please feel free to ask me anything.',
      ack: 'One moment, please. Let me check.',
      sorry: "I'm sorry, I couldn't answer that.",
      listening: 'Please speak',
      hearing: 'Listening',
      thinking: 'Checking',
      speaking: 'Answering',
      stop: 'Stop speaking',
      reset: 'Start over',
      answerRules: [
        '[Answer rules] This answer will be read aloud to a visitor at a trade show booth. Always answer in English.',
        '- Be polite. Give the conclusion in the first sentence.',
        '- Use 2 to 3 short sentences, about 50 words in total. No preamble, no repeating the question, no closing remarks.',
        '- No bullet points, tables, headings, URLs, footnotes, emoji or symbols. Write sentences that work when read aloud.',
        '- If you are not sure, do not guess. Say "Please ask our booth staff for details."'
      ]
    }
  }
};

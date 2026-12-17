'use strict';
// LLM の回答を、読み上げ用の文に切り分ける。
(function (CX) {
  // 推論モデルの「考え中」の出力を取り除く。閉じタグがまだ届いていない分と、書きかけのタグも出さない
  function stripThinking(text) {
    return text
      .replace(/<(think|thinking|reasoning)>[\s\S]*?(<\/\1>|$)/gi, '')
      .replace(/<\/?[a-z]*$/i, '')
      .trimStart();
  }

  // 記号や URL など、読み上げると不自然になるものを取り除く
  function cleanForSpeech(text) {
    const cleaned = text
      .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1') // [文字](リンク) → 文字
      .replace(/https?:\/\/\S+/g, '')
      .replace(/\[\^?\d+\]|【\d+[^】]*】/g, '') // 脚注番号
      .replace(/^\s*(?:[-・•]|\d+[.)])\s+/gm, '')
      .replace(/[*_`#>|]+/g, '')
      .replace(/\p{Extended_Pictographic}/gu, '')
      .replace(/\s+/g, ' ')
      .trim();
    return /[\p{L}\p{N}]/u.test(cleaned) ? cleaned : '';
  }

  // 文の終わり: 「。」「！」「？」改行はその場で、「.」「!」「?」は後ろに空白が来たとき(3.5 などで切らない)
  const SENTENCE_END = /[。！？\n]+[」』）]*|[.!?]+["')\]]*(?=\s)/g;
  const ABBREVIATION = /(?:^|\s)(?:Mr|Mrs|Ms|Dr|Prof|St|vs|etc|No|Inc|Ltd|Co|e\.g|i\.e|[A-Z])\.$/;

  // ストリームで届く回答の「ここまでの全文」を渡すと、新しく完成した文を返す
  class SentenceSplitter {
    constructor() {
      this.consumed = 0;
    }

    next(fullText, isFinal = false) {
      const rest = fullText.slice(this.consumed);
      const sentences = [];
      let start = 0;
      for (const match of rest.matchAll(SENTENCE_END)) {
        const end = match.index + match[0].length;
        const sentence = rest.slice(start, end);
        if (ABBREVIATION.test(sentence)) continue;
        sentences.push(sentence);
        start = end;
      }
      if (isFinal && start < rest.length) {
        sentences.push(rest.slice(start));
        start = rest.length;
      }
      this.consumed += start;
      return sentences.map(cleanForSpeech).filter(Boolean);
    }
  }

  CX.stripThinking = stripThinking;
  CX.SentenceSplitter = SentenceSplitter;
})((globalThis.CX = globalThis.CX || {}));

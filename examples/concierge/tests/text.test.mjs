// 実行: node --test "examples/concierge/tests/*.mjs"
import assert from 'node:assert/strict';
import { test } from 'node:test';
import '../web/voice/text.js';

const { SentenceSplitter, stripThinking } = globalThis.CX;

// 1文字ずつ届いたときに、読み上げる文がどう切れるか
function stream(text) {
  const splitter = new SentenceSplitter();
  const out = [];
  for (let i = 1; i <= text.length; i++) out.push(...splitter.next(stripThinking(text.slice(0, i))));
  out.push(...splitter.next(stripThinking(text), true));
  return out;
}

test('日本語は句点で切る', () => {
  assert.deepEqual(stream('はい、できます。詳しくは「こちら。」です！最後'), [
    'はい、できます。', '詳しくは「こちら。', '」です！', '最後'
  ]);
});

test('英語はピリオドと空白で切り、小数や敬称では切らない', () => {
  assert.deepEqual(stream('It takes 3.5 months. Ask Dr. Smith. Is that OK? Yes'), [
    'It takes 3.5 months.', 'Ask Dr. Smith.', 'Is that OK?', 'Yes'
  ]);
});

test('考え中の出力は読まない', () => {
  assert.deepEqual(stream('<think>調べよう。たぶん。</think>\nはい。'), ['はい。']);
});

test('記号と URL は読まない', () => {
  assert.deepEqual(stream('**生成AI**の[資料](https://example.com)です。\n---\n- 項目'), ['生成AIの資料です。', '項目']);
});

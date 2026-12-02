import test from 'node:test';
import assert from 'node:assert/strict';
import { toCodePoints, toUTF16 } from './offsets.js';
import { Autosaver } from './autosave.js';

test('Unicode offsets round-trip emoji, combining characters, repeated words, and CRLF', () => {
  const text = 'A🛩️ e\u0301\r\nrepeat repeat';
  const count = Array.from(text).length;
  for (let point=0; point<=count; point++) assert.equal(toCodePoints(text, toUTF16(text, point)), point);
  assert.throws(() => toCodePoints('A🛩️', 2));
  assert.throws(() => toUTF16('abc', -1));
});

test('concurrent flushes serialize edits and use the acknowledged revision', async () => {
  const state = {revision: 0, comment: 'first'};
  const requests = [];
  let resolveFirst;
  const gate = new Promise(resolve => { resolveFirst=resolve; });
  let active=0, maximum=0;
  const saver = new Autosaver({
    delay: 60000, snapshot: () => ({...state}), status: () => {},
    apply: result => {state.revision=result.revision;},
    send: async payload => {
      active++; maximum=Math.max(maximum, active); requests.push(payload);
      if (requests.length===1) await gate;
      active--; return {revision: payload.revision+1};
    }
  });
  saver.touch(); const one=saver.flush();
  state.comment='second'; saver.touch(); const two=saver.flush();
  resolveFirst(); await Promise.all([one,two]);
  assert.equal(maximum,1);
  assert.deepEqual(requests,[{revision:0,comment:'first'},{revision:1,comment:'second'}]);
  assert.equal(saver.dirty,false);
});

test('failed saves remain dirty and can retry without dropping work', async () => {
  let attempts=0;
  const saver=new Autosaver({
    delay:60000,snapshot:()=>({comment:'keep this'}),apply:()=>{},status:()=>{},
    send:async()=>{if(++attempts===1) throw new Error('offline'); return {revision:1};}
  });
  saver.touch(); await assert.rejects(saver.flush());
  assert.equal(saver.dirty,true); await saver.flush(); assert.equal(saver.dirty,false);
});

test('revision conflicts block further writes and retain the draft', async () => {
  let attempts=0;
  const saver=new Autosaver({
    delay:60000,snapshot:()=>({comment:'keep this'}),apply:()=>{},status:()=>{},
    send:async()=>{attempts++;const error=new Error('newer revision');error.status=409;throw error;}
  });
  saver.touch(); await assert.rejects(saver.flush());
  saver.touch(); await assert.rejects(saver.flush());
  assert.equal(saver.blocked,true); assert.equal(saver.dirty,true); assert.equal(attempts,1);
});

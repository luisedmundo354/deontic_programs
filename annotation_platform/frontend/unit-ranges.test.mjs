import test from 'node:test';
import assert from 'node:assert/strict';
import {readUnitRange, sliceUnit} from './unit-ranges.js';

test('manual unit indices preserve emoji, combining characters, repeated text and final boundary', () => {
  const text = '🛩️ fly\nfly e\u0301';
  const first = readUnitRange(1, true, '0', '2', text);
  assert.equal(sliceUnit(text, first), '🛩️');
  assert.equal(sliceUnit(text, readUnitRange(3, true, '7', '10', text)), 'fly');
  const end = Array.from(text).length;
  assert.equal(sliceUnit(text, readUnitRange(5, true, String(end - 2), String(end), text)), 'e\u0301');
  assert.deepEqual(readUnitRange(2, false, '', '', text), {slot: 2, active: false, start: null, end: null});
});

test('range validation is local to each slot and rejects only invalid ranges', () => {
  const text = 'abcdef';
  const first = readUnitRange(1, true, '0', '4', text);
  const overlap = readUnitRange(3, true, '0', '6', text);
  assert.equal(sliceUnit(text, first), 'abcd');
  assert.equal(sliceUnit(text, overlap), text);
  for (const [start, end] of [['', '2'], ['-1', '2'], ['0.5', '3'], ['2', '2'], ['0', '7']]) {
    assert.throws(() => readUnitRange(1, true, start, end, text));
  }
});

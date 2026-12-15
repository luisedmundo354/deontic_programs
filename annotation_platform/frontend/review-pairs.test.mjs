import assert from 'node:assert/strict';
import test from 'node:test';
import {
  availableCounterparts, counterpartFor, linkCounterpart, needsCounterpart, removeHighlight, unlinkCounterpart
} from './review-pairs.js';

function highlight(id, side, label = 'contradictory') {
  return {id, side, label, link_group: null};
}

test('only available Contradictory highlights from the other pane can be paired', () => {
  const original = highlight('original', 'source');
  const representation = highlight('representation', 'representation');
  const secondOriginal = highlight('second', 'source');
  const unsupported = highlight('added', 'representation', 'unsupported');
  const highlights = [original, representation, secondOriginal, unsupported];

  assert.deepEqual(availableCounterparts(highlights, original), [representation]);
  assert.equal(linkCounterpart(highlights, original, unsupported.id), false);
  assert.equal(linkCounterpart(highlights, representation, original.id), true);
  assert.ok(original.link_group);
  assert.equal(original.link_group, representation.link_group);
  assert.equal(counterpartFor(highlights, original), representation);
  assert.equal(counterpartFor(highlights, representation), original);
  assert.deepEqual(availableCounterparts(highlights, secondOriginal), []);
  assert.equal(linkCounterpart(highlights, secondOriginal, representation.id), false);
  assert.equal(counterpartFor(highlights, original), representation);
  assert.equal(needsCounterpart(original), false);
  assert.equal(needsCounterpart(secondOriginal), true);
  assert.equal(needsCounterpart(unsupported), false);
});

test('unlinking frees both spans and allows pairing again', () => {
  const original = highlight('original', 'source');
  const representation = highlight('representation', 'representation');
  const highlights = [original, representation];

  assert.ok(linkCounterpart(highlights, original, representation.id));
  const previousGroup = original.link_group;
  unlinkCounterpart(highlights, representation);
  assert.ok(highlights.every(needsCounterpart));
  assert.ok(linkCounterpart(highlights, original, representation.id));
  assert.notEqual(original.link_group, previousGroup);
});

test('Supported highlights require a matching label from the opposite pane', () => {
  const original = highlight('source', 'source', 'supported');
  const supported = highlight('supported', 'representation', 'supported');
  const contradiction = highlight('conflict', 'representation');
  const highlights = [original, supported, contradiction];
  assert.deepEqual(availableCounterparts(highlights, original), [supported]);
  assert.equal(linkCounterpart(highlights, original, contradiction.id), false);
  assert.ok(linkCounterpart(highlights, original, supported.id));
  assert.equal(counterpartFor(highlights, supported), original);
  removeHighlight(highlights, original);
  assert.ok(needsCounterpart(supported));
});
test('deleting either side removes that highlight and clears its surviving link', () => {
  for (const side of ['source', 'representation']) {
    const original = highlight('original', 'source');
    const representation = highlight('representation', 'representation');
    const highlights = [original, representation];
    assert.ok(linkCounterpart(highlights, original, representation.id));
    const removed = side === 'source' ? original : representation;
    const surviving = side === 'source' ? representation : original;

    removeHighlight(highlights, removed);
    removeHighlight(highlights, removed);
    assert.deepEqual(highlights, [surviving]);
    assert.equal(needsCounterpart(surviving), true);
  }
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { passageSegments } from './dashboard/passage-connections.js';

test('preserves overlapping, identical, cross-paragraph and Unicode spans', () => {
  const highlights = [
    {highlight_id: 'first', start_offset: 0, end_offset: 3},
    {highlight_id: 'second', start_offset: 2, end_offset: 4},
    {highlight_id: 'third', start_offset: 2, end_offset: 4},
  ];
  const segments = passageSegments(['a😊b', 'cde'], highlights);
  assert.deepEqual(segments[0][1], {text: 'b', ids: ['first', 'second', 'third']});
  assert.deepEqual(segments[1][0], {text: 'c', ids: ['second', 'third']});
});

test('all exported highlighted text survives segmentation', () => {
  const data = JSON.parse(readFileSync('lift_annotations/dashboard/data/annotations.json'));
  let checked = 0;
  for (const review of data.cases) {
    for (const passage of [review.original_decision, review.extracted_facts]) {
      const segments = passageSegments([passage.text], passage.highlights).flat();
      for (const highlight of passage.highlights) {
        const quote = segments.filter(segment => segment.ids.includes(highlight.highlight_id))
          .map(segment => segment.text).join('');
        assert.equal(quote, highlight.quoted_text);
        checked++;
      }
    }
  }
  assert.equal(checked, 566);
});

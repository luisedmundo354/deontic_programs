import assert from 'node:assert/strict';
import { test } from 'node:test';
import { selectedPassage } from './uscis-checklist-evidence.js';
import { evaluateChecklist } from './uscis-checklist-rules.js';

test('exact evidence selections use code point offsets', () => {
  const narrative = '😀 original order\n😀 original order';
  assert.deepEqual(selectedPassage(narrative, 20, narrative.length), {start_offset: 19, end_offset: 33});
  assert.equal(selectedPassage(narrative, 17, 18), null);
});

test('higher-level findings reuse the evidence for alternative routes', () => {
  const conclusions = [
    {element_id: 'dependency_or_placement', routes: {dependency: ['dependent'], custody: ['in_custody']}},
    {element_id: 'qualifying_order', routes: {order: ['dependency_or_placement', 'effective_at_filing']}}
  ];
  const observations = {dependent: 'supported', in_custody: 'contradicted', effective_at_filing: 'supported'};
  const outcomes = {accepted: 'qualifying_order'};
  const supported = evaluateChecklist(observations, conclusions, outcomes);
  assert.deepEqual(supported.supportedDispositions, ['accepted']);
  assert.equal(supported.routeStatuses.custody, 'contradicted');
  const pending = evaluateChecklist({...observations, dependent: 'pending'}, conclusions, outcomes);
  assert.equal(pending.elementStatuses.qualifying_order, 'pending');
  assert.deepEqual(pending.supportedDispositions, []);
});

test('an exception needs affirmative evidence against a negated premise', () => {
  const conclusions = [{element_id: 'condition_satisfied', routes: {
    documented_consent: ['specific_consent'], no_trigger: ['!requires_consent']
  }}];
  const statuses = {requires_consent: 'insufficient_evidence', specific_consent: 'insufficient_evidence'};
  assert.equal(evaluateChecklist(statuses, conclusions, {}).elementStatuses.condition_satisfied, 'insufficient_evidence');
  assert.equal(evaluateChecklist({...statuses, requires_consent: 'contradicted'}, conclusions, {}).elementStatuses.condition_satisfied, 'supported');
});

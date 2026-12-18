import assert from 'node:assert/strict';
import test from 'node:test';
import { enableCaseFilters } from './dashboard/explorer.js';

test('explorer removes empty filters and keeps nonempty search terms', () => {
  const form = new EventTarget();
  enableCaseFilters(form);
  const formData = new FormData();
  formData.set('q', 'labor certification');
  formData.set('class', '');
  formData.set('year', '');
  formData.set('reviewed', 'false');
  form.dispatchEvent(Object.assign(new Event('formdata'), { formData }));
  assert.deepEqual([...formData], [['q', 'labor certification'], ['reviewed', 'false']]);
});

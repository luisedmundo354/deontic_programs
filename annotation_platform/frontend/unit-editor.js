import { createTextAnnotator } from '@recogito/text-annotator';
import { annotationFor } from './highlighting.js';
import { explicitEditor } from './explicit-save.js';
import { readUnitRange, sliceUnit } from './unit-ranges.js';

export function startUnitEditor(boot) {
  const form = document.getElementById('unit-editor');
  const source = document.getElementById('unit-source');
  const slots = [...form.querySelectorAll('[data-slot]')];
  const editor = explicitEditor(form);
  const disposition = document.getElementById('rule-disposition');
  const reason = document.getElementById('rule-reason');
  // HTML parsing folds CRLF. Restore the exact imported string before measuring.
  source.textContent = boot.text;
  for (const reference of boot.references) {
    document.getElementById('reference-' + reference.id).textContent = reference.text;
  }
  let saved = boot.rule;
  reason.value = saved.disposition_reason;
  let savedReasonDisplay = reason.value;
  let focused = null;
  const annotator = createTextAnnotator(source, {
    annotatingEnabled: false,
    style: annotation => {
      const slot = Number(annotation.bodies[0].value);
      return {fill: boot.settings.unit_colors[slot - 1],
        fillOpacity: focused === null || focused === slot ? 0.55 : 0.13};
    }
  });

  function readSlot(element) {
    return readUnitRange(Number(element.dataset.slot), element.querySelector('[data-active]').checked,
      element.querySelector('[data-start]').value, element.querySelector('[data-end]').value, boot.text);
  }

  function payload() {
    return {revision: saved.revision, text_hash: saved.text_hash,
      disposition: disposition.value,
      disposition_reason: reason.value === savedReasonDisplay ? saved.disposition_reason : reason.value,
      units: slots.map(readSlot)};
  }

  function fingerprint() {
    return JSON.stringify([disposition.value, reason.value, ...slots.map(element => [
      element.querySelector('[data-active]').checked,
      element.querySelector('[data-start]').value,
      element.querySelector('[data-end]').value
    ])]);
  }

  function preview() {
    const annotations = [];
    for (const element of slots) {
      const active = element.querySelector('[data-active]').checked;
      element.querySelectorAll('input[type="number"]').forEach(input => { input.disabled = !active; });
      const note = element.querySelector('[data-range-message]');
      const slice = element.querySelector('[data-slice]');
      try {
        const range = readSlot(element);
        const quote = sliceUnit(boot.text, range);
        note.textContent = active ? `[${range.start}, ${range.end}) · ${range.end - range.start} code points` : 'Disabled · empty';
        note.dataset.state = '';
        slice.textContent = quote;
        if (active) annotations.push(annotationFor({
          id: `unit-slot-${range.slot}`, label: String(range.slot), ...range, quote
        }, boot.text));
      } catch (error) {
        note.textContent = error.message;
        note.dataset.state = 'error';
        slice.textContent = '';
      }
    }
    annotator.setAnnotations(annotations);
  }

  function updateSavedCodeLinks() {
    for (const element of slots) {
      const savedSlot = saved.units.find(row => row.slot === Number(element.dataset.slot));
      const link = element.querySelector('[data-unit-code-link]');
      link.hidden = !savedSlot.active;
      if (savedSlot.active) link.href = link.dataset.url;
      else link.removeAttribute('href');
    }
  }

  for (const element of slots) {
    element.addEventListener('focusin', () => {
      focused = Number(element.dataset.slot);
      preview();
    });
    element.querySelector('[data-active]').addEventListener('change', event => {
      if (!event.target.checked) {
        element.querySelector('[data-start]').value = '';
        element.querySelector('[data-end]').value = '';
      }
    });
  }

  form.addEventListener('input', () => {
    editor.changed();
    preview();
  });
  // Checkbox change is dispatched after input; clear bounds before redrawing.
  form.addEventListener('change', preview);

  form.addEventListener('submit', event => {
    event.preventDefault();
    let sent;
    try {
      sent = payload();
      if (sent.disposition !== 'included' && !sent.disposition_reason.trim()) {
        throw new Error('Give a reason for excluding this rule.');
      }
    } catch (error) {
      editor.message(error.message, 'error');
      return;
    }
    const sentInputs = fingerprint();
    editor.save(boot.save_url, sent, result => {
      saved = result;
      savedReasonDisplay = result.disposition_reason.replace(/\r\n?/g, '\n');
      document.getElementById('rule-revision').textContent = saved.revision;
      updateSavedCodeLinks();
      preview();
      return fingerprint() === sentInputs;
    });
  });
  preview();
}

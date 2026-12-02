import { explicitEditor } from './explicit-save.js';

export function startCodeEditors(boot) {
  for (const [id, text] of Object.entries(boot.texts)) {
    document.getElementById(id).textContent = text;
  }
  for (const [language, code] of Object.entries(boot.drafts)) {
    const form = document.querySelector(`[data-code-editor="${language}"]`);
    const input = form.querySelector('[data-code-input]');
    // Restore leading newlines; retain the saved raw string for unchanged saves.
    input.value = code.code_text;
    const verbalization = form.querySelector('[data-verbalization]');
    verbalization.value = code.verbalization.text === null ? '' : code.verbalization.text;
    if (!boot.active) continue;

    const editor = explicitEditor(form);
    let saved = code;
    let savedDisplay = input.value;
    input.addEventListener('input', editor.changed);
    form.addEventListener('submit', event => {
      event.preventDefault();
      const sentDisplay = input.value;
      const sent = {
        unit_revision: saved.unit_revision, revision: saved.revision,
        code_text: sentDisplay === savedDisplay ? saved.code_text : sentDisplay
      };
      editor.save(boot.save_urls[language], sent, result => {
        saved = result;
        savedDisplay = result.code_text.replace(/\r\n?/g, '\n');
        form.querySelector('[data-code-alignment]').textContent = result.alignment_status.replaceAll('_', ' ');
        form.querySelector('[data-code-empty]').hidden = result.code_text !== '';
        form.querySelector('[data-code-stale]').hidden = result.alignment_status !== 'needs_review';
        form.querySelector('[data-generation-status]').textContent = result.verbalization.status;
        form.querySelector('[data-generation-stale]').hidden = result.verbalization.status !== 'stale';
        return input.value === sentDisplay;
      });
    });
    input.disabled = false;
    form.querySelector('button[type="submit"]').disabled = false;
  }
}

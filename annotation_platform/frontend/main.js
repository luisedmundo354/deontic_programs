import './style.css';
import { toCodePoints } from './offsets.js';
import { Autosaver } from './autosave.js';
import { annotatePane, annotationFor, jumpToHighlight, startInspection } from './highlighting.js';
import { createReviewHighlights } from './review-highlights.js';

const bootElement = document.getElementById('review-data');
if (bootElement) startReview(JSON.parse(bootElement.textContent));
const inspection = document.getElementById('admin-review-data');
if (inspection) startInspection(JSON.parse(inspection.textContent));

function startReview(boot) {
  const state = structuredClone(boot.review);
  let sending = false, submissionToken = null;
  const annotators = {};
  const annotationButtons = [...document.querySelectorAll('.annotation-toolbar button')];
  const activeLabels = Object.fromEntries(annotationButtons
    .filter(button => button.getAttribute('aria-pressed') === 'true')
    .map(button => [button.dataset.side, button.dataset.label]));
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const $ = id => document.getElementById(id);
  const editable = () => !state.submitted && !sending;
  const errorBox = $('review-error');
  function showError(message, source = 'review') {
    errorBox.textContent = message;
    errorBox.hidden = !message;
    errorBox.dataset.source = source;
  }

  function snapshot() {
    return {
      revision: state.revision, content_hash: state.content_hash,
      rating: state.rating, cannot_assess: state.cannot_assess,
      comment: state.comment, issues: structuredClone(state.issues)
    };
  }
  async function send(payload, submit=false) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(submit ? boot.submit_url : boot.save_url, {
        method: submit ? 'POST' : 'PUT', headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf},
        credentials: 'same-origin', body: JSON.stringify(payload), signal: controller.signal
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) {
        const error = new Error(result.message || 'Could not save. Keep this page open and retry.');
        error.status = response.status; throw error;
      }
      return result;
    } finally { clearTimeout(timeout); }
  }
  const saver = new Autosaver({
    snapshot, send,
    apply: result => { state.revision = result.revision; },
    status: (kind, message) => {
      $('save-dot').className = kind;
      $('save-message').textContent = message;
      $('retry-save').hidden = kind !== 'error' || saver.blocked;
      $('download-draft').hidden = kind !== 'error';
      if (kind === 'error') showError(message + ' Your unsaved work remains on this page.', 'save');
      else if (kind === 'saved' && errorBox.dataset.source === 'save') showError('');
    }
  });
  function changed() {
    if (!editable()) return;
    showError(''); submissionToken = null; saver.touch();
  }
  const highlightTable = createReviewHighlights({
    highlights: state.issues,
    readOnly: () => state.submitted,
    editable,
    jumpTo: highlight => jumpToHighlight(annotators[highlight.side], highlight.id),
    onChange: changed,
    onRemove: () => {
      renderAnnotations();
      changed();
    }
  });
  function unlockControls() {
    [...annotationButtons, $('submit-review'), $('overall-comment'), $('cannot-assess')].forEach(element => {
      element.disabled = !editable();
    });
    highlightTable.syncEditing();
    $('rating-fieldset').disabled = !editable() || state.cannot_assess;
    for (const annotator of Object.values(annotators)) annotator.setAnnotatingEnabled(editable());
    $('submit-review').textContent = state.submitted ? 'Submitted' : sending ? 'Submitting…' : 'Submit review';
  }
  function renderAnnotations() {
    for (const side of ['source', 'representation']) {
      annotators[side].setAnnotations(
        state.issues.filter(issue => issue.side === side).map(issue => annotationFor(issue, boot[side]))
      );
    }
  }
  for (const side of ['source', 'representation']) {
    const annotator = annotatePane(side, boot[side], {editable: editable(), activeLabel: () => activeLabels[side]});
    annotators[side] = annotator;
    annotator.on('createAnnotation', annotation => {
      if (!editable() || state.issues.some(issue => issue.id === annotation.id)) return;
      const selector = annotation.target.selector[0];
      try {
        const start = toCodePoints(boot[side], selector.start), end = toCodePoints(boot[side], selector.end);
        const quote = Array.from(boot[side]).slice(start, end).join('');
        if (quote !== selector.quote || !quote.trim()) throw new Error('Please select a passage within one text pane.');
        state.issues.push({id: annotation.id, side, start, end, quote, label: activeLabels[side], comment: '', link_group: null});
        renderAnnotations();
        highlightTable.render();
        highlightTable.showHighlight(annotation.id);
        changed();
      } catch (error) { annotator.removeAnnotation(annotation.id); showError(error.message); }
    });
    annotator.on('clickAnnotation', annotation => {
      highlightTable.showHighlight(annotation.id, true);
    });
  }
  annotationButtons.forEach(button => {
    button.addEventListener('click', () => {
      activeLabels[button.dataset.side] = button.dataset.label;
      annotationButtons.filter(other => other.dataset.side === button.dataset.side)
        .forEach(other => other.setAttribute('aria-pressed', String(other === button)));
    });
  });
  document.querySelectorAll('input[name="rating"]').forEach(input => {
    input.checked = Number(input.value) === state.rating;
    input.addEventListener('change', () => { state.rating = Number(input.value); changed(); });
  });
  $('cannot-assess').checked = state.cannot_assess;
  $('cannot-assess').addEventListener('change', event => {
    state.cannot_assess = event.target.checked;
    if (state.cannot_assess) { state.rating = null; document.querySelectorAll('input[name="rating"]').forEach(input => { input.checked = false; }); }
    $('comment-requirement').textContent = state.cannot_assess ? 'Required: explain why' : 'Optional';
    unlockControls(); changed();
  });
  $('comment-requirement').textContent = state.cannot_assess ? 'Required: explain why' : 'Optional';
  $('overall-comment').value = state.comment;
  $('overall-comment').addEventListener('input', event => { state.comment = event.target.value; changed(); });
  $('toggle-guide').addEventListener('click', event => {
    $('quick-guide').hidden = !$('quick-guide').hidden;
    event.target.setAttribute('aria-expanded', String(!$('quick-guide').hidden));
  });
  async function leave(url) {
    if (sending) return;
    try { await saver.flush(); window.location.assign(url); } catch { /* Stay with unsaved work. */ }
  }
  document.querySelectorAll('[data-leave], .brand').forEach(link => link.addEventListener('click', event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault(); leave(link.href);
  }));
  const logout = document.querySelector('form[action="/logout"]');
  logout?.addEventListener('submit', async event => {
    event.preventDefault();
    try { await saver.flush(); logout.submit(); } catch { /* Preserve unsaved work. */ }
  });
  $('save-next').addEventListener('click', () => leave(boot.next_url));
  $('retry-save').addEventListener('click', () => saver.flush().catch(() => {}));
  $('download-draft').addEventListener('click', () => {
    const blob = new Blob([JSON.stringify({assignment_id: boot.assignment_id, ...snapshot()}, null, 2)], {type: 'application/json'});
    const url = URL.createObjectURL(blob); const link = document.createElement('a');
    link.href = url; link.download = 'review-draft-' + boot.assignment_id + '.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $('submit-review').addEventListener('click', async () => {
    if (!editable()) return;
    if (highlightTable.focusUnpaired()) {
      showError('Link a counterpart for every contradiction before submitting.');
      return;
    }
    if ((!state.cannot_assess && !state.rating) || (state.cannot_assess && !state.comment.trim())) {
      showError('Choose a quality rating, or explain why you cannot assess this representation.'); return;
    }
    sending = true; unlockControls(); showError('');
    try {
      await saver.flush();
      submissionToken ||= crypto.randomUUID();
      const result = await send({...snapshot(), submission_token: submissionToken}, true);
      state.revision = result.revision; state.submitted = true;
      highlightTable.render();
      $('workspace-progress-label').textContent = (boot.completed_count + 1) + ' submitted';
      $('workspace-progress-bar').style.width = ((boot.completed_count + 1) / boot.total_count * 100) + '%';
      $('submitted-banner').hidden = false; $('save-message').textContent = 'Review submitted';
      $('save-dot').className = 'saved';
    } catch (error) { showError(error.message + ' Your work remains on this page.'); }
    finally { sending = false; unlockControls(); }
  });
  document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); saver.flush().catch(() => {}); }
  });
  window.addEventListener('beforeunload', event => {
    if (saver.dirty || saver.inFlight || sending) { event.preventDefault(); event.returnValue = ''; }
  });
  renderAnnotations();
  highlightTable.render();
  unlockControls();
}

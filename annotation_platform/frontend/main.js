import './style.css';
import { toCodePoints } from './offsets.js';
import { Autosaver } from './autosave.js';
import { annotatePane, annotationFor, jumpToHighlight, startInspection } from './highlighting.js';
import { createReviewHighlights } from './review-highlights.js';
import { startEvidenceSearch } from './review-evidence.js';
import { createPassageSelection } from './passage-selection.js';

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
  const assessmentNote = $('overall-comment');
  const cannotAssessControl = $('cannot-assess');
  const ratingFieldset = $('rating-fieldset');
  const editable = () => !state.submitted && !sending;
  const passageSelection = boot.select_before_label ? createPassageSelection(boot, syncLabelButtons) : null;
  const canDrawHighlight = () => editable() && !passageSelection;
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
    paneTitles: boot.pane_titles,
    readOnly: () => state.submitted,
    editable,
    scrollWithinTable: boot.select_before_label,
    jumpTo: highlight => jumpToHighlight(annotators[highlight.side], highlight, boot[highlight.side]),
    onChange: changed,
    onRemove: () => {
      renderAnnotations();
      syncLabelButtons();
      changed();
    }
  });
  function canLabelPassage(passage) {
    return editable() && passage && !state.issues.some(issue => (
      issue.side === passage.side && issue.start === passage.start && issue.end === passage.end
    ));
  }
  function syncLabelButtons() {
    const passage = passageSelection?.current;
    const canLabel = passageSelection ? canLabelPassage(passage) : editable();
    annotationButtons.forEach(button => {
      button.disabled = !canLabel || (passageSelection && button.dataset.side !== passage.side);
    });
    const findEvidence = $('find-evidence');
    if (findEvidence) findEvidence.disabled = !passage;
  }
  function unlockControls() {
    syncLabelButtons();
    [$('submit-review'), assessmentNote].forEach(element => {
      element.disabled = !editable();
    });
    highlightTable.syncEditing();
    if (!boot.note_only) {
      cannotAssessControl.disabled = !editable();
      ratingFieldset.disabled = !editable() || state.cannot_assess;
    }
    for (const annotator of Object.values(annotators)) annotator.setAnnotatingEnabled(canDrawHighlight());
    $('submit-review').textContent = state.submitted ? 'Submitted' : sending ? 'Submitting…' : 'Submit review';
  }
  function renderAnnotations() {
    for (const side of ['source', 'representation']) {
      annotators[side].setAnnotations(
        state.issues.filter(issue => issue.side === side).map(issue => annotationFor(issue, boot[side]))
      );
    }
  }
  function addHighlight(passage, label, id) {
    state.issues.push({...passage, id, label, comment: '', link_group: null});
    renderAnnotations();
    highlightTable.render();
    highlightTable.showHighlight(id, boot.select_before_label);
    syncLabelButtons();
    changed();
  }
  for (const side of ['source', 'representation']) {
    const annotator = annotatePane(side, boot[side], {editable: canDrawHighlight(), activeLabel: () => activeLabels[side]});
    annotators[side] = annotator;
    if (passageSelection) {
      // Recogito emits a click only when its selected annotation changes.
      annotator.element.addEventListener('pointerdown', () => annotator.setSelected());
    }
    annotator.on('createAnnotation', annotation => {
      if (!canDrawHighlight() || state.issues.some(issue => issue.id === annotation.id)) return;
      const selector = annotation.target.selector[0];
      try {
        const start = toCodePoints(boot[side], selector.start), end = toCodePoints(boot[side], selector.end);
        const quote = Array.from(boot[side]).slice(start, end).join('');
        if (quote !== selector.quote || !quote.trim()) throw new Error('Please select a passage within one text pane.');
        addHighlight({side, start, end, quote}, activeLabels[side], annotation.id);
      } catch (error) { annotator.removeAnnotation(annotation.id); showError(error.message); }
    });
    annotator.on('clickAnnotation', annotation => {
      highlightTable.showHighlight(annotation.id, true);
      const issue = state.issues.find(candidate => candidate.id === annotation.id);
      if (passageSelection && issue) passageSelection.selectHighlight(issue);
    });
  }
  annotationButtons.forEach(button => {
    button.addEventListener('click', () => {
      if (passageSelection) {
        const passage = passageSelection.capture();
        if (canLabelPassage(passage) && passage.side === button.dataset.side) {
          addHighlight(passage, button.dataset.label, crypto.randomUUID());
        }
        return;
      }
      activeLabels[button.dataset.side] = button.dataset.label;
      annotationButtons.filter(other => other.dataset.side === button.dataset.side)
        .forEach(other => other.setAttribute('aria-pressed', String(other === button)));
    });
  });
  if (!boot.note_only) {
    const ratings = document.querySelectorAll('input[name="rating"]');
    ratings.forEach(input => {
      input.checked = Number(input.value) === state.rating;
      input.addEventListener('change', () => { state.rating = Number(input.value); changed(); });
    });
    cannotAssessControl.checked = state.cannot_assess;
    cannotAssessControl.addEventListener('change', event => {
      state.cannot_assess = event.target.checked;
      if (state.cannot_assess) {
        state.rating = null;
        ratings.forEach(input => { input.checked = false; });
      }
      $('comment-requirement').textContent = state.cannot_assess ? 'Required: explain why' : 'Optional';
      unlockControls(); changed();
    });
    $('comment-requirement').textContent = state.cannot_assess ? 'Required: explain why' : 'Optional';
  }
  assessmentNote.value = state.comment;
  assessmentNote.addEventListener('input', event => { state.comment = event.target.value; changed(); });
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
      showError('Link a counterpart for each highlight marked Needs counterpart before submitting.');
      return;
    }
    if (boot.note_only && !state.comment.trim()) {
      showError('Add a case assessment before submitting.'); return;
    }
    if (!boot.note_only && ((!state.cannot_assess && !state.rating) || (state.cannot_assess && !state.comment.trim()))) {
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
  if (boot.evidence_url) startEvidenceSearch(boot, csrf, passageSelection);
  unlockControls();
}

import {
  availableCounterparts, counterpartFor, linkCounterpart, needsCounterpart, removeHighlight, unlinkCounterpart
} from './review-pairs.js';

const paneNames = {source: 'Original rule', representation: 'Representation'};

function excerpt(quote) {
  const characters = Array.from(quote.replace(/\s+/g, ' ').trim());
  return characters.length <= 72 ? characters.join('') : characters.slice(0, 72).join('') + '…';
}

function comparePosition(first, second) {
  return first.start - second.start || first.end - second.end || first.id.localeCompare(second.id);
}

function clone(templateId) {
  return document.getElementById(templateId).content.firstElementChild.cloneNode(true);
}

function button(text, variant) {
  const control = document.createElement('button');
  control.type = 'button';
  control.className = 'btn';
  control.dataset.variant = variant;
  control.dataset.size = 'sm';
  control.textContent = text;
  return control;
}

export function createReviewHighlights({highlights, readOnly, editable, jumpTo, onChange, onRemove}) {
  const list = document.getElementById('issues-list');
  const panel = document.getElementById('highlights-panel');
  const toggle = document.getElementById('toggle-highlights');
  const count = document.getElementById('issue-count');
  const rows = new Map();
  let selectedId = null;
  let openDetailsId = null;
  let noteOpen = false;

  const orderedHighlights = () => [...highlights].sort((first, second) =>
    first.side === second.side ? comparePosition(first, second) : first.side === 'source' ? -1 : 1
  );
  const detailsButton = id => rows.get(id)?.querySelector('[data-highlight-details]');

  function setPanelOpen(open) {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
  }
  toggle.addEventListener('click', () => setPanelOpen(panel.hidden));

  function syncEditing() {
    list.querySelectorAll('[data-highlight-edit]').forEach(control => {
      control.disabled = !editable();
    });
  }

  function showHighlight(id, scroll = false) {
    rows.get(selectedId)?.classList.remove('selected');
    selectedId = id;
    setPanelOpen(true);
    const row = rows.get(id);
    row?.classList.add('selected');
    if (scroll) row?.scrollIntoView({block: 'nearest'});
  }

  function renderCounterpart(container, highlight) {
    if (highlight.label !== 'contradictory') return;
    const counterpart = counterpartFor(highlights, highlight);
    if (counterpart) {
      const caption = document.createElement('small');
      caption.textContent = 'Counterpart in ' + paneNames[counterpart.side];
      const jump = button(counterpart.quote, 'link');
      jump.classList.add('highlight-quote');
      jump.addEventListener('click', () => jumpTo(counterpart));
      container.append(caption, jump);
      container.hidden = false;
      if (!readOnly()) {
        const unlink = button('Unlink counterpart', 'ghost');
        unlink.dataset.highlightEdit = '';
        unlink.addEventListener('click', () => {
          if (!editable()) return;
          unlinkCounterpart(highlights, highlight);
          render();
          detailsButton(highlight.id)?.focus();
          onChange();
        });
        container.append(unlink);
      }
      return;
    }
    if (readOnly()) return;

    container.hidden = false;
    const candidates = availableCounterparts(highlights, highlight).sort(comparePosition);
    if (!candidates.length) {
      const hint = document.createElement('small');
      const opposite = highlight.side === 'source' ? 'representation' : 'source';
      hint.textContent = 'Mark an available passage in ' + paneNames[opposite] + ' as Contradictory.';
      container.append(hint);
      return;
    }

    const label = document.createElement('label');
    label.textContent = 'Link counterpart';
    const picker = document.createElement('select');
    picker.className = 'select';
    picker.id = 'counterpart-' + highlight.id;
    picker.dataset.highlightEdit = '';
    label.htmlFor = picker.id;
    picker.add(new Option('Select a highlight', ''));
    candidates.forEach((candidate, index) => {
      const prefix = candidates.length > 1 ? String(index + 1) + '. ' : '';
      picker.add(new Option(prefix + excerpt(candidate.quote), candidate.id));
    });
    picker.addEventListener('change', () => {
      if (!editable() || !linkCounterpart(highlights, highlight, picker.value)) return;
      render();
      detailsButton(highlight.id)?.focus();
      onChange();
    });
    container.append(label, picker);
  }

  function renderNote(details, highlight) {
    const actions = details.querySelector('[data-note-actions]');
    const showNote = details.querySelector('[data-show-note]');
    const remove = details.querySelector('[data-remove-highlight]');
    const field = details.querySelector('[data-note-field]');
    const canEdit = !readOnly();
    field.id = 'note-' + highlight.id;
    showNote.setAttribute('aria-controls', field.id);
    showNote.textContent = canEdit ? (highlight.comment ? 'Edit note' : 'Add note') : 'View note';
    if (canEdit) showNote.dataset.highlightEdit = '';
    showNote.hidden = !canEdit && !highlight.comment;
    remove.hidden = !canEdit;
    actions.hidden = showNote.hidden && remove.hidden;

    function openNote(focus) {
      noteOpen = true;
      field.hidden = false;
      showNote.setAttribute('aria-expanded', 'true');
      showNote.hidden = true;
      actions.hidden = remove.hidden;
      if (canEdit) {
        const label = document.createElement('label');
        label.textContent = 'Note';
        const note = document.createElement('textarea');
        note.className = 'textarea';
        note.id = field.id + '-input';
        label.htmlFor = note.id;
        note.rows = 2;
        note.maxLength = 2000;
        note.value = highlight.comment;
        note.dataset.highlightEdit = '';
        note.addEventListener('input', () => {
          highlight.comment = note.value;
          onChange();
        });
        field.replaceChildren(label, note);
        if (focus) note.focus();
      } else {
        const saved = document.createElement('p');
        saved.className = 'highlight-quote';
        saved.tabIndex = -1;
        saved.textContent = highlight.comment;
        field.replaceChildren(saved);
        if (focus) saved.focus();
      }
    }

    showNote.addEventListener('click', () => {
      if (!canEdit || editable()) openNote(true);
    });
    if (noteOpen && (canEdit || highlight.comment)) openNote(false);
    remove.addEventListener('click', () => {
      if (!editable()) return;
      const counterpart = counterpartFor(highlights, highlight);
      removeHighlight(highlights, highlight);
      const nextId = counterpart?.id ?? orderedHighlights()[0]?.id ?? null;
      selectedId = nextId;
      openDetailsId = null;
      noteOpen = false;
      render();
      (detailsButton(nextId) ?? toggle).focus();
      onRemove();
    });
  }

  function render() {
    rows.clear();
    count.textContent = String(highlights.length);
    const content = document.createDocumentFragment();
    if (!highlights.length) content.append(clone('empty-issues-template'));

    for (const highlight of orderedHighlights()) {
      const row = clone('highlight-row-template');
      row.dataset.issueId = highlight.id;
      row.classList.toggle('selected', selectedId === highlight.id);
      const label = row.querySelector('[data-issue-label]');
      label.textContent = highlight.label[0].toUpperCase() + highlight.label.slice(1);
      const side = row.querySelector('[data-issue-side]');
      side.textContent = paneNames[highlight.side];
      side.dataset.side = highlight.side;
      const quote = row.querySelector('[data-issue-quote]');
      quote.textContent = excerpt(highlight.quote);
      quote.addEventListener('click', () => jumpTo(highlight));
      row.querySelector('[data-pair-status]').hidden = !needsCounterpart(highlight);

      const details = row.querySelector('[data-highlight-details]');
      const detailsOpen = openDetailsId === highlight.id;
      details.setAttribute('aria-expanded', String(detailsOpen));
      details.setAttribute('aria-label', 'Details for ' + paneNames[highlight.side] + ': ' + quote.textContent);
      details.addEventListener('click', () => {
        openDetailsId = detailsOpen ? null : highlight.id;
        noteOpen = false;
        render();
        detailsButton(highlight.id)?.focus();
      });
      rows.set(highlight.id, row);
      content.append(row);
      if (detailsOpen) {
        const detailRow = clone('highlight-details-template');
        detailRow.id = 'detail-' + highlight.id;
        details.setAttribute('aria-controls', detailRow.id);
        detailRow.querySelector('[data-full-quote]').textContent = highlight.quote;
        renderCounterpart(detailRow.querySelector('[data-counterpart]'), highlight);
        renderNote(detailRow, highlight);
        content.append(detailRow);
      }
    }
    list.replaceChildren(content);
    syncEditing();
  }

  function focusUnpaired() {
    const highlight = orderedHighlights().find(needsCounterpart);
    if (!highlight) return false;
    if (openDetailsId !== highlight.id) noteOpen = false;
    openDetailsId = highlight.id;
    showHighlight(highlight.id);
    render();
    detailsButton(highlight.id)?.focus();
    return true;
  }

  return {render, showHighlight, syncEditing, focusUnpaired};
}

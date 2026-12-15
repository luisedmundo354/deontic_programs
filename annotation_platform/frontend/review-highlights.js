import {
  availableCounterparts, canHaveCounterpart, counterpartFor, linkCounterpart, needsCounterpart, removeHighlight, unlinkCounterpart
} from './review-pairs.js';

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

export function createReviewHighlights({highlights, paneTitles, readOnly, editable, scrollWithinTable, jumpTo, onChange, onRemove}) {
  const list = document.getElementById('issues-list');
  const viewport = list.closest('.highlights-scroll');
  const panel = document.getElementById('highlights-panel');
  const toggle = document.getElementById('toggle-highlights');
  const toggleLabel = document.getElementById('highlights-toggle-label');
  const count = document.getElementById('issue-count');
  const rows = new Map();
  let selectedId = null;
  let openDetailsId = null;
  let noteOpen = false;
  let panelCollapsedByReviewer = false;

  const orderedHighlights = () => [...highlights].sort((first, second) =>
    first.side === second.side ? comparePosition(first, second) : first.side === 'source' ? -1 : 1
  );
  const detailsButton = id => rows.get(id)?.querySelector('[data-highlight-details]');

  function setPanelOpen(open) {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    toggleLabel.textContent = open ? 'Hide highlights' : 'Show highlights';
  }
  toggle.addEventListener('click', () => {
    panelCollapsedByReviewer = !panel.hidden;
    setPanelOpen(!panelCollapsedByReviewer);
    if (!panel.hidden && scrollWithinTable) scrollToRow(rows.get(selectedId));
  });

  function syncEditing() {
    list.querySelectorAll('[data-highlight-edit]').forEach(control => {
      control.disabled = !editable();
    });
  }

  function scrollToRow(row) {
    if (!row) return;
    if (!scrollWithinTable) {
      row.scrollIntoView({block: 'nearest'});
      return;
    }
    const viewportBounds = viewport.getBoundingClientRect();
    const rowBounds = row.getBoundingClientRect();
    if (rowBounds.top < viewportBounds.top) viewport.scrollTop += rowBounds.top - viewportBounds.top;
    else if (rowBounds.bottom > viewportBounds.bottom) viewport.scrollTop += rowBounds.bottom - viewportBounds.bottom;
  }

  function showHighlight(id, scroll = false) {
    rows.get(selectedId)?.classList.remove('selected');
    selectedId = id;
    const row = rows.get(id);
    row?.classList.add('selected');
    if (panelCollapsedByReviewer) return;
    setPanelOpen(true);
    if (scroll) scrollToRow(row);
  }

  function bindRemoval(control, highlight) {
    if (!control) return;
    control.hidden = readOnly();
    control.addEventListener('click', () => {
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

  function renderCounterpart(container, highlight) {
    if (!canHaveCounterpart(highlight)) return;
    const counterpart = counterpartFor(highlights, highlight);
    if (counterpart) {
      const caption = document.createElement('small');
      caption.textContent = 'Counterpart in ' + paneTitles[counterpart.side];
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
      const label = highlight.label === 'supported' ? 'Supported' : 'Contradictory';
      hint.textContent = 'Mark an available passage in ' + paneTitles[opposite] + ' as ' + label + '.';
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
    bindRemoval(remove, highlight);
    const canRemoveInDetails = remove && canEdit;
    actions.hidden = showNote.hidden && !canRemoveInDetails;

    function openNote(focus) {
      noteOpen = true;
      field.hidden = false;
      showNote.setAttribute('aria-expanded', 'true');
      showNote.hidden = true;
      actions.hidden = !canRemoveInDetails;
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
      side.textContent = paneTitles[highlight.side];
      side.dataset.side = highlight.side;
      const quote = row.querySelector('[data-issue-quote]');
      quote.textContent = excerpt(highlight.quote);
      quote.addEventListener('click', () => jumpTo(highlight));
      row.querySelector('[data-pair-status]').hidden = !needsCounterpart(highlight);
      bindRemoval(row.querySelector('[data-remove-highlight]'), highlight);

      const details = row.querySelector('[data-highlight-details]');
      const detailsOpen = openDetailsId === highlight.id;
      details.setAttribute('aria-expanded', String(detailsOpen));
      details.setAttribute('aria-label', 'Details for ' + paneTitles[highlight.side] + ': ' + quote.textContent);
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
    panelCollapsedByReviewer = false;
    showHighlight(highlight.id);
    render();
    detailsButton(highlight.id)?.focus();
    return true;
  }

  return {render, showHighlight, syncEditing, focusUnpaired};
}

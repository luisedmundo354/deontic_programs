import { drawConnection, passageSegments } from './passage-connections.js';
import { rangeForPassage } from '../passage-selection.js';

function renderPassages(pane, data, entries) {
  const identifiers = new Map(data.highlights.map(span => [span.highlight_id, span]));
  const elements = [];
  for (const segments of passageSegments(data.paragraphs, data.highlights)) {
    const paragraph = document.createElement('p');
    for (const segment of segments) {
      if (!segment.ids.length) {
        paragraph.append(segment.text);
        continue;
      }
      const button = document.createElement('mark');
      button.setAttribute('role', 'button');
      button.className = 'marked-passage';
      button.textContent = segment.text;
      const indices = entries.flatMap((entry, index) => segment.ids.includes(entry[pane.dataset.side]) ? [index] : []);
      button.dataset.entries = indices.join(' ');
      if (indices.length > 1) button.title = indices.length + ' annotations · select again to cycle';
      elements.push({ button, indices });
      paragraph.append(button);
    }
    pane.append(paragraph);
  }
  return { pane, elements, identifiers, text: data.paragraphs.join('') };
}

function centerPassage({ pane, text, identifiers }, identifier) {
  const highlight = identifiers.get(identifier);
  if (!highlight) return;
  const range = rangeForPassage(pane, text, { start: highlight.start_offset, end: highlight.end_offset });
  const bounds = range.getBoundingClientRect();
  pane.scrollTop += bounds.top - pane.getBoundingClientRect().top - Math.max(8, (pane.clientHeight - bounds.height) / 2);
}

export function enableAnnotationViewer(viewer) {
  const { entries, labels, panes } = JSON.parse(viewer.querySelector('#public-annotations').textContent);
  const columns = Array.from(viewer.querySelectorAll('[data-side]'));
  const rendered = columns.map(pane => renderPassages(pane, panes[pane.dataset.side], entries));
  const connector = viewer.querySelector('.passage-connector');
  const filters = viewer.querySelectorAll('[data-finding]');
  const previous = viewer.querySelector('[data-previous]');
  const next = viewer.querySelector('[data-next]');
  let selected;
  let visible;

  function redraw() {
    drawConnection(connector, columns);
  }

  function selectEntry(index) {
    selected = index;
    const entry = entries[index];
    viewer.dataset.label = entry.label;
    viewer.dataset.entry = entry.identifier;
    const position = visible.indexOf(index) + 1;
    viewer.querySelector('[data-position]').textContent =
      labels[entry.label] + ' · ' + position + ' / ' + visible.length;
    for (const column of rendered) {
      for (const { button, indices } of column.elements) {
        const active = indices.includes(index);
        const available = indices.filter(candidate => visible.includes(candidate));
        button.tabIndex = available.length ? 0 : -1;
        button.setAttribute('aria-disabled', String(!available.length));
        button.classList.toggle('current-passage', active);
        button.dataset.label = entries[active ? index : available[0] ?? indices[0]].label;
        button.setAttribute('aria-pressed', String(active));
        button.setAttribute('aria-label', labels[button.dataset.label] + ' · ' + button.textContent);
      }
      centerPassage(column, entry[column.pane.dataset.side]);
    }
    redraw();
  }

  function filterBy(label) {
    visible = entries.flatMap((entry, index) => label === 'all' || entry.label === label ? [index] : []);
    for (const button of filters) button.setAttribute('aria-pressed', String(button.dataset.finding === label));
    previous.disabled = next.disabled = visible.length === 1;
    selectEntry(visible[0]);
  }

  for (const button of filters) button.addEventListener('click', () => filterBy(button.dataset.finding));
  for (const { pane, elements } of rendered) {
    pane.addEventListener('scroll', redraw, { passive: true });
    for (const { button, indices } of elements) {
      button.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          button.click();
        }
      });
      button.addEventListener('click', () => {
        const choices = indices.filter(index => visible.includes(index));
        if (!choices.length) return;
        selectEntry(choices[(choices.indexOf(selected) + 1) % choices.length]);
      });
    }
  }
  previous.addEventListener('click', () => selectEntry(visible.at(visible.indexOf(selected) - 1)));
  next.addEventListener('click', () => selectEntry(visible[(visible.indexOf(selected) + 1) % visible.length]));
  new ResizeObserver(() => selectEntry(selected)).observe(viewer.querySelector('.passage-columns'));
  filterBy('all');
  const linkedIndex = entries.findIndex(entry => location.hash === '#annotation-' + entry.identifier);
  if (linkedIndex >= 0) {
    selectEntry(linkedIndex);
    viewer.scrollIntoView({ block: 'nearest' });
  }
}

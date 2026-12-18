import { toUTF16 } from '../offsets.js';

// Split text at every boundary. A segment can belong to multiple distinct links.
export function passageSegments(paragraphs, highlights) {
  const text = paragraphs.join('');
  const spans = highlights.map(highlight => ({
    id: highlight.highlight_id,
    start: toUTF16(text, highlight.start_offset),
    end: toUTF16(text, highlight.end_offset)
  }));
  let offset = 0;
  return paragraphs.map(paragraph => {
    const start = offset;
    offset += paragraph.length;
    const cuts = new Set([start, offset]);
    for (const span of spans) {
      if (span.start > start && span.start < offset) cuts.add(span.start);
      if (span.end > start && span.end < offset) cuts.add(span.end);
    }
    const positions = [...cuts].sort((a, b) => a - b);
    return positions.slice(1).map((end, index) => {
      const beginning = positions[index];
      const covering = spans.filter(span => span.start <= beginning && span.end >= end);
      return { text: text.slice(beginning, end), ids: covering.map(span => span.id) };
    });
  });
}

export function drawConnection(connector, panes) {
  const bounds = connector.getBoundingClientRect();
  if (!bounds.width) return;
  const path = connector.querySelector('path');
  const positions = panes.map(pane => {
    const viewport = pane.getBoundingClientRect();
    const active = Array.from(pane.querySelectorAll('.current-passage'));
    const lines = active.flatMap(element => Array.from(element.getClientRects()))
      .filter(line => line.bottom > viewport.top && line.top < viewport.bottom);
    if (!lines.length) return null;
    return (lines[0].top + lines.at(-1).bottom) / 2 - bounds.top;
  });
  if (positions.includes(null)) {
    path.removeAttribute('d');
    return;
  }
  const [start, end] = positions;
  const middle = bounds.width / 2;
  path.setAttribute('d', 'M0 ' + start + ' C' + middle + ' ' + start + ' ' + middle + ' ' + end + ' ' + bounds.width + ' ' + end);
}

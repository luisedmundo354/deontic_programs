import { toCodePoints, toUTF16 } from './offsets.js';

const paneSides = ['source', 'representation'];

export function rangeForPassage(pane, text, passage) {
  const start = toUTF16(text, passage.start);
  const end = toUTF16(text, passage.end);
  const range = document.createRange();
  const reader = document.createTreeWalker(pane, NodeFilter.SHOW_TEXT);
  let offset = 0;
  let foundStart = false;
  for (let node = reader.nextNode(); node; node = reader.nextNode()) {
    const nextOffset = offset + node.length;
    if (!foundStart && start < nextOffset) {
      range.setStart(node, start - offset);
      foundStart = true;
    }
    if (foundStart && end <= nextOffset) {
      range.setEnd(node, end - offset);
      return range;
    }
    offset = nextOffset;
  }
  return null;
}

export function scrollToPassage(pane, range) {
  const viewport = pane.closest('.text-scroll') ?? pane;
  pane.focus({preventScroll: true});
  viewport.scrollIntoView({block: 'nearest'});
  const firstLine = range.getClientRects()[0];
  if (firstLine) viewport.scrollTop += firstLine.top - viewport.getBoundingClientRect().top - 32;
}

export function createPassageSelection(texts, onChange) {
  const panes = Object.fromEntries(paneSides.map(side => [side, document.getElementById(side + '-text')]));
  let current = null;

  function setSelection(passage) {
    if (current?.side !== passage?.side || current?.start !== passage?.start || current?.end !== passage?.end) {
      current = passage;
      onChange();
    }
    return current;
  }

  function capture() {
    const selection = document.getSelection();
    if (!selection?.rangeCount || selection.isCollapsed) {
      // Focusing an action can collapse the native selection before its click.
      const actionFocused = document.activeElement?.matches('#find-evidence, .annotation-toolbar button');
      return actionFocused ? current : setSelection(null);
    }
    const range = selection.getRangeAt(0);
    const side = paneSides.find(candidate => (
      panes[candidate].contains(range.startContainer) && panes[candidate].contains(range.endContainer)
    ));
    const quote = range.toString();
    if (!side || !quote.trim()) return setSelection(null);
    const text = texts[side];
    const prefix = document.createRange();
    prefix.selectNodeContents(panes[side]);
    prefix.setEnd(range.startContainer, range.startOffset);
    const start = prefix.toString().length;
    const end = start + quote.length;
    if (text.slice(start, end) !== quote) return setSelection(null);
    return setSelection({side, start: toCodePoints(text, start), end: toCodePoints(text, end), quote});
  }

  for (const pane of Object.values(panes)) {
    pane.addEventListener('pointerdown', () => setSelection(null));
  }
  document.addEventListener('selectionchange', capture);
  document.addEventListener('focusin', capture);

  return {
    get current() { return current; },
    capture,
    selectHighlight({side, start, end, quote}) {
      const pane = panes[side];
      const range = rangeForPassage(pane, texts[side], {start, end});
      if (!range) return;
      scrollToPassage(pane, range);
      const selection = document.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      setSelection({side, start, end, quote});
    }
  };
}

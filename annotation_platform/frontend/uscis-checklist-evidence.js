import { toCodePoints, toUTF16 } from './offsets.js';

export function selectedPassage(narrative, selectionStart, selectionEnd) {
  const selection = narrative.slice(selectionStart, selectionEnd);
  const trimmedSelection = selection.trim();
  if (!trimmedSelection) return null;
  const startOffset = selectionStart + selection.length - selection.trimStart().length;
  return {
    start_offset: toCodePoints(narrative, startOffset),
    end_offset: toCodePoints(narrative, startOffset + trimmedSelection.length)
  };
}

export function evidencePicker(row, narrative, passageTemplate, passages, changed) {
  const passageList = row.querySelector('[data-passages]');
  const selectionMessage = row.querySelector('[data-selection-message]');

  function showSelectionMessage(message) {
    selectionMessage.textContent = message;
    selectionMessage.hidden = !message;
  }

  function renderPassages() {
    passageList.replaceChildren(...passages.map((passage, index) => {
      const item = passageTemplate.content.firstElementChild.cloneNode(true);
      const startIndex = toUTF16(narrative.value, passage.start_offset);
      const endIndex = toUTF16(narrative.value, passage.end_offset);
      const jump = item.querySelector('[data-jump-to-passage]');
      jump.textContent = narrative.value.slice(startIndex, endIndex);
      jump.addEventListener('click', () => {
        narrative.focus();
        narrative.setSelectionRange(startIndex, endIndex);
      });
      item.querySelector('[data-remove-passage]').addEventListener('click', () => {
        passages.splice(index, 1);
        renderPassages();
        showSelectionMessage('');
        changed();
      });
      return item;
    }));
    passageList.hidden = passages.length === 0;
  }

  row.querySelector('[data-add-passage]').addEventListener('click', () => {
    const passage = selectedPassage(narrative.value, narrative.selectionStart, narrative.selectionEnd);
    if (!passage) {
      showSelectionMessage('Select a passage in the narrative first.');
      narrative.focus();
      return;
    }
    if (passages.some(saved => saved.start_offset === passage.start_offset && saved.end_offset === passage.end_offset)) {
      showSelectionMessage('This passage is already attached.');
      return;
    }
    passages.push(passage);
    renderPassages();
    showSelectionMessage('');
    changed();
  });
  renderPassages();
}

import { createTextAnnotator } from '@recogito/text-annotator';
import { toUTF16 } from './offsets.js';
import { rangeForPassage, scrollToPassage } from './passage-selection.js';

const colors = {
  missing: '#bae7de',
  unsupported: '#d8c9ef',
  incorrect: '#ffdfaa',
  contradictory: '#efb6bb',
  supported: '#bbdfb5'
};

export function annotatePane(side, text, {editable = false, activeLabel} = {}) {
  const element = document.getElementById(side + '-text');
  if (element.textContent !== text) element.textContent = text;
  return createTextAnnotator(element, {
    annotatingEnabled: editable,
    selectionMode: 'shortest',
    allowModifierSelect: false,
    style: annotation => ({
      fill: colors[annotation.bodies.find(body => body.purpose === 'tagging')?.value ?? activeLabel?.()],
      fillOpacity: 0.65
    })
  });
}

export function jumpToHighlight(annotator, issue, text) {
  if (annotator.element.closest('.text-scroll')) {
    const range = rangeForPassage(annotator.element, text, issue);
    if (range) scrollToPassage(annotator.element, range);
    return;
  }
  annotator.element.focus({preventScroll: true});
  annotator.element.scrollIntoView({block: 'nearest'});
  annotator.scrollIntoView(issue.id, annotator.element);
}

export function annotationFor(issue, text) {
  return {
    id: issue.id,
    bodies: [{
      id: issue.id + '-label', annotation: issue.id,
      purpose: 'tagging', value: issue.label
    }],
    target: {annotation: issue.id, selector: [{
      quote: issue.quote,
      start: toUTF16(text, issue.start),
      end: toUTF16(text, issue.end)
    }]}
  };
}

export function startInspection(boot) {
  const annotators = {};
  const issues = new Map(boot.issues.map(issue => [issue.id, issue]));
  const rows = new Map([...document.querySelectorAll('[data-issue-id]')]
    .map(row => [row.dataset.issueId, row]));
  for (const side of ['source', 'representation']) {
    const annotator = annotatePane(side, boot[side]);
    annotators[side] = annotator;
    annotator.setAnnotations(
      boot.issues.filter(issue => issue.side === side).map(issue => annotationFor(issue, boot[side]))
    );
    annotator.on('clickAnnotation', annotation => {
      for (const [id, row] of rows) row.classList.toggle('selected', id === annotation.id);
      rows.get(annotation.id)?.scrollIntoView({block: 'nearest'});
    });
  }
  document.querySelectorAll('[data-inspection-jump]').forEach(control => {
    const issue = issues.get(control.dataset.inspectionJump);
    control.addEventListener('click', () => jumpToHighlight(annotators[issue.side], issue, boot[issue.side]));
  });
  document.querySelectorAll('[data-inspection-details]').forEach(control => {
    const details = document.getElementById(control.getAttribute('aria-controls'));
    control.addEventListener('click', () => {
      details.hidden = !details.hidden;
      control.setAttribute('aria-expanded', String(!details.hidden));
    });
  });
}

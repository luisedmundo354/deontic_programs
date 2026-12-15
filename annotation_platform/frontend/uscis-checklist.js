import { explicitEditor } from './explicit-save.js';
import { evidencePicker } from './uscis-checklist-evidence.js';
import { evaluateChecklist } from './uscis-checklist-rules.js';

const boot = JSON.parse(document.getElementById('uscis-checklist-data').textContent);
const form = document.getElementById('uscis-checklist-form');
const narrative = document.getElementById('checklist-narrative');
const passageTemplate = document.getElementById('checklist-passage-template');
const comparison = document.querySelector('[data-checklist-comparison]');
const editor = explicitEditor(form);
let revision = boot.revision;

const evidenceRows = Array.from(form.querySelectorAll('[data-evidence-element]'), row => ({
  row,
  elementId: row.dataset.evidenceElement,
  supported: row.querySelector('[data-mark-supported]'),
  otherStatus: row.querySelector('[data-other-status]'),
  rationale: row.querySelector('[data-rationale]'),
  passages: boot.element_reviews[row.dataset.evidenceElement]?.passages ?? []
}));

function evidenceStatus(evidenceRow) {
  return evidenceRow.supported.checked ? 'supported' : evidenceRow.otherStatus.value;
}

function currentReviews() {
  return Object.fromEntries(evidenceRows.flatMap(evidenceRow => {
    const status = evidenceStatus(evidenceRow);
    const rationale = evidenceRow.rationale.value;
    const passages = evidenceRow.passages;
    if (status === 'pending' && !rationale.trim() && !passages.length) return [];
    return [[evidenceRow.elementId, {status, passages, rationale}]];
  }));
}

function renderChecklistFindings() {
  const evidenceStatuses = Object.fromEntries(evidenceRows.map(row => [row.elementId, evidenceStatus(row)]));
  const findings = evaluateChecklist(evidenceStatuses, boot.conclusions, boot.outcome_elements);
  for (const badge of form.querySelectorAll('[data-status-element], [data-status-route]')) {
    const status = badge.dataset.statusElement
      ? findings.elementStatuses[badge.dataset.statusElement]
      : findings.routeStatuses[badge.dataset.statusRoute];
    badge.dataset.checklistStatus = status;
    badge.textContent = boot.status_labels[status];
  }
  for (const group of form.querySelectorAll('[data-checklist-group]')) {
    const groupElements = Array.from(group.querySelectorAll('[data-evidence-element]'));
    const complete = groupElements.filter(row => evidenceStatuses[row.dataset.evidenceElement] !== 'pending').length;
    group.querySelector('[data-group-progress]').textContent = `${complete} of ${groupElements.length}`;
  }
  const dispositions = findings.supportedDispositions;
  const resultPending = Object.values(boot.outcome_elements)
    .some(elementId => findings.elementStatuses[elementId] === 'pending');
  const summary = form.querySelector('[data-checklist-disposition]');
  if (dispositions.length) {
    summary.textContent = dispositions.map(label => label[0].toUpperCase() + label.slice(1)).join(', ');
  } else {
    summary.textContent = resultPending ? 'Pending' : 'Unresolved';
  }
}

function judgmentChanged() {
  editor.changed();
  renderChecklistFindings();
}

for (const evidenceRow of evidenceRows) {
  evidenceRow.supported.addEventListener('change', () => {
    if (evidenceRow.supported.checked) evidenceRow.otherStatus.value = 'pending';
    judgmentChanged();
  });
  evidenceRow.otherStatus.addEventListener('change', () => {
    if (evidenceRow.otherStatus.value !== 'pending') evidenceRow.supported.checked = false;
    judgmentChanged();
  });
  evidenceRow.rationale.addEventListener('input', editor.changed);
  evidencePicker(evidenceRow.row, narrative, passageTemplate, evidenceRow.passages, editor.changed);
}

function revealPrerequisite(hash) {
  const element = document.getElementById(hash.slice(1));
  const group = element?.closest('[data-checklist-group]');
  if (group) group.open = true;
  if (group) element.scrollIntoView();
}

form.addEventListener('click', event => {
  const prerequisite = event.target.closest('[data-prerequisite]');
  if (prerequisite) revealPrerequisite(prerequisite.hash);
});
window.addEventListener('hashchange', () => revealPrerequisite(window.location.hash));

form.addEventListener('submit', event => {
  event.preventDefault();
  const elementReviews = currentReviews();
  const draft = JSON.stringify(elementReviews);
  editor.save(boot.save_url, {revision, content_hash: boot.content_hash, element_reviews: elementReviews}, saved => {
    revision = saved.revision;
    comparison.hidden = Object.keys(saved.element_reviews).length === 0;
    return JSON.stringify(currentReviews()) === draft;
  });
});

renderChecklistFindings();
revealPrerequisite(window.location.hash);

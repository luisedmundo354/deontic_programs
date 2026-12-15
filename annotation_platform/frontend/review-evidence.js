import { toUTF16 } from './offsets.js';
import { rangeForPassage, scrollToPassage } from './passage-selection.js';

const percent = new Intl.NumberFormat(undefined, {style: 'percent', maximumFractionDigits: 1});

function preview(text) {
  const characters = Array.from(text.replace(/\s+/g, ' ').trim());
  return characters.length > 170 ? characters.slice(0, 170).join('') + '…' : characters.join('');
}

export function startEvidenceSearch(boot, csrf, passageSelection) {
  const element = id => document.getElementById(id);
  const results = element('evidence-results');
  const status = element('evidence-status');
  const matchList = element('evidence-matches');
  const matchRows = element('evidence-rows');
  const sort = element('evidence-sort');
  let latestQuery = null;
  let queuedQuery = null;
  let running = false;
  let displayedResults = null;

  function renderMatches() {
    if (!displayedResults) return;
    const {targetSide, blocks} = displayedResults;
    const pane = element(targetSide + '-text');
    const text = boot[targetSide];
    const rows = [...blocks].sort((first, second) => (
      sort.value === 'document' ? first.start - second.start
        : second.scores[sort.value] - first.scores[sort.value] || first.start - second.start
    )).map(block => {
      const row = document.createElement('tr');
      const jump = document.createElement('button');
      jump.type = 'button';
      jump.className = 'btn evidence-passage';
      jump.dataset.variant = 'link';
      jump.textContent = preview(text.slice(toUTF16(text, block.start), toUTF16(text, block.end)));
      jump.addEventListener('click', () => {
        const range = rangeForPassage(pane, text, block);
        if (!range) return;
        if (CSS.highlights) CSS.highlights.set('evidence-match', new Highlight(range));
        scrollToPassage(pane, range);
      });
      row.insertCell().append(jump);
      for (const label of ['support', 'contradiction', 'neutral']) {
        row.insertCell().textContent = percent.format(block.scores[label]);
      }
      return row;
    });
    matchRows.replaceChildren(...rows);
  }

  async function scoreQuery(query) {
    const {side, start, end, targetSide} = query;
    let cursor = 0;
    const blocks = [];
    do {
      const response = await fetch(boot.evidence_url, {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-CSRFToken': csrf},
        body: JSON.stringify({side, start, end, content_hash: boot.review.content_hash, cursor})
      });
      const page = await response.json().catch(() => ({}));
      if (latestQuery !== query) return;
      if (!response.ok) throw new Error(page.message || 'Could not score this passage. Try again.');
      if (page.candidate_side !== targetSide) throw new Error('Could not read matches for the opposite pane. Try again.');
      blocks.push(...page.blocks);
      cursor = page.next_cursor;
      status.textContent = blocks.length + ' of ' + page.total + ' passages scored';
    } while (cursor !== null);
    displayedResults = {targetSide, blocks};
    renderMatches();
    matchList.hidden = false;
  }

  async function runQueuedSearches() {
    if (running) return;
    running = true;
    try {
      // Let the in-flight batch finish before sending a replacement to the scorer.
      while (queuedQuery) {
        const query = queuedQuery;
        queuedQuery = null;
        try {
          await scoreQuery(query);
        } catch (error) {
          if (latestQuery === query) status.textContent = error.message;
        }
      }
    } finally {
      running = false;
    }
  }

  sort.addEventListener('change', renderMatches);
  element('find-evidence').addEventListener('click', () => {
    const passage = passageSelection.capture();
    if (!passage) return;
    const targetSide = passage.side === 'source' ? 'representation' : 'source';
    latestQuery = {...passage, targetSide};
    queuedQuery = latestQuery;
    displayedResults = null;
    matchRows.replaceChildren();
    CSS.highlights?.delete('evidence-match');
    results.hidden = false;
    results.open = true;
    matchList.hidden = true;
    status.textContent = 'Scoring passages…';
    element('evidence-target').textContent = 'Matches in ' + boot.pane_titles[targetSide];
    element('evidence-query').textContent = boot.pane_titles[passage.side] + ' — ' + preview(passage.quote);
    runQueuedSearches();
  });
}

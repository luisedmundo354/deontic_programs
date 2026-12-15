export function canHaveCounterpart(highlight) {
  return highlight.label === 'contradictory' || highlight.label === 'supported';
}

export function counterpartFor(highlights, highlight) {
  if (!canHaveCounterpart(highlight) || !highlight.link_group) return null;
  return highlights.find(candidate =>
    candidate.label === highlight.label &&
    candidate.side !== highlight.side &&
    candidate.link_group === highlight.link_group
  ) ?? null;
}

function canPair(highlight, candidate) {
  return needsCounterpart(highlight) &&
    candidate.label === highlight.label && !candidate.link_group &&
    highlight.side !== candidate.side;
}

export function availableCounterparts(highlights, highlight) {
  return highlights.filter(candidate => canPair(highlight, candidate));
}

export function linkCounterpart(highlights, highlight, counterpartId) {
  const counterpart = highlights.find(candidate => candidate.id === counterpartId);
  if (!counterpart || !canPair(highlight, counterpart)) return false;
  const group = crypto.randomUUID();
  highlight.link_group = group;
  counterpart.link_group = group;
  return true;
}

export function unlinkCounterpart(highlights, highlight) {
  const counterpart = counterpartFor(highlights, highlight);
  highlight.link_group = null;
  if (counterpart) counterpart.link_group = null;
}

export function removeHighlight(highlights, highlight) {
  const index = highlights.indexOf(highlight);
  if (index < 0) return;
  unlinkCounterpart(highlights, highlight);
  highlights.splice(index, 1);
}

export function needsCounterpart(highlight) {
  return canHaveCounterpart(highlight) && !highlight.link_group;
}

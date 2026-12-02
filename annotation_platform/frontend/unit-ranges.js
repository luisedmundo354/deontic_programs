// All persisted indices count Unicode code points; boundaries never use UTF-16.
export function readUnitRange(slot, active, startText, endText, source) {
  if (!active) return {slot, active: false, start: null, end: null};
  if (!/^\d+$/.test(startText) || !/^\d+$/.test(endText)) {
    throw new Error('Enter a whole start and end index.');
  }
  const start = Number(startText);
  const end = Number(endText);
  const points = Array.from(source);
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end)
      || start < 0 || end <= start || end > points.length
      || !points.slice(start, end).join('').trim()) {
    throw new Error(`Choose a nonempty range inside 0–${points.length}.`);
  }
  return {slot, active: true, start, end};
}

export function sliceUnit(source, range) {
  return range.active ? Array.from(source).slice(range.start, range.end).join('') : '';
}

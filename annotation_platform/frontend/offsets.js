export function toCodePoints(text, utf16) {
  if (!Number.isInteger(utf16) || utf16 < 0 || utf16 > text.length) throw new Error('Invalid browser offset');
  const index = Array.from(text.slice(0, utf16)).length;
  if (toUTF16(text, index) !== utf16) throw new Error('A selection splits a Unicode character');
  return index;
}
export function toUTF16(text, codePoints) {
  const points = Array.from(text);
  if (!Number.isInteger(codePoints) || codePoints < 0 || codePoints > points.length) throw new Error('Invalid stored offset');
  return points.slice(0, codePoints).join('').length;
}

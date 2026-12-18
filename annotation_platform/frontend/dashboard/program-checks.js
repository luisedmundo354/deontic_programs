export async function verifySource(caseIdentifier, sourceBytes, checksums) {
  if (!Object.hasOwn(checksums, caseIdentifier)) throw new Error('Unknown published case.');
  if (sourceBytes.byteLength > 8192) throw new Error('Program exceeds 8 KiB.');
  const source = new TextDecoder('utf-8', { fatal: true }).decode(sourceBytes);
  if (source.split(/\r\n?|\n/).length - Number(/[\r\n]$/.test(source)) > 128) throw new Error('Program exceeds 128 lines.');
  const digest = await crypto.subtle.digest('SHA-256', sourceBytes);
  const actual = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
  if (actual !== checksums[caseIdentifier]) throw new Error('Program differs from the published release.');
  return source;
}

export function runDecision(prolog) {
  const query = goal => prolog.query(goal).once();
  const decision = query('decision(Result).');
  if (!decision.success || !['Accepted', 'Dismissed', 'Remanded'].includes(decision.Result)) {
    throw new Error('The program did not return a disposition.');
  }
  // Repeat only the checks reached by the shared decision/1 definition.
  const remand = query('remand_required.').success;
  const eligibility = remand ? null : query('eligibility_met.').success;
  if ((remand ? 'Remanded' : eligibility ? 'Accepted' : 'Dismissed') !== decision.Result) {
    throw new Error('Decision and predicate checks disagree.');
  }
  return { result: decision.Result, remand, eligibility };
}

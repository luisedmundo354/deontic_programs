import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import { runDecision, verifySource } from './dashboard/program-checks.js';

function bytes(source) {
  return new TextEncoder().encode(source);
}

test('only exact, known release program bytes are accepted', async () => {
  const program = 'decision(accepted).\n';
  const checksums = { uscis_test: createHash('sha256').update(program).digest('hex') };
  assert.equal(await verifySource('uscis_test', bytes(program), checksums), program);
  await assert.rejects(verifySource('other', bytes(program), checksums), /Unknown/);
  await assert.rejects(verifySource('uscis_test', bytes(program + ' '), checksums), /differs/);
  await assert.rejects(verifySource('uscis_test', bytes('a'.repeat(8193)), checksums), /8 KiB/);
  await assert.rejects(verifySource('uscis_test', bytes(program.repeat(129)), checksums), /128 lines/);
  await assert.rejects(verifySource('uscis_test', bytes(program + '\n'.repeat(128)), checksums), /128 lines/);
});

for (const [result, remand, eligibility] of [
  ['Accepted', false, true], ['Dismissed', false, false], ['Remanded', true, null]
]) {
  test(result + ' checks only the decision conditions reached', () => {
    const calls = [];
    const prolog = {
      query(goal) {
        calls.push(goal);
        return { once() {
          if (goal === 'decision(Result).') return { success: true, Result: result };
          return { success: goal === 'remand_required.' ? remand : eligibility };
        } };
      }
    };
    assert.deepEqual(runDecision(prolog), { result, remand, eligibility });
    assert.equal(calls.includes('eligibility_met.'), !remand);
  });
}

test('unavailable decision is not silently marked as a dismissal', () => {
  assert.throws(() => runDecision({ query: () => ({ once: () => ({ success: false }) }) }),
                /did not return/);
});

'use strict';
const assert = require('node:assert/strict');
const changedEntryProgrammeIds = new Set(Object.keys(require('../../data/research/programme-entry-sources-20261201.json')));
const cityuAdmissionsSources = new Set(['cityu-rpg-steps-20261201','cityu-rpg-entrance-20261201','cityu-rpg-apply-fee-20261201','cityu-rpg-fees-20261201']);
function priorProgrammeShape(programme) {
  const copy = structuredClone(programme);
  if (changedEntryProgrammeIds.has(copy.id)) delete copy.entryUrl;
  if (copy.universityId === 'cityu') {
    copy.sourceIds = copy.sourceIds.filter(id => !cityuAdmissionsSources.has(id));
    copy.requirements = (copy.requirements || []).filter(item => !item.sourceIds?.some(id => cityuAdmissionsSources.has(id)));
    copy.finances = (copy.finances || []).filter(item => !item.id.endsWith('-application-fee-reference-2026-27') && !item.id.endsWith('-tuition-reference-2026-27'));
    if (!copy.requirements.length) delete copy.requirements;
    if (!copy.finances.length) delete copy.finances;
  }
  return copy;
}
function assertProgrammeHistory(actual, expected, message) { assert.deepEqual(priorProgrammeShape(actual), expected, message); }
function assertProgrammeListHistory(actual, expected) { assert.deepEqual(actual.map(priorProgrammeShape), expected); }
module.exports = { assertProgrammeHistory, assertProgrammeListHistory, priorProgrammeShape };

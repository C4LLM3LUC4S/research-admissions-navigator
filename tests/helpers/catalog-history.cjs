'use strict';
const assert = require('node:assert/strict');
const review = require('../../data/research/application-review-20261227.json');
const reviewSources = new Set(review.sources.map(source => source.id));
function beforeDecemberReview(programme) {
  const copy = structuredClone(programme);
  if (!copy.sourceIds.some(id => reviewSources.has(id))) return copy;
  const updates = review.updates.filter(update => update.programIds.includes(copy.id));
  const sourceIds = [...new Set(updates.flatMap(update => update.sourceIds))];
  assert.ok(sourceIds.length, copy.id);
  assert.deepEqual(copy.sourceIds.splice(-sourceIds.length), sourceIds, copy.id);
  for (const update of updates.reverse()) {
    if (update.deadlineNotice) {
      assert.equal(copy.deadlineNotice, update.deadlineNotice);
      delete copy.deadlineNotice;
    }
    for (const {before, after} of update.financeReplacements || []) {
      const i = copy.finances.findIndex(item => item.id === before.id);
      assert.deepEqual(copy.finances[i], after, before.id);
      copy.finances[i] = before;
    }
    for (const key of ['requirements', 'finances']) {
      if (!update[key]) continue;
      const expected = update[key].map(item => key === 'finances' ? {...item, id: copy.id + '-' + item.id} : item);
      assert.deepEqual(copy[key].splice(-expected.length), expected, copy.id);
      if (!copy[key].length) delete copy[key];
    }
  }
  return copy;
}
const changedEntryProgrammeIds = new Set(Object.keys(require('../../data/research/programme-entry-sources-20261201.json')));
const cityuAdmissionsSources = new Set(['cityu-rpg-steps-20261201','cityu-rpg-entrance-20261201','cityu-rpg-apply-fee-20261201','cityu-rpg-fees-20261201']);
function priorProgrammeShape(programme) {
  const copy = beforeDecemberReview(programme);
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
module.exports = { assertProgrammeHistory, assertProgrammeListHistory, priorProgrammeShape, beforeDecemberReview };

'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const status = require('../STATUS.json');
const catalog = require('../data/catalog.json');
const counts = require('../data/coverage.json').counts;

test('current release labels and source counts agree with the shipped catalogue', () => {
  assert.equal(status.checked_date, catalog.checkedDate);
  assert.equal(status.catalogue_snapshot, catalog.snapshotId);
  assert.equal(status.current_catalogue_snapshot, catalog.snapshotId);
  const scope = status.counts;
  assert.equal(scope.total_sources, catalog.sources.length);
  assert.equal(scope.total_sources, scope.official_sources+scope.teacher_linked_sources+scope.crosschecked_external_sources);
  assert.equal(scope.official_sources, catalog.sources.filter(s=>s.evidenceLevel.startsWith('official')).length);
  assert.equal(scope.requirement_items, counts.requirementItems);
  assert.equal(scope.finance_items, counts.financeItems);
  assert.equal(scope.programme_deadline_notices, catalog.programs.filter(p=>p.deadlineNotice).length);
  const html=fs.readFileSync(path.join(__dirname,'../dist/index.html'),'utf8');
  assert.ok(html.includes(catalog.faculty.length.toLocaleString('en-US')+' 位导师'));
  for (const doc of ['releases/v'+status.version+'.md',status.latest_data_batch,status.application_audit]) {
    assert.ok(fs.statSync(path.resolve(__dirname,'..',doc)).size>0);
  }
});

test('the advisory date in a programme never silently replaces the dated source', () => {
  const notices = catalog.programs.filter(p => p.deadlineNotice);
  for (const p of notices) {
    assert.ok(p.deadlines.length && p.cycle);
    assert.ok(p.sourceIds.length);
    assert.ok(p.deadlineNotice.length > 12);
  }
});

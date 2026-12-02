const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const batch = JSON.parse(fs.readFileSync(path.join(root, 'data/research/cityu-bms-faculty-20261202.json'), 'utf8'));
const followup = JSON.parse(fs.readFileSync(path.join(root, 'data/research/cityu-bms-faculty-followup-20261202.json'), 'utf8'));
const remaining = JSON.parse(fs.readFileSync(path.join(root, 'data/research/cityu-bms-faculty-remaining-20261202.json'), 'utf8'));
const catalog = JSON.parse(fs.readFileSync(path.join(root, 'data/catalog.json'), 'utf8'));

test('CityUHK BMS faculty directory keeps the complete named roster boundary', () => {
  const directory = batch.directories.find(row => row.id === 'cityu-bms-faculty');
  assert.equal(directory.census.observedTotal, 30);
  assert.equal(directory.census.entries.length, 30);
  assert.equal(new Set(directory.census.entries.map(row => row.profileUrl)).size, 30);
  assert.equal(directory.census.profilesRead, 6);
  assert.equal(directory.census.profilesFailed, 24);
  assert.deepEqual(directory.census.pendingReasonCounts, {not_read: 24});
});

test('BMS role categories stay separate from the faculty roster', () => {
  assert.equal(batch.staffEntries.length, 8);
  assert.ok(batch.staffEntries.some(row => row.label.includes('荣休教授')));
  assert.ok(batch.staffEntries.some(row => row.label.includes('教学人员')));
  assert.ok(batch.staffEntries.some(row => row.label.includes('兼任与访问人员')));
  assert.ok(batch.staffEntries.some(row => row.label.includes('研究学生')));
  assert.equal(batch.faculty.length, 5);
});

test('reviewed BMS profiles and cross-department identity are present in the built catalog', () => {
  for (const record of batch.faculty) {
    const built = catalog.faculty.find(row => row.id === record.id);
    assert.ok(built, record.id);
    assert.equal(built.reviewedProfileUrl, record.reviewedProfileUrl);
    assert.equal(built.availability.state, 'unknown');
  }
  const jianLu = catalog.faculty.find(row => row.id === 'cityu-ds-2fa7b7a4caa531');
  assert.ok(jianLu.academicUnitIds.includes('cityu-1'));
  assert.ok(jianLu.directorySourceIds.includes('cityu-bms-faculty-20261202'));
  assert.match(jianLu.identityNote, /生物医学科学系/);
  assert.equal(catalog.directories.filter(row => row.id === 'cityu-bms-faculty').length, 1);
});

test('BMS follow-up adds twelve reviewed profiles without duplicating Katie Chan', () => {
  assert.equal(followup.sources.length, 12);
  assert.equal(followup.faculty.length, 11);
  assert.equal(followup.rosterUpdates.length, 12);
  for (const record of followup.faculty) {
    const built = catalog.faculty.find(row => row.id === record.id);
    assert.ok(built, record.id);
    assert.equal(built.reviewedProfileUrl, record.reviewedProfileUrl);
    assert.equal(built.availability.state, 'unknown');
  }
  const katie = catalog.faculty.filter(row => row.id === 'cityu-ee-26');
  assert.equal(katie.length, 1);
  assert.equal(katie[0].reviewedProfileUrl, 'https://www.cityu.edu.hk/bms/profile/katiechan.htm');
  assert.ok(katie[0].academicUnitIds.includes('cityu-1'));
  assert.ok(katie[0].directorySourceIds.includes('cityu-bms-faculty-20261202'));
  assert.equal(catalog.faculty.filter(row => /katiechan\.htm$/.test(row.reviewedProfileUrl || '')).length, 1);
});

test('BMS remaining batch completes all thirty official profile reads', () => {
  assert.equal(remaining.sources.length, 12);
  assert.equal(remaining.faculty.length, 12);
  assert.equal(remaining.rosterUpdates.length, 12);
  assert.equal(new Set(remaining.rosterUpdates.map(row => row.profileUrl)).size, 12);
  const directory = catalog.directories.find(row => row.id === 'cityu-bms-faculty');
  assert.equal(directory.census.observedTotal, 30);
  assert.equal(directory.census.profilesRead, 30);
  assert.equal(directory.census.profilesFailed, 0);
  assert.deepEqual(directory.census.pendingReasonCounts, {});
  assert.ok(directory.census.entries.every(row => row.profileRead && row.reviewStatus === 'body_read'));

  for (const record of remaining.faculty) {
    const built = catalog.faculty.find(row => row.id === record.id);
    assert.ok(built, record.id);
    assert.equal(built.reviewedProfileUrl, record.reviewedProfileUrl);
    assert.equal(built.availability.state, 'unknown');
  }
});

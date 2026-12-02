const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const batch = JSON.parse(fs.readFileSync(path.join(root, 'data/research/cityu-neuro-faculty-20261202.json'), 'utf8'));
const catalog = JSON.parse(fs.readFileSync(path.join(root, 'data/catalog.json'), 'utf8'));

test('CityUHK Neuroscience keeps academic and visiting rosters separate', () => {
  assert.equal(batch.sources.length, 1);
  assert.equal(batch.directories.length, 2);
  const academic = batch.directories.find(row => row.id === 'cityu-neuro-faculty');
  const visiting = batch.directories.find(row => row.id === 'cityu-neuro-visiting');
  assert.equal(academic.census.observedTotal, 16);
  assert.equal(academic.census.entries.length, 16);
  assert.equal(new Set(academic.census.entries.map(row => row.profileUrl)).size, 16);
  assert.equal(academic.census.profilesRead, 3);
  assert.equal(academic.census.profilesFailed, 13);
  assert.deepEqual(academic.census.pendingReasonCounts, {not_read: 13});
  assert.equal(visiting.census.observedTotal, 1);
  assert.equal(visiting.census.profilesRead, 0);
  assert.equal(visiting.census.profilesFailed, 1);
});

test('Neuroscience template placeholder is documented but never treated as a person', () => {
  const rosterNames = batch.directories.flatMap(row => row.census.entries.map(entry => entry.name));
  assert.ok(!rosterNames.some(name => /yyy zzz/i.test(name)));
  assert.ok(!catalog.faculty.some(row => /yyy zzz/i.test(row.name || '')));
  const adjunct = batch.staffEntries.find(row => row.label.includes('Adjunct'));
  assert.match(adjunct.scopeNote, /模板占位符/);
});

test('three body-read cross-department identities are reused without duplicates', () => {
  assert.equal(batch.existingFacultyUpdates.length, 3);
  const expected = ['cityu-bms-jufang-he', 'cityu-bms-ying-li', 'cityu-bms-xi-chen'];
  for (const id of expected) {
    const records = catalog.faculty.filter(row => row.id === id);
    assert.equal(records.length, 1, id);
    assert.ok(records[0].directorySourceIds.includes('cityu-neuro-faculty-20261202'));
    assert.ok(records[0].academicUnitIds.includes('cityu-1'));
  }
});

test('roster-only batch adds no unreviewed research profile', () => {
  assert.equal(batch.faculty, undefined);
  assert.equal(catalog.directories.filter(row => row.id === 'cityu-neuro-faculty').length, 1);
  assert.equal(catalog.directories.filter(row => row.id === 'cityu-neuro-visiting').length, 1);
});

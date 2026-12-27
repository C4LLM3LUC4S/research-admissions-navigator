'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {beforeDecemberReview} = require('./helpers/catalog-history.cjs');
const L = require('../dist/logic.js');
const catalog = require('../data/catalog.json');
const base = require('../data/snapshots/ae0327bdf580bdea658dc050754461369be5d3a353d1925224522898092c6356.json');
const review = require('../data/research/application-review-20261227.json');
const audit = require('../data/research/application-audit-20261227.json');
const programs = new Map(catalog.programs.map(p => [p.id,p]));
const currentSources = new Map(review.sources.map(source => [source.id,source]));
const matches = item => L.financeRates(item,{cycle:'2027/28'}).matched;

test('the December review preserves all a115 records except its explicitly enumerated changes', () => {
  assert.equal(audit.baseSnapshotId,base.snapshotId);
  assert.deepEqual(catalog.programs.map(beforeDecemberReview),base.programs);
  assert.deepEqual(catalog.sources.slice(0,base.sources.length),base.sources);
  assert.deepEqual(catalog.sources.slice(base.sources.length),review.sources);
  assert.equal(currentSources.size,42);
  for (const source of currentSources.values()) {
    assert.equal(source.checkedAt,audit.asOf);
    assert.ok(source.claims.length && source.scope);
    if (source.readMethod === 'web_reader') {
      assert.match(source.readReceiptSha256,/^[0-9a-f]{64}$/);
      assert.equal(source.bodySha256,undefined);
    } else {
      assert.equal(source.readMethod,'anonymous_HTTP');
      assert.match(source.bodySha256,/^[0-9a-f]{64}$/);
    }
  }
  const updated = new Set(review.updates.flatMap(update => update.programIds));
  assert.equal(updated.size,186);
  for (const [pid,p] of programs) {
    assert.equal(p.sourceIds.some(id => currentSources.has(id)),updated.has(pid),pid);
  }
  const tampered = structuredClone(programs.get('cuhk-cse-rpg'));
  tampered.requirements.at(-1).text = 'missing';
  assert.throws(() => beforeDecemberReview(tampered),assert.AssertionError);
});

test('a115 application evidence is counted by URL and does not accept empty bodies or failed reads', () => {
  const ids = new Set(base.programs.flatMap(p => audit.scope.flatMap(k => (p[k] || []).flatMap(item => item.sourceIds))));
  assert.equal(ids.size,293);
  const old = new Map(base.sources.map(s => [s.id,s]));
  assert.equal(new Set(audit.pages.map(page => page.url)).size,265);
  assert.equal(audit.pages.filter(page => page.status === 'body').length,199);
  for (const page of audit.pages) {
    for (const id of page.sourceIds) {
      assert.ok(ids.delete(id),id);
      assert.equal(old.get(id).url,page.url);
    }
    if (page.status === 'body') assert.match(page.bodySha256,/^[0-9a-f]{64}$/);
    else {
      assert.equal(page.bodySha256,undefined);
      assert.equal((page.matchedDates || []).length,0);
    }
  }
  assert.equal(ids.size,0);
  assert.equal(Object.keys(audit.watchUnits).length,4);
  for (const [id,row] of Object.entries(audit.watchUnits)) {
    const unit = catalog.academicCoverage.flatMap(s => s.units).find(u => u.id === id);
    assert.equal(unit.url,row.url);
  }
});

test('every deadline has exactly one review outcome and no historical-only date drives future reminders', () => {
  const pages = new Map(audit.pages.flatMap(page => page.sourceIds.map(id => [id,page])));
  const readers = new Map(audit.readerConfirmations.map(r => [r.programId + '/' + r.deadlineIndex,r.reviewSourceId]));
  const pending = new Set(audit.unconfirmedHistoricalDeadlines.map(r => r.programId + '/' + r.deadlineIndex));
  let total=0, direct=0, future=0, readerFuture=0;
  const stillDated = new Set();
  for (const p of catalog.programs) {
    p.deadlines.forEach((d,i) => {
      const key=p.id+'/'+i;
      const match=d.sourceIds.some(id => pages.get(id).matchedDates.includes(d.date));
      assert.equal(Number(match)+Number(readers.has(key))+Number(pending.has(key)),1,key);
      total++;
      if (match) direct++;
      if (readers.has(key)) {
        const sid=readers.get(key);
        assert.ok(p.sourceIds.includes(sid),key);
        const source=currentSources.get(sid);
        assert.equal(source.readMethod,'web_reader');
        assert.ok(source.claims.some(claim => claim.includes(d.date)),key);
      }
      if (d.date >= audit.asOf) {
        assert.equal(pending.has(key),false,key);
        future++;
        stillDated.add(p.id);
        if (readers.has(key)) readerFuture++;
      }
    });
  }
  assert.deepEqual([total,direct,readers.size,pending.size],[464,414,41,9]);
  assert.deepEqual([future,readerFuture,stillDated.size],[221,22,164]);
});

test('six CityU intake gaps stay undated and past reference costs never become confirmed 2027 amounts', () => {
  const unknown=catalog.programs.filter(p => p.cycleVerified === false);
  assert.equal(unknown.length,6);
  for (const p of unknown) {
    assert.equal(audit.unconfirmedIntakes[p.id].url,p.entryUrl);
    assert.equal(p.cycle,null);
    assert.deepEqual(p.deadlines,[]);
    assert.ok(p.requirements.length && p.finances.length);
    for (const item of p.finances) {
      assert.deepEqual(matches(item),[]);
      for (const rate of item.rates) {
        assert.equal(rate.basis,'page_reference');
        assert.equal(rate.cycle,null);
        assert.match(rate.condition,/2026\/27/);
      }
    }
  }
});

test('date conflicts retain campus and department context, without inventing a calendar day or clock', () => {
  const notices=catalog.programs.filter(p => p.deadlineNotice);
  assert.equal(notices.length,3);
  assert.match(programs.get('cuhksz-ai-rpg').deadlineNotice,/教师.*5 月 31 日.*学院.*6 月 30 日/);
  assert.match(programs.get('cuhksz-sse-med-bme-rpg').deadlineNotice,/医学院.*4 月 15 日.*理工学院.*5 月 31 日/);
  const may=programs.get('polyu-cee-rpg-may-2027');
  assert.match(may.deadlineNotice,/学系.*12 月底.*校级.*1 月 31 日/);
  assert.deepEqual(may.deadlines.map(d => d.date),['2027-01-31']);
  assert.ok(notices.every(p => p.deadlines.every(d => d.at === null)));
  const cse=programs.get('cuhk-cse-rpg');
  assert.ok(cse.requirements.some(r => /简历、最新成绩单及班级排名证明/.test(r.text)));
  assert.ok(cse.deadlines.some(d => d.date === '2027-01-12' && d.at === null));
  assert.deepEqual(programs.get('hkust-gz-phd-entry').deadlines.map(d => [d.cycle,d.at]),[
    ['2027/28','2027-07-15T23:59:00+08:00'],['2027/28','2027-06-15T23:59:00+08:00'],
    ['2026/27 Spring','2026-12-25T23:59:00+08:00'],['2026/27 Spring','2026-12-04T23:59:00+08:00']
  ]);
});

test('all programmes describe funding, but eligibility, degree and year still govern actual amounts', () => {
  for (const p of catalog.programs) {
    assert.ok(p.requirements.length && p.finances.some(f => f.kind === 'studentship'),p.id);
    for (const item of p.finances.filter(f => f.sourceIds.some(id => currentSources.has(id)))) {
      if (item.kind === 'studentship') assert.deepEqual(matches(item),[],item.id);
      if (item.degrees?.length === 1 && item.degrees[0] === 'PhD')
        assert.ok(!L.financesFor(p,{degree:'MPhil',cycle:'2027/28'}).includes(item));
    }
  }
  const gz=programs.get('hkustgz-roas-phd-2027').finances.find(f => f.kind === 'tuition');
  assert.deepEqual(matches(gz).map(r => r.value),[60000]);
  assert.deepEqual(L.financeRates(gz,{cycle:'2027/28'}).reference.map(r => r.value),[150000]);
  const med=programs.get('cuhksz-med-biology-rpg');
  assert.ok(!L.financesFor(med,{degree:'MPhil',cycle:'2027/28'}).some(f => f.kind === 'studentship'));
  assert.ok(L.financesFor(med,{degree:'PhD',cycle:'2027/28'}).some(f => f.kind === 'studentship'));
});

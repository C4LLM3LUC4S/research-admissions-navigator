'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const logic = require('../dist/logic.js');
const {column} = require('../dist/compare.js');

const university = { id:'hku', name:'香港大学', short:'港大', entryUrl:'https://www.hku.hk/' };
const catalog = { universities:[university] };
const autumn = '2027/28';
const spring = '2027/28 Spring';
const phd = { degree:'PhD', cycle:autumn };
const mphil = { degree:'MPhil', cycle:autumn };
const now = Date.parse('2026-12-20T10:00:00+08:00');
const program = {
  id:'p', name:'甲项目', universityId:university.id,
  degrees:['PhD','MPhil'], cycle:autumn,
  entryUrl:'https://www.hku.hk/programme',
  deadlines:[
    { date:'2026-12-19', label:'主轮' },
    { degree:'PhD', cycle:spring, date:'2026-12-20', label:'春季轮' },
    { degree:'MPhil', at:'2026-12-21T17:00:00+08:00', label:'补录' },
    { route:'系内面试批次', date:'2026-12-25' },
    { route:'HKPFS', date:'2027-01-01' }
  ],
  requirements:[{ label:'通用材料' }, { label:'研究计划', degrees:['PhD'] }],
  finances:[
    { kind:'studentship', degrees:['PhD'], rates:[{ basis:'intake', cycle:autumn }] },
    { kind:'tuition', rates:[
      { basis:'academic_year', cycle:autumn }, { basis:'academic_year', cycle:'2026/27' },
      { basis:'page_reference', cycle:null }
    ]}
  ]
};

test('comparison shows direct-entry degrees and only their applicable cycles', () => {
  const direct = {...catalog, directApplicationRoutes:{ p:{ cycle:autumn, degrees:['PhD'] } }};
  const col = column(direct, logic, program, mphil, now);
  assert.deepEqual(col.options, [phd, {degree:'PhD', cycle:spring}]);
  assert.deepEqual(col.route, phd);
  const other = column(catalog, logic, program, {degree:'MPhil', cycle:spring}, now);
  assert.deepEqual(other.options, [...col.options, mphil]);
  assert.deepEqual(other.route, mphil);
  assert.deepEqual(other.requirements.map(r => r.label), ['通用材料']);
  assert.deepEqual(other.costs.map(c => c.kind), ['tuition']);
});

test('future interviews and HKPFS do not reopen an expired regular deadline', () => {
  const col = column(catalog, logic, program, phd, now);
  assert.equal(col.deadline.code, 'expired');
  assert.deepEqual(col.dates.map(d => d.group), ['application','interview','scholarship']);
  assert.deepEqual(col.dates.map(d => d.status), ['expired','date_only','date_only']);
  assert.match(col.dates[0].label, /2026-12-19/);
  const other = column(catalog, logic, program, mphil, now);
  assert.equal(other.deadline.code, 'late');
  assert.equal(other.deadline.urgency, 'soon');
  assert.deepEqual(other.dates.map(d => d.group), ['application','application','interview']);
  assert.match(other.dates[1].label, /2026-12-21 17:00（UTC\+8）/);
});

test('a date-only deadline turns expired at the next Hong Kong midnight', () => {
  const selected = {degree:'PhD', cycle:spring};
  const before = column(catalog, logic, program, selected, Date.parse('2026-12-20T15:59:59Z'));
  assert.equal(before.dates.length, 1);
  assert.equal(before.dates[0].status, 'date_only');
  assert.match(before.dates[0].label, /具体时间待核/);
  assert.equal(before.deadline.urgency, 'today');
  const after = column(catalog, logic, program, selected, Date.parse('2026-12-20T16:00:00Z'));
  assert.equal(after.deadline.code, 'expired');
});

test('spring intake excludes autumn-only funding and keeps reference tuition separate', () => {
  const {costs} = column(catalog, logic, program, {degree:'PhD', cycle:spring}, now);
  assert.deepEqual(costs[0].matched, []);
  assert.deepEqual(costs[0].reference, program.finances[0].rates);
  assert.deepEqual(costs[1].matched, [program.finances[1].rates[0]]);
  assert.deepEqual(costs[1].reference, program.finances[1].rates.slice(1));
});

test('unverified cycles do not inherit a date or a yearly rate from the filter', () => {
  const col = column(catalog, logic, {...program, cycleVerified:false}, phd, now);
  assert.deepEqual(col.route, {degree:'PhD', cycle:''});
  assert.equal(col.deadline.code, 'unknown');
  assert.deepEqual(col.dates, []);
  assert.ok(col.costs.every(c => !c.matched.length));
  assert.equal(col.url, program.entryUrl);
  const unsafe = column(catalog, logic, {...program, entryUrl:'https://www.hku.hk.invalid/'}, phd, now);
  assert.equal(unsafe.url, university.entryUrl);
});

'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const L = require('../dist/logic.js');
const P = require('../dist/planner.js');
const C = require('../data/catalog.json');
const program = id => C.programs.find(p => p.id === id);
const spring = '2026/27 Spring';
const plan = (id, degree = 'PhD', cycle = '2027/28') => P.createPlan(C, program(id), {degree, cycle});
const view = (plans, now, tasks = []) => P.overview({catalog: C, state: {plans, tasks}, now: new Date(now)});

test('all real direct routes create valid bookmarks without silently choosing between intakes', () => {
  const all = {};
  for (const p of C.programs) {
    all[p.id] = P.createPlan(C, p, {degree: 'MPhil', cycle: ''});
    assert.ok(L.applicationDegrees(C, p).includes(all[p.id].degree));
  }
  assert.deepEqual(P.normalizePlans(all, C), all);
  assert.equal(all['hkust-om-rpg-2027'].degree, 'PhD');
  assert.equal(all['hkust-gz-phd-entry'].cycle, '');
  assert.equal(all['cityu-neuro-rpg'].cycle, '');
  assert.equal(all['cuhk-cse-rpg'].cycle, '2027/28');
});

test('planner works before logic is loaded and round-trips only scoped plans through portable backups', () => {
  const context = vm.createContext({URL, TextEncoder});
  for (const name of ['planner', 'logic']) {
    vm.runInContext(fs.readFileSync(require.resolve('../dist/' + name + '.js'), 'utf8'), context);
  }
  const logic = context.APP_LOGIC;
  const state = {profile: L.defaultProfile(C), shortlist: [], tasks: [], sourceIds: []};
  const old = logic.portable(C, state);
  assert.equal(old.schemaVersion, 3);
  assert.deepEqual(P.normalizePlans(old.plans, C), {});
  state.plans = {'hkust-gz-phd-entry': {...plan('hkust-gz-phd-entry', 'PhD', spring), stage: 'preparing'}};
  const saved = logic.portable(C, state);
  assert.equal(saved.schemaVersion, 4);
  assert.deepEqual(JSON.parse(JSON.stringify(logic.parsePortable(JSON.stringify(saved), C).plans)), state.plans);
  assert.throws(() => logic.parsePortable(JSON.stringify({...old, plans: state.plans}), C));
  assert.throws(() => logic.parsePortable(JSON.stringify({...saved, plans: null}), C));
});

test('a corrupt program, degree, stage, cycle or injected property invalidates the backup', () => {
  const id = 'hkust-om-rpg-2027';
  const valid = plan(id);
  for (const invalid of [null, [], {missing: valid}, {['__proto__']: valid}, {[id]: null},
    ...[{degree: 'MPhil'}, {cycle: spring}, {stage: 'constructor'}, {stage: ['closed']},
      {url: 'https://example.org/'}].map(patch => ({[id]: {...valid, ...patch}}))]) {
    assert.throws(() => P.normalizePlans(invalid, C), /收藏项目/);
  }
});

test('Hong Kong midnight, 30-day inclusion, timed expiry and same-day date-only nodes remain distinct', () => {
  const id = 'hkust-om-rpg-2027';
  const plans = {[id]: plan(id)};
  const before = view(plans, '2026-11-30T15:59:59Z');
  assert.deepEqual(before.upcoming.map(e => e.time), ['12:00', '23:59']);
  const midnight = view(plans, '2026-11-30T16:00:00Z');
  assert.deepEqual(midnight.upcoming.map(e => e.days), [0, 0, 30]);
  const late = view(plans, '2026-12-01T04:00:01Z');
  assert.deepEqual(late.upcoming.map(e => e.time), ['23:59', '']);
  assert.equal(view(plans, '2026-12-31T15:59:59Z').upcoming[0].allDay, true);
  assert.equal(view(plans, '2026-12-31T16:00:00Z').upcoming.length, 0);
});

test('inactive applications retain task progress and official link but no application alerts', () => {
  const id = 'hkust-gz-phd-entry';
  const tasks = [{programId:id, done:true}, {programId:id, done:false}, {programId:null, done:true}];
  const active = plan(id, 'PhD', spring);
  const now = '2026-12-10T00:00:00Z';
  assert.deepEqual(view({[id]: active}, now).upcoming.map(e => e.day), ['2026-12-25']);
  for (const stage of ['submitted', 'interview', 'closed']) {
    const {rows, upcoming} = view({[id]: {...active, stage}}, now, tasks);
    assert.equal(upcoming.length, 0);
    assert.equal(rows[0].total, 2);
    assert.equal(rows[0].done, 1);
    assert.ok(L.officialUrl(rows[0].url));
  }
  assert.equal(view({[id]: active}, '2026-12-26').rows[0].next, undefined);
  const noIntake = view({[id]: plan(id, 'PhD', '')}, now);
  assert.ok(noIntake.rows[0].unknown);
  assert.equal(noIntake.upcoming.length, 0);
});

test('master’s plans exclude PhD fellowships, and tentative interview dates are visible but not exported', () => {
  const id = 'cuhk-cse-rpg';
  assert.deepEqual(view({[id]:plan(id, 'MPhil')}, '2026-11-28').upcoming.map(e=>e.label), ['研究院主轮截止']);
  const {upcoming} = view({[id]: plan(id)}, '2026-12-27');
  assert.equal(upcoming.length, 1);
  assert.match(upcoming[0].label, /暂定/);
  assert.equal(P.calendar(upcoming), '');
  const unverified = 'cityu-neuro-rpg';
  assert.ok(view({[unverified]: plan(unverified)}, '2026-12-27').rows[0].unknown);
});

test('iCalendar preserves UTC instants and all-day dates, escapes injected lines and folds UTF-8 safely', () => {
  const now = new Date('2026-12-01T01:02:03Z');
  const id = 'hkust-om-rpg-2027';
  const {upcoming} = view({[id]: plan(id)}, now);
  const malicious = '院系🍃'.repeat(10) + ',;\\\r\nBEGIN:VALARM\r\nATTENDEE:bad';
  const events = upcoming.map(e=>({...e, name:malicious}));
  const file = P.calendar([...events, events[0]], now);
  assert.ok(file.split('\r\n').every(line=>Buffer.byteLength(line) <= 75));
  const unfolded = file.replace(/\r\n /g, '');
  assert.doesNotMatch(unfolded, /\r\n(?:ATTENDEE|BEGIN:VALARM)/);
  assert.ok(unfolded.includes('院系🍃'.repeat(10) + '\\,\\;\\\\ BEGIN:VALARM'));
  assert.match(unfolded, /DTSTAMP:20261201T010203Z/);
  assert.match(unfolded, /DTSTART:20261201T040000Z/);
  assert.match(unfolded, /DTSTART;VALUE=DATE:20261231\r\n/);
  assert.equal(unfolded.match(/BEGIN:VEVENT/g).length, 3);
  assert.equal(new Set(unfolded.match(/^UID:.+$/gm)).size, 3);
  assert.ok(unfolded.endsWith('END:VCALENDAR\r\n'));
  assert.equal(P.calendar([{...events[2], day:'2026-12-31\r\nBEGIN:VALARM'},
    {...events[2], day:'2026-02-30'}, {...events[0], instant:null}], now), '');
});

test('a disagreement between school notices stays visible without creating a calendar event', () => {
  const id='cuhksz-sse-med-bme-rpg', now=new Date('2027-04-01T00:00:00+08:00');
  const catalog={...C,programs:C.programs.map(p=>p.id===id?{...p,deadlineNotice:'两个院系给出的时间不同，请核实。'}:p)};
  const {upcoming}=P.overview({catalog,state:{plans:{[id]:plan(id)}},now});
  assert.ok(upcoming.length>0);
  assert.ok(upcoming.every(d=>d.tentative && d.notice));
  assert.equal(P.calendar(upcoming,now),'');
});

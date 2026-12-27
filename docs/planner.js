(function (root, factory) {
  'use strict';
  if (typeof module === 'object' && module.exports) module.exports = factory(() => require('./logic.js'));
  else root.YXPlanner = factory(() => root.APP_LOGIC);
}(typeof window !== 'undefined' ? window : globalThis, function (getLogic) {
  'use strict';

  const stages = {
    saved: '感兴趣', preparing: '准备中', submitted: '已提交', interview: '面试中', closed: '已结束'
  };
  const dayMs = 86400000;
  // All seven campuses use UTC+8. A date with no time stays a calendar date.
  const localISO = stamp => new Date(stamp + 8 * 3600000).toISOString();
  const localDay = stamp => localISO(stamp).slice(0, 10);

  function optionsFor(catalog, program, degree, logic) {
    const university = catalog.universities.find(u => u.id === program.universityId);
    const dates = logic.deadlinesFor(program, {degree}, university);
    const cycles = program.cycleVerified === false ? [] :
      [...new Set([program.cycle, ...dates.map(d => d.cycle)].filter(Boolean))];
    return {university, cycles};
  }

  function createPlan(catalog, program, profile = {}, logic = getLogic()) {
    const degrees = logic.applicationDegrees(catalog, program);
    const degree = degrees.includes(profile.degree) ? profile.degree : degrees[0];
    const {cycles} = optionsFor(catalog, program, degree, logic);
    const cycle = cycles.includes(profile.cycle) ? profile.cycle : cycles.length === 1 ? cycles[0] : '';
    return {degree, cycle, stage: 'saved'};
  }

  function normalizePlans(raw, catalog, logic = getLogic()) {
    if (raw === undefined) return {};
    const record = v => v !== null && typeof v === 'object' && !Array.isArray(v);
    if (!record(raw) || Object.keys(raw).length > catalog.programs.length) {
      throw new Error('收藏项目的格式或数量不正确。');
    }
    const plans = {};
    for (const [id, plan] of Object.entries(raw)) {
      const program = catalog.programs.find(p => p.id === id);
      if (!program || Object.hasOwn(Object.prototype, id) || !record(plan) ||
          Object.keys(plan).length !== 3 || !['degree', 'cycle', 'stage'].every(k => Object.hasOwn(plan, k))) {
        throw new Error('收藏项目的编号或字段不正确。');
      }
      const {degree, cycle, stage} = plan;
      if (typeof stage !== 'string' || !Object.hasOwn(stages, stage) ||
          !logic.applicationDegrees(catalog, program).includes(degree)) {
        throw new Error('收藏项目的申请阶段或学位不匹配。');
      }
      const {cycles} = optionsFor(catalog, program, degree, logic);
      if (cycle !== '' && !cycles.includes(cycle)) throw new Error('收藏项目的入学轮次不匹配。');
      plans[id] = {degree, cycle, stage};
    }
    return plans;
  }

  function deadlineLabel(d) {
    return (d.label || d.route || '申请节点')
      .replace(/[:：]\s*\d{4}-\d\d-\d\d(?:\s+\d\d:\d\d)?(?:（UTC\+8）|（官网未说明具体时间）)?\s*$/, '')
      .replace(/（官网未说明具体时间）$/, '');
  }

  function milestone(d, context, now, logic, sources) {
    const value = d.at || d.date;
    const status = logic.deadlineState(d, context.cycle, now).code;
    if (status !== 'dated' && status !== 'date_only') return {status};
    const allDay = status === 'date_only';
    const stamp = Date.parse(value);
    // Date.parse can silently roll e.g. February 30 into March.
    if (!allDay && (!/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d)$/.test(value) ||
        new Date(value.slice(0, 10)).toISOString().slice(0, 10) !== value.slice(0, 10))) {
      return {status: 'unknown'};
    }
    const day = allDay ? value : localDay(stamp);
    const days = (Date.parse(day) - Date.parse(localDay(+now))) / dayMs;
    const label = deadlineLabel(d);
    const tentative = !!context.notice || /暂定|待核|待定|预计/.test(label + ' ' + d.route);
    const url = (d.sourceIds || []).map(id => logic.officialUrl(sources.get(id)?.url)).find(Boolean) || context.url;
    return {...context, status, day, days, label, tentative, allDay, url,
      instant: allDay ? null : stamp,
      time: allDay ? '' : localISO(stamp).slice(11, 16)};
  }

  function overview({catalog, logic = getLogic(), state, now = new Date()}) {
    const rows = [], upcoming = [];
    const plans = normalizePlans(state.plans, catalog, logic);
    if (!Object.keys(plans).length) return {rows, upcoming};
    const sources = new Map(catalog.sources.map(s => [s.id, s]));
    for (const [id, plan] of Object.entries(plans)) {
      const program = catalog.programs.find(p => p.id === id);
      const {university, cycles} = optionsFor(catalog, program, plan.degree, logic);
      const school = university?.short || university?.name || '';
      const url = logic.officialUrl(program.entryUrl) ||
        (program.sourceIds || []).map(key => logic.officialUrl(sources.get(key)?.url)).find(Boolean);
      const notice = plan.cycle === program.cycle ? program.deadlineNotice : undefined;
      const context = {id, school, name: program.name, url, degree: plan.degree, cycle: plan.cycle, notice};
      const active = ['saved', 'preparing'].includes(plan.stage);
      const tasks = (state.tasks || []).filter(t => t.programId === id);
      const dates = plan.cycle ? logic.deadlinesFor(program, plan, university)
        .map(d => milestone(d, context, now, logic, sources)) : [];
      const pending = dates.filter(event => event.day).sort(byDate);
      const unknown = !dates.length || dates.some(d => d.status === 'unknown');
      if (active) upcoming.push(...pending.filter(event => event.days <= 30));
      rows.push({program, plan, school, cycles, url, active, unknown, next: pending[0],
        total: tasks.length, done: tasks.filter(t => t.done).length});
    }
    upcoming.sort(byDate);
    return {rows, upcoming};
  }

  function byDate(a, b) {
    return a.day.localeCompare(b.day) || (a.instant ?? Infinity) - (b.instant ?? Infinity);
  }

  // RFC 5545 TEXT: keep content on a single logical line. Fold in UTF-8 octets,
  // counting the leading space on each continuation line.
  function icalText(value) {
    return String(value).replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g, ' ')
      .replace(/[\\;,]/g, '\\$&');
  }
  function fold(line) {
    let result = '', bytes = 0;
    for (const ch of line) {
      const code = ch.codePointAt(0);
      const width = code <= 127 ? 1 : code <= 2047 ? 2 : code <= 65535 ? 3 : 4;
      if (bytes + width > 75) { result += '\r\n '; bytes = 1; }
      result += ch;
      bytes += width;
    }
    return result;
  }

  const utc = stamp => new Date(stamp).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
  function calendar(events, now = new Date()) {
    const eligible = events.filter(e => !e.tentative && e.days >= 0 && e.days <= 30 &&
      (e.allDay ? /^\d{4}-\d\d-\d\d$/.test(e.day) && Number.isFinite(Date.parse(e.day)) &&
        new Date(e.day).toISOString().slice(0, 10) === e.day : Number.isFinite(e.instant)));
    if (!eligible.length) return '';
    const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Yanxiang//Application dates//ZH'];
    const seen = new Set();
    for (const e of eligible) {
      const start = e.allDay ? 'DTSTART;VALUE=DATE:' + e.day.replace(/-/g, '') : 'DTSTART:' + utc(e.instant);
      const uid = [e.id, e.degree, e.cycle, e.label, start].map(encodeURIComponent).join('/') + '@yanxiang.local';
      if (seen.has(uid)) continue;
      seen.add(uid);
      const title = [e.school, e.name, e.degree, e.label].join(' · ');
      const detail = [e.cycle, e.allDay ? '仅公布日期，具体时间请查官网。' : '请核对官网的截止时间及适用范围。', e.url].filter(Boolean).join(' ');
      lines.push('BEGIN:VEVENT', 'UID:' + uid, 'DTSTAMP:' + utc(now), start,
        'SUMMARY:' + icalText(title), 'DESCRIPTION:' + icalText(detail), 'TRANSP:TRANSPARENT', 'END:VEVENT');
    }
    lines.push('END:VCALENDAR');
    return lines.map(fold).join('\r\n') + '\r\n';
  }

  function downloadCalendar(doc, events, now) {
    const data = calendar(events, now);
    if (!data) return;
    const link = doc.createElement('a');
    const url = URL.createObjectURL(new Blob([data], {type: 'text/calendar;charset=utf-8'}));
    link.href = url;
    link.download = '研向-申请节点-' + localDay(+now) + '.ics';
    doc.body.append(link);
    try { link.click(); }
    finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
  }

  function render(host, api) {
    const {catalog, logic, state, now = new Date()} = api;
    const doc = host.ownerDocument || document;
    const {rows, upcoming} = overview({...api, now});
    const make = (tag, cls, text) => {
      const el = doc.createElement(tag);
      if (cls) el.className = 'yx-' + cls;
      if (text != null) el.textContent = text;
      return el;
    };
    const button = (cls, text, action) => {
      const el = make('button', cls, text);
      el.type = 'button';
      el.addEventListener('click', action);
      return el;
    };
    function official(url, name) {
      const link = make('a', 'official', '官网 ↗');
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.setAttribute('aria-label', name + '，打开官网（新窗口）');
      return link;
    }

    const panel = make('section', 'planner');
    panel.setAttribute('aria-label', '已收藏项目');
    host.replaceChildren(panel);
    const header = make('div', 'header');
    const title = make('h2', 'title', '已收藏项目');
    title.tabIndex = -1;
    header.append(title);
    panel.append(header);
    if (!rows.length) {
      panel.append(make('p', 'hint', '收藏感兴趣的项目后，在这里跟进申请进度和近期截止日期。'));
      return;
    }
    header.append(make('span', 'count', String(rows.length)));
    const grid = make('div', 'grid');
    const agenda = make('section', 'agenda');
    const list = make('div', 'plans');
    panel.append(grid);
    grid.append(agenda, list);

    agenda.append(make('h3', 'agenda-title', '未来 30 天'),
      make('p', 'hint', '含今天，按香港时间。仅提醒感兴趣和准备中的项目。'));
    if (upcoming.length) {
      let entries = make('ol', 'events');
      agenda.append(entries);
      for (const [index, e] of upcoming.entries()) {
        if (index === 3) {
          const more = make('details', 'more');
          entries = make('ol', 'events');
          entries.start = index + 1;
          more.append(make('summary', '', '还有 ' + (upcoming.length - index) + ' 个节点'), entries);
          agenda.append(more);
        }
        const entry = make('li', 'event');
        const date = make('time', 'date', e.days === 0 ? '今天' : e.day.slice(5).replace('-', '/'));
        date.dateTime = e.day;
        date.append(make('span', 'clock', e.time || '时间待核'));
        const body = make('div', 'event-info');
        body.append(make('strong', '', e.school + ' · ' + e.name),
          make('p', '', e.degree + ' · ' + logic.cycleLabel(e.cycle)),
          make('span', '', e.label));
        if (e.notice) body.append(make('p','review',e.notice));
        if (e.url) body.append(official(e.url, e.name + ' ' + e.label));
        entry.append(date, body);
        entries.append(entry);
      }
      const count = upcoming.filter(e => !e.tentative).length;
      if (count) {
        agenda.append(button('export', '导出日历（' + count + ' 项）', () => downloadCalendar(doc, upcoming, now)),
          make('p', 'hint', '导出 .ics 文件。仅有日期的节点按全天记录，暂定或来源有分歧的日期不导出。请核对适用身份及补录条件。'));
      } else agenda.append(make('p', 'hint', '近期节点均待确认，暂不导出日历。'));
    } else {
      agenda.append(make('p', 'no-events', '近期暂无已知节点'));
    }
    const review = rows.filter(r => r.active && r.unknown).length;
    if (review) agenda.append(make('p', 'review', review + ' 个项目的轮次或日期待核，请查看官网。'));

    for (const row of rows) {
      const {program, plan, cycles, school, url, next} = row;
      const card = make('article', 'plan');
      const subject = school + ' · ' + program.name;
      const top = make('div', 'plan-top');
      top.append(make('span', 'school', school), make('span', 'progress',
        row.total ? '项目待办 已完成 ' + row.done + '/' + row.total : '暂无项目待办'));
      card.append(top, make('h3', 'name', program.name));
      const controls = make('div', 'controls');
      function field(key, caption, choices) {
        const label = make('label', 'field');
        label.append(make('span', '', caption));
        const select = make('select', key);
        select.setAttribute('aria-label', subject + ' ' + caption);
        select.id = 'yx-' + key + '-' + program.id;
        for (const [id, text] of choices) {
          const option = make('option', '', text);
          option.value = id;
          select.append(option);
        }
        select.value = plan[key];
        select.disabled = choices.length === 1;
        select.addEventListener('change', () => {
          const value = select.value;
          if (key === 'degree') {
            const scoped = createPlan(catalog, program, {degree: value, cycle: plan.cycle}, logic);
            state.plans[program.id] = {...scoped, stage: plan.stage};
          } else state.plans[program.id] = {...plan, [key]: value};
          api.save();
          host.ownerDocument?.getElementById(select.id)?.focus();
        });
        label.append(select);
        controls.append(label);
      }
      field('degree', '学位', logic.applicationDegrees(catalog, program).map(d => [d, d]));
      const cycleChoices = cycles.map(c => [c, logic.cycleLabel(c)]);
      if (!plan.cycle) cycleChoices.unshift(['', cycles.length ? '请选择轮次' : '轮次待核']);
      field('cycle', '入学轮次', cycleChoices);
      field('stage', '申请阶段', Object.entries(stages));
      card.append(controls);
      if (program.deadlineNotice && plan.cycle === program.cycle) card.append(make('p', 'review', program.deadlineNotice));
      if (row.active) {
        if (next) card.append(make('p', 'next', next.day + (next.time ? ' ' + next.time : '（时间待核）') + ' · ' + next.label));
        if (row.unknown) card.append(make('p', 'review', !plan.cycle && cycles.length ?
          '请选择入学轮次，再查看截止日期。' : '申请日期待核，请查看当期招生页。'));
        else if (!next) card.append(make('p', 'review', '本轮已列日期均已过，请查看下一轮安排。'));
      }
      const actions = make('div', 'actions');
      const open = button('open', '查看项目', () => api.openProgram(program.id, {degree: plan.degree, cycle: plan.cycle}));
      open.setAttribute('aria-label', '查看项目 ' + subject);
      actions.append(open);
      if (url) actions.append(official(url, subject));
      const remove = button('remove', '移除收藏', () => {
        if (api.removePlan) api.removePlan(program.id);
        else { delete state.plans[program.id]; api.save(); }
        if (!state.plans[program.id]) host.querySelector?.('.yx-title')?.focus();
      });
      remove.setAttribute('aria-label', '移除收藏 ' + subject);
      actions.append(remove);
      card.append(actions);
      list.append(card);
    }
  }

  return {createPlan, normalizePlans, overview, calendar, render};
}));

(function (root, factory) {
  'use strict';
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.YXCompare = factory();
}(typeof window === 'undefined' ? globalThis : window, function () {
  'use strict';

  const limit = 3;
  const sections = ['概览', '截止时间', '申请要求', '费用资助'];
  const contact = {
    required: '申请前须联系导师',
    recommended: '建议提前联系导师',
    not_required: '无须提前联系导师',
    after_admission: '录取后再填报意向导师'
  };
  const deadlineSummary = {
    upcoming: '仍有未过期的轮次，开放状态请查官网', late: '仅余补录或晚轮，须核对余位',
    expired: '本轮截止已过', unknown: '日期待核'
  };
  const money = { application_fee: '申请费', tuition: '学费', studentship: '资助与津贴' };

  // A column keeps its own route when the user changes the search filters.
  function routes(catalog, logic, program) {
    return logic.applicationDegrees(catalog, program).flatMap(degree => {
      if (program.cycleVerified === false) return [{ degree, cycle: '' }];
      const school = catalog.universities.find(u => u.id === program.universityId);
      const dates = logic.deadlinesFor(program, {degree}, school);
      const cycles = new Set([program.cycle, ...dates.map(d => d.cycle)].filter(Boolean));
      return [...(cycles.size ? cycles : [''])].map(cycle => ({ degree, cycle }));
    });
  }

  function matchRoute(options, profile) {
    return options.find(r => r.degree === profile.degree && r.cycle === profile.cycle)
      || options.find(r => r.degree === profile.degree) || options[0];
  }

  function datedLabel(d) {
    const label = d.label || d.route || '申请日期';
    const value = d.at || d.date;
    if (!value || label.includes(value.slice(0, 10))) return label;
    const stamp = d.at ? d.at.replace('T', ' ').replace(/(\d\d:\d\d)(?::00)?\+08:00$/, '$1（UTC+8）') : d.date;
    return label.replace(/（(?:香港时间|UTC\+8|官网未说明具体时间)）$/, '') + ' · ' + stamp
      + (d.at ? '' : '（具体时间待核）');
  }

  const groups = {
    application:'申请轮次', interview:'系内面试批次', scholarship:'香港博士研究生奖学金计划（HKPFS）'
  };

  function column(catalog, logic, program, profile, now) {
    const university = catalog.universities.find(u => u.id === program.universityId);
    const options = routes(catalog, logic, program);
    const route = matchRoute(options, profile);
    const dates = route.cycle ? logic.deadlinesFor(program, route, university).map(d => ({
      ...d, status: logic.deadlineState(d, route.cycle, now).code, label:datedLabel(d),
      group: /HKPFS/i.test([d.route, d.label].join(' ')) ? 'scholarship' : d.route === groups.interview ? 'interview' : 'application'
    })) : [];
    const deadline = route.cycle ? logic.programDeadline(program, route, university, now) : {code:'unknown'};
    const costs = logic.financesFor(program, route).map(item => ({
      ...item, ...logic.financeRates(item, route)
    }));
    return {
      program, university, options, route, dates, deadline, costs,
      requirements: logic.requirementsFor(program, route),
      caption: university.short + ' · ' + program.name,
      url: logic.officialUrl(program.entryUrl) || logic.officialUrl(university.entryUrl)
    };
  }

  function create({catalog, logic, host, getProfile = () => ({}), openProgram}) {
    const doc = host.ownerDocument;
    const selected = new Map();
    let visible = true, page = 0;
    function el(tag, cls, text) {
      const n = doc.createElement(tag);
      if (cls) n.className = 'yx-cp-' + cls;
      if (text) n.textContent = text;
      return n;
    }
    function button(label, action, cls, name) {
      const control = el('button', cls, label);
      control.type = 'button';
      if (name) control.setAttribute('aria-label', name);
      control.addEventListener('click', action);
      return control;
    }
    function external(label, url) {
      const link = el('a', 'link', label + ' ↗');
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      return link;
    }
    function sources(cell, ids) {
      const list = el('details', 'refs');
      const records = [...new Set(ids || [])].map(id => catalog.sources.find(s => s.id === id))
        .filter(Boolean).map(s => ({...s, href:logic.sourceUrl(catalog, s)})).filter(s => s.href);
      if (!records.length) return;
      list.append(el('summary', null, '查看依据'));
      for (const record of records) {
        list.append(external(record.title, record.href), el('small', null, '核查于 ' + (record.checkedAt || '日期待核')));
      }
      cell.append(list);
    }
    function routeName(r) {
      return r.degree + ' · ' + (r.cycle ? logic.cycleLabel(r.cycle) : '招生年度待核');
    }

    const dock = el('div', 'bar');
    const count = el('span', 'count');
    count.setAttribute('role', 'status');
    const start = button('', open, 'start');
    start.setAttribute('aria-haspopup', 'dialog');
    dock.append(count, start, button('清空', clear, 'clear', '清空对比'));
    const dialog = el('dialog', 'dialog');
    dialog.setAttribute('aria-labelledby', 'yx-cp-title');
    const header = el('div', 'header');
    const title = el('h2', 'title', '项目对比');
    title.id = 'yx-cp-title';
    const close = button('返回', () => dialog.close(), 'action', '返回项目列表');
    header.append(title, button('清空对比', clear, 'plain'), close);
    const tabs = el('div', 'tabs');
    tabs.setAttribute('role', 'group');
    tabs.setAttribute('aria-label', '选择对比内容');
    const scroll = el('div', 'scroll');
    scroll.tabIndex = 0;
    scroll.setAttribute('role', 'region');
    sections.forEach((name, i) => tabs.append(button(name, () => {
      page = i;
      render();
      scroll.scrollTop = 0;
    }, 'tab')));
    dialog.append(header, tabs, scroll);
    host.replaceChildren(dock, dialog);
    host.hidden = true;

    function updateToggle(control) {
      const on = selected.has(control.dataset.yxCompareId);
      control.setAttribute('aria-pressed', String(on));
      control.textContent = on ? '已选对比 ✓' : '加入对比';
      control.setAttribute('aria-label', (on ? '已选对比，点击移除' : '加入对比') + ' · ' + control.dataset.yxCompareTitle);
    }
    function sync() {
      for (const control of doc.querySelectorAll('[data-yx-compare-id]')) updateToggle(control);
      host.hidden = !visible || !selected.size;
      count.textContent = selected.size === 1 ? '已选 1 项，再选一项' : '已选 ' + selected.size + ' / ' + limit;
      start.textContent = selected.size === 1 ? '查看已选' : '对比项目';
    }
    function toggle(program) {
      const control = button('', () => {
        if (selected.has(program.id)) selected.delete(program.id);
        else if (selected.size === limit) {
          open();
          return;
        } else {
          selected.set(program.id, matchRoute(routes(catalog, logic, program), getProfile()));
        }
        sync();
      }, 'toggle');
      control.dataset.yxCompareId = program.id;
      control.dataset.yxCompareTitle = catalog.universities.find(u => u.id === program.universityId).short + ' · ' + program.name;
      control.setAttribute('aria-controls', host.id);
      updateToggle(control);
      return control;
    }
    function open() {
      page = 0;
      render();
      scroll.scrollTop = 0;
      dialog.showModal();
      close.focus();
    }
    function clear() {
      const first = [...doc.querySelectorAll('[data-yx-compare-id]')].find(c => selected.has(c.dataset.yxCompareId));
      if (dialog.open) dialog.close();
      selected.clear();
      sync();
      (first || doc.getElementById('show-programs'))?.focus();
    }
    function remove(id) {
      if (selected.size === 1) return clear();
      selected.delete(id);
      sync();
      render();
      close.focus();
    }
    function heading(col) {
      const head = el('section', 'project');
      const {program, university, route, options, caption} = col;
      const top = el('div', 'top');
      top.append(el('strong', 'school', university.short),
        button('移除', () => remove(program.id), 'plain', '移除 ' + caption));
      head.append(top, el('h3', 'name', program.name));
      if (options.length === 1) {
        head.append(el('div', 'route', routeName(route)));
      } else {
        const select = el('select', 'select');
        select.setAttribute('aria-label', caption + ' 学位和入学轮次');
        options.forEach((r, i) => {
          const item = el('option', null, routeName(r));
          item.value = String(i);
          item.selected = r === route;
          select.append(item);
        });
        select.addEventListener('change', () => {
          selected.set(program.id, options[select.selectedIndex]);
          render(program.id);
        });
        head.append(select);
      }
      const links = el('div', 'links');
      links.append(button('查看项目', () => { dialog.close(); openProgram(program.id, route); }, 'plain'));
      if (col.url) links.append(external('官网', col.url));
      head.append(links);
      return head;
    }
    function render(focusId) {
      const now = Date.now();
      const cols = [...selected].map(([id, route]) =>
        column(catalog, logic, catalog.programs.find(p => p.id === id), route, now));
      [...tabs.children].forEach((b, i) => b.setAttribute('aria-pressed', String(page === i)));
      scroll.setAttribute('aria-label', sections[page] + '对比');
      scroll.dataset.overview = String(page === 0);
      scroll.style.setProperty('--yx-cp-columns', String(cols.length));
      scroll.replaceChildren();
      const intro = cols.length === 1 ? '返回列表，再选一个项目即可对比。'
        : cols.length === limit ? '已选满 3 项。要更换项目，请先移除一项。' : '';
      if (!page && intro) scroll.append(el('p', 'intro', intro));
      const headings = el('div', 'projects');
      cols.forEach(col => headings.append(heading(col)));
      scroll.append(headings);
      function row(label, fill) {
        const block = el('section', 'row');
        const cells = el('div', 'cells');
        for (const col of cols) {
          const cell = el('div', 'cell');
          cell.append(el('h4', 'identity', col.caption + ' · ' + routeName(col.route)));
          fill(cell, col);
          cells.append(cell);
        }
        block.append(el('h3', 'label', label), cells);
        scroll.append(block);
      }
      function showDateNotice(cell, col) {
        const p=col.program;
        if(p.deadlineNotice && p.cycle===col.route.cycle) cell.append(el('p','warn',p.deadlineNotice));
      }
      if (page === 0) {
        row('申请截止', (cell, col) => {
          showDateNotice(cell, col);
          const {code, urgency} = col.deadline;
          const onlyFunding = col.dates.length > 0 && col.dates.every(d => d.group === 'scholarship');
          const prefix = onlyFunding ? '仅 HKPFS 申请 · ' : '';
          cell.append(el('strong', code === 'upcoming' ? 'good' : 'warn', prefix + deadlineSummary[code]));
          if (urgency) cell.append(el('p', 'warn', urgency === 'today' ? '今天截止，请核对时刻' : '7 天内截止'));
          if (code === 'unknown') return;
          const general = col.dates.filter(d => d.group === 'application');
          const dates = general.length ? general : col.dates;
          for (const d of dates) {
            if (d.status === 'dated' || d.status === 'date_only') cell.append(el('p', null, d.label));
          }
        });
        row('申请前联系导师', (cell, {program:p}) => {
          cell.append(el('strong', null, contact[p.contact?.status] || '联系要求待核'));
          if (p.contact?.text) cell.append(el('p', null, p.contact.text));
          sources(cell, p.contact?.sourceIds);
        });
        row('适用范围', (cell, {program:p}) => {
          cell.append(el('p', null, p.scope || '请在官网核对适用范围。'));
          sources(cell, p.sourceIds);
        });
      } else if (page === 1) {
        for (const [group, label] of Object.entries(groups)) {
          if (!cols.some(col => col.dates.some(d => d.group === group)) &&
              !(group === 'application' && cols.some(col => !col.dates.length))) continue;
          row(label, (cell, col) => {
            if (group === 'application') showDateNotice(cell, col);
            const dates = col.dates.filter(d => d.group === group);
            if (!dates.length) cell.append(el('p', 'muted', !col.dates.length ? '日期待核，请查看项目官网。' : '未列出此类日期'));
            for (const d of dates) {
              const status = {expired:'已过期', dated:'尚未截止', date_only:'具体时间待核'};
              cell.append(el('strong', d.status === 'dated' ? 'good' : 'warn', status[d.status] || '日期待核'),
                el('p', null, d.label));
              sources(cell, d.sourceIds);
            }
          });
        }
      } else if (page === 2) {
        row('申请条件与材料', (cell, col) => {
          if (!col.requirements.length) cell.append(el('p', 'warn', '请在官网确认学历、语言和材料要求。'));
          for (const item of col.requirements) {
            cell.append(el('strong', null, item.label), el('p', null, item.text));
            const url = logic.officialUrl(item.url);
            if (url) cell.append(external('查看官方要求', url));
            sources(cell, item.sourceIds);
          }
        });
        row('审核与遴选', (cell, {program:p}) => {
          cell.append(el('p', null, p.selection?.text || '请向项目办公室确认。'));
          sources(cell, p.selection?.sourceIds);
        });
      } else {
        for (const [kind, label] of Object.entries(money)) {
          row(label, (cell, col) => {
            const entries = col.costs.filter(c => c.kind === kind);
            if (!entries.length) cell.append(el('p', 'muted', '请在官网核对' + label + '。'));
            for (const item of entries) {
              if (!item.matched.length) cell.append(el('strong', 'warn', '本轮金额待核'));
              for (const rate of item.matched) cell.append(el('strong', 'good', logic.financeRateText(rate)));
              if (item.reference.length) {
                const details = el('details', 'refs');
                details.append(el('summary', null, '其他年度或未注明轮次的参考金额'));
                for (const rate of item.reference) details.append(el('p', null, logic.financeRateText(rate)));
                if (!item.matched.length) details.append(el('p', null, item.text));
                cell.append(details);
              }
              if (item.matched.length || !item.reference.length) cell.append(el('p', null, item.text));
              sources(cell, item.sourceIds);
            }
          });
        }
      }
      if (focusId) headings.children[cols.findIndex(c => c.program.id === focusId)].querySelector('select')?.focus();
    }

    return {
      button:toggle, sync,
      hide() { visible = false; if (dialog.open) dialog.close(); host.hidden = true; },
      show() { visible = true; sync(); }
    };
  }
  return { create, column };
}));

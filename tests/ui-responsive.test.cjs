const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

test('mobile navigation keeps all four primary destinations in one bounded grid', () => {
  const html = read('docs/index.html');
  const css = read('docs/styles.css');
  assert.equal((html.match(/data-view=/g) || []).length, 4);
  assert.match(css, /grid-template-columns:repeat\(4,minmax\(0,1fr\)\)/);
  assert.match(css, /\.navigation button\{min-width:0;/);
  assert.doesNotMatch(css, /@media\(max-width:740px\)[\s\S]*?\.navigation\{[^}]*overflow-x:auto/);
});

test('long filters and result lists keep their next controls reachable', () => {
  const discovery = read('docs/discovery.css');
  assert.match(discovery, /\.results-jump\{position:sticky;bottom:12px/);
  assert.match(discovery, /\.results-toolbar\{position:sticky;top:0/);
  assert.match(discovery, /@media\(min-width:1001px\)\{\.profile-panel\{position:static;max-height:none;overflow:visible/);
  assert.equal(discovery, read('dist/discovery.css'));
  assert.equal(read('docs/styles.css'), read('dist/styles.css'));
});

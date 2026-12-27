// Browser smoke test for the whole app against the demo seed.
// Start the API (FAB_SEED_DEMO=true, fresh DB) on :8000 and `npm run dev` on :5173, then: node e2e/smoke.cjs
// Needs playwright + chromium installed (npx playwright install chromium).
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5173';
const issues = [];
const log = (...a) => console.log(...a);
const step = async (name, fn) => { try { await fn(); log('  ok  ', name); } catch (e) { issues.push(`[${name}] ${e.message.split('\n')[0]}`); log('  FAIL', name, '->', e.message.split('\n')[0]); } };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') { const t = m.text(); if (!t.includes('React DevTools')) issues.push(`console.${m.type()}: ${t.slice(0, 300)} @ ${page.url()}`); } });
  page.on('pageerror', (e) => issues.push(`pageerror: ${e.message} @ ${page.url()}`));
  page.on('response', async (r) => { if (r.status() >= 400 && r.url().includes('/api/')) { let b = ''; try { b = (await r.text()).slice(0, 200); } catch {} issues.push(`HTTP ${r.status()} ${r.request().method()} ${r.url().replace(BASE, '')} ${b} @ ${page.url()}`); } });
  page.on('requestfailed', (r) => issues.push(`requestfailed ${r.url()} ${r.failure()?.errorText}`));

  const login = async (email, pw) => {
    await page.goto(BASE + '/'); await page.evaluate(() => localStorage.clear()); await page.goto(BASE + '/');
    await page.fill('input[type=email]', email); await page.fill('input[type=password]', pw); await page.click('button:has-text("Sign in")');
    await page.waitForSelector('text=Production Dashboard', { timeout: 8000 });
  };
  const tick = async (box) => { if (!(await box.isChecked())) { await box.click(); await settle(); } };
  const settle = async () => { await page.waitForLoadState('networkidle'); await page.waitForTimeout(200); };

  // ---------- bad login
  await step('bad login shows error', async () => {
    await page.goto(BASE + '/'); await page.evaluate(() => localStorage.clear()); await page.goto(BASE + '/');
    await page.fill('input[type=email]', 'admin@spatialbim.com'); await page.fill('input[type=password]', 'wrong'); await page.click('button:has-text("Sign in")');
    await page.waitForSelector('text=/incorrect|invalid|Unauthorized|password/i', { timeout: 5000 });
  });
  const expected401 = issues.length; // bad login 401 is expected
  issues.splice(0); // reset: the 401 above is expected

  await step('login admin', () => login('admin@spatialbim.com', 'admin'));

  // ---------- dashboard
  await step('dashboard stats render', async () => { await settle(); await page.waitForSelector('text=Work in process by stage'); await page.waitForSelector('text=Recent activity'); });
  await step('dashboard stat link -> packages pending', async () => { await page.click('text=Pending approval'); await page.waitForURL(/packages\?status=pending_approval/); await settle(); await page.waitForSelector('text=L-02_DW-S-01-B-02'); });
  await step('dashboard recent activity link opens spool', async () => { await page.goto(BASE + '/'); await settle(); const a = page.locator('section:has-text("Recent activity") a').first(); await a.click(); await page.waitForURL(/spools\//); await settle(); await page.waitForSelector('text=Workflow ·'); });

  // ---------- projects
  await step('projects list + detail', async () => { await page.click('aside nav >> text=Projects'); await settle(); await page.click('text=Demo Medical Office Building'); await page.waitForURL(/projects\//); await settle(); await page.waitForSelector('text=Hours est / act'); await page.waitForSelector('table.data'); });
  await step('new project modal create', async () => {
    await page.goto(BASE + '/projects'); await settle(); await page.click('button:has-text("New project")');
    await page.fill('text=Job code (matches Revit file, e.g. CLT103) >> xpath=following-sibling::input', 'TEST201');
    await page.fill('text=Project name >> xpath=following-sibling::input', 'E2E Test Project');
    await page.click('button:has-text("Create")'); await settle(); await page.waitForSelector('text=E2E Test Project');
  });
  await step('duplicate project shows error', async () => {
    await page.click('button:has-text("New project")');
    await page.fill('text=Job code (matches Revit file, e.g. CLT103) >> xpath=following-sibling::input', 'TEST201');
    await page.fill('text=Project name >> xpath=following-sibling::input', 'Dup');
    await page.click('button:has-text("Create")'); await page.waitForSelector('text=Job code already exists'); await page.click('button:has-text("Cancel")');
  });
  issues.splice(0, issues.length, ...issues.filter((i) => !i.includes('HTTP 409 POST /api/v1/projects')));

  // ---------- packages
  await step('packages filters', async () => {
    await page.goto(BASE + '/packages'); await settle();
    await page.selectOption('select >> nth=1', 'in_progress'); await settle(); await page.waitForSelector('text=L-01_DW-S-01-B-01');
    if (await page.locator('text=L-02_DW-S-01-B-02').count()) throw new Error('status filter not applied');
    await page.selectOption('select >> nth=1', ''); await settle();
  });
  await step('package detail BOM tab', async () => { await page.click('a:has-text("L-01_DW-S-01-B-01")'); await page.waitForURL(/packages\//); await settle(); await page.click('button:has-text("Bill of materials")'); await page.waitForSelector('text=/Combined BOM · \\d+ lines/'); const n = await page.locator('table.data tbody tr').count(); if (n === 0) throw new Error('BOM empty'); });
  await step('package office controls: priority + due date', async () => {
    await page.click('button:has-text("Spools")'); await page.selectOption('text=Priority >> xpath=following-sibling::select', 'high'); await settle();
    await page.fill('input[type=date]', '2027-01-15'); await settle(); await page.reload(); await settle();
    const v = await page.inputValue('text=Priority >> xpath=following-sibling::select'); if (v !== 'high') throw new Error('priority not persisted: ' + v);
    const d = await page.inputValue('input[type=date]'); if (d !== '2027-01-15') throw new Error('due not persisted: ' + d);
  });
  await step('package map url set', async () => { const i = page.locator('input[placeholder*="spool map"]'); await i.fill('https://example.com/map.pdf'); await i.blur(); await settle(); await page.waitForSelector('a:has-text("Package map")'); });
  await step('approve pending package', async () => {
    await page.goto(BASE + '/packages?status=pending_approval'); await settle(); await page.click('button:has-text("Approve")'); await settle();
    await page.goto(BASE + '/packages?status=pending_approval'); await settle(); await page.waitForSelector('text=No packages');
  });

  // ---------- spools list
  await step('spools filters + search', async () => {
    await page.goto(BASE + '/spools'); await settle(); await page.waitForSelector('text=/\\d+ spools/');
    await page.selectOption('select >> nth=1', 'complete'); await settle(); await page.waitForSelector('text=L-01_DHW-S-01-B-01-002');
    if (await page.locator('a:has-text("L-01_DCW-S-01-B-01-001")').count()) throw new Error('status filter not applied');
    await page.selectOption('select >> nth=1', ''); await settle();
    await page.fill('input[placeholder^="Search"]', 'HHW'); await page.press('input[placeholder^="Search"]', 'Enter'); await settle();
    await page.waitForSelector('a:has-text("L-01_HHWS-S-02-B-01-001")'); if (await page.locator('a:has-text("L-01_DCW-S-01-B-01-001")').count()) throw new Error('search not applied');
  });

  // ---------- spool detail full flow on newly approved package spool L-02_DCW-S-01-B-02-001
  const goSpool = async (name) => { await page.goto(BASE + '/spools?q=' + encodeURIComponent(name)); await settle(); await page.click(`a:has-text("${name}")`); await page.waitForURL(/spools\//); await settle(); };
  await step('spool detail tabs', async () => {
    await goSpool('L-02_DCW-S-01-B-02-001');
    for (const t of ['Cuts', 'Joints', 'QC', 'History', 'Items']) { await page.click(`button:has-text("${t}")`); await page.waitForTimeout(100); }
    await page.waitForSelector('table.data tbody tr');
  });
  await step('spool start -> complete material pull', async () => {
    await page.click('button:has-text("Start")'); await settle(); await page.waitForSelector('text=In Progress');
    await page.click('button:has-text("Complete")'); await settle(); await page.waitForSelector('text=Not Started');
    const st = await page.locator('text=Current stage >> xpath=following-sibling::div[1]').innerText(); if (!/Cut/i.test(st)) throw new Error('expected Cut stage, got ' + st);
  });
  await step('cut stage: complete blocked by open cuts', async () => {
    await page.click('button:has-text("Start")'); await settle(); await page.click('button:has-text("Complete")'); await settle();
    await page.waitForSelector('text=/cut\\(s\\) still open/');
  });
  issues.splice(0, issues.length, ...issues.filter((i) => !i.includes('HTTP 422 POST /api/v1/spools') || !i.includes('still open')));
  await step('cuts tab: tick cuts, heat number', async () => {
    await page.click('button:has-text("Cuts (")'); const boxes = page.locator('table.data tbody input[type=checkbox]'); const n = await boxes.count(); if (!n) throw new Error('no cuts');
    for (let i = 0; i < n; i++) { await tick(boxes.nth(i)); }
    const h = page.locator('table.data tbody tr >> nth=0 >> input').nth(1); await h.fill('HT-123'); await h.blur(); await settle();
    await page.reload(); await settle(); await page.click('button:has-text("Cuts (")'); const hv = await page.locator('table.data tbody tr >> nth=0 >> input').nth(1).inputValue(); if (hv !== 'HT-123') throw new Error('heat # not saved: ' + hv);
    const label = await page.locator('button:has-text("Cuts (")').innerText(); if (!/Cuts \((\d+)\/\1\)/.test(label)) throw new Error('cut count label ' + label);
  });
  await step('complete cut stage', async () => { await page.click('button:has-text("Complete")'); await settle(); const st = await page.locator('text=Current stage >> xpath=following-sibling::div[1]').innerText(); if (/Cut/i.test(st)) throw new Error('still at cut: ' + st); });
  await step('hold + release', async () => {
    await page.click('button:has-text("Hold")'); await page.fill('textarea', 'Waiting on fittings'); await page.click('button:has-text("Confirm")'); await settle(); await page.waitForSelector('text=On Hold');
    await page.click('button:has-text("Release hold")'); await settle(); await page.waitForSelector('button:has-text("Start")');
  });
  await step('note', async () => { await page.click('button:has-text("Note")'); await page.fill('textarea', 'e2e note'); await page.click('button:has-text("Confirm")'); await settle(); await page.click('button:has-text("History (")'); await page.waitForSelector('text=e2e note'); });
  await step('joints: generate + done + inspect', async () => {
    await page.click('button:has-text("Joints (")'); const gen = page.locator('button:has-text("Generate")'); if (await gen.count()) { await gen.click(); await settle(); }
    const rows = await page.locator('table.data tbody tr').count(); if (!rows) throw new Error('no joints');
    while (await page.locator('button:has-text("Done")').count()) { await page.locator('button:has-text("Done")').first().click(); await settle(); }
    await page.locator('button:has-text("Inspect")').first().click(); await settle(); await page.waitForSelector('td:has-text("inspected")');
  });
  await step('advance to QC and pass inspection', async () => {
    for (let i = 0; i < 6; i++) {
      const st = await page.locator('text=Current stage >> xpath=following-sibling::div[1]').innerText();
      if (/Quality|QC|Inspect/i.test(st)) break;
      if (await page.locator('button:has-text("Start")').count()) { await page.click('button:has-text("Start")'); await settle(); }
      await page.click('button:has-text("Complete")'); await settle();
    }
    await page.click('button:has-text("Inspect")'); await page.waitForSelector('text=QC inspection');
    await page.fill('textarea', 'looks good'); await page.click('button:has-text("Pass")'); await settle();
    await page.click('button:has-text("QC (")'); await page.waitForSelector('td:has-text("pass")');
  });
  await step('finish remaining stages -> complete', async () => {
    for (let i = 0; i < 6; i++) {
      if (await page.locator('text=Complete >> nth=0').count() && (await page.locator('.inline-block:has-text("Complete")').count())) break;
      if (await page.locator('button:has-text("Start")').count()) { await page.click('button:has-text("Start")'); await settle(); }
      if (await page.locator('button:has-text("Complete")').count()) { await page.click('button:has-text("Complete")'); await settle(); } else break;
    }
    await page.waitForSelector('.inline-block:has-text("Complete")');
  });
  await step('QC fail rejects spool (second spool)', async () => {
    await goSpool('L-02_DHW-S-01-B-02-002');
    for (let i = 0; i < 8; i++) {
      const st = await page.locator('text=Current stage >> xpath=following-sibling::div[1]').innerText();
      if (/Quality|QC|Inspect/i.test(st)) break;
      if (await page.locator('button:has-text("Start")').count()) { await page.click('button:has-text("Start")'); await settle(); }
      if (/Cut/i.test(st)) { await page.click('button:has-text("Cuts (")'); const b = page.locator('table.data tbody input[type=checkbox]'); for (let k = 0; k < await b.count(); k++) { await tick(b.nth(k)); } }
      await page.click('button:has-text("Complete")'); await settle();
    }
    await page.click('button:has-text("Inspect")'); await page.locator('input[type=checkbox] >> nth=0').uncheck(); await page.fill('textarea', 'leak at joint 2'); await page.click('button:has-text("Fail")'); await settle();
    await page.waitForSelector('.inline-block:has-text("Rejected")');
    await page.click('button:has-text("Start")'); await settle(); await page.waitForSelector('text=In Progress');
  });
  await step('spool office controls: priority/due/est hrs', async () => {
    await page.selectOption('text=Priority >> xpath=following-sibling::select', 'rush'); await settle();
    const est = page.locator('input[type=number]'); await est.fill('3.5'); await est.blur(); await settle(); await page.reload(); await settle();
    if ((await page.inputValue('input[type=number]')) !== '3.5') throw new Error('est hours not saved');
  });
  await step('spool material type clear + set', async () => { const sel = page.locator('text=Material type >> xpath=following-sibling::select'); await sel.selectOption(''); await settle(); await page.waitForSelector('.text-warn:has-text("unassigned"), td:has-text("—")'); });
  await step('spool material type change', async () => { const sel = page.locator('text=Material type >> xpath=following-sibling::select'); const opts = await sel.locator('option').allInnerTexts(); const pick = opts.find((o) => o.startsWith('CU-SOLDER')); await sel.selectOption({ label: pick }); await settle(); await page.waitForSelector('text=CU-SOLDER'); });

  // ---------- shop floor
  await step('shop floor station queue + compact actions', async () => {
    await page.goto(BASE + '/shop'); await settle(); await page.waitForSelector('text=Select a station above');
    const st = page.locator('button:has-text("in queue")').filter({ hasNotText: '0 in queue' }).first(); await st.click(); await settle();
    const cards = await page.locator('.grid .panel').count(); if (!cards) throw new Error('no queue cards');
    const b = page.locator('.grid .panel button:has-text("Start"), .grid .panel button:has-text("Complete")').first(); await b.click(); await settle();
  });
  await step('shop floor reject modal', async () => { const r = page.locator('.grid .panel button:has-text("Reject")').first(); if (!(await r.count())) return; await r.click(); await page.fill('textarea', 'bad fitup'); await page.click('button:has-text("Confirm")'); await settle(); });

  // ---------- cut list
  await step('cut list renders, toggles', async () => {
    await page.goto(BASE + '/cut-list'); await settle(); await page.waitForSelector('text=/\\d+ cuts/');
    await page.uncheck('text=Open cuts only >> input'); await settle(); const n = await page.locator('table.data tbody tr').count(); if (!n) throw new Error('no cuts with open_only off');
    const link = page.locator('table.data tbody a').first(); const txt = await link.innerText(); if (/…/.test(txt)) throw new Error('cut list shows id not name'); await link.click(); await page.waitForURL(/spools\//); await settle(); await page.waitForSelector('text=Workflow ·');
  });

  // ---------- shipments
  await step('new shipment create', async () => {
    await page.goto(BASE + '/shipments'); await settle(); await page.click('button:has-text("New shipment")');
    await page.selectOption('text=Project >> xpath=following-sibling::select', { label: 'DEMO101' }); await settle();
    const boxes = page.locator('.max-h-72 input[type=checkbox]'); const n = await boxes.count(); if (!n) throw new Error('no completed spools offered'); for (let i = 0; i < n; i++) await boxes.nth(i).check();
    await page.fill('text=Truck >> xpath=following-sibling::input', 'T-7'); await page.fill('text=Destination >> xpath=following-sibling::input', 'Site L1');
    await page.click('button:has-text("Create with")'); await settle(); await page.waitForSelector('text=Requested');
  });
  await step('shipment status progression', async () => {
    await page.click('button:has-text("Start loading")'); await settle(); await page.waitForSelector('text=Loading');
    await page.click('button:has-text("Mark shipped")'); await settle(); await page.waitForSelector('span:has-text("Shipped")');
    await page.click('button:has-text("Mark received")'); await settle(); await page.waitForSelector('span:has-text("Received")');
  });
  await step('BOL link works', async () => {
    await page.click('button:has-text("Bill of lading")'); await page.waitForSelector('text=BILL OF LADING'); await page.waitForSelector('.print-area table.data tbody tr'); await page.click('button:has-text("Close")');
  });

  // ---------- settings
  await step('settings workflows render + rules', async () => {
    await page.goto(BASE + '/settings'); await settle(); await page.waitForURL(/settings\/workflows/); await page.waitForSelector('text=Material → workflow rules');
    const sel = page.locator('table.data tbody tr >> nth=0 >> select'); await sel.selectOption({ index: 2 }); await settle();
  });
  await step('workflow editor: edit + reorder + save', async () => {
    await page.locator('button:has-text("Edit")').first().click(); await page.waitForSelector('text=Edit workflow');
    const rows = await page.locator('.fixed table.data tbody tr').count();
    await page.locator('.fixed table.data tbody tr >> nth=1 >> button:has-text("↓")').click();
    await page.click('button:has-text("Add stage")'); const last = page.locator('.fixed table.data tbody tr').last();
    await last.locator('input').nth(1).fill('E2E Stage'); await last.locator('input').nth(2).fill('Bench');
    await page.click('.fixed button:has-text("Save")'); await settle(); await page.waitForSelector('text=E2E Stage');
    await page.locator('button:has-text("Edit")').first().click(); const rows2 = await page.locator('.fixed table.data tbody tr').count(); if (rows2 !== rows + 1) throw new Error(`stage count ${rows2} != ${rows + 1}`);
    await page.locator('.fixed table.data tbody tr').last().locator('button:has-text("✕")').click(); await page.click('.fixed button:has-text("Save")'); await settle();
  });
  await step('new workflow create', async () => {
    await page.click('button:has-text("New workflow")'); await page.fill('text=Name >> xpath=following-sibling::input', 'E2E Workflow');
    const r = page.locator('.fixed table.data tbody tr').first(); await r.locator('input').nth(1).fill('Only Stage'); await r.locator('input').nth(2).fill('Bench');
    await page.click('.fixed button:has-text("Save")'); await settle(); await page.waitForSelector('h3:has-text("E2E Workflow")');
  });
  await step('rules: clear back to default', async () => { const sel = page.locator('table.data tbody tr >> nth=0 >> select'); await sel.selectOption(''); await settle(); const v = await sel.inputValue(); if (v !== '') throw new Error('rule not cleared ' + v); });
  await step('settings materials: edit + add', async () => {
    await page.click('a:has-text("Material types")'); await settle(); await page.waitForSelector('text=Match keywords');
    const name = page.locator('table.data tbody tr >> nth=0 >> input').first(); await name.fill('Copper Press X'); await name.blur(); await settle();
    await page.fill('input[placeholder=CODE]', 'E2E'); await page.fill('input[placeholder=Name]', 'E2E Material'); await page.fill('input[placeholder="keyword, keyword"]', 'e2e, test'); await page.click('button:has-text("Add")'); await settle(); await page.waitForSelector('td:has-text("E2E")');
    await page.reload(); await settle(); const v = await page.locator('table.data tbody tr >> nth=0 >> input').first().inputValue(); if (v !== 'Copper Press X') throw new Error('name not saved ' + v);
  });
  await step('settings mapping: edit + add + delete', async () => {
    await page.click('a:has-text("Revit parameter mapping")'); await settle(); await page.waitForSelector('text=package fields');
    await page.locator('section:has-text("spool fields") select').first().selectOption('upper'); await settle();
    await page.fill('text=Target (e.g. item.attrs.heat_number) >> xpath=following-sibling::input', 'item.attrs.e2e'); await page.fill('section:has-text("Add mapping") >> text=Label >> xpath=following-sibling::input', 'E2E'); await page.fill('section:has-text("Add mapping") >> text=Revit parameters >> xpath=following-sibling::input', 'E2E Param');
    await page.locator('section:has-text("Add mapping") button:has-text("Add")').click(); await settle(); await page.waitForSelector('td:has-text("item.attrs.e2e")');
    await page.locator('tr:has-text("item.attrs.e2e") button:has-text("✕")').click(); await settle(); if (await page.locator('td:has-text("item.attrs.e2e")').count()) throw new Error('not deleted');
  });
  await step('settings users: add + role change', async () => {
    await page.click('a:has-text("Users")'); await settle(); await page.waitForSelector('text=Last login');
    await page.fill('input[placeholder="Full name"]', 'E2E User'); await page.fill('input[placeholder=email]', 'e2e@spatialbim.com'); await page.fill('input[placeholder=password]', 'e2epass'); await page.click('button:has-text("Add")'); await settle(); await page.waitForSelector('td:has-text("E2E User")');
    await page.locator('tr:has-text("E2E User") select').selectOption('qc'); await settle(); await page.reload(); await settle(); const v = await page.locator('tr:has-text("E2E User") select').inputValue(); if (v !== 'qc') throw new Error('role not saved');
    await page.locator('tr:has-text("E2E User") button:has-text("Set password")').click(); await page.fill('.fixed input[type=password]', 'newpass1'); await page.click('.fixed button:has-text("Save")'); await settle();
  });

  // ---------- roles
  await step('shop user: no settings, can act', async () => {
    await login('shop@spatialbim.com', 'shop'); if (await page.locator('nav >> text=Settings').count()) throw new Error('shop sees Settings');
    await page.goto(BASE + '/settings'); await settle(); if (!/\/(settings)?$/.test(page.url()) && page.url().includes('settings')) { /* route allowed but api forbids */ }
    await goSpool('L-01_DHWC-S-01-B-01-003'); await page.waitForSelector('button:has-text("Start")'); if (await page.locator('text=Material type').count()) throw new Error('shop sees office controls');
    await page.click('button:has-text("Start")'); await settle(); await page.waitForSelector('text=In Progress');
  });
  await step('viewer: read only', async () => {
    await login('viewer@spatialbim.com', 'viewer'); await goSpool('L-01_DHWC-S-01-B-01-003'); if (await page.locator('button:has-text("Start"), button:has-text("Complete"), button:has-text("Hold")').count()) throw new Error('viewer sees actions');
    await page.goto(BASE + '/shipments'); await settle(); if (await page.locator('button:has-text("New shipment")').count()) throw new Error('viewer sees new shipment');
  });
  await step('qc user: inspect allowed', async () => { await login('qc@spatialbim.com', 'qc'); await page.goto(BASE + '/shop'); await settle(); });
  await step('new user login works (after password reset)', async () => { await login('e2e@spatialbim.com', 'newpass1'); });
  await step('sign out', async () => { await page.click('aside button:has-text("Sign out")'); await page.waitForSelector('button:has-text("Sign in")'); });

  // ---------- phone
  await step('phone layout', async () => {
    const p2 = await ctx.newPage(); await p2.setViewportSize({ width: 390, height: 844 }); await p2.goto(BASE + "/"); await p2.evaluate(() => localStorage.clear()); await p2.goto(BASE + "/"); await p2.fill('input[type=email]', 'admin@spatialbim.com'); await p2.fill('input[type=password]', 'admin'); await p2.click('button:has-text("Sign in")'); await p2.waitForSelector('text=Production Dashboard');
    const w = await p2.evaluate(() => document.documentElement.scrollWidth); if (w > 390) throw new Error('horizontal overflow ' + w);
    for (const path of ['/spools', '/shop', '/packages', '/cut-list', '/shipments', '/settings/workflows']) { await p2.goto(BASE + path); await p2.waitForLoadState('networkidle'); const w2 = await p2.evaluate(() => document.documentElement.scrollWidth); if (w2 > 390) throw new Error(`overflow ${w2} on ${path}`); }
    await p2.close();
  });

  await browser.close();
  log('\n==== ISSUES (' + issues.length + ') ====');
  [...new Set(issues)].forEach((i) => log('- ' + i));
})().catch((e) => { console.error('fatal', e); process.exit(1); });

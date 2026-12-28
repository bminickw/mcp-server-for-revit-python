// Second browser suite: Revit push and re-push, reopen for rework, cancel/reinstate package, shop-floor QC,
// field receiving, inline error messages, phone modals. Same setup as smoke.cjs: node e2e/scenarios.cjs
const { chromium } = require('playwright');
const BASE = 'http://127.0.0.1:5173', API = 'http://127.0.0.1:8000/api/v1';
const issues = [];
const step = async (name, fn) => { try { await fn(); console.log('  ok  ', name); } catch (e) { issues.push(`[${name}] ${e.message.split('\n')[0]}`); console.log('  FAIL', name, '->', e.message.split('\n')[0]); } };
const tok = async (e, p) => (await (await fetch(API + '/auth/login/json', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ email: e, password: p }) })).json()).access_token;
const apiCall = async (t, method, path, body) => { const r = await fetch(API + path, { method, headers: { 'content-type': 'application/json', Authorization: 'Bearer ' + t }, body: body ? JSON.stringify(body) : undefined }); const txt = await r.text(); if (r.status >= 400) throw new Error(`${method} ${path} ${r.status} ${txt.slice(0, 120)}`); return txt ? JSON.parse(txt) : null; };
const push = async (pkgName, spools, replace = true) => { const r = await fetch(API + '/ingest/revit', { method: 'POST', headers: { 'content-type': 'application/json', 'X-API-Key': 'dev-ingest-key' }, body: JSON.stringify({ source: { file_name: 'PUSH101-PMI-10-ZZ-3D-P-00001.rvt', pushed_by: 'e2e' }, project: { job_code: 'PUSH101', name: 'Pushed Job' }, replace_items: replace, packages: [{ name: pkgName, sheet_number: pkgName, sheet_name: 'Level 1 Domestic Water', level: 'L1', spools }] }) }); if (r.status >= 400) throw new Error('push ' + r.status + ' ' + await r.text()); return r.json(); };
const mkItems = (p, n, mat = 'Copper Type L', spec = 'Copper Press') => Array.from({ length: n }, (_, i) => i % 2 ? { revit_unique_id: `${p}-${i}`, item_number: String(i + 1), category: 'MEP Fabrication Pipework', description: 'Pipe', size: '2"', length_in: 30 + i * 10, material: mat, specification: spec } : { revit_unique_id: `${p}-${i}`, item_number: String(i + 1), category: 'MEP Fabrication Pipework', description: 'Elbow', size: '2"', material: mat, specification: spec, joint_count: 2 });

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') { const t = m.text(); if (!t.includes('React DevTools')) issues.push(`console.${m.type()}: ${t.slice(0, 200)} @ ${page.url()}`); } });
  page.on('pageerror', (e) => issues.push(`pageerror: ${e.message} @ ${page.url()}`));
  page.on('response', async (r) => { if (r.status() >= 500 && r.url().includes('/api/')) issues.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  page.on('dialog', (d) => d.accept());
  const settle = async () => { await page.waitForLoadState('networkidle'); await page.waitForTimeout(150); };
  const login = async (email, pw) => { await page.goto(BASE + '/'); await page.evaluate(() => localStorage.clear()); await page.goto(BASE + '/'); await page.fill('input[type=email]', email); await page.fill('input[type=password]', pw); await page.click('button:has-text("Sign in")'); await page.waitForSelector('text=Production Dashboard'); };
  const admin = await tok('admin@spatialbim.com', 'admin');

  // ---- Revit push -> UI
  await step('revit push creates project/package/spools visible in UI', async () => {
    const res = await push('L1-DW-01', [{ name: 'L1-DW-01-001', service: 'DCW', level: 'L1', items: mkItems('a', 4) }, { name: 'L1-DW-01-002', service: 'DHW', level: 'L1', material_hint: 'carbon steel weld', items: mkItems('b', 3, 'Carbon Steel A53', 'Sch 40 Weld') }]);
    if (!res.project_created) throw new Error('project not created ' + JSON.stringify(res).slice(0, 200));
    await login('brandon@spatialbim.com', 'office');
    await page.click('aside nav >> text=Projects'); await settle(); await page.click('text=Pushed Job'); await settle();
    await page.waitForSelector('a:has-text("L1-DW-01")'); await page.waitForSelector('text=1 pending approval');
  });
  await step('approve from project detail table; spools got workflows by material', async () => {
    await page.click('button:has-text("Approve")'); await settle(); await page.waitForSelector('.inline-block:has-text("Approved")');
    await page.click('a:has-text("L1-DW-01")'); await settle();
    const rows = await page.locator('table.data tbody tr').allInnerTexts();
    if (!rows.some((r) => r.includes('L1-DW-01-001') && r.includes('CU-PRESS'))) throw new Error('copper spool not CU-PRESS: ' + rows.join(' | '));
    if (!rows.some((r) => r.includes('L1-DW-01-002') && r.includes('CS-WELD'))) throw new Error('steel spool not CS-WELD: ' + rows.join(' | '));
  });
  await step('re-push bumps revision and replaces items', async () => {
    await push('L1-DW-01', [{ name: 'L1-DW-01-001', service: 'DCW', level: 'L1', items: mkItems('a', 6) }, { name: 'L1-DW-01-002', service: 'DHW', level: 'L1', material_hint: 'carbon steel weld', items: mkItems('b', 3, 'Carbon Steel A53', 'Sch 40 Weld') }, { name: 'L1-DW-01-003', service: 'DHWC', level: 'L1', items: mkItems('c', 2) }]);
    await page.reload(); await settle(); await page.waitForSelector('text=rev 2');
    await page.waitForSelector('a:has-text("L1-DW-01-003")');
    await page.click('a:has-text("L1-DW-01-001")'); await settle(); await page.waitForSelector('button:has-text("Items (6)")');
    const st = await page.locator('.inline-block').first().innerText(); if (!/Not Started/i.test(st)) throw new Error('status ' + st);
  });
  await step('new spool from re-push is approved (package already approved) and startable', async () => {
    await page.goto(BASE + '/spools?q=L1-DW-01-003'); await settle(); await page.click('a:has-text("L1-DW-01-003")'); await settle();
    await page.click('button:has-text("Start")'); await settle(); await page.waitForSelector('text=In Progress');
  });

  // ---- reopen for rework
  const forceComplete = async (name) => { const sp = (await apiCall(admin, 'GET', '/spools?q=' + name)).items[0]; for (let i = 0; i < 8; i++) { const d = await apiCall(admin, 'GET', `/spools/${sp.id}`); if (d.status === 'complete') return d; await apiCall(admin, 'POST', `/spools/${sp.id}/action`, { action: 'complete', data: { force: true, photos: ['p.jpg'] } }); } };
  await step('reopen a complete spool for rework from UI', async () => {
    await forceComplete('L1-DW-01-002');
    await page.goto(BASE + '/spools?status=complete'); await settle(); await page.locator('table.data tbody a').first().click(); await settle();
    await page.click('button:has-text("Reopen for rework")'); await page.waitForSelector('text=Reopen finished spool');
    await page.selectOption('.fixed select', { index: 1 }); await page.fill('textarea', 'field found a leak'); await page.click('button:has-text("Confirm")'); await settle();
    await page.waitForSelector('.inline-block:has-text("Rejected")'); await page.click('button:has-text("History (")'); await page.waitForSelector('text=field found a leak');
    await page.click('button:has-text("Start")'); await settle(); await page.waitForSelector('text=In Progress');
  });

  // ---- cancel / reinstate package
  await step('cancel and reinstate package', async () => {
    await page.goto(BASE + '/packages'); await settle(); await page.click('a:has-text("L1-DW-01")'); await settle();
    await page.click('button:has-text("Cancel package")'); await settle(); await page.waitForSelector('.inline-block:has-text("Cancelled")');
    await page.goto(BASE + '/shop'); await settle(); const txt = await page.locator('main').innerText(); if (txt.includes('L1-DW-01-')) throw new Error('cancelled spools still on shop floor');
    await page.goto(BASE + '/packages?status=cancelled'); await settle(); await page.click('a:has-text("L1-DW-01")'); await settle();
    await page.click('button:has-text("Reinstate")'); await settle(); await page.waitForSelector('.inline-block:has-text("In Progress")');
  });

  // ---- shop floor QC as qc user
  await step('qc user inspects from the shop floor', async () => {
    // drive a copper spool to QC via API
    const sp = (await apiCall(admin, 'GET', '/spools?q=L1-DW-01-001')).items[0];
    for (let i = 0; i < 6; i++) { const d = await apiCall(admin, 'GET', `/spools/${sp.id}`); if (d.current_stage_kind === 'qc') break; await apiCall(admin, 'POST', `/spools/${sp.id}/action`, { action: 'complete', data: { force: true } }); }
    await login('qc@spatialbim.com', 'qc'); await page.goto(BASE + '/shop'); await settle();
    await page.click('main button:has-text("QC")'); await settle();
    const card = page.locator('.grid .panel:has-text("L1-DW-01-001")'); await card.waitFor();
    await card.locator('button:has-text("Inspect")').click(); await page.waitForSelector('text=QC inspection');
    await page.click('.fixed button:has-text("Pass")'); await settle();
    if (await page.locator('.grid .panel:has-text("L1-DW-01-001")').count()) throw new Error('spool still in QC queue after pass');
  });
  await step('qc user cannot start a shop stage (clear error)', async () => {
    await page.click('main button:has-text("Material")'); await settle();
    const b = page.locator('.grid .panel button:has-text("Start")').first(); if (!(await b.count())) return;
    await b.click(); await settle(); await page.waitForSelector('text=/can only be worked by/');
  });

  // ---- field receiving
  await step('field user receives a shipped load', async () => {
    await forceComplete('L1-DW-01-003');
    const comp = (await apiCall(admin, 'GET', '/spools?status=complete&limit=50')).items; if (!comp.length) throw new Error('no complete spools');
    const sh = await apiCall(admin, 'POST', '/shipments', { project_id: comp[0].project_id, shipment_number: 'SH-FIELD-1', truck: 'T-2', destination: 'Site', spool_ids: comp.filter((s) => s.project_id === comp[0].project_id).map((s) => s.id).slice(0, 2) });
    await apiCall(admin, 'PATCH', `/shipments/${sh.id}`, { status: 'loading' }); await apiCall(admin, 'PATCH', `/shipments/${sh.id}`, { status: 'shipped' });
    await login('field@spatialbim.com', 'field'); await page.goto(BASE + '/shipments'); await settle();
    const panel = page.locator('section:has-text("SH-FIELD-1")'); await panel.locator('button:has-text("Mark received")').click(); await settle();
    await panel.locator('span:has-text("Received")').first().waitFor();
    await panel.locator('a').first().click(); await settle(); await page.waitForSelector('.inline-block:has-text("Received")');
    if (await page.locator('button:has-text("Start"), button:has-text("Hold"), button:has-text("Reopen")').count()) throw new Error('field sees actions on received spool');
  });

  // ---- admin misc
  await login('admin@spatialbim.com', 'admin');
  await step('dashboard rejected/on hold link + every spool status filter', async () => {
    await page.click('text=Rejected / on hold'); await page.waitForURL(/status=rejected/); await settle();
    for (const s of ['not_started', 'in_progress', 'on_hold', 'rejected', 'complete', 'shipped', 'received']) { await page.goto(BASE + '/spools?status=' + s); await settle(); await page.waitForSelector('text=/\\d+ spools/'); }
  });
  await step('duplicate user email shows inline error', async () => {
    await page.goto(BASE + '/settings/users'); await settle();
    await page.fill('input[placeholder="Full name"]', 'Dup'); await page.fill('input[placeholder=email]', 'shop@spatialbim.com'); await page.fill('input[placeholder=password]', 'x1234'); await page.click('button:has-text("Add")'); await page.waitForSelector('text=Email already registered');
  });
  await step('duplicate material code shows inline error', async () => {
    await page.goto(BASE + '/settings/materials'); await settle(); await page.fill('input[placeholder=CODE]', 'CU-PRESS'); await page.fill('input[placeholder=Name]', 'Dup'); await page.click('button:has-text("Add")'); await page.waitForSelector('text=already exists');
  });
  await step('mapping transform + required persist', async () => {
    await page.goto(BASE + '/settings/mapping'); await settle();
    const row = page.locator('tr:has-text("spool.service")'); await row.locator('select').selectOption('upper'); await settle(); await row.locator('input[type=checkbox]').first().check(); await settle();
    await page.reload(); await settle(); const r2 = page.locator('tr:has-text("spool.service")');
    if ((await r2.locator('select').inputValue()) !== 'upper') throw new Error('transform not saved'); if (!(await r2.locator('input[type=checkbox]').first().isChecked())) throw new Error('required not saved');
  });
  await step('workflow editor: removing an occupied stage shows the server message', async () => {
    await page.goto(BASE + '/settings/workflows'); await settle();
    const panel = page.locator('section:has-text("Copper Press")'); await panel.locator('button:has-text("Edit")').click(); await page.waitForSelector('text=Edit workflow');
    await page.locator('.fixed table.data tbody tr >> nth=0 >> button:has-text("✕")').click(); await page.click('.fixed button:has-text("Save")'); await settle();
    await page.waitForSelector('text=/Cannot remove stage/'); await page.click('.fixed button:has-text("Cancel")');
  });
  await step('invalid token -> back to login without errors', async () => {
    await page.evaluate(() => localStorage.setItem('sbfab.token', 'garbage')); await page.goto(BASE + '/spools'); await page.waitForSelector('button:has-text("Sign in")', { timeout: 8000 });
  });
  issues.splice(0, issues.length, ...issues.filter((i) => !/HTTP 40[19]|status of (401|409|422)/.test(i)));

  // ---- phone: detail pages and modals
  await step('phone: spool detail, modals, settings editor without horizontal overflow', async () => {
    const p2 = await ctx.newPage(); p2.on('pageerror', (e) => issues.push('phone pageerror ' + e.message)); await p2.setViewportSize({ width: 390, height: 844 });
    await p2.goto(BASE + '/'); await p2.evaluate(() => localStorage.clear()); await p2.goto(BASE + '/'); await p2.fill('input[type=email]', 'admin@spatialbim.com'); await p2.fill('input[type=password]', 'admin'); await p2.click('button:has-text("Sign in")'); await p2.waitForSelector('text=Production Dashboard');
    const ok = async (label) => { const w = await p2.evaluate(() => document.documentElement.scrollWidth); if (w > 390) throw new Error(`overflow ${w} at ${label}`); };
    await p2.goto(BASE + '/spools'); await p2.waitForLoadState('networkidle'); await p2.locator('table.data tbody a').first().click(); await p2.waitForSelector('text=Workflow ·'); await ok('spool detail');
    for (const t of ['Cuts', 'Joints', 'QC', 'History']) { await p2.click(`button:has-text("${t}")`); await ok('tab ' + t); }
    if (await p2.locator('button:has-text("Hold")').count()) { await p2.click('button:has-text("Hold")'); await p2.waitForSelector('text=Put spool on hold'); await ok('hold modal'); await p2.click('button:has-text("Cancel")'); }
    await p2.goto(BASE + '/settings/workflows'); await p2.waitForLoadState('networkidle'); await p2.locator('button:has-text("Edit")').first().click(); await p2.waitForSelector('text=Edit workflow'); await ok('workflow editor'); await p2.click('.fixed button:has-text("Cancel")');
    await p2.goto(BASE + '/shipments'); await p2.waitForLoadState('networkidle'); await p2.click('button:has-text("New shipment")'); await p2.waitForSelector('text=New shipment'); await ok('new shipment modal'); await p2.click('button:has-text("Cancel")');
    await p2.goto(BASE + '/packages'); await p2.waitForLoadState('networkidle'); await p2.locator('table.data tbody a').first().click(); await p2.waitForLoadState('networkidle'); await p2.click('button:has-text("Bill of materials")'); await ok('package bom');
    await p2.close();
  });

  await browser.close();
  console.log('\n==== ISSUES (' + issues.length + ') ===='); [...new Set(issues)].forEach((i) => console.log('- ' + i));
})().catch((e) => { console.error('fatal', e); process.exit(1); });

"""Randomized API stress test with invariant checks (not collected by pytest).
Run against a live API seeded with demo data: python tests/stress_api.py SEED STEPS"""
import sys, random, json, httpx, datetime as dt
SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 1
STEPS = int(sys.argv[2]) if len(sys.argv) > 2 else 400
rnd = random.Random(SEED)
B = 'http://127.0.0.1:8000/api/v1'
c = httpx.Client(timeout=30)
def tok(e, p): return c.post(B + '/auth/login/json', json={'email': e, 'password': p}).json()['access_token']
H = {r: {'Authorization': 'Bearer ' + tok(f'{r}@spatialbim.com', r)} for r in ('shop', 'qc', 'field', 'viewer')}
H['admin'] = {'Authorization': 'Bearer ' + tok('admin@spatialbim.com', 'admin')}
H['office'] = {'Authorization': 'Bearer ' + tok('brandon@spatialbim.com', 'office')}
K = {'X-API-Key': 'dev-ingest-key'}
problems = []
def prob(msg): problems.append(msg); print('PROBLEM:', msg)
def req(method, path, hdr='admin', **kw):
    r = c.request(method, B + path, headers=H[hdr] if isinstance(hdr, str) else hdr, **kw)
    if r.status_code >= 500: prob(f'{r.status_code} {method} {path} {kw.get("json")} -> {r.text[:200]}')
    elif r.status_code >= 400:
        try:
            d = r.json()['detail']
            if not isinstance(d, (str, list)): prob(f'bad error detail {method} {path}: {r.text[:200]}')
        except Exception: prob(f'non-json error {method} {path}: {r.text[:200]}')
    return r
def get(path, hdr='admin'):
    r = req('GET', path, hdr); return r.json() if r.status_code == 200 else None

DONE = {'complete', 'shipped', 'received', 'installed'}
def check_invariants(tag=''):
    spools = get('/spools?limit=1000')['items']; packages = get('/packages'); dash = get('/dashboard/summary'); stations = get('/stations')
    if dash['spools_total'] != len(spools): prob(f'{tag} dashboard total {dash["spools_total"]} != {len(spools)}')
    by = {}
    for s in spools:
        by[s['status']] = by.get(s['status'], 0) + 1
        if not (0 <= s['percent_complete'] <= 100): prob(f'{tag} pct out of range {s["name"]} {s["percent_complete"]}')
        if s['status'] in DONE and s['percent_complete'] != 100: prob(f'{tag} done but pct {s["percent_complete"]} {s["name"]}')
        if s['status'] in DONE and s['current_stage_id']: prob(f'{tag} done spool still has stage {s["name"]}')
        if s['status'] not in DONE and s['workflow_id'] and not s['current_stage_id']: prob(f'{tag} active spool has no stage {s["name"]} {s["status"]}')
        if (s['actual_hours'] or 0) < 0: prob(f'{tag} negative hours {s["name"]}')
    for k, exp in (('not_started', 'spools_not_started'), ('in_progress', 'spools_in_progress'), ('complete', 'spools_complete'), ('rejected', 'spools_rejected'), ('on_hold', 'spools_on_hold')):
        if by.get(k, 0) != dash[exp]: prob(f'{tag} dashboard {exp} {dash[exp]} != {by.get(k,0)}')
    # package status derived from spools
    for p in packages:
        ss = [s['status'] for s in spools if s['package_id'] == p['id']]
        if p['spool_count'] != len(ss): prob(f'{tag} pkg spool_count {p["name"]}')
        if p['status'] in ('pending_approval', 'cancelled') or not ss: continue
        if all(x in DONE for x in ss):
            want = 'shipped' if all(x in ('shipped', 'received', 'installed') for x in ss) else 'complete'
        elif any(x != 'not_started' for x in ss): want = 'in_progress'
        else: want = 'approved'
        if p['status'] != want: prob(f'{tag} pkg {p["name"]} status {p["status"]} want {want} from {ss}')
        if p['spools_complete'] != sum(1 for x in ss if x in DONE): prob(f'{tag} pkg spools_complete {p["name"]}')
    # station queues: spools in approved/in_progress packages, not done, at a station stage
    live_pk = {p['id'] for p in packages if p['status'] in ('approved', 'in_progress')}
    wfs = get('/workflows'); stage_station = {st['id']: st['station'] for w in wfs for st in w['stages']}
    want_q = {}
    for s in spools:
        if s['package_id'] in live_pk and s['status'] not in DONE and s['current_stage_id'] in stage_station and stage_station[s['current_stage_id']]:
            want_q[stage_station[s['current_stage_id']]] = want_q.get(stage_station[s['current_stage_id']], 0) + 1
    got_q = {st['station']: st['queue'] for st in stations}
    for k in set(want_q) | {k for k, v in got_q.items() if v}:
        if want_q.get(k, 0) != got_q.get(k, 0): prob(f'{tag} station queue {k}: api {got_q.get(k,0)} want {want_q.get(k,0)}')
    # detail consistency for a sample
    for s in rnd.sample(spools, min(4, len(spools))):
        d = get(f'/spools/{s["id"]}')
        if d is None: prob(f'{tag} detail 404 {s["id"]}'); continue
        if d['status'] != s['status'] or d['percent_complete'] != s['percent_complete']: prob(f'{tag} detail/summary mismatch {s["name"]}')
        if d['current_stage_id'] and d['current_stage_id'] not in {st['id'] for st in d['stages']}: prob(f'{tag} current stage not in workflow stages {s["name"]}')
        cuts_done = sum(1 for x in d['cuts'] if x['is_complete'])
        if d['status'] in DONE and d['stages'] and any(st['kind'] == 'cut' for st in d['stages']) and cuts_done < len(d['cuts']) and not any(e['data'].get('force') for e in d['events']) and len(d['cuts']) and d['events'] and not any(e['action'] == 'skip' for e in d['events']):
            pass  # cuts may be re-opened after completion via PATCH; not an invariant
    return spools, packages

def push(job, pkgname, spools, replace=True, pending=False):
    payload = {'source': {'file_name': f'{job}-PMI-10-ZZ-3D-P-00001.rvt', 'pushed_by': 'stress'}, 'project': {'job_code': job, 'name': f'Job {job}'}, 'replace_items': replace,
               'packages': [{'name': pkgname, 'sheet_number': pkgname, 'sheet_name': 'Stress sheet', 'level': 'L1', 'spools': spools}]}
    return req('POST', '/ingest/revit', K, json=payload)

def mk_spool(name, kind='cu', n_items=4):
    mats = {'cu': ('Copper Type L', 'Copper Press', '90 Elbow Press', '1 1/2"'), 'cs': ('Carbon Steel A53 Gr B', 'Sch 40 Weld', '90 LR Elbow BW', '4"'), 'pvc': ('PVC Sch 40', 'Solvent Weld', 'PVC 90', '2"'), 'none': ('Mystery Metal', 'Unknown', 'Thing', '3"')}[kind]
    items = []
    for i in range(n_items):
        it = {'revit_unique_id': f'{name}-{i}', 'item_number': str(i + 1), 'category': 'MEP Fabrication Pipework', 'material': mats[0], 'specification': mats[1], 'size': mats[3], 'service': 'DCW'}
        if i % 2: it.update(description='Pipe', length_in=round(rnd.uniform(6, 240), 2))
        else: it.update(description=mats[2], joint_count=2)
        items.append(it)
    return {'name': name, 'service': 'DCW', 'level': 'L1', 'items': items, 'joint_count': rnd.choice([None, 3, 6])}

# ---------------- run
check_invariants('initial')
jobs = ['STR' + str(SEED)]
push(jobs[0], 'S-01', [mk_spool(f'S-01-{i:03d}', rnd.choice(['cu', 'cs', 'pvc', 'none'])) for i in range(1, 5)])
actions = ['start', 'complete', 'reject', 'hold', 'release', 'note', 'skip']
roles = ['admin', 'office', 'shop', 'qc', 'field', 'viewer']
n5xx_before = len(problems)
for step in range(STEPS):
    spools, packages = get('/spools?limit=1000')['items'], get('/packages')
    op = rnd.random()
    try:
        if op < 0.45 and spools:
            s = rnd.choice(spools); a = rnd.choice(actions); role = rnd.choice(roles)
            body = {'action': a}
            if a in ('reject', 'hold', 'note'): body['notes'] = f'{a} step {step}'
            if a == 'reject' and rnd.random() < 0.5:
                d = get(f'/spools/{s["id"]}'); 
                if d['stages']: body['stage_id'] = rnd.choice(d['stages'])['id']
            if a == 'complete' and rnd.random() < 0.3: body['data'] = {'force': True}
            if a == 'complete' and rnd.random() < 0.3: body['data'] = {**body.get('data', {}), 'photos': ['x.jpg']}
            req('POST', f'/spools/{s["id"]}/action', role, json=body)
        elif op < 0.52 and spools:
            s = rnd.choice(spools); d = get(f'/spools/{s["id"]}')
            for cjob in d['cuts']:
                if rnd.random() < 0.6: req('PATCH', f'/cuts/{cjob["id"]}', rnd.choice(['shop', 'admin', 'viewer']), json={'is_complete': rnd.random() < 0.8, 'heat_number': f'H{step}'})
        elif op < 0.58 and spools:
            s = rnd.choice(spools); role = rnd.choice(['shop', 'qc', 'admin'])
            req('POST', f'/spools/{s["id"]}/joints/generate', role)
            d = get(f'/spools/{s["id"]}')
            for j in d['joints']:
                if rnd.random() < 0.5: req('PATCH', f'/joints/{j["id"]}', role, json={'status': rnd.choice(['complete', 'inspected', 'pending', 'rejected'])})
        elif op < 0.66 and spools:
            s = rnd.choice(spools); d = get(f'/spools/{s["id"]}')
            rw = rnd.choice(d['stages'])['id'] if d['stages'] and rnd.random() < 0.7 else None
            req('POST', f'/spools/{s["id"]}/inspections', rnd.choice(['qc', 'shop', 'admin', 'office']), json={'result': rnd.choice(['pass', 'fail']), 'defects': 'd', 'checklist': [{'item': 'a', 'ok': True}], 'rework_stage_id': rw})
        elif op < 0.72 and spools:
            s = rnd.choice(spools); mts = get('/material-types'); wfs = get('/workflows')
            body = rnd.choice([{'priority': rnd.choice(['low', 'normal', 'high', 'rush', 'hold'])}, {'due_date': rnd.choice([None, '2027-02-01', (dt.date.today() - dt.timedelta(days=3)).isoformat()])},
                               {'material_type_id': rnd.choice(mts)['id']}, {'material_type_id': ''}, {'workflow_id': rnd.choice(wfs)['id']}, {'estimated_hours': rnd.choice([None, 2.5, 0])}])
            req('PATCH', f'/spools/{s["id"]}', rnd.choice(['office', 'shop', 'admin']), json=body)
        elif op < 0.76 and packages:
            p = rnd.choice(packages)
            if p['status'] == 'pending_approval' and rnd.random() < 0.7: req('POST', f'/packages/{p["id"]}/approve', rnd.choice(['office', 'shop', 'admin']))
            else: req('PATCH', f'/packages/{p["id"]}', 'office', json=rnd.choice([{'priority': 'rush'}, {'due_date': '2027-03-01'}, {'workflow_id': None}, {'status': rnd.choice(['cancelled', 'approved', 'pending_approval'])}]))
        elif op < 0.82:
            # re-push: same package with changes (drop an item, add items, change material), maybe a new package
            job = jobs[0]; pk = rnd.choice(['S-01', f'S-{rnd.randint(2, 4):02d}'])
            sp = [mk_spool(f'{pk}-{i:03d}', rnd.choice(['cu', 'cs', 'pvc', 'none']), n_items=rnd.randint(1, 6)) for i in range(1, rnd.randint(2, 5))]
            push(job, pk, sp, replace=rnd.random() < 0.7)
        elif op < 0.88:
            comp = [s for s in spools if s['status'] == 'complete']
            shs = get('/shipments')
            if comp and rnd.random() < 0.5:
                pid = comp[0]['project_id']; grp = [s['id'] for s in comp if s['project_id'] == pid][:rnd.randint(1, 3)]
                req('POST', '/shipments', rnd.choice(['shop', 'office', 'field', 'viewer']), json={'project_id': pid, 'shipment_number': f'SH-{step}', 'spool_ids': grp})
            elif shs:
                sh = rnd.choice(shs); body = rnd.choice([{'status': rnd.choice(['requested', 'loading', 'shipped', 'received'])}, {'add_spool_ids': [rnd.choice(spools)['id']]}, {'remove_spool_ids': [x['id'] for x in sh['spools'][:1]]}, {'truck': 'T1'}])
                req('PATCH', f'/shipments/{sh["id"]}', rnd.choice(['shop', 'office', 'field']), json=body)
                req('GET', f'/shipments/{sh["id"]}/bol')
        elif op < 0.93:
            wfs = get('/workflows'); w = rnd.choice(wfs)
            st = [{k: v for k, v in x.items() if k not in ('id', 'workflow_id')} for x in w['stages']]
            r = rnd.random()
            if r < 0.3 and len(st) > 1: st.pop(rnd.randrange(len(st)))
            elif r < 0.6: st.insert(rnd.randrange(len(st) + 1), {'sequence': 0, 'code': f'X{step}', 'name': f'Extra {step}', 'kind': rnd.choice(['cut', 'assemble', 'qc', 'weld', 'finish']), 'station': rnd.choice(['Bench', 'Saw 1', None, ' QC ']), 'allowed_roles': ['shop', 'office', 'admin'], 'requires_photo': rnd.random() < 0.2, 'checklist': ['a']})
            else: rnd.shuffle(st)
            for i, x in enumerate(st): x['sequence'] = i + 1
            req('PATCH', f'/workflows/{w["id"]}', 'office', json={'stages': st, 'is_default': rnd.random() < 0.1})
        else:
            mts = get('/material-types'); wfs = get('/workflows'); m = rnd.choice(mts)
            if rnd.random() < 0.5: req('PUT', '/workflow-rules', 'office', json={'material_type_id': m['id'], 'workflow_id': rnd.choice(wfs)['id'], 'project_id': None})
            else:
                rules = get('/workflow-rules')
                if rules: req('DELETE', f'/workflow-rules/{rnd.choice(rules)["id"]}', 'office')
            req('PATCH', f'/material-types/{m["id"]}', 'office', json={'match_keywords': rnd.choice([['copper', 'press'], [], ['x']]), 'is_active': rnd.random() < 0.9})
    except Exception as e:
        prob(f'exception at step {step}: {e!r}')
    if step % 25 == 24: check_invariants(f'step {step}')
check_invariants('final')
# read-only endpoints sweep
for path in ['/cut-list', '/cut-list?open_only=false', '/joint-log', '/stations', '/parameter-mappings/export', '/shipments', '/users', '/workflow-rules']:
    req('GET', path, 'admin')
for p in get('/packages'): req('GET', f'/packages/{p["id"]}/bom'); req('GET', f'/packages/{p["id"]}/spools')
print(f'\nSEED {SEED}: {STEPS} steps, {len(problems)} problems')
for p in problems: print(' -', p)

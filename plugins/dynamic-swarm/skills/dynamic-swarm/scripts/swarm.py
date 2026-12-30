"""Non-interactive coordination ledger. The host launches each claimed agent turn."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import re
import sqlite3
import sys
import uuid

from swarm_budget import DEFAULTS, plan, priced_usd


SCHEMA = """
PRAGMA user_version=3;
CREATE TABLE run(goal TEXT, config TEXT, finished TEXT, root_tokens INTEGER, root_usd REAL,
                 root_usd_known INTEGER DEFAULT 1);
CREATE TABLE tasks(
    id TEXT PRIMARY KEY, spec TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
    reservation TEXT, wave TEXT, host TEXT, charge_tokens INTEGER, charge_usd REAL, measured INTEGER,
    note TEXT, queued_seq INTEGER, ended_seq INTEGER, recovery TEXT
);
CREATE TABLE waves(id TEXT PRIMARY KEY, state TEXT NOT NULL, proposals TEXT NOT NULL, review_text TEXT NOT NULL);
CREATE TABLE events(
    seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, src TEXT NOT NULL, dst TEXT NOT NULL,
    task TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL, ts TEXT NOT NULL,
    message_key TEXT UNIQUE
);
"""
ACTIVE = ('claimed', 'running', 'waiting')
FINAL = ('done', 'failed', 'blocked', 'cancelled')
IDENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z')


def now():
    return datetime.now(timezone.utc).isoformat()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def emit(db, kind, src='root', dst='root', task='', status='', detail='', key=None):
    row = db.execute(
        'INSERT INTO events(kind,src,dst,task,status,detail,ts,message_key) VALUES(?,?,?,?,?,?,?,?)',
        (kind, src, dst, task, status, detail, now(), key))
    return row.lastrowid


@contextmanager
def connection(path, create=False):
    if create:
        with path.open('xb'):
            pass
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=rw', uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        if create:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)
        db.execute('BEGIN IMMEDIATE')
        if not create:
            # Keep the pre-v2 version marker: it selects the legacy implicit limits.
            version = db.execute('PRAGMA user_version').fetchone()[0]
            require(version <= 3, 'This journal requires a newer version of swarm.py.')
            columns = {row[1] for row in db.execute('PRAGMA table_info(tasks)')}
            require(columns, 'Initialize a run first.')
            for name, kind in [('note', 'TEXT'), ('queued_seq', 'INTEGER'),
                               ('ended_seq', 'INTEGER'), ('recovery', 'TEXT')]:
                if name not in columns:
                    db.execute(f'ALTER TABLE tasks ADD COLUMN {name} {kind}')
            if 'root_usd_known' not in {r[1] for r in db.execute('PRAGMA table_info(run)')}:
                db.execute('ALTER TABLE run ADD COLUMN root_usd_known INTEGER DEFAULT 1')
                # Old ledgers retained an earlier USD total on token-only updates.
                db.execute('UPDATE run SET root_usd_known=0 WHERE root_tokens>0')
            if version == 2:
                db.execute('PRAGMA user_version=3')
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def task_rows(db):
    return [dict(row) | {'spec': json.loads(row['spec'])}
            for row in db.execute('SELECT * FROM tasks ORDER BY rowid')]


def agent_id(row):
    return row['spec'].get('target') or row['id']


def roster(rows):
    result = {'root': {'host': '/root', 'depth': 0, 'state': 'running'}}
    confirmed = [r for r in rows if r['host']]
    for row in sorted(confirmed, key=lambda r: json.loads(r['reservation'])['confirmed_seq']):
        result[agent_id(row)] = dict(host=row['host'], depth=row['spec']['depth'],
                                     state=row['state'])
    return result


def check_config(config):
    require(isinstance(config, dict), 'Configuration must be a JSON object.')
    extra = config.keys() - DEFAULTS.keys()
    require(not extra, 'Unknown settings: ' + ', '.join(sorted(extra)))
    json.dumps(config, allow_nan=False)
    plan(config, [], [], {})


def run_config(db, run):
    config = json.loads(run['config'])
    # Journals written before automatic dispatch left their defaults implicit.
    if db.execute('PRAGMA user_version').fetchone()[0] < 2:
        config = dict(max_agents=4, max_starts=12, min_complexity=2, token_budget=24000) | config
    return config


def completed(rows):
    return {r['id'] for r in rows if r['state'] == 'done' or r['recovery']}


def check_local_work(spec, rows):
    missing = set(spec['depends_on']) - completed(rows)
    require(not missing, 'Requires completed tasks: ' + ', '.join(sorted(missing)))
    busy = {scope for r in rows if r['state'] in ACTIVE for scope in r['spec'].get('scopes', [])}
    require(not busy.intersection(spec.get('scopes', [])), 'Write scope already reserved.')


def total_usd(values):
    """Propagate unknown amounts, avoiding binary rounding when adding prices."""
    total = Decimal(0)
    for value in values:
        if value is None:
            return None
        total += Decimal(str(value))
    return float(total)


def coordinator_usd(run):
    return run['root_usd'] if run['root_usd_known'] else None


def preview(db, only=None):
    run = db.execute('SELECT * FROM run').fetchone()
    config = run_config(db, run)
    rows = task_rows(db)
    agents = roster(rows)
    active = [json.loads(r['reservation']) for r in rows if r['state'] in ACTIVE]
    spent = dict(tokens=run['root_tokens'] + sum(r['charge_tokens'] or 0 for r in rows),
                 usd=total_usd([coordinator_usd(run)] +
                               [r['charge_usd'] for r in rows if r['charge_tokens'] is not None]),
                 coordinator_usd_known=bool(run['root_usd_known']),
                 done=completed(rows),
                 started=sum(bool(r['reservation']) for r in rows))
    reasons, candidates = {}, []
    occupied = {agent_id(r) for r in rows if r['state'] in ACTIVE}
    busy = {scope for r in rows if r['state'] in ACTIVE for scope in r['spec'].get('scopes', [])}
    for r in rows:
        if r['state'] != 'queued' or (only is not None and r['id'] not in only):
            continue
        s = r['spec']
        parent = agents[s['parent']]
        target = s.get('target')
        if busy.intersection(s.get('scopes', [])):
            reasons[r['id']] = 'write scope already reserved'
        elif not target and parent['state'] not in ('running', 'waiting'):
            reasons[r['id']] = 'requesting agent is idle; coordinator can take over or requeue'
        elif target and target in occupied:
            reasons[r['id']] = 'target agent already has an active assignment'
        else:
            causal_depth = 1 + max(parent['depth'], agents.get(target, {}).get('depth', 0))
            candidates.append(s | {'depth': max(s['depth'], causal_depth)})
    result = plan(config, candidates, active, spent)
    by_id = {s['id']: s for s in candidates}
    result['deferred'].update(reasons)
    result['selected'] = [item | {'assignment': by_id[item['id']]} for item in result['selected']]
    result['booked_tokens'] = spent['tokens']
    result['outstanding_tokens'] = sum(a['tokens'] for a in active)
    result['pending_dispatch'] = [r['id'] for r in rows if r['state'] == 'claimed']
    return result


def get_task(db, name):
    row = db.execute('SELECT * FROM tasks WHERE id=?', (name,)).fetchone()
    require(row is not None, f'Unknown task {name}.')
    return dict(row) | {'spec': json.loads(row['spec'])}


def get_wave(db, name):
    row = db.execute('SELECT * FROM waves WHERE id=?', (name,)).fetchone()
    require(row is not None, f'Unknown wave {name}.')
    return row['state'], json.loads(row['proposals'])


def same_terms(old, new):
    return all(old.get(k) == new.get(k) for k in
               ('id', 'input_tokens', 'output_tokens', 'usd', 'assignment',
                'input_usd_per_million', 'output_usd_per_million'))


def queue(db, a):
    require(IDENT.fullmatch(a.id) and a.id != 'root', 'Use a unique alphanumeric task ID.')
    require(a.title.strip() and a.result.strip(), 'Supply an assignment and an expected result.')
    rows = task_rows(db)
    agents = roster(rows)
    require(a.parent in agents, 'Register the requesting agent first.')
    require(a.target is None or (a.target in agents and a.target != 'root'),
            'Follow-up target must be a registered worker.')
    ids = {r['id'] for r in rows}
    require(set(a.after) <= ids, 'Queue each prerequisite before its dependents.')
    spec = dict(id=a.id, title=a.title, result=a.result, parent=a.parent, target=a.target,
                evidence=a.evidence, complexity=a.complexity, priority=a.priority,
                depends_on=a.after, parallelizable=not a.serial,
                depth=1 + max(agents[a.parent]['depth'], agents.get(a.target, {}).get('depth', 0)))
    if a.scope:
        require(all(IDENT.fullmatch(scope) for scope in a.scope),
                'Use a shared alphanumeric scope label, with optional hyphens or underscores.')
        spec['scopes'] = sorted(set(a.scope))
    for key in ('input_tokens', 'output_tokens'):
        if getattr(a, key) is not None:
            require(getattr(a, key) >= 0, 'Token estimates must be nonnegative.')
            spec[key] = getattr(a, key)
    if a.id in ids:
        # Depth is recomputed on claim and can change when an agent is resumed.
        stored = get_task(db, a.id)['spec']
        require(stored == spec | {'depth': stored['depth']}, 'This task ID already has different terms.')
        return dict(queued=a.id, duplicate=True)
    identity = ('parent', 'target', 'title', 'result', 'scopes', 'depends_on', 'evidence')
    for row in rows:
        if row['state'] in (*ACTIVE, 'queued'):
            require(any(spec.get(k) != row['spec'].get(k) for k in identity),
                    f"Assignment already pending as {row['id']}. Check state before retrying.")
    require(spec['depth'] == 1 or bool(a.evidence.strip()), 'Give the evidence for a recursive turn.')
    seq = emit(db, 'decision', src=a.parent, task=a.title, detail=f'Queued {a.id}. {a.evidence}')
    db.execute('INSERT INTO tasks(id,spec,queued_seq) VALUES(?,?,?)', (a.id, json.dumps(spec), seq))
    return dict(queued=a.id, depth=spec['depth'])


def wave_text(wave, p):
    lines = [f'Wave {wave or "(no starts)"}  |  {p["n"]} ready agent turn(s)  |  '
             f'{p["booked_tokens"]:,} tokens booked, {p["outstanding_tokens"]:,} reserved']
    if p['pending_dispatch']:
        lines.append('  Check host before retrying claimed jobs: ' + ', '.join(p['pending_dispatch']))
    for r in p['selected']:
        s = r['assignment']
        dollars = 'unpriced' if r['usd'] is None else f'USD {r["usd"]:.6f} est.'
        lines += [f'  {r["id"]}  {s["parent"]} -> {s.get("target") or r["id"]}  '
                  f'complexity {s["complexity"]}/5, depth {s["depth"]}  '
                  f'{r["input_tokens"]:,} in + {r["output_tokens"]:,} out, {dollars}',
                  f'    {s["title"]}  |  Return: {s["result"]}']
        if s['evidence']:
            lines.append('    Evidence: ' + s['evidence'])
    lines.append('  Estimated wave total: ' + f'{sum(x["tokens"] for x in p["selected"]):,} tokens')
    if p['selected'] and all(x['usd'] is not None for x in p['selected']):
        lines[-1] += f', USD {sum(x["usd"] for x in p["selected"]):.6f}'
    limits = p['limits']
    starts = limits["starts_remaining"]
    tokens = limits["token_headroom"]
    lines.append(f'  {limits["usage_state"].capitalize()} usage  |  {limits["free_slots"]} '
                 'worker seat(s) in plan  |  ' +
                 ('no local start cap' if starts is None else f'{starts} starts left'))
    if tokens is not None:
        lines.append(f'  {tokens:,} tokens available after reserving '
                     f'{limits["reserve_tokens"]:,} for completion')
    if limits['usd_headroom'] is not None:
        lines.append(f'  USD {limits["usd_headroom"]:.6f} available for this wave')
    lines += [f'  Held {key}: {reason}' for key, reason in p['deferred'].items()]
    return '\n'.join(lines)


def verify_wave(db, proposals):
    ids = [r['id'] for r in proposals]
    fresh = {r['id']: r for r in preview(db, ids)['selected']}
    require(all(r['id'] in fresh and same_terms(r, fresh[r['id']]) for r in proposals),
            'Admission changed. Replan with propose.')
    return fresh


def settle(db, a):
    r = get_task(db, a.id)
    require(r['state'] in ('running', 'waiting'), 'Only confirmed running/waiting jobs can settle.')
    measured = a.input_tokens is not None or a.output_tokens is not None
    reservation = json.loads(r['reservation'])
    if measured:
        require(a.input_tokens is not None and a.output_tokens is not None
                and min(a.input_tokens, a.output_tokens) >= 0, 'Supply both measured token counts.')
        tokens = a.input_tokens + a.output_tokens
        usd = None
        if reservation['usd'] is not None:
            usd = float(priced_usd(a.input_tokens, a.output_tokens, reservation['input_usd_per_million'],
                                   reservation['output_usd_per_million']))
    else:
        tokens, usd = reservation['tokens'], reservation['usd']
    emit(db, 'usage', dst=agent_id(r), task=r['spec']['title'],
         detail=f'{tokens} tokens ({"measured" if measured else "reservation estimate"}).')
    seq = emit(db, 'status', dst=agent_id(r), task=r['spec']['title'], status=a.state, detail=a.note)
    db.execute('UPDATE tasks SET state=?,charge_tokens=?,charge_usd=?,measured=?,note=?,ended_seq=? WHERE id=?',
               (a.state, tokens, usd, measured, a.note, seq, a.id))
    return dict(task=a.id, state=a.state, tokens=tokens, source='measured' if measured else 'estimated',
                estimated_usd=usd)


def recover(db, a):
    """Link fresh evidence to one unsuccessful task without rewriting its history."""
    original = get_task(db, a.id)
    replacement = get_task(db, a.replacement)
    require(original['state'] in ('failed', 'blocked', 'cancelled') and not original['recovery'],
            'Expected an unrecovered failed, blocked or cancelled task.')
    require(replacement['state'] == 'done' and replacement['note'] and replacement['note'].strip(),
            'Supply a successful replacement with recorded evidence.')
    # Older tasks lack sequence numbers. Only new replacements are eligible.
    queued = replacement['queued_seq']
    require(queued and queued > (original['ended_seq'] or 0),
            'Queue the replacement after the unsuccessful attempt.')
    require(set(original['spec'].get('scopes', [])) <= set(replacement['spec'].get('scopes', [])),
            'The replacement must cover the original write scopes.')
    rows = task_rows(db)
    check_local_work(original['spec'], rows)
    for row in rows:
        recovery = json.loads(row['recovery']) if row['recovery'] else None
        require(not recovery or recovery['replacement'] != a.replacement,
                'This replacement already covers a different task.')
        if (row['id'] in original['spec']['depends_on'] and
                row['id'] not in replacement['spec']['depends_on']):
            ready = recovery['seq'] if recovery else row['ended_seq']
            require((ready or 0) < queued, 'Replacement must respect original dependencies.')
    seq = emit(db, 'decision', task=original['spec']['title'],
               detail=f'Recovered {a.id} with {a.replacement}. {a.note}')
    record = dict(replacement=a.replacement, note=a.note, seq=seq)
    db.execute('UPDATE tasks SET recovery=? WHERE id=?', (json.dumps(record), a.id))
    return dict(task=a.id, recovery=record)


def inspect_state(db, run):
    rows = task_rows(db)
    agents = roster(rows)
    result = db.execute("SELECT detail FROM events WHERE kind='close' ORDER BY seq DESC LIMIT 1").fetchone()
    if run['finished']:
        agents['root']['state'] = run['finished']
    for row in rows:
        row['assignment'] = row.pop('spec')
        for key in ('reservation', 'recovery'):
            if row[key]:
                row[key] = json.loads(row[key])
        if row['measured'] is not None:
            row['measured'] = bool(row['measured'])
    reserved = [r['reservation'] for r in rows if r['state'] in ACTIVE]
    charged = [r for r in rows if r['charge_tokens'] is not None]
    usage = dict(worker_measured_tokens=sum(r['charge_tokens'] for r in charged if r['measured']),
                 worker_estimated_tokens=sum(r['charge_tokens'] for r in charged if not r['measured']),
                 worker_estimated_usd=total_usd(r['charge_usd'] for r in charged),
                 reserved_tokens=sum(item['tokens'] for item in reserved),
                 reserved_usd=total_usd(item['usd'] for item in reserved),
                 admissions=sum(bool(r['reservation']) for r in rows),
                 confirmed_turns=sum(bool(r['host']) for r in rows),
                 coordinator_reported_tokens=run['root_tokens'], coordinator_reported_usd=coordinator_usd(run))
    return dict(goal=run['goal'], finished=run['finished'], result=result['detail'] if result else None,
                agents=agents, usage=usage, config=run_config(db, run), tasks=rows,
                pending_dispatch=[r['id'] for r in rows if r['state'] == 'claimed'],
                waves=[dict(w) for w in db.execute('SELECT id,state FROM waves ORDER BY rowid DESC LIMIT 10')])


def change_config(db, a, run):
    config = run_config(db, run)
    if a.cmd == 'limits':
        require(a.remaining is None or 0 <= a.remaining <= 100, 'Use 0 to 100 for remaining quota.')
        require(a.slots is None or a.slots >= 0, 'Free slots must be nonnegative.')
        last = config.get('usage') or {}
        require(a.slots is not None or a.remaining is not None, 'Supply a slot or quota reading.')
        snap = dict(last)
        sampled = now()
        if a.slots is not None:
            snap.update(available_slots=a.slots, slots_as_of=sampled)
        elif 'available_slots' in last:
            snap['slots_as_of'] = last.get('slots_as_of', last.get('as_of'))
        if a.remaining is not None:
            snap.update(remaining_pct=a.remaining, as_of=sampled)
        config['usage'] = snap
    else:
        patch = json.loads(a.settings.read_text(encoding='utf-8-sig'))
        require(isinstance(patch, dict) and 'usage' not in patch, 'Use limits to update usage.')
        prices = ('input_usd_per_million', 'output_usd_per_million')
        if db.execute('SELECT 1 FROM tasks WHERE reservation IS NOT NULL LIMIT 1').fetchone():
            require(all(k not in patch or patch[k] == config.get(k) for k in prices),
                    'Start a new run to change prices after dispatch.')
        config.update(patch)
    check_config(config)
    db.execute('UPDATE run SET config=?', (json.dumps(config),))
    emit(db, 'limit', detail='Updated ' + ('usage snapshot' if a.cmd == 'limits' else 'run settings')
         + ': ' + json.dumps(snap if a.cmd == 'limits' else patch))
    return config


def initialize(a):
    # Validate before taking the path exclusively so a corrected init can retry.
    config = json.loads(a.settings.read_text(encoding='utf-8-sig')) if a.settings else {}
    require(isinstance(config, dict), 'Configuration must be a JSON object.')
    if a.host_max_agents is not None:
        config['host_max_agents'] = a.host_max_agents
    check_config(config)
    with connection(a.db, create=True) as db:
        db.execute('INSERT INTO run(goal,config,root_tokens,root_usd) VALUES(?,?,0,0)',
                   (a.goal, json.dumps(config)))
        emit(db, 'root', task=a.goal, status='running', detail='Automatic dispatch at available capacity.')
    return dict(database=str(a.db.resolve()), goal=a.goal, dispatch='automatic')


def dispatch(db, a):
    if hasattr(a, 'note'):
        require(a.note.strip(), 'Supply nonempty evidence or a specific reason.')
    run = db.execute('SELECT * FROM run').fetchone()
    require(run is not None, 'Initialize a run first.')
    if a.cmd == 'state':
        return inspect_state(db, run)
    if a.cmd == 'inbox':
        return [dict(row) for row in db.execute(
            "SELECT seq,src,kind,detail FROM events WHERE dst=? AND seq>? AND "
            "kind IN ('ask','finding','progress','followup') ORDER BY seq", (a.agent, a.after))]
    require(not run['finished'], 'This run has finished.')
    if a.cmd in ('limits', 'configure'):
        return change_config(db, a, run)
    if a.cmd == 'queue':
        return queue(db, a)
    if a.cmd == 'propose':
        p = preview(db)
        db.execute("UPDATE waves SET state='superseded' WHERE state IN ('ready','proposed','approved')")
        wave = None
        if p['n']:
            wave = uuid.uuid4().hex[:12]
            db.execute('INSERT INTO waves VALUES(?,?,?,?)', (wave, 'ready', json.dumps(p['selected']),
                                                             wave_text(wave, p)))
        emit(db, 'decision', detail=wave_text(wave, p))
        return dict(wave=wave, **p) if a.json else wave_text(wave, p)
    if a.cmd == 'review':
        get_wave(db, a.wave)
        return db.execute('SELECT review_text FROM waves WHERE id=?', (a.wave,)).fetchone()[0]
    if a.cmd == 'decline':
        state, _ = get_wave(db, a.wave)
        require(state in ('ready', 'approved', 'proposed'), 'Wave is no longer pending.')
        db.execute("UPDATE waves SET state='declined' WHERE id=?", (a.wave,))
        emit(db, 'decision', detail=f'Wave {a.wave} withdrawn.')
        return dict(wave=a.wave, state='declined')
    if a.cmd == 'claim':
        state, proposals = get_wave(db, a.wave)
        require(state in ('ready', 'approved'), 'Wave is not ready. Replan with propose.')
        term = next((r for r in proposals if r['id'] == a.id), None)
        require(term, 'Task was not part of this wave.')
        r = get_task(db, a.id)
        require(r['state'] == 'queued', 'Already claimed or settled. Check host state before retrying.')
        remaining = [s for s in proposals if get_task(db, s['id'])['state'] == 'queued']
        entry = verify_wave(db, remaining)[a.id]
        ts = entry.pop('assignment')
        db.execute("UPDATE tasks SET state='claimed', reservation=?, spec=?, wave=? WHERE id=?",
                   (json.dumps(entry), json.dumps(ts), a.wave, a.id))
        emit(db, 'decision', task=ts['title'], detail=f'Claimed {a.id} for wave {a.wave}.')
        if all(get_task(db, s['id'])['state'] != 'queued' for s in proposals):
            db.execute("UPDATE waves SET state='dispatched' WHERE id=?", (a.wave,))
        agents = roster(task_rows(db))
        return dict(task=ts, requester=agents[ts['parent']]['host'],
                    target_host=agents[ts['target']]['host'] if ts['target'] else None,
                    reservation=entry)
    if a.cmd in ('started', 'unstarted'):
        r = get_task(db, a.id)
        require(r['state'] == 'claimed', 'Expected a claimed task.')
        s = r['spec']
        if a.cmd == 'unstarted':
            seq = emit(db, 'decision', detail=f'Host did not start {a.id}. {a.note}')
            db.execute("UPDATE tasks SET state='failed',charge_tokens=0,charge_usd=0,note=?,ended_seq=? WHERE id=?",
                       (a.note, seq, a.id))
            return dict(task=a.id, state='failed')
        agents = roster(task_rows(db))
        require(a.host and a.host == a.host.strip(), 'Record the exact host-returned agent identity.')
        target = agent_id(r)
        if s['target']:
            require(a.host == agents[target]['host'], 'Expected the existing worker host identity.')
            emit(db, 'followup', s['parent'], target, s['title'], detail=s['evidence'])
            seq = emit(db, 'status', s['parent'], target, s['title'], 'running', a.host)
        else:
            require(a.host not in [t['host'] for t in agents.values()], 'Host identity already registered.')
            seq = emit(db, 'spawn', s['parent'], target, s['title'], 'running', a.host)
        reservation = json.loads(r['reservation']) | {'confirmed_at': now(), 'confirmed_seq': seq}
        db.execute("UPDATE tasks SET state='running',host=?,reservation=? WHERE id=?",
                   (a.host, json.dumps(reservation), a.id))
        return dict(task=a.id, agent=target, host=a.host)
    if a.cmd == 'message':
        prior = db.execute('SELECT * FROM events WHERE message_key=?', (a.key,)).fetchone()
        if prior:
            require((prior['src'], prior['dst'], prior['kind'], prior['detail']) ==
                    (a.src, a.dst, a.kind, a.note), 'Message key reused with different content.')
            return dict(seq=prior['seq'], duplicate=True)
        agents = roster(task_rows(db))
        require(a.src in agents and a.dst in agents, 'Both endpoints must be registered agents.')
        return dict(seq=emit(db, a.kind, a.src, a.dst, detail=a.note, key=a.key))
    if a.cmd == 'status':
        r = get_task(db, a.id)
        require(r['state'] in ('running', 'waiting'), 'Expected a live turn.')
        db.execute('UPDATE tasks SET state=?,note=? WHERE id=?', (a.state, a.note, a.id))
        emit(db, 'status', dst=agent_id(r), task=r['spec']['title'], status=a.state, detail=a.note)
        return dict(task=a.id, state=a.state)
    if a.cmd == 'settle':
        return settle(db, a)
    if a.cmd == 'recover':
        return recover(db, a)
    if a.cmd == 'resolve':
        r = get_task(db, a.id)
        require(r['state'] == 'queued', 'Only queued work can be resolved by the coordinator.')
        if a.state == 'done':
            check_local_work(r['spec'], task_rows(db))
        seq = emit(db, 'decision', task=r['spec']['title'], detail=f'Coordinator marked {a.id} {a.state}. {a.note}')
        db.execute('UPDATE tasks SET state=?,note=?,ended_seq=? WHERE id=?', (a.state, a.note, seq, a.id))
        return dict(task=a.id, state=a.state)
    if a.cmd == 'root-usage':
        from math import isfinite
        known = a.usd is not None or (run['root_usd_known'] and a.tokens == run['root_tokens'])
        if a.usd is None:
            require(json.loads(run['config']).get('usd_budget') is None,
                    'Dollar budgeting requires a cumulative coordinator USD estimate.')
            a.usd = run['root_usd']
        require(a.tokens >= run['root_tokens'] and isfinite(a.usd) and a.usd >= run['root_usd'],
                'Use cumulative coordinator-only totals, increasing or unchanged.')
        db.execute('UPDATE run SET root_tokens=?,root_usd=?,root_usd_known=?', (a.tokens, a.usd, known))
        emit(db, 'usage', detail=f'Coordinator cumulative {a.tokens} tokens, USD {a.usd if known else "unknown"}.')
        return dict(root_tokens=a.tokens, root_usd=a.usd if known else None)
    if a.cmd == 'finish':
        rows = task_rows(db)
        require(all(r['state'] in FINAL for r in rows),
                'Resolve pending tasks and reconcile all claimed/running turns before finishing.')
        if a.state == 'done':
            unresolved = {r['id'] for r in rows} - completed(rows)
            require(not unresolved, 'Recover unsuccessful tasks before finishing done: ' +
                    ', '.join(sorted(unresolved)))
        db.execute('UPDATE run SET finished=?', (a.state,))
        emit(db, 'close', task=run['goal'], status=a.state, detail=a.note)
        return dict(state=a.state, result=a.note)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('db', type=Path, help='path to a single run database')
    subs = p.add_subparsers(dest='cmd', required=True)
    c = subs.add_parser('init', help='create a new run')
    c.add_argument('goal')
    c.add_argument('--settings', type=Path)
    c.add_argument('--host-max-agents', type=int, help='host ceiling including the coordinator')
    c = subs.add_parser('limits', help='record freshly read account and free-slot limits')
    c.add_argument('--remaining', type=float, help='minimum remaining percentage across applicable windows')
    c.add_argument('--slots', type=int, help='additional free host worker slots')
    subs.add_parser('configure', help='merge a settings JSON file').add_argument('settings', type=Path)
    c = subs.add_parser('queue', help='queue independent work for automatic dispatch')
    c.add_argument('id')
    c.add_argument('title')
    c.add_argument('--result', required=True)
    c.add_argument('--parent', default='root')
    c.add_argument('--target', help='resume an idle logical agent, including the requester')
    c.add_argument('--evidence', default='')
    c.add_argument('--after', nargs='+', default=[])
    c.add_argument('--scope', action='append', help='exclusive write label, repeat for multiple scopes')
    c.add_argument('--serial', action='store_true')
    c.add_argument('--complexity', type=int, choices=range(1, 6), default=3)
    c.add_argument('--priority', type=int, default=0)
    c.add_argument('--input-tokens', type=int)
    c.add_argument('--output-tokens', type=int)
    subs.add_parser('propose', help='replace the pending wave and show its exact terms').add_argument(
        '--json', action='store_true')
    subs.add_parser('review', help='print a wave summary without prompting').add_argument('wave')
    subs.add_parser('decline').add_argument('wave')
    c = subs.add_parser('claim', help='atomically reserve one ready job immediately before host dispatch')
    c.add_argument('wave')
    c.add_argument('id')
    c = subs.add_parser('started', help='acknowledge a successful host dispatch')
    c.add_argument('id')
    c.add_argument('host')
    c = subs.add_parser('unstarted', help='record a confirmed host rejection')
    c.add_argument('id')
    c.add_argument('note')
    c = subs.add_parser('message', help='append one peer or self message to the shared inbox')
    c.add_argument('src')
    c.add_argument('dst')
    c.add_argument('kind', choices=('finding','progress','ask','followup'))
    c.add_argument('note')
    c.add_argument('--key', required=True, help='stable unique delivery ID for retries')
    c = subs.add_parser('inbox')
    c.add_argument('agent')
    c.add_argument('--after', type=int, default=0, help='last seen event sequence number')
    for cmd, states in [('status', ('running','waiting')), ('settle', FINAL), ('resolve', FINAL)]:
        c = subs.add_parser(cmd)
        c.add_argument('id')
        c.add_argument('state', choices=states)
        c.add_argument('note')
        if cmd == 'settle':
            c.add_argument('--input-tokens', type=int)
            c.add_argument('--output-tokens', type=int)
    c = subs.add_parser('recover', help='link an unsuccessful job to a new verified replacement')
    c.add_argument('id')
    c.add_argument('replacement')
    c.add_argument('note')
    c = subs.add_parser('root-usage')
    c.add_argument('tokens', type=int)
    c.add_argument('--usd', type=float)
    c = subs.add_parser('finish')
    c.add_argument('state', choices=FINAL)
    c.add_argument('note')
    subs.add_parser('state')
    return p


def main():
    a = parser().parse_args()
    try:
        if a.cmd == 'init':
            output = json.dumps(initialize(a), indent=2)
        else:
            with connection(a.db) as db:
                out = dispatch(db, a)
                output = printable(out) if isinstance(out, str) else json.dumps(out, indent=2, allow_nan=False)
        print(output)
    except (OSError, sqlite3.Error, ValueError, TypeError, EOFError, OverflowError, DecimalException) as err:
        print(f'swarm: {err}', file=sys.stderr)
        return 2
    return 0


def printable(out):
    return '\n'.join(''.join(c if c.isprintable() else ' ' for c in line)
                     for line in out.split('\n'))


if __name__ == '__main__':
    sys.exit(main())

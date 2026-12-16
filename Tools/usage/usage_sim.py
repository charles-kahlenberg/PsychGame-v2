"""Replay every recorded request under different policies and price it.
Run: python sim.py   (reads ~/.claude/projects/*Psych*; Opus 5.5 API prices as the unit)"""
import json, glob, os, collections, datetime as dt
root = os.path.expanduser('~/.claude/projects')
READ, WRITE, OUT = 0.20 / 1e6, 8 / 1e6, 20 / 1e6   # Opus 5.5 $/token: cache read, 1h write, output
HALF = 'sonnet-5-5 is exactly 0.5x each of these'
seen, sessions, compacts, models = set(), [], [], collections.defaultdict(collections.Counter)
for f in sorted(glob.glob(root + '/*Psych*/*.jsonl'), key=os.path.getmtime):
    reqs = {}
    for l in open(f, encoding='utf-8'):
        try: d = json.loads(l)
        except ValueError: continue
        if d.get('compactMetadata'): compacts.append((d['compactMetadata'].get('preTokens'), d['compactMetadata'].get('postTokens'), d['compactMetadata'].get('trigger')))
        m = d.get('message')
        if not isinstance(m, dict) or not m.get('usage') or m.get('model') == '<synthetic>' or d.get('isSidechain'): continue
        if m['id'] in seen: continue
        u = m['usage']; it = (u.get('iterations') or [u])[0]
        size = sum(it.get(k) or 0 for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
        out = sum(i.get('output_tokens', 0) for i in (u.get('iterations') or [u]) if i.get('type') != 'advisor_message')
        if size:
            reqs[m['id']] = (dt.datetime.fromisoformat(d['timestamp'][:19]), size, out, it.get('cache_creation_input_tokens') or 0, m['model'])
    seen |= set(reqs)
    if reqs:
        s = sorted(reqs.values()); sessions.append(s)
        for r in s: models[r[0].strftime('%Y-%m')][r[4]] += 1

def replay(cap=10**9, reread=0, summary=15000, warm=False, outx=1.0, idle_reset=False, trim=0):
    """cap: compact whenever context would exceed it. reread: tokens re-read after each compaction.
    warm: never let the 1h cache expire."""
    cost, n = 0.0, 0
    for s in sessions:
        base = min(s[0][1], 80000) - trim; ctx = s[0][1] - trim; prev = s[0]
        cost += (s[0][1] - s[0][3]) * READ + max(0, s[0][3] - trim) * WRITE + s[0][2] * OUT * outx
        for r in s[1:]:
            delta = r[1] - prev[1]
            if delta < 0: ctx = max(base, ctx + delta); delta = 0      # a real compaction/clear in the log
            gap = (r[0] - prev[0]).total_seconds() / 3600
            if idle_reset and gap > 1 and ctx > base + summary + reread:
                ctx = base + summary + reread; cost += summary * OUT + ctx * WRITE + delta * WRITE + r[2] * OUT * outx
                ctx += delta; n += 1; prev = r; continue
            if ctx + delta > cap and ctx > base + summary + reread:
                cost += ctx * READ + summary * OUT                       # the summarising call
                ctx = base + summary + reread; cost += (summary + reread) * WRITE; n += 1
            if gap > 1 and not warm: cost += (ctx + delta) * WRITE       # cold cache: everything rewritten
            else: cost += ctx * READ + delta * WRITE
            ctx += delta; cost += r[2] * OUT * outx; prev = r
    return cost, n

reqs = sum(map(len, sessions))
actual = sum((r[1] - r[3]) * READ + r[3] * WRITE + r[2] * OUT for s in sessions for r in s)
base_cost = replay()[0]
print(f'{len(sessions)} sessions, {reqs} requests (all priced as Opus 5.5)')
print(f'recorded ${actual:.0f} | replay with no changes ${base_cost:.0f} ({100*(base_cost/actual-1):+.1f}% model error)')
print('\ncompact/fresh-session threshold -> cost, saving (by tokens re-read after each reset)')
for reread in (0, 20000, 60000):
    res = {c: replay(cap=c * 1000, reread=reread) for c in (90,100,110,120,130,140,150,160,180,200,250,300,400,600)}
    best = min(res, key=lambda c: res[c][0])
    print(f' reread {reread//1000}k: ' + '  '.join(f'{c}k=${v:.0f}' for c, (v, _) in res.items()))
    print(f'   best {best}k: -{100*(1-res[best][0]/base_cost):.0f}% with {res[best][1]} resets; 200k: -{100*(1-res[200][0]/base_cost):.0f}% with {res[200][1]} resets')
print(f'\nnever letting the cache go cold: -{100*(1-replay(warm=True)[0]/base_cost):.1f}%')
for x in (0.75, 0.55):
    print(f'output tokens x{x} (all thinking removed is ~x0.55): -{100*(1-replay(outx=x)[0]/base_cost):.1f}%')
# floor for the same requests and the same output: pay output, write each new token once, re-read only the startup context
floor = 0
for s in sessions:
    base = min(s[0][1], 80000)
    grown = sum(max(0, b[1] - a[1]) for a, b in zip(s, s[1:]))
    for label, B in (('floor', base),):
        floor += B * WRITE + grown * WRITE + (len(s) - 1) * B * READ + sum(r[2] for r in s) * OUT
print(f'\nhard floor, same work, history free: ${floor:.0f} (-{100*(1-floor/base_cost):.0f}%)')
print('parts of floor: output $%.0f, new content $%.0f, startup context $%.0f' % (
    sum(r[2] for s in sessions for r in s) * OUT,
    sum(min(s[0][1],80000) + sum(max(0, b[1]-a[1]) for a, b in zip(s, s[1:])) for s in sessions) * WRITE,
    sum(min(s[0][1],80000) * (len(s)-1) for s in sessions) * READ))
print('\nmodel by month:', {k: dict(v) for k, v in sorted(models.items())})
print('recorded compactions:', len(compacts), compacts[:8])

print('\n--- combined policies (reread 20k after each reset) ---')
def show(name, mult=1.0, **k):
    c = replay(**k)[0] * mult; print(f'{name:58} ${c:5.0f}  -{100*(1-c/base_cost):.0f}%')
show('startup context 10k smaller', trim=10000)
show('startup context 37k smaller (bare safe-mode level)', trim=37000)
show('fresh session when returning after >1h idle', idle_reset=True, reread=20000)
show('cap 200k', cap=200000, reread=20000)
both = dict(cap=200000, reread=20000, idle_reset=True)
show('cap 200k + idle reset', **both)
show('cap 200k + idle reset + 10k trim', trim=10000, **both)
show('cap 200k + idle reset + 10k trim + Sonnet 5.5', mult=0.5, trim=10000, **both)
for rr in (0, 60000):
    show(f'   same minus Sonnet, if re-reading is {rr//1000}k', cap=200000, reread=rr, idle_reset=True, trim=10000)
grid = {(c, i): replay(cap=c*1000, reread=20000, idle_reset=i)[0] for c in range(130, 320, 5) for i in (False, True)}
b = min(grid, key=grid.get); print(f'fine sweep 130k-315k in 5k steps: best cap {b[0]}k idle_reset={b[1]} -{100*(1-grid[b]/base_cost):.1f}%')
# request count lever
calls = collections.Counter(); seenb = set()
for f in glob.glob(root + '/*Psych*/*.jsonl'):
    for l in open(f, encoding='utf-8'):
        try: d = json.loads(l)
        except ValueError: continue
        m = d.get('message')
        if isinstance(m, dict) and m.get('role') == 'assistant' and m.get('id'):
            calls.setdefault(m['id'], 0) if False else None
            for c in m.get('content') or []:
                if isinstance(c, dict) and c.get('type') == 'tool_use' and c['id'] not in seenb:
                    seenb.add(c['id']); calls[m['id'], 'n'] += 1
                    if 'Browser' in c['name'] or 'computer' in c['name']: calls[m['id'], 'v'] = 1
n = [v for k, v in calls.items() if k[1] == 'n']
print(f'requests with tool calls: {len(n)}, with exactly one call: {100*n.count(1)/len(n):.0f}%, browser/desktop-check requests: {sum(1 for k in calls if k[1]=="v")} of {reqs}')

# ---- per-request tool detail ----
import re, statistics as st
detail, order = {}, []
for f in sorted(glob.glob(root + '/*Psych*/*.jsonl'), key=os.path.getmtime):
    seq, idx, uses = [], {}, {}
    for l in open(f, encoding='utf-8'):
        try: d = json.loads(l)
        except ValueError: continue
        m = d.get('message')
        if not isinstance(m, dict) or d.get('isSidechain'): continue
        if m.get('role') == 'assistant' and m.get('usage') and m.get('model') != '<synthetic>':
            if m['id'] in detail: continue
            u = m['usage']; it = (u.get('iterations') or [u])[0]
            if m['id'] not in idx:
                idx[m['id']] = len(seq)
                seq.append({'out': u.get('output_tokens', 0), 'size': sum(it.get(k) or 0 for k in ('input_tokens','cache_read_input_tokens','cache_creation_input_tokens')), 'tools': {}, 'res': {}})
            for c in m.get('content') or []:
                if c.get('type') == 'tool_use': seq[idx[m['id']]]['tools'][c['id']] = (c['name'], c['input']); uses[c['id']] = m['id']
        elif isinstance(m.get('content'), list):
            for c in m['content']:
                if c.get('type') == 'tool_result' and uses.get(c.get('tool_use_id')) in idx:
                    rc = c.get('content'); L = len(rc) if isinstance(rc, str) else sum(len(x.get('text','')) + 6000*(x.get('type')=='image') for x in rc or [])
                    seq[idx[uses[c['tool_use_id']]]]['res'][c['tool_use_id']] = L
    detail.update(dict.fromkeys(idx))
    if seq: order.append(seq)

# 1. orientation cost: context added before a session first edits a file
ori = []
for s in order:
    for r in s:
        if any(n in ('Edit','Write') or (n=='Bash' and re.search(r"write_text|\.write\(|sed -i|<< ?'?EOF'? *>|> *Assets", i.get('command',''))) for n,i in r['tools'].values()):
            ori.append(max(0, r['size'] - s[0]['size'])); break
q = st.quantiles(ori, n=4)
print(f'\norientation before first edit ({len(ori)} sessions): p25 {q[0]/1e3:.0f}k, median {q[1]/1e3:.0f}k, p75 {q[2]/1e3:.0f}k')
for lab, rr in (('median', int(q[1])), ('p75', int(q[2]))):
    res = {c: replay(cap=c*1000, reread=rr, idle_reset=True)[0] for c in (150,180,200,250,300,400)}
    b = min(res, key=res.get); print(f'  reread={lab}: ' + '  '.join(f'{c}k -{100*(1-v/base_cost):.0f}%' for c,v in res.items()) + f'  best {b}k')

# 2. what tool output costs: tokens x (write once + re-read by every later request)
total_c = collections.Counter(); over = 0
for s in order:
    for i, r in enumerate(s):
        later = len(s) - i - 1
        for tid, L in r['res'].items():
            n = r['tools'][tid][0]; tok = L / 4
            total_c[n if n in ('Bash','Read','Grep') else 'browser/desktop' if ('Browser' in n or 'computer' in n) else 'other'] += tok * (WRITE + READ*later)
            over += max(0, tok - 2000) * (WRITE + READ*later)
print('cost carried by tool results:', {k: f'${v:.0f}' for k, v in total_c.most_common()}, f'| trimming every result to 2k tokens saves at most ${over:.0f} ({100*over/base_cost:.0f}%)')

# 3. batching upper bound: runs of consecutive single read-only calls could at best become one request
def ro(r):
    if len(r['tools']) != 1: return False
    n, i = next(iter(r['tools'].values()))
    if n in ('Read','Grep','Glob'): return True
    c = i.get('command','') if n=='Bash' else ''
    return bool(c) and bool(re.match(r'\s*(cd [^;&]+[;&]+\s*)?(cat|sed -n|head|tail|grep|rg|ls|wc|find|git (log|diff|show|status))\b', c)) and '>' not in c.replace('2>/dev/null','')
gone = 0; saved = 0
for s in order:
    prev = False
    for r in s:
        cur = ro(r)
        if cur and prev: gone += 1; saved += r['size'] * READ
        prev = cur
print(f'batching: at most {gone} of {reqs} requests removable, saving at most ${saved:.0f} ({100*saved/base_cost:.0f}%)')

# 4. the setup going forward: Sonnet main (0.5x) + Opus advisor, whose input is never cached
sizes = [[r['size'] for r in s] for s in order if len(s) > 3]
main = base_cost * 0.5 / len(sessions)
def adv(where, k):
    return sum(st.mean(s[int(w*(len(s)-1))] for s in sizes) * 4/1e6 + 8000*OUT for w in where[:k])
print(f'\nSonnet main, average session ${main:.2f} without advisor')
for lab, where in (('early calls (10% into session)', (0.1,0.1,0.1)), ('late calls (end of session)', (1,1,1)), ('one mid + one end (as instructed by default)', (0.5,1,1))):
    print(f'  {lab:46}' + '  '.join(f'{k} call(s) +${adv(where,k):.2f} = {100*adv(where,k)/(main+adv(where,k)):.0f}% of spend' for k in (1,2)))

# 5. headline numbers at the measured 28k re-read
print('\n--- headline, reread = measured median 28k ---')
N = dict(reread=28000)
show('fresh session after >1h idle', idle_reset=True, **N)
show('compact at 250k only', cap=250000, **N)
show('compact 250k + idle fresh', cap=250000, idle_reset=True, **N)
show('compact 250k + idle fresh + 10k smaller startup', cap=250000, idle_reset=True, trim=10000, **N)
show('same, on Sonnet 5.5', mult=0.5, cap=250000, idle_reset=True, trim=10000, **N)

# 6. step-count lever: what did everything from the first check onward cost?  (= perfect first-try edits)
VERIFY = re.compile(r'Unity\.exe|-batchmode|-executeMethod|BuildPlayer|unity_?build|http\.server', re.I)
def is_check(n, i):
    return ('Browser' in n or 'computer' in n or (n == 'Read' and str(i.get('file_path','')).lower().endswith('.png'))
            or (n in ('Bash','PowerShell') and bool(VERIFY.search(i.get('command','')))))
tot = after = fix = 0; nsess = 0; hits = collections.Counter()
for s in order:
    started = False; touched = set()
    for r in s:
        cost = r['size'] * READ + r.get('out', 0) * OUT
        tot += cost
        edits = {i.get('file_path') for n, i in r['tools'].values() if n in ('Edit', 'Write')}
        for n, i in r['tools'].values():
            if is_check(n, i): hits[n if n in ('Read','Bash','PowerShell') else 'browser/desktop'] += 1
        if not started and any(is_check(n, i) for n, i in r['tools'].values()): started = True; nsess += 1
        if started:
            after += cost
        else: touched |= edits
print(f'\nsessions with a check: {nsess} of {len(order)}; check events: {dict(hits)}')
print(f'reads+output from the first check to session end: ${after:.0f} of ${tot:.0f} reads+output = {100*after/tot:.0f}%, i.e. {100*after/actual:.0f}% of all spend')

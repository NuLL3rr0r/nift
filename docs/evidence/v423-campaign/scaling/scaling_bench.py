#!/usr/bin/env python3
"""Controlled global-validation A/B runner (invoked on the Linode host)."""
import argparse, json, os, pathlib, shutil, subprocess, sys, time

ap = argparse.ArgumentParser()
ap.add_argument('--project', required=True)
ap.add_argument('--old', required=True)
ap.add_argument('--new', required=True)
ap.add_argument('--out', required=True)
ap.add_argument('--samples', type=int, default=3)
ap.add_argument('--cgroup-mb', default='4096,8192,12288,16384')
ap.add_argument('--skip-cold', action='store_true')
ap.add_argument('--no-old-cold', action='store_true')
args = ap.parse_args()
HERE = pathlib.Path(__file__).resolve().parent
MEASURE = str(HERE / 'measure_run.py')
OUT = pathlib.Path(args.out); OUT.parent.mkdir(parents=True, exist_ok=True)
TMP = pathlib.Path('/tmp/v423-scale-measure'); TMP.mkdir(parents=True, exist_ok=True)
results = {'project': args.project, 'binaries': {'old': args.old, 'new': args.new},
           'started': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'runs': []}
ENV = ['NIFT_INFO_PACK_THRESHOLD=20000', 'NIFT_VM_TEMPLATES=0', 'NIFT_AUTH_FAST_STATS=1']

def measure(label, binary, cmd, extra_env=None, cgroup_mb=None):
    out = TMP / f'{label}.json'
    argv = [sys.executable, MEASURE, '--cwd', args.project, '--out', str(out), '--label', label]
    for e in ENV + (extra_env or []): argv += ['--env', e]
    if cgroup_mb: argv += ['--cgroup-mem-bytes', str(int(cgroup_mb * 1024 * 1024)), '--cgroup-name', 'niftbench']
    argv += ['--', binary, *cmd]
    subprocess.run(argv, check=False)
    data = json.loads(out.read_text()) if out.exists() else {'error': 'no result'}
    data['label'] = label; data['cgroup_mb_requested'] = cgroup_mb
    results['runs'].append(data)
    OUT.write_text(json.dumps(results, indent=2) + '\n')
    print(label, data.get('rc'), data.get('wall_s'), data.get('max_rss_kib'), data.get('cgroup', {}).get('peak_bytes'), flush=True)
    return data

def drop_caches():
    subprocess.run(['sync'], check=False)
    try: pathlib.Path('/proc/sys/vm/drop_caches').write_text('3\n')
    except Exception as e: print('drop_caches:', e, file=sys.stderr)

# Warm up each binary once (tracked witness / page-cache witness / fast sidecar).
measure('warmup_old', args.old, ['build'])
measure('warmup_new', args.new, ['build'])
# Interleaved warm no-op and status samples.
for i in range(args.samples):
    measure(f'noop_old_{i+1}', args.old, ['build'])
    measure(f'noop_new_{i+1}', args.new, ['build'])
for i in range(min(2, args.samples)):
    measure(f'status_old_{i+1}', args.old, ['status'])
    measure(f'status_new_{i+1}', args.new, ['status'])
if not args.skip_cold:
    drop_caches()
    measure('noop_new_cold', args.new, ['build'])
    if not args.no_old_cold:
        drop_caches()
        measure('noop_old_cold', args.old, ['build'])
if args.cgroup_mb:
    for mb in [int(x) for x in args.cgroup_mb.split(',') if x.strip()]:
        measure(f'noop_new_cgroup_{mb}', args.new, ['build'], cgroup_mb=mb)
        measure(f'status_new_cgroup_{mb}', args.new, ['status'], cgroup_mb=mb)
# Small edit path: ensure fallback remains correct and fast path settles again.
p = pathlib.Path(args.project) / 'content' / 'r' / '01' / '1.html'
if not p.exists():
    cands = list((pathlib.Path(args.project) / 'content').rglob('*.html'))
    p = cands[0] if cands else None
if p and p.exists():
    original = p.read_text()
    try:
        p.write_text(original + '<p>global scaling edit</p>\n')
        d = measure('edit_new', args.new, ['build'])
        results['edit_marker'] = 'global scaling edit' in (pathlib.Path(args.project) / 'public' / p.relative_to(pathlib.Path(args.project) / 'content')).with_suffix('.html').read_text()
    finally:
        p.write_text(original)
    measure('edit_restore_new', args.new, ['build'])
    measure('settled_after_edit_new', args.new, ['build'])
results['finished'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
OUT.write_text(json.dumps(results, indent=2) + '\n')
print('SCALING_BENCH_DONE', flush=True)

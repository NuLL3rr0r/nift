#!/usr/bin/env python3
"""Measure CLI batch tracking/untracking on a pre-initialized fixture root."""
import argparse, json, os, pathlib, struct, subprocess, tempfile, time

DEFAULT_ENV = {'NIFT_INFO_PACK_THRESHOLD': '20000', 'NIFT_VM': '0'}

def timed(cmd, cwd, timeout=600):
    env = dict(os.environ); env.update(DEFAULT_ENV)
    with tempfile.NamedTemporaryFile(delete=False) as tf:
        timefile = tf.name
    t0 = time.perf_counter()
    try:
        p = subprocess.run(['/usr/bin/time', '-f', 'NIFT_RSS_KB=%M', '-o', timefile] + cmd,
                           cwd=cwd, env=env, capture_output=True, timeout=timeout)
    finally:
        wall = time.perf_counter() - t0
    rss = 0
    try:
        for line in pathlib.Path(timefile).read_text().splitlines():
            if line.startswith('NIFT_RSS_KB='):
                rss = int(line.split('=', 1)[1])
    finally:
        pathlib.Path(timefile).unlink(missing_ok=True)
    return {'wall_ms': round(wall * 1000.0, 2), 'rss_kib': rss, 'rc': p.returncode,
            'stdout': p.stdout.decode(errors='replace')[-500:],
            'stderr': p.stderr.decode(errors='replace')[-500:]}

def overlay(root):
    p = root / '.nift/public/tracked-overlay.bin'
    if not p.exists():
        return {'present': False}
    b = p.read_bytes()
    base_count, final_count, op_count = struct.unpack_from('<III', b, 40)
    array_close = struct.unpack_from('<I', b, 52)[0] | (struct.unpack_from('<I', b, 92)[0] << 32)
    return {'present': True, 'size': len(b), 'base_count': base_count,
            'final_count': final_count, 'op_count': op_count, 'array_close': array_close}

def sizes(root):
    out = {}
    for rel in ('.nift/tracked.json', '.nift/public/tracked-cache.bin',
                '.nift/public/tracking-index.bin', '.nift/public/tracked-overlay.bin',
                '.nift/public/tracking-wal.bin'):
        p = root / rel
        out[rel] = p.stat().st_size if p.exists() else 0
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--bin', required=True)
    ap.add_argument('--label', required=True)
    ap.add_argument('--adds', default='1000,5000')
    ap.add_argument('--removals', action='store_true')
    ap.add_argument('--output')
    a = ap.parse_args()
    root = pathlib.Path(a.root)
    res = {'label': a.label, 'binary': a.bin, 'root': str(root),
           'initial_sizes': sizes(root), 'initial_overlay': overlay(root), 'workloads': {}}
    for count in [int(x) for x in a.adds.split(',') if x]:
        add = timed([a.bin, 'track', '--batch', str(root / f'batch{count}.jsonl')], root)
        res['workloads'][f'add_{count}'] = {
            'result': add, 'sizes': sizes(root), 'overlay': overlay(root)}
        print(a.label, 'add', count, add['wall_ms'], 'ms', add['rss_kib'], 'KiB',
              'rc', add['rc'], res['workloads'][f'add_{count}']['overlay'], flush=True)
        if add['rc'] != 0:
            break
        if a.removals:
            rem = timed([a.bin, 'track', '--batch', str(root / f'untrack{count}.jsonl')], root)
            res['workloads'][f'remove_{count}'] = {
                'result': rem, 'sizes': sizes(root), 'overlay': overlay(root)}
            print(a.label, 'untrack', count, rem['wall_ms'], 'ms', rem['rss_kib'], 'KiB',
                  'rc', rem['rc'], res['workloads'][f'remove_{count}']['overlay'], flush=True)
            if rem['rc'] != 0:
                break
    text = json.dumps(res, indent=2) + '\n'
    if a.output:
        pathlib.Path(a.output).write_text(text)
    else:
        print(text)

if __name__ == '__main__':
    main()

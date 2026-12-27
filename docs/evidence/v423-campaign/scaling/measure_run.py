#!/usr/bin/env python3
"""Run one command with time -v, RSS/memory sampling and optional cgroup memory limit."""
import argparse, json, os, pathlib, re, shutil, signal, subprocess, sys, time

def keys_ints(d): return {k: int(v) for k, v in d.items()}
def parse_time(text):
    out = {}
    pats = {
        'user_s': r'User time \(seconds\): ([0-9.]+)',
        'sys_s': r'System time \(seconds\): ([0-9.]+)',
        'wall_s': r'Elapsed \(wall clock\) time.*?: ([0-9:.]+)',
        'max_rss_kib': r'Maximum resident set size \(kbytes\): (\d+)',
        'major_faults': r'Major \(requiring I/O\) page faults: (\d+)',
        'minor_faults': r'Minor \(reclaiming a frame\) page faults: (\d+)',
        'fs_inputs': r'File system inputs: (\d+)',
        'fs_outputs': r'File system outputs: (\d+)',
        'voluntary_ctx': r'Voluntary context switches: (\d+)',
        'involuntary_ctx': r'Involuntary context switches: (\d+)',
    }
    for key, pat in pats.items():
        m = re.search(pat, text)
        if m:
            v = m.group(1)
            if key == 'wall_s':
                parts = [float(x) for x in v.split(':')]
                val = parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else (parts[0] * 60 + parts[1] if len(parts) == 2 else parts[0])
                out[key] = val
            elif key in ('user_s','sys_s'):
                out[key] = float(v)
            else:
                out[key] = int(v)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cwd', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--env', action='append', default=[])
    ap.add_argument('--cgroup-mem-bytes', type=int, default=0)
    ap.add_argument('--cgroup-name', default='niftbench')
    ap.add_argument('--label', default='')
    ap.add_argument('cmd', nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd
    if cmd and cmd[0] == '--': cmd = cmd[1:]
    env = dict(os.environ)
    for item in a.env:
        k, v = item.split('=', 1); env[k] = v
    time_file = pathlib.Path('/tmp/measure.time')
    full_cmd = ['/usr/bin/time', '-v', '-o', str(time_file), *cmd]
    cg = None
    if a.cgroup_mem_bytes:
        cg = pathlib.Path('/sys/fs/cgroup') / a.cgroup_name
        try:
            if cg.exists(): shutil.rmtree(cg)
        except Exception:
            pass
        cg.mkdir(parents=True, exist_ok=True)
        try:
            (cg.parent / 'cgroup.subtree_control').write_text('+memory +io\n')
        except Exception:
            pass
        (cg / 'memory.max').write_text(str(a.cgroup_mem_bytes))
        (cg / 'memory.swap.max').write_text('0')
        full_cmd = ['bash', '-c', 'echo $$ > "$1/cgroup.procs"; shift; exec "$@"', '_', str(cg), *full_cmd]
    vm_before = pathlib.Path('/proc/vmstat').read_text()
    t0 = time.monotonic()
    p = subprocess.Popen(full_cmd, cwd=a.cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    peak_rss = peak_anon = peak_file = peak_cg = 0
    samples = 0
    while p.poll() is None:
        samples += 1
        try:
            st = pathlib.Path(f'/proc/{p.pid}/status').read_text()
            for line in st.splitlines():
                if line.startswith('VmRSS:'): peak_rss = max(peak_rss, int(line.split()[1]))
            if cg:
                cur = int((cg / 'memory.current').read_text())
                peak_cg = max(peak_cg, cur)
                stat = dict(line.split() for line in (cg / 'memory.stat').read_text().splitlines() if len(line.split()) == 2)
                peak_anon = max(peak_anon, int(stat.get('anon', 0)))
                peak_file = max(peak_file, int(stat.get('file', 0)))
        except Exception:
            pass
        time.sleep(0.05)
    stdout, stderr = p.communicate()
    wall = time.monotonic() - t0
    tn = parse_time(time_file.read_text() if time_file.exists() else '')
    result = {
        'label': a.label, 'cmd': cmd, 'cwd': a.cwd, 'env': {k: env[k] for k in env if k.startswith('NIFT_')},
        'rc': p.returncode, 'wall_s': round(wall, 3), **{k: v for k, v in tn.items() if k != 'wall_s'},
        'sampled_peak_rss_kib': peak_rss, 'samples': samples,
        'stdout_tail': stdout[-3000:], 'stderr_tail': stderr[-3000:],
    }
    if cg:
        try:
            stat = dict(line.split() for line in (cg / 'memory.stat').read_text().splitlines() if len(line.split()) == 2)
            events = dict(line.split() for line in (cg / 'memory.events').read_text().splitlines() if len(line.split()) == 2)
            result['cgroup'] = {
                'limit_bytes': a.cgroup_mem_bytes,
                'peak_bytes': int((cg / 'memory.peak').read_text()) if (cg / 'memory.peak').exists() else peak_cg,
                'sampled_peak_rss_kib': peak_cg // 1024,
                'sampled_peak_anon_kib': peak_anon // 1024,
                'sampled_peak_file_kib': peak_file // 1024,
                'events': keys_ints(events),
                'stat_final': keys_ints({k: stat[k] for k in ('anon','file','kernel','slab','pagetables','pgmajfault','pgfault','workingset_refault_file','workingset_refault_anon','workingset_activate_file','workingset_activate_anon','file_dirty','file_writeback') if k in stat}),
            }
        except Exception as e:
            result['cgroup'] = {'error': str(e)}
        try:
            import shutil as _sh; _sh.rmtree(cg)
        except Exception: pass
    vm_after = pathlib.Path('/proc/vmstat').read_text()
    def vm_delta(before, after):
        b = {l.split()[0]: int(l.split()[1]) for l in before.splitlines() if len(l.split()) == 2}
        c = {l.split()[0]: int(l.split()[1]) for l in after.splitlines() if len(l.split()) == 2}
        return {k: c.get(k,0)-b.get(k,0) for k in ('pgmajfault','pgfault','pgsteal_kswapd','pgsteal_direct','pgscan_kswapd','pgscan_direct','workingset_refault_file','workingset_refault_anon','workingset_activate_file','workingset_activate_anon') if k in c}
    result['vm_delta'] = vm_delta(vm_before, vm_after)
    result['meminfo_final'] = {l.split(':')[0]: int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if l.startswith(('MemTotal:','MemAvailable:','Cached:','SwapCached:','Dirty:','Writeback:'))}
    pathlib.Path(a.out).write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({k: result[k] for k in ('label','rc','wall_s','user_s','sys_s','max_rss_kib','major_faults','minor_faults','fs_inputs','fs_outputs') if k in result}))

if __name__ == '__main__': main()

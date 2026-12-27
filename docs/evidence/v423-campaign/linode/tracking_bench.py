#!/usr/bin/env python3
"""Linode 10M tracked-registry batch addition/removal certification."""
import json, os, pathlib, shutil, struct, subprocess, time
BASE = pathlib.Path('/root/v423')
RUN = BASE/'run'/'tracking'; OUT = BASE/'results'; OUT.mkdir(parents=True, exist_ok=True)
BIN = {'base': str(BASE/'nift-v422'/'nift'), 'cand': str(BASE/'nift-v423'/'nift')}
ENV = dict(os.environ, NIFT_INFO_PACK_THRESHOLD='20000', NIFT_VM='0')
N = 10_000_000

def timed(args, cwd, timeout=300):
    tf = pathlib.Path('/tmp/tracking.time')
    t0 = time.perf_counter()
    try:
        p = subprocess.run(['/usr/bin/time','-f','NIFT_RSS_KB=%M','-o',str(tf)]+args, cwd=cwd, env=ENV,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'timeout': True, 'wall_ms': round((time.perf_counter()-t0)*1000.0, 2)}
    wall = (time.perf_counter()-t0)*1000.0
    rss = 0
    try:
        for line in tf.read_text().splitlines():
            if line.startswith('NIFT_RSS_KB='): rss = int(line.split('=')[1])
    except Exception: pass
    return {'wall_ms': round(wall,2), 'rss_kib': rss, 'rc': p.returncode,
            'stderr': p.stderr[-500:] if p.returncode else ''}

def gen_project(root):
    if root.exists(): shutil.rmtree(root)
    for d in ('.nift/public','templates','public','content'): (root/d).mkdir(parents=True, exist_ok=True)
    (root/'.nift/config.json').write_text(json.dumps({'config': {
        'content-dir':'content/','content-ext':'.html','output-dir':'public/','output-ext':'.html',
        'default-template':'templates/template.html','build-threads':4,'incremental-mode':'modified',
        'optional-content':True}}))
    (root/'templates/template.html').write_text('<div class="p">$[page.title]|@content</div>\n')
    with (root/'.nift/tracked.json').open('w') as f:
        f.write('{"tracked":[')
        for base in range(0,N,5000):
            parts=[]
            for i in range(base,min(base+5000,N)):
                parts.append('{"name":"p/%d","title":"T%d","template":"templates/template.html"}'%(i,i))
            if base: f.write(',')
            f.write(','.join(parts))
        f.write(']}\n')

def manifest(root, name, ops):
    p = root/name
    with p.open('w') as f:
        for op in ops: f.write(json.dumps(op)+'\n')
    return str(p)

def overlay_info(root):
    p = root/'.nift/public/tracked-overlay.bin'
    if not p.exists(): return {'present': False, 'size': 0}
    b = p.read_bytes()[:144]
    return {'present': True, 'size': p.stat().st_size, 'version': struct.unpack_from('<I',b,16)[0],
            'base_count': struct.unpack_from('<I',b,40)[0], 'final_count': struct.unpack_from('<I',b,44)[0],
            'op_count': struct.unpack_from('<I',b,48)[0]}

def sizes(root):
    out={}
    for rel in ('.nift/tracked.json','.nift/public/tracked-cache.bin','.nift/public/tracking-index.bin','.nift/public/tracked-overlay.bin'):
        p=root/rel; out[rel]=p.stat().st_size if p.exists() else 0
    return out

def prep_copy(pristine, dst, label):
    if dst.exists(): shutil.rmtree(dst)
    subprocess.run(['cp','-a',str(pristine),str(dst)], check=True)
    init = timed([BIN[label],'build','p/0'], dst, timeout=300)
    return {'init': init, 'sizes': sizes(dst)}

def run_sequence(root, label, plan, timeout=300):
    res={'init': prep_copy(root.parent/'pristine' if False else root, root, label)} if False else {}
    return res

def main():
    WORK = RUN; WORK.mkdir(parents=True, exist_ok=True)
    pristine = WORK/'pristine'
    print('generating 10M fixture', flush=True)
    t0=time.perf_counter(); gen_project(pristine); print('generated in', round(time.perf_counter()-t0,2), flush=True)
    results={'fixture': {'tracked': N, 'tracked_json_bytes': (pristine/'.nift/tracked.json').stat().st_size},
             'binaries': {k: {'path': v} for k,v in BIN.items()}, 'environment': ENV}
    # Baseline: prefill 2000 overlay then add 1000 (v4.22 compacts); also try add 5000 bounded.
    root = WORK/'base'; 
    if root.exists(): shutil.rmtree(root)
    subprocess.run(['cp','-a',str(pristine),str(root)], check=True)
    print('baseline init', flush=True)
    b={'init': timed([BIN['base'],'build','p/0'], root, timeout=300)}
    bsamples={}
    m=manifest(root,'pre2000.jsonl',[{'op':'add','name':f'pre/i{i}','title':f'P{i}','template':'templates/template.html'} for i in range(2000)])
    bsamples['add_pre2000']={'result':timed([BIN['base'],'track','--batch',m],root,timeout=300),'overlay':overlay_info(root)}
    m=manifest(root,'step1000.jsonl',[{'op':'add','name':f'step/i{i}','title':f'S{i}','template':'templates/template.html'} for i in range(1000)])
    bsamples['add_step1000_with_overlay']={'result':timed([BIN['base'],'track','--batch',m],root,timeout=300),'overlay':overlay_info(root)}
    m=manifest(root,'step5000.jsonl',[{'op':'add','name':f'step5/i{i}','title':f'S5{i}','template':'templates/template.html'} for i in range(5000)])
    bsamples['add_step5000']={'result':timed([BIN['base'],'track','--batch',m],root,timeout=180),'overlay':overlay_info(root)}
    b['workloads']=bsamples; results['baseline']=b
    print('baseline done', bsamples, flush=True)
    shutil.rmtree(root)
    # Candidate sequence
    root = WORK/'cand'
    if root.exists(): shutil.rmtree(root)
    subprocess.run(['cp','-a',str(pristine),str(root)], check=True)
    print('candidate init', flush=True)
    c={'init': timed([BIN['cand'],'build','p/0'], root, timeout=300)}
    cw={}
    for n in (1000,5000,10000):
        m=manifest(root,f'add{n}.jsonl',[{'op':'add','name':f'batch/{n}/i{i}','title':f'B{n}I{i}','template':'templates/template.html'} for i in range(n)])
        ta=timed([BIN['cand'],'track','--batch',m],root,timeout=300)
        m=manifest(root,f'rem{n}.jsonl',[{'op':'remove','name':f'batch/{n}/i{i}'} for i in range(n)])
        tr=timed([BIN['cand'],'track','--batch',m],root,timeout=300)
        cw[f'overlay_add_{n}']={'result':ta,'overlay':overlay_info(root)}
        cw[f'overlay_remove_{n}']={'result':tr,'overlay':overlay_info(root)}
        print('overlay',n,ta,tr,flush=True)
    # repeated 1000 cycles
    cycles=[]
    for ci in range(5):
        ma=manifest(root,f'ca{ci}.jsonl',[{'op':'add','name':f'cyc/{ci}/i{i}','title':'C','template':'templates/template.html'} for i in range(1000)])
        mr=manifest(root,f'cr{ci}.jsonl',[{'op':'remove','name':f'cyc/{ci}/i{i}'} for i in range(1000)])
        cycles.append({'add':timed([BIN['cand'],'track','--batch',ma],root,timeout=300),
                       'remove':timed([BIN['cand'],'track','--batch',mr],root,timeout=300)})
    cw['repeated_1000_cycles']=cycles
    # non-contiguous base removals (10k)
    mb=manifest(root,'base_rm.jsonl',[{'op':'remove','name':f'p/{2*i}'} for i in range(10000)])
    cw['base_remove_noncontiguous_10000']={'result':timed([BIN['cand'],'track','--batch',mb],root,timeout=300),'overlay':overlay_info(root)}
    # mixed base+overlay removals
    ma=manifest(root,'mix_add.jsonl',[{'op':'add','name':f'mix/i{i}','title':'M','template':'templates/template.html'} for i in range(5000)])
    ta=timed([BIN['cand'],'track','--batch',ma],root,timeout=300)
    mr=manifest(root,'mix_rm.jsonl',[{'op':'remove','name':f'p/{2*i+1}'} for i in range(2500)]+[{'op':'remove','name':f'mix/i{i}'} for i in range(2500,5000)])
    tr=timed([BIN['cand'],'track','--batch',mr],root,timeout=300)
    cw['mixed_base_overlay']={'add_5000':ta,'remove_5000':tr,'overlay':overlay_info(root)}
    c['workloads']=cw; c['final_sizes']=sizes(root)
    results['candidate']=c
    (OUT/'tracking_results.json').write_text(json.dumps(results,indent=2)+'\n')
    print('DONE tracking', flush=True)
if __name__=='__main__': main()

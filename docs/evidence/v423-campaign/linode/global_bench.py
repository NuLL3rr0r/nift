#!/usr/bin/env python3
"""Linode website-generation certification: v4.22 vs v4.23 candidate."""
import hashlib, json, multiprocessing as mp, os, pathlib, re, shutil, statistics, subprocess, sys, time
BASE = pathlib.Path('/root/v423'); RUN=BASE/'run'/'global'; OUT=BASE/'results'; OUT.mkdir(parents=True,exist_ok=True)
BIN = {'v422': str(BASE/'nift-v422'/'nift'), 'v423': str(BASE/'nift-v423'/'nift')}
ENV = dict(os.environ, NIFT_INFO_PACK_THRESHOLD='20000', NIFT_VM='0')
RESULTS_PATH = OUT/'global_results.json'

RECORD_TEMPLATE = '''<!doctype html><html><head><title>$[page.title] | NHM synthetic</title>
<meta name="description" content="$[html_escape(page.title)]"></head><body>
@input('partials/header.html')
<main class="record">
$[sets := ["Botany", "Zoology", "Entomology", "Palaeontology"]]
<h1>$[html_escape(page.title)]</h1>
<p class="name">$[page.name]</p>
@if(true){<ul class="sets">@for(s : sets){<li>$[html_escape(s)]</li>}</ul>}
@content
</main>
@input('partials/footer.html')
</body></html>
'''
HEADER = '<header><nav><a href="/">NHM</a><a href="/about">About</a></nav></header>'
FOOTER = '<footer><p>Synthetic catalogue record for performance certification.</p></footer>'

def write_tree(root):
    for d in ('.nift/public','templates/partials','content/p','public'):
        (root/d).mkdir(parents=True,exist_ok=True)
    (root/'.nift/config.json').write_text(json.dumps({'config': {
        'content-dir':'content/','content-ext':'.html','output-dir':'public/','output-ext':'.html',
        'default-template':'templates/record.html','build-threads':4,'incremental-mode':'modified',
        'optional-content':True}}))
    (root/'templates/record.html').write_text(RECORD_TEMPLATE)
    (root/'templates/partials/header.html').write_text(HEADER)
    (root/'templates/partials/footer.html').write_text(FOOTER)

def make_content(i, heavy=False):
    pad = ('<p>Detailed synthetic catalogue text for specimen record %d with repeated narrative content.</p>\n' % i) * (8 if heavy else 1)
    return ('<article><h2>Specimen %d</h2>\n<p class="cat">NHMUK%010d</p>\n'
            '<p class="locality">Locality %d, Rift Valley, Kenya</p>\n%s'
            '<ul class="details"><li>Collection: Botany</li><li>Type status: Type</li>'
            '<li>Family: Poaceae</li></ul></article>\n') % (i, i, i, pad)

def gen_content_range(args):
    root_s, a, b = args; root=pathlib.Path(root_s)
    for i in range(a,b):
        p=root/f'content/p/{i}.html'
        p.write_text(make_content(i))

def gen_content_fixture(root, n, heavy=False):
    if root.exists(): shutil.rmtree(root)
    write_tree(root)
    workers=min(6, os.cpu_count() or 1)
    step=max(1, n//(workers*4))
    with mp.get_context('fork').Pool(workers) as pool:
        list(pool.imap_unordered(gen_content_range, [(str(root), i, min(n,i+step)) for i in range(0,n,step)], chunksize=1))
    with (root/'.nift/tracked.json').open('w') as f:
        f.write('{"tracked":[')
        for i in range(n):
            if i: f.write(',')
            f.write(json.dumps({'name':f'p/{i}','title':f'Specimen {i} Author, 1900','template':'templates/record.html'},separators=(',',':')))
        f.write(']}\n')

def gen_minimal_fixture(root, n):
    if root.exists(): shutil.rmtree(root)
    for d in ('.nift/public','templates','public','content'):
        (root/d).mkdir(parents=True,exist_ok=True)
    (root/'.nift/config.json').write_text(json.dumps({'config':{
        'content-dir':'content/','content-ext':'.html','output-dir':'public/','output-ext':'.html',
        'default-template':'templates/template.html','build-threads':4,'incremental-mode':'modified',
        'optional-content':True}}))
    (root/'templates/template.html').write_text('M:$[page.title]|@content\n')
    with (root/'.nift/tracked.json').open('w') as f:
        f.write('{"tracked":[')
        for i in range(n):
            if i: f.write(',')
            f.write('{"name":"p/%d","title":"T%d","template":"templates/template.html"}'%(i,i))
        f.write(']}\n')

def timed(args, cwd, env=None, timeout=1800):
    e=dict(os.environ); e.update(ENV); e.update(env or {})
    tf=pathlib.Path('/tmp/global.time')
    t0=time.perf_counter()
    try:
        p=subprocess.run(['/usr/bin/time','-f','NIFT_RSS_KB=%M','-o',str(tf)]+args,cwd=cwd,env=e,
                         capture_output=True,text=True,timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'timeout':True,'wall_ms':round((time.perf_counter()-t0)*1000,2)}
    wall=(time.perf_counter()-t0)*1000
    rss=0
    try:
        for line in tf.read_text().splitlines():
            if line.startswith('NIFT_RSS_KB='): rss=int(line.split('=')[1])
    except Exception: pass
    return {'wall_ms':round(wall,2),'rss_kib':rss,'rc':p.returncode,'stdout':p.stdout[-2000:],'stderr':p.stderr[-1000:]}

def require(r,label):
    if r.get('timeout'): raise RuntimeError(label+' timed out')
    if r['rc']!=0: raise RuntimeError(label+' rc='+str(r['rc'])+' '+r['stderr'][-1000:])
    return r

def built_count(stdout):
    for pat in (r'(\d+) of (\d+) files built successfully', r'(\d+) files rebuilt successfully', r'(\d+) files built successfully'):
        m=re.search(pat,stdout)
        if m: return int(m.group(1))
    if 'up to date' in stdout: return 0
    return None

def sizes(root):
    out={}
    for rel in ('.nift/tracked.json','.nift/public/tracked-cache.bin','.nift/public/page-cache.bin',
                '.nift/public/page-cache-delta.bin','.nift/public/dir-snapshot.bin','.nift/public/sidecar-cache.bin'):
        p=root/rel; out[rel]=p.stat().st_size if p.exists() else 0
    return out

def tree_digest(root):
    h=hashlib.sha256(); count=0
    for p in sorted((root/'public').rglob('*')):
        if not p.is_file(): continue
        h.update(str(p.relative_to(root/'public')).encode()); h.update(b'\0'); h.update(p.read_bytes()); count+=1
    return count,h.hexdigest()

def copy_pristine(pristine,dst):
    if dst.exists(): shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for rel in ('templates','content'):
        shutil.copytree(pristine/rel, dst/rel, copy_function=os.link)
    (dst/'public').mkdir(); (dst/'.nift/public').mkdir(parents=True)
    shutil.copy2(pristine/'.nift/config.json', dst/'.nift/config.json')
    shutil.copy2(pristine/'.nift/tracked.json', dst/'.nift/tracked.json')

def atomic_write(path,text):
    tmp=path.with_suffix(path.suffix+'.tmpedit'); tmp.write_text(text); os.replace(tmp,path)

def save(results):
    tmp=RESULTS_PATH.with_suffix('.tmp'); tmp.write_text(json.dumps(results,indent=2)+'\n'); tmp.replace(RESULTS_PATH)

def bench_scale(scale, results):
    pristine=RUN/f'pristine-{scale}'
    if scale==1_000_000:
        gen_minimal_fixture(pristine, scale)
    else:
        gen_content_fixture(pristine, scale)
    results[f'scale_{scale}']={}
    for label in ('v422','v423'):
        root=RUN/f'run-{scale}-{label}'
        copy_pristine(pristine, root)
        row={}
        r=require(timed([BIN[label],'build','--all'],root,timeout=900),f'{scale} full {label}')
        row['full_build']={k:r[k] for k in ('wall_ms','rss_kib')}
        row['full_build']['built']=built_count(r['stdout'])
        row['digest']=tree_digest(root)
        row['sizes']=sizes(root)
        if scale<=100000:
            time.sleep(2.2)
            row['noop_cold']=timed([BIN[label],'build'],root)
            sam=[]
            for _ in range(3): sam.append({k:timed([BIN[label],'build'],root)[k] for k in ('wall_ms','rss_kib')})
            row['noop_warm']=sam
            # single content edit
            p=root/'content/p/1.html'; orig=p.read_text()
            atomic_write(p, orig+'<p>edited</p>\n')
            r=require(timed([BIN[label],'build'],root),f'{scale} edit1 {label}')
            row['edit_one']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout'])}
            # targeted edit
            atomic_write(p, orig)
            r=require(timed([BIN[label],'build','p/1'],root),f'{scale} targeted {label}')
            row['targeted_build']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout'])}
            # status
            r=require(timed([BIN[label],'status'],root),f'{scale} status {label}')
            row['status']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib']}
            # shared template change (restore after)
            tpl=root/'templates/record.html'; torig=tpl.read_text()
            atomic_write(tpl, torig.replace('</main>', '<p>shared-change</p></main>'))
            r=require(timed([BIN[label],'build'],root,timeout=900),f'{scale} shared {label}')
            row['shared_template_change']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout'])}
            atomic_write(tpl, torig)
            # fully dirty incremental (edit 100 content files, then global build not --all)
            dirty=[]
            for i in range(min(100,scale)):
                pp=root/f'content/p/{i}.html'; old=pp.read_text(); atomic_write(pp, old+'<p>dirty</p>\n')
            r=require(timed([BIN[label],'build'],root,timeout=900),f'{scale} dirty100 {label}')
            row['dirty_100']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout'])}
            # add/remove single and batch 1000 via tracking overlay
            mf=root/'add1000.jsonl'
            with mf.open('w') as f:
                for i in range(1000):
                    f.write(json.dumps({'op':'add','name':f'new/{i}','title':f'New {i}','template':'templates/record.html'})+'\n')
            r=require(timed([BIN[label],'track','--batch',str(mf)],root),f'{scale} batchadd {label}')
            row['batch_add_1000']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib']}
            mf=root/'rem1000.jsonl'
            with mf.open('w') as f:
                for i in range(1000): f.write(json.dumps({'op':'remove','name':f'new/{i}'})+'\n')
            r=require(timed([BIN[label],'track','--batch',str(mf)],root),f'{scale} batchrem {label}')
            row['batch_remove_1000']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib']}
        results[f'scale_{scale}'][label]=row
        save(results)
        print(scale,label,'full',row['full_build']['wall_ms'],'noop',row.get('noop_warm'),flush=True)
        shutil.rmtree(root)
    shutil.rmtree(pristine)

def main():
    scales=[int(x) for x in sys.argv[1:]] or [100,1000,10000,100000,1000000]
    RUN.mkdir(parents=True,exist_ok=True)
    results=json.loads(RESULTS_PATH.read_text()) if RESULTS_PATH.exists() else {}
    results.setdefault('binaries',BIN); results.setdefault('environment',ENV)
    for s in scales: bench_scale(s,results)
    print('DONE global',flush=True)
if __name__=='__main__': main()

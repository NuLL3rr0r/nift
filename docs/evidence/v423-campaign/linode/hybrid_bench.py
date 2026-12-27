#!/usr/bin/env python3
"""Linode hybrid-mode certification (same-machine; cross-machine helper writes export)."""
import json, os, pathlib, re, shutil, statistics, subprocess, sys, time
BASE=pathlib.Path('/root/v423'); RUN=BASE/'run'/'hybrid'; OUT=BASE/'results'; OUT.mkdir(parents=True,exist_ok=True)
BIN={'v422':str(BASE/'nift-v422'/'nift'),'v423':str(BASE/'nift-v423'/'nift')}
ENV=dict(os.environ, NIFT_INFO_PACK_THRESHOLD='20000', NIFT_VM='0')
SCALE=int(sys.argv[1]) if len(sys.argv)>1 else 10000
RESULTS_PATH=OUT/'hybrid_results.json'

def timed(args,cwd,env=None,timeout=1800):
    e=dict(os.environ); e.update(ENV); e.update(env or {})
    tf=pathlib.Path('/tmp/hybrid.time'); t0=time.perf_counter()
    try:
        p=subprocess.run(['/usr/bin/time','-f','NIFT_RSS_KB=%M','-o',str(tf)]+args,cwd=cwd,env=e,
                         capture_output=True,text=True,timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'timeout':True,'wall_ms':round((time.perf_counter()-t0)*1000,2)}
    wall=(time.perf_counter()-t0)*1000; rss=0
    try:
        for line in tf.read_text().splitlines():
            if line.startswith('NIFT_RSS_KB='): rss=int(line.split('=')[1])
    except Exception: pass
    return {'wall_ms':round(wall,2),'rss_kib':rss,'rc':p.returncode,
            'stdout':p.stdout[-1800:],'stderr':p.stderr[-1200:]}

def require(r,label):
    if r.get('timeout'): raise RuntimeError(label+' timeout')
    if r['rc']!=0: raise RuntimeError(label+' rc='+str(r['rc'])+' '+r['stderr'][-1200:])
    return r

def built_count(stdout):
    for pat in (r'(\d+) of (\d+) files built successfully', r'(\d+) files rebuilt successfully', r'(\d+) files built successfully'):
        m=re.search(pat,stdout)
        if m: return int(m.group(1))
    if 'up to date' in stdout: return 0
    return None

def stats(stderr):
    m=re.search(r'NIFT_HYBRID_STATS hashes=(\d+) bytes=(\d+) metadata-refreshes=(\d+) metadata-bytes=(\d+)',stderr)
    return {'hashes':int(m.group(1)),'hash_bytes':int(m.group(2)),
            'metadata_refreshes':int(m.group(3)),'metadata_bytes':int(m.group(4))} if m else None

def set_mode(root,mode,engine=None):
    p=root/'.nift/config.json'; cfg=json.loads(p.read_text()); cfg['config']['incremental-mode']=mode
    if engine: cfg['config']['template-engine']=engine
    p.write_text(json.dumps(cfg))

def gen_pristine(root):
    if root.exists(): shutil.rmtree(root)
    for d in ('.nift/public','templates','public','content/p'): (root/d).mkdir(parents=True,exist_ok=True)
    (root/'.nift/config.json').write_text(json.dumps({'config':{
        'content-dir':'content/','content-ext':'.html','output-dir':'public/','output-ext':'.html',
        'default-template':'templates/template.html','build-threads':4,'incremental-mode':'modified'}}))
    (root/'templates/template.html').write_text('T:$[page.title]|@input(\'partials/shared.html\')|@content\n')
    (root/'templates/partials').mkdir()
    (root/'templates/partials/shared.html').write_text('SHARED\n')
    tr=[]
    for i in range(SCALE):
        tr.append({'name':f'p/{i}','title':f'T{i}','template':'templates/template.html'})
        (root/f'content/p/{i}.html').write_text(f'body{i}\n')
    (root/'.nift/tracked.json').write_text(json.dumps({'tracked':tr},separators=(',',':')))

def copy_project(src,dst,link=True):
    if dst.exists(): shutil.rmtree(dst)
    if link:
        dst.mkdir(parents=True)
        for rel in ('templates','content'):
            shutil.copytree(src/rel,dst/rel,copy_function=os.link)
    else:
        shutil.copytree(src,dst,ignore=shutil.ignore_patterns('.nift','public'))
    (dst/'.nift/public').mkdir(parents=True,exist_ok=True); (dst/'public').mkdir(exist_ok=True)
    shutil.copy2(src/'.nift/config.json',dst/'.nift/config.json')
    shutil.copy2(src/'.nift/tracked.json',dst/'.nift/tracked.json')

def atomic_write(path,text):
    t=path.with_suffix(path.suffix+'.tmpedit'); t.write_text(text); os.replace(t,path)

def sizes(root):
    out={}
    pub=root/'.nift/public'
    infos=list(pub.rglob('*.info.json'))
    out['info_files']=len(infos); out['info_bytes']=sum(p.stat().st_size for p in infos)
    for name in ('tracked-cache.bin','page-cache.bin','tracked-overlay.bin','hybrid-refresh.bin'):
        p=pub/name; out[name]=p.stat().st_size if p.exists() else 0
    return out

def tree(root):
    return {str(p.relative_to(root/'public')):p.read_bytes() for p in (root/'public').rglob('*') if p.is_file()}

def run_case(pristine, label, mode, version, relocate=True, upgrade_from=None):
    root=RUN/f'{label}-{version}-{mode}'
    copy_project(pristine,root)
    set_mode(root,mode)
    out={'mode':mode,'version':version}
    r=require(timed([BIN[version],'build','--all'],root),'full')
    out['full_build']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout'])}
    out['sizes_after_full']=sizes(root)
    time.sleep(2.2)
    # no-op samples
    ns=[]
    for _ in range(3):
        r=require(timed([BIN[version],'build'],root,env={'NIFT_HYBRID_STATS':'1'}),'noop')
        ns.append({'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr'])})
    out['noop']={'samples':ns,'median_ms':statistics.median(x['wall_ms'] for x in ns)}
    # touch shared template with identical content
    os.utime(root/'templates/partials/shared.html',None); time.sleep(0.02)
    r=require(timed([BIN[version],'build'],root,env={'NIFT_HYBRID_STATS':'1'}),'touch')
    out['touch_unchanged']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr'])}
    # single edit
    p=root/'content/p/1.html'; orig=p.read_text(); atomic_write(p,orig+'edit1\n')
    r=require(timed([BIN[version],'build'],root,env={'NIFT_HYBRID_STATS':'1'}),'edit1')
    out['edit_one']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr']),'output':p.with_name('1.html').read_text() if False else (root/'public/p/1.html').read_text()}
    # ten edits
    for i in range(2,12):
        p=root/f'content/p/{i}.html'; atomic_write(p,p.read_text()+f'edit{i}\n')
    r=require(timed([BIN[version],'build'],root,env={'NIFT_HYBRID_STATS':'1'}),'edit10')
    out['edit_ten']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr'])}
    # shared template content change -> all rebuild
    sp=root/'templates/partials/shared.html'; sp.write_text('SHARED2\n')
    r=require(timed([BIN[version],'build'],root,env={'NIFT_HYBRID_STATS':'1'}),'shared-change')
    out['shared_template_change']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr'])}
    # targeted build of one page after edit
    p=root/'content/p/2.html'; atomic_write(p,p.read_text()+'target\n')
    r=require(timed([BIN[version],'build','p/2'],root,env={'NIFT_HYBRID_STATS':'1'}),'targeted')
    out['targeted_build']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr'])}
    # add/remove single tracked page through overlay
    mf=root/'addone.jsonl'; mf.write_text(json.dumps({'op':'add','name':'new/one','title':'New','template':'templates/template.html'})+'\n')
    r=require(timed([BIN[version],'track','--batch',str(mf)],root),'addone')
    out['add_one']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib']}
    (root/'content/new').mkdir(parents=True,exist_ok=True); (root/'content/new/one.html').write_text('new\n')
    require(timed([BIN[version],'build','new/one'],root),'build new')
    mf.write_text(json.dumps({'op':'remove','name':'new/one'})+'\n')
    r=require(timed([BIN[version],'track','--batch',str(mf)],root),'removeone')
    out['remove_one']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib']}
    out['sizes_final']=sizes(root)
    if relocate:
        dst=RUN/f'{label}-{version}-{mode}-relocated/deeper'
        if dst.parent.exists(): shutil.rmtree(dst.parent)
        dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copytree(root,dst)
        for p in [dst/'templates/template.html',dst/'templates/partials/shared.html',dst/'.nift/tracked.json']+list((dst/'content').rglob('*.html')):
            os.utime(p,None)
        before=tree(dst)
        r=require(timed([BIN[version],'build'],dst,env={'NIFT_HYBRID_STATS':'1'}),'relocate')
        after=tree(dst)
        out['relocate']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr']),'outputs_equal':before==after}
        r=require(timed([BIN[version],'build'],dst,env={'NIFT_HYBRID_STATS':'1'}),'relocate noop')
        out['relocate_noop']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr'])}
        shutil.rmtree(dst.parent)
    if upgrade_from:
        up=RUN/f'upgrade-{upgrade_from}-to-{mode}'
        copy_project(pristine,up)
        set_mode(up,upgrade_from)
        require(timed([BIN['v422'],'build','--all'],up),'upgrade full')
        set_mode(up,mode)
        r=require(timed([BIN[version],'build'],up,env={'NIFT_HYBRID_STATS':'1'}),'upgrade')
        out[f'upgrade_from_{upgrade_from}']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':built_count(r['stdout']),'stats':stats(r['stderr'])}
        shutil.rmtree(up)
    shutil.rmtree(root)
    return out

def main():
    RUN.mkdir(parents=True,exist_ok=True)
    pristine=RUN/'pristine'
    gen_pristine(pristine)
    results={'scale':SCALE,'pristine':str(pristine),
             'binaries':BIN,'environment':ENV,'cases':{}}
    cases=[('v422','modified'),('v422','hash'),('v422','hybrid'),('v422','hybrid-exp'),
           ('v423','modified'),('v423','hash'),('v423','hybrid')]
    for version,mode in cases:
        key=f'{version}-{mode}'
        results['cases'][key]=run_case(pristine,key,mode,version)
        p=RESULTS_PATH.with_suffix('.tmp'); p.write_text(json.dumps(results,indent=2)+'\n'); p.replace(RESULTS_PATH)
        print(key,results['cases'][key]['full_build'],results['cases'][key]['noop']['median_ms'],flush=True)
    # upgrade tests
    results['upgrade']={}
    for frm in ('hybrid','hybrid-exp'):
        key=f'v422-{frm}-to-v423-hybrid'
        results['upgrade'][key]=run_case(pristine,key,'hybrid','v423',relocate=False,upgrade_from=frm)
        print(key,results['upgrade'][key].get(f'upgrade_from_{frm}'),flush=True)
    # prepare cross-machine transfer copy from a clean v4.23 hybrid project
    xfer=RUN/'xfer'
    copy_project(pristine,xfer)
    set_mode(xfer,'hybrid')
    require(timed([BIN['v423'],'build','--all'],xfer),'xfer full')
    p=RESULTS_PATH.with_suffix('.tmp'); p.write_text(json.dumps(results,indent=2)+'\n'); p.replace(RESULTS_PATH)
    print('DONE hybrid; xfer at',xfer,flush=True)

if __name__=='__main__': main()

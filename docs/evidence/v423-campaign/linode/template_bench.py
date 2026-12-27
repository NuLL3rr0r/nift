#!/usr/bin/env python3
"""Linode VM-templating workload matrix: v4.22/v4.23 legacy and VM."""
import hashlib, json, os, pathlib, re, shutil, subprocess, sys, time
BASE=pathlib.Path('/root/v423'); RUN=BASE/'run'/'templates'; OUT=BASE/'results'; OUT.mkdir(parents=True,exist_ok=True)
BINS={'v422':str(BASE/'nift-v422'/'nift'),'v423':str(BASE/'nift-v423'/'nift')}
ENV=dict(os.environ, NIFT_INFO_PACK_THRESHOLD='20000', NIFT_VM='0')
SCALE=int(sys.argv[1]) if len(sys.argv)>1 else 2000
RESULTS_PATH=OUT/'template_results.json'

WORKLOADS={
 'minimal': ('<div>$[page.title]|@content</div>\n', None),
 'documentation': (
   '<!doctype html><html><head><title>$[page.title]</title></head><body>'
   "@input('partials/nav.html')<main><h1>$[html_escape(page.title)]</h1>"
   "@if(page.name != ''){<p>$[page.name]</p>}@content</main>"
   "@input('partials/footer.html')</body></html>\n", None),
 'content_heavy': ('<div class="heavy">$[page.title]|@content</div>\n', 64000),
 'interactive': ('@script { return 1 }$[page.title]|@content\n', None),
 'heterogeneous': ('<section>$[page.title]|@content|@if(true){<b>ok</b>}</section>\n', 'vary'),
 'complex_nested': (
   "$[sets := ['A','B','C']]$[n := 0]"
   "@for(s : sets){<section>@for(t : [1,2]){<span>$[s]-$[t]</span>"
   "@if(t == 2){<em>$[page.title]</em>}</details>}</section>}@content\n", None),
 'museum_catalogue': (
   "$[d := inject('data/site.json')]"
   "<article><h1>$[html_escape(page.title)]</h1><p>$[html_escape(page.name)]</p>"
   "@if(d.sets){<ul>@for(s : d.sets){<li>$[html_escape(s)]</li>}</ul>}"
   "@if(d.media){<div class=\"media\">@for(m : d.media){<span>$[html_escape(m)]</span>}</div>}"
   "<div class=\"body\">@content</div></article>\n", 'museum'),
 'shared_unique_deps': (
   "@input('partials/shared.html')"
   "$[d := inject('data/site.json')]"
   "$[page.title]|$[d.cat]|@content\n", 'unique'),
}
NAV='<nav><a href="/">Nift</a><a href="/docs">Docs</a></nav>'
FOOTER='<footer>Documentation page</footer>'
SHARED='<div class="shared">Shared partial for all pages</div>'

def timed(args,cwd,env=None,timeout=900):
    e=dict(os.environ); e.update(ENV); e.update(env or {})
    tf=pathlib.Path('/tmp/template.time'); t0=time.perf_counter()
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
            'stdout':p.stdout[-1500:],'stderr':p.stderr[-1500:]}

def require(r,label):
    if r.get('timeout'): raise RuntimeError(label+' timeout')
    if r['rc']!=0: raise RuntimeError(label+' rc='+str(r['rc'])+' '+r['stderr'][-1200:])
    return r

def digest(root):
    h=hashlib.sha256(); n=0
    for p in sorted((root/'public').rglob('*')):
        if not p.is_file(): continue
        h.update(str(p.relative_to(root/'public')).encode()); h.update(b'\0'); h.update(p.read_bytes()); n+=1
    return n,h.hexdigest()

def make_case(root, workload, scale, variant):
    if root.exists(): shutil.rmtree(root)
    for d in ('.nift/public','templates/partials','content/p','public','data/records'):
        (root/d).mkdir(parents=True,exist_ok=True)
    cfg={'content-dir':'content/','content-ext':'.html','output-dir':'public/','output-ext':'.html',
         'default-template':'templates/template.html','build-threads':4,'incremental-mode':'modified'}
    if variant=='v423vm': cfg['template-engine']='vm'
    if variant=='v423legacy': cfg['template-engine']='legacy'
    (root/'.nift/config.json').write_text(json.dumps({'config':cfg}))
    tpl,heavy=WORKLOADS[workload]
    (root/'templates/template.html').write_text(tpl)
    (root/'data/site.json').write_text(json.dumps({'cat':'NHMUK0000000001','sets':['Botany','Type'],'media':['Image A','Image B']}))
    if workload in ('documentation','shared_unique_deps'):
        (root/'templates/partials/nav.html').write_text(NAV)
        (root/'templates/partials/footer.html').write_text(FOOTER)
        (root/'templates/partials/shared.html').write_text(SHARED)
    tracked=[]
    for i in range(scale):
        name=f'p/{i}'
        if workload=='content_heavy': content=('C'*int(heavy)+'\n')
        elif heavy=='vary': content=('V'*(0 if i%5==0 else [32,256,2048,16384,65536][i%5])+f' page{i}\n')
        else: content=f'<p>Body {i}</p>\n'
        (root/f'content/{name}.html').write_text(content)
        entry={'name':name,'title':f'Title {i}','template':'templates/template.html'}
        tracked.append(entry)
    (root/'.nift/tracked.json').write_text(json.dumps({'tracked':tracked},separators=(',',':')))

def main():
    RUN.mkdir(parents=True,exist_ok=True)
    results=json.loads(RESULTS_PATH.read_text()) if RESULTS_PATH.exists() else {}
    results.setdefault('scale',SCALE); results.setdefault('workloads',{})
    for wl in WORKLOADS:
        wres={}
        for variant,label,binp in (('v422legacy','v422','v422'),('v422vm','v422','v422'),
                                   ('v423legacy','v423','v423'),('v423vm','v423','v423')):
            root=RUN/f'{wl}-{variant}'
            make_case(root,wl,SCALE,variant)
            env={'NIFT_VM_TEMPLATES':'0' if variant=='v422legacy' else ('fallback' if variant=='v422vm' else None)}
            env={k:v for k,v in env.items() if v is not None}
            stats=OUT/f'stats-{wl}-{variant}.jsonl'
            if stats.exists(): stats.unlink()
            if variant in ('v423vm','v422vm'): env['NIFT_TEMPLATE_STATS']=str(stats)
            r=require(timed([BINS[binp],'build','--all'],root,env=env,timeout=900),f'{wl} {variant}')
            count,d=digest(root)
            ev=[]
            if stats.exists(): ev=[json.loads(x) for x in stats.read_text().splitlines() if x.strip()]
            wres[variant]={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'files':count,'digest':d,
                           'vm_pages':sum(1 for e in ev if e.get('vm_executions',0)>0),
                           'fallback_pages':sum(1 for e in ev if e.get('fallback'))}
            print(wl,variant,wres[variant],flush=True)
            shutil.rmtree(root)
        # compare digests: v4.23 legacy vs v4.22 legacy vs v4.23 vm
        wres['outputs_equal_v422_v423_legacy']=wres['v422legacy']['digest']==wres['v423legacy']['digest']
        wres['outputs_equal_v423_legacy_vm']=wres['v423legacy']['digest']==wres['v423vm']['digest']
        wres['outputs_equal_v422_legacy_v423_vm']=wres['v422legacy']['digest']==wres['v423vm']['digest']
        results['workloads'][wl]=wres
        tmp=RESULTS_PATH.with_suffix('.tmp'); tmp.write_text(json.dumps(results,indent=2)+'\n'); tmp.replace(RESULTS_PATH)
    print('DONE templates',flush=True)
if __name__=='__main__': main()

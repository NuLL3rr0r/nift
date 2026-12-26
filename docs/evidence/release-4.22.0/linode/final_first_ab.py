#!/usr/bin/env python3
import json, pathlib, subprocess, time, shutil, re
import global_scale as gs
BASE=gs.BASE
def mem():
    try:
        t=pathlib.Path('/proc/meminfo').read_text(); out={}
        for k in ('MemFree','MemAvailable','Dirty','Writeback','Cached'):
            m=re.search(r'^'+k+r':\s+(\d+)',t,re.M); out[k]=int(m.group(1)) if m else None
        return out
    except Exception: return {}
res={'pages':2000000,'runs':{}}
pr=BASE/'nhm-2000000-pristine'
assert pr.exists()
for label,binp in (('base',gs.BASE_BIN),('cand',gs.CAND_BIN)):
    root=BASE/f'fpab-2m-{label}'; gs.hardlink_project(pr,root)
    out={'bin':binp,'steps':{}}
    r=gs.timed([binp,'build','--all'],root)
    out['steps']['full']={'wall_ms':r['wall_ms'],'rss_kib':r['rss_kib'],'built':gs.built_count(r),'mem_after':mem()}
    print(label,'full',round(r['wall_ms']),out['steps']['full']['built'],flush=True)
    subprocess.run(['sync'],check=False); time.sleep(1)
    out['steps']['after_sync_mem']=mem()
    r=gs.timed([binp,'build'],root)
    out['steps']['first']={'wall_ms':r['wall_ms'],'user_ms':r['user_ms'],'sys_ms':r['sys_ms'],'rss_kib':r['rss_kib'],'built':gs.built_count(r),'mem_after':mem()}
    print(label,'first',round(r['wall_ms']),out['steps']['first']['built'],flush=True)
    time.sleep(2.5)
    r=gs.timed([binp,'build'],root)
    out['steps']['second']={'wall_ms':r['wall_ms'],'user_ms':r['user_ms'],'sys_ms':r['sys_ms'],'rss_kib':r['rss_kib'],'built':gs.built_count(r),'mem_after':mem()}
    print(label,'second',round(r['wall_ms']),out['steps']['second']['built'],flush=True)
    time.sleep(30)
    r=gs.timed([binp,'build'],root)
    out['steps']['third']={'wall_ms':r['wall_ms'],'user_ms':r['user_ms'],'sys_ms':r['sys_ms'],'rss_kib':r['rss_kib'],'built':gs.built_count(r),'mem_after':mem()}
    print(label,'third',round(r['wall_ms']),out['steps']['third']['built'],flush=True)
    out['sizes']=gs.sizes(root)
    res['runs'][label]=out
    shutil.rmtree(root)
    (BASE/'first_pass_ab_final_results.json').write_text(json.dumps(res,indent=2)+'\n')
print('WROTE AB',flush=True)

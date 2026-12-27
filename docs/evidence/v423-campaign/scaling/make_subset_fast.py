#!/usr/bin/env python3
import json, multiprocessing as mp, os, pathlib, shutil, sys, time
src=pathlib.Path('/data/sm17m'); dst=pathlib.Path(sys.argv[1]); n=int(sys.argv[2])
def link_range(args):
 a,b=args
 for i in range(a,b):
  name=f'r/{i%256:02x}/{i}'
  c=src/'content'/(name+'.html'); d=dst/'content'/(name+'.html')
  try: os.link(c,d)
  except FileNotFoundError: d.write_text('')
  cp=src/'generated/data/routes'/(name+'.json'); dp=dst/'generated/data/routes'/(name+'.json')
  try: os.link(cp,dp)
  except FileNotFoundError: dp.write_text('{"t":""}')
 return b-a
if dst.exists(): shutil.rmtree(dst)
for d in ('.nift/public','public','templates/partials'): (dst/d).mkdir(parents=True)
shutil.copy2(src/'.nift/config.json',dst/'.nift/config.json')
shutil.copy2(src/'templates/template.html',dst/'templates/template.html')
tpl = """$[p := "generated/data/routes/" + page.name + ".json"]$[d := inject(p)]<!doctype html>
<html><head>@input('templates/partials/head.html')</head><body>
@input('templates/partials/header.html')
<main><h1>$[html_escape(page.title)]</h1><p>$[html_escape(page.name)]</p><pre>$[html_escape(d.x)]</pre>@content</main>
@input('templates/partials/footer.html')
</body></html>
"""
(dst/'templates/record.html').write_text(tpl)
for part in ('head','header','footer'): shutil.copy2(src/f'templates/partials/{part}.html',dst/f'templates/partials/{part}.html')
for sh in range(256):
 (dst/f'content/r/{sh:02x}').mkdir(parents=True); (dst/f'generated/data/routes/r/{sh:02x}').mkdir(parents=True)
t0=time.time(); workers=min(8,os.cpu_count() or 1); step=max(1,n//(workers*8))
with mp.get_context('fork').Pool(workers) as pool:
 list(pool.imap_unordered(link_range,[(i,min(n,i+step)) for i in range(0,n,step)],chunksize=1))
with (dst/'.nift/tracked.json').open('w') as out:
 out.write('{"tracked":[\n'); first=True; count=0
 with (src/'.nift/tracked.json').open() as f:
  for line in f:
   s=line.strip().strip(',')
   if not s.startswith('{"name"'): continue
   if count>=n: break
   if not first: out.write(',\n')
   out.write(s); first=False; count+=1
 out.write('\n]}\n')
print(json.dumps({'dst':str(dst),'n':n,'seconds':round(time.time()-t0,2),'tracked_bytes':(dst/'.nift/tracked.json').stat().st_size}))

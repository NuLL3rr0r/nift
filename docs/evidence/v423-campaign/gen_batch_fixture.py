import json, pathlib, shutil, sys, time
root=pathlib.Path('/tmp/nift10m')
if root.exists(): shutil.rmtree(root)
for d in ('.nift/public','templates','public','content'):
    (root/d).mkdir(parents=True, exist_ok=True)
(root/'.nift/config.json').write_text(json.dumps({'config': {
    'content-dir':'content/','content-ext':'.html','output-dir':'public/',
    'output-ext':'.html','default-template':'templates/template.html',
    'build-threads':4,'incremental-mode':'modified','optional-content':True}}))
(root/'templates/template.html').write_text('<div class="p">$[page.title]|@content</div>\n')
n=10_000_000
t0=time.perf_counter()
with (root/'.nift/tracked.json').open('w') as f:
    f.write('{"tracked":[')
    for base in range(0,n,5000):
        parts=[]
        for i in range(base,min(base+5000,n)):
            parts.append('{"name":"p/%d","title":"T%d","template":"templates/template.html"}'%(i,i))
        if base: f.write(',')
        f.write(','.join(parts))
    f.write(']}\n')
print('generated', n, 'in', round(time.perf_counter()-t0,2), 's', 'size', (root/'.nift/tracked.json').stat().st_size)
# batch files
for count in (1000,5000,10000):
    with (root/f'batch{count}.jsonl').open('w') as f:
        for i in range(count):
            f.write('{"op":"add","name":"bx/%d","title":"B%d","template":"templates/template.html"}\n'%(i,i))
    with (root/f'untrack{count}.jsonl').open('w') as f:
        for i in range(count):
            f.write('{"op":"remove","name":"bx/%d"}\n'%i)

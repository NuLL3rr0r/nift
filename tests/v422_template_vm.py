#!/usr/bin/env python3
"""v4.22 opt-in Runtime 2.0 bytecode template execution contracts.

Compares legacy and compiled-template output bytes, observations, diagnostics,
cache witnesses, incremental equivalence, composition boundaries and refusal
before Host effects. Production default remains the legacy renderer.
"""
import argparse, json, os, pathlib, shutil, subprocess, sys, tempfile
AP = argparse.ArgumentParser()
AP.add_argument("--nift", default=os.environ.get("NIFT_BIN", str(pathlib.Path(__file__).resolve().parents[1] / "nift")))
A = AP.parse_args()
if sys.platform == "win32":
    print("SKIP v4.22 template VM on Windows (POSIX fixture paths)")
    sys.exit(77)
NIFT = str(pathlib.Path(A.nift).resolve())
BASE_ENV = dict(os.environ, NIFT_VM="0")
CHECKS = 0

def check(label, cond, detail=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(f"{label}: {detail}")

def write(root, rel, text):
    p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)

def setup(root, template, pages=2, content="body\n"):
    for d in (".nift", "templates/parts", "content/p", "public", "data"):
        (root / d).mkdir(parents=True, exist_ok=True)
    write(root, ".nift/config.json", json.dumps({"config": {
        "content-dir": "content/", "content-ext": ".html", "output-dir": "public/", "output-ext": ".html",
        "default-template": "templates/template.html", "build-threads": 1, "incremental-mode": "modified"}}))
    write(root, "templates/template.html", template)
    tracked = []
    for i in range(pages):
        tracked.append({"name": f"p{i}", "title": f"Title {i}", "template": "templates/template.html"})
        write(root, f"content/p{i}.html", content.replace("PAGE", str(i)))
    write(root, ".nift/tracked.json", json.dumps({"tracked": tracked}))

def run(root, engine="legacy", *args, env=None, ok=True):
    stats = root / "stats.jsonl"
    if stats.exists(): stats.unlink()
    e = dict(BASE_ENV)
    if engine == "config":
        e.pop("NIFT_VM_TEMPLATES", None)
    else:
        e["NIFT_VM_TEMPLATES"] = ("0" if engine == "legacy" else
                                  "fallback" if engine == "fallback" else
                                  "require" if engine == "require" else "1")
    e["NIFT_TEMPLATE_STATS"] = str(stats)
    if env: e.update(env)
    p = subprocess.run([NIFT, *args], cwd=root, env=e, capture_output=True, text=True)
    if ok and p.returncode != 0:
        raise AssertionError(f"{' '.join(args)} ({engine}) rc={p.returncode}\n{p.stdout}\n{p.stderr}")
    if not ok and p.returncode == 0:
        raise AssertionError(f"{' '.join(args)} unexpectedly succeeded")
    evidence = [json.loads(line) for line in stats.read_text().splitlines()] if stats.exists() else []
    return p, evidence

def outputs(root):
    return {str(p.relative_to(root / "public")): p.read_bytes()
            for p in sorted((root / "public").rglob("*")) if p.is_file()}

def observations(root):
    fields = ("dependencies", "absent", "reqs", "dependency-hashes", "environment", "environment-snapshot")
    result = {}
    for info in sorted((root / ".nift/public").glob("*.info.json")):
        data = json.loads(info.read_text())
        result[info.name] = {k: data[k] for k in fields if k in data}
    return result

cases = [
    ("metadata", '<div>$[page.title]|$[title]|$[page.name]|$[name]|@content</div>', None),
    ("metadata-expression", '<div>$[page.name + "|" + page.title]|@if(page.name == "p1"){ONE}else{TWO}|$[page.path]|@content</div>', None),
    ("values", '$[1 + 2 * 3]|$[html_escape("<b>")]|@content', None),
    ("variables", '$[x := 2]$[y := x * 3]$[x]|$[y]|@content', None),
    ("loop", '<ul>@for(x : [1,2,3]){<li>$[x]</li>}</ul>@content', None),
    ("loop-multiline", '<ul>\n@for(x : [1,2]){\n<li>$[x]</li>\n}\n</ul>@content', None),
    ("if", '@if(true){Y}else{N}@content', None),
    ("if-variable", '$[v := 2]@if(v == 2){EQ}else{NE}@content', None),
    ("if-chain", '@if(false){A}else if(true){B}else{C}@content', None),
    ("if-multiline", '<div>\n@if(true){\n<p>Hi</p>\n}\n</div>@content', None),
    ("include", '@input("parts/p.html")@content', ("PART:$[title]\n",)),
    ("host-leaf", "@content", ("", None, "host")),
]

with tempfile.TemporaryDirectory(prefix="nift-v422-tvm-") as td:
    base = pathlib.Path(td)
    for label, template, extra in cases:
        legacy, vm = base / (label + "-legacy"), base / (label + "-vm")
        for root in (legacy, vm):
            setup(root, template, content="body-PAGE\n")
            write(root, "data/one.txt", "ONE")
            if extra is not None and label == "include":
                write(root, "templates/parts/p.html", extra[0])
            if label == "host-leaf":
                write(root, "content/p0.html", "$[getenv('V422_TVM_ENV')]|$[exists('data/opt.txt')]|$[open('data/one.txt')]")
                write(root, "content/p1.html", "$[getenv('V422_TVM_ENV')]|$[exists('data/opt.txt')]|$[open('data/one.txt')]")
                write(root, "data/one.txt", "ONE")
                write(root, "data/opt.txt", "now-present")
        env = {"V422_TVM_ENV": "env-value"}
        lp, legend = run(legacy, "legacy", "build", "--all", env=env)
        vp, vev = run(vm, "vm", "build", "--all", env=env)
        check(f"{label}: legacy did not enter VM adapter", legend == [], legend)
        check(f"{label}: vm executed", len(vev) == 2 and all(e["vm_executions"] >= 1 for e in vev), vev)
        check(f"{label}: bytes equal", outputs(vm) == outputs(legacy), (outputs(vm), outputs(legacy)))
        check(f"{label}: observations equal", observations(vm) == observations(legacy),
              (observations(vm), observations(legacy)))
        if label == "include":
            check("include: shared cache reused", sum(e["cache_hits"] for e in vev) >= 1, vev)
        # No-op never enters the template adapter.
        _, noop = run(vm, "vm", "build", env=env)
        check(f"{label}: no-op did not enter adapter", noop == [], noop)

    # Conditional @input is resolved only when its insert call executes: an
    # unselected branch neither compiles an invalid child nor records its path.
    for label, template, bad in (
        ("conditional-invalid-input", "@if(false){@input('parts/bad.html')}OK@content", "@script { return 1 }"),
        ("conditional-selected-input", "@if(false){@input('parts/bad.html')}OK@content", "PART:$[title]\n"),
    ):
        legacy, vm = base / (label + "-legacy"), base / (label + "-vm")
        for root in (legacy, vm):
            setup(root, template, content="body-PAGE\n")
            write(root, "templates/parts/bad.html", bad)
        lp, legend = run(legacy, "legacy", "build", "--all")
        vp, vev = run(vm, "vm", "build", "--all")
        check(f"{label}: vm executed", len(vev) == 2 and all(e["vm_executions"] >= 1 for e in vev), vev)
        check(f"{label}: bytes equal", outputs(vm) == outputs(legacy), (outputs(vm), outputs(legacy)))
        check(f"{label}: unselected input has no dependency", observations(vm) == observations(legacy),
              (observations(vm), observations(legacy)))

    # Genuine template/content edits keep incremental and clean outputs equal.
    legacy, vm = base / "inc-legacy", base / "inc-vm"
    for root in (legacy, vm):
        setup(root, '<ul>@for(x : [1,2,3]){<li>$[x]-$[title]</li>}</ul>@content', pages=3, content="body-PAGE\n")
    run(legacy, "legacy", "build", "--all"); run(vm, "vm", "build", "--all")
    for label, edit in (("content", lambda r: write(r, "content/p1.html", "changed\n")),
                        ("template", lambda r: write(r, "templates/template.html", '<b>$[title]</b>@content'))):
        for root in (legacy, vm): edit(root)
        run(legacy, "legacy", "build"); _, ev = run(vm, "vm", "build")
        check(f"incremental {label}: vm ran", len(ev) >= 1, ev)
        check(f"incremental {label}: parity", outputs(vm) == outputs(legacy))
        clean = base / f"clean-{label}"; shutil.copytree(vm, clean)
        for generated in (clean / ".nift/public").glob("*.info.json"): generated.unlink()
        for generated in (clean / "public").rglob("*"):
            if generated.is_file(): generated.unlink()
        run(clean, "vm", "build", "--all")
        check(f"incremental {label}: equals clean", outputs(vm) == outputs(clean))

    # Refusal happens before Host side effects or output publication.
    refusal = base / "refusal"
    setup(refusal, "@input('parts/early.html')@input('parts/late.html')@content")
    write(refusal, "templates/parts/early.html", "$[open('data/one.txt')]")
    write(refusal, "templates/parts/late.html", "@script { return 1 }")
    write(refusal, "data/one.txt", "ONE")
    p, ev = run(refusal, "vm", "build", "--all", ok=False)
    check("refusal: explicit diagnostic", "template-directive-unadmitted" in p.stderr, p.stderr)
    check("refusal: no VM execution", ev and all(e["vm_executions"] == 0 for e in ev), ev)
    check("refusal: no output", not (refusal / "public/p0.html").exists())

    # Host-observing expressions compose with @content/@input in lexical order.
    composition_cases = [
        ("host-order", "$[getenv('V422_TVM_ENV')]|@content", "body-PAGE\n", {}),
        ("inject-before", "$[inject('data/injected.json').v]|@content", "body-PAGE\n", {}),
        ("inject-after", "@content|$[inject('data/injected.json').v]", "$[inject('data/injected.json').v]-body-PAGE\n", {}),
        ("inject-in-content", "@input('parts/p.html')|@content", "$[inject('data/injected.json').v]/body-PAGE\n", {}),
        ("conditional-missing-input", "@if(false){@input('parts/missing.html')}OK@content", "body-PAGE\n", {}),
        ("loop-shared-input", "@for(x : [1,2]){@input('parts/p.html')}@content", "body-PAGE\n", {}),
    ]
    for label, template, content, env in composition_cases:
        legacy, vm = base / (label + "-legacy"), base / (label + "-vm")
        for root in (legacy, vm):
            setup(root, template, content=content)
            write(root, "data/injected.json", '{"v":"INJECTED"}')
            write(root, "templates/parts/p.html", "P:$[inject('data/injected.json').v];")
        env = dict(env, V422_TVM_ENV="env-value")
        _, legend = run(legacy, "legacy", "build", "--all", env=env)
        vp, vev = run(vm, "vm", "build", "--all", env=env)
        check(f"composition {label}: legacy did not enter VM", legend == [], legend)
        check(f"composition {label}: vm executed", len(vev) == 2 and all(e["vm_executions"] >= 1 for e in vev), vev)
        check(f"composition {label}: bytes equal", outputs(vm) == outputs(legacy), (outputs(vm), outputs(legacy)))
        check(f"composition {label}: observations equal", observations(vm) == observations(legacy),
              (observations(vm), observations(legacy)))
    # Cross-partial lexical variables, nested partials, shadowing and loop
    # bindings visible to included partials.
    xp_legacy, xp_vm = base / "xpartial-legacy", base / "xpartial-vm"
    xp_template = ("$[d := inject('data/injected.json')]"
                   "$[x := 'outer']@input('parts/a.html')|"
                   "@input('parts/chain.html')|@input('parts/b.html')|"
                   "$[x]|@for(item : ['L1','L2']){@input('parts/item.html')}|"
                   "$[d.k]@content")
    for root in (xp_legacy, xp_vm):
        setup(root, xp_template, content="body-PAGE\n")
        write(root, "data/injected.json", '{"k":"YES"}')
        write(root, "templates/parts/a.html", "@if(d.k){A:$[x]}")
        write(root, "templates/parts/chain.html", "@input('nested.html')")
        write(root, "templates/parts/nested.html", "N:$[x]")
        write(root, "templates/parts/item.html", "[$[item]]")
        write(root, "templates/parts/b.html", "$[x := 'inner']B:$[x]|@input('c.html')")
        write(root, "templates/parts/c.html", "C:$[x]")
    run(xp_legacy, "legacy", "build", "--all")
    _, xp_ev = run(xp_vm, "vm", "build", "--all")
    check("xpartial: bytes equal", outputs(xp_vm) == outputs(xp_legacy),
          (outputs(xp_vm), outputs(xp_legacy)))
    check("xpartial: observations equal", observations(xp_vm) == observations(xp_legacy),
          (observations(xp_vm), observations(xp_legacy)))
    check("xpartial: VM admitted", len(xp_ev) == 2 and all(e["vm_executions"] >= 1 for e in xp_ev), xp_ev)
    # @path static asset, tracked target and root-relative index behaviour.
    pt_legacy, pt_vm = base / "path-legacy", base / "path-vm"
    for root in (pt_legacy, pt_vm):
        setup(root, "@path('public/assets/a.css')|@path('p1')|@content")
        write(root, "public/assets/a.css", "x")
    run(pt_legacy, "legacy", "build", "--all")
    _, pt_ev = run(pt_vm, "vm", "build", "--all")
    check("path: bytes equal", outputs(pt_vm) == outputs(pt_legacy), (outputs(pt_vm), outputs(pt_legacy)))
    check("path: observations equal", observations(pt_vm) == observations(pt_legacy))
    check("path: VM admitted", len(pt_ev) == 2 and all(e["vm_executions"] >= 1 for e in pt_ev), pt_ev)
    # Fallback mode reports admission refusals before execution and matches legacy.
    fb_legacy, fb_vm = base / "fallback-legacy", base / "fallback-vm"
    fb_template = "@if(true){@markup('md'){# hi}}@content"
    for root in (fb_legacy, fb_vm):
        setup(root, fb_template, content="body-PAGE\n")
    run(fb_legacy, "legacy", "build", "--all")
    _, fb_ev = run(fb_vm, "fallback", "build", "--all")
    check("fallback: legacy outputs match", outputs(fb_vm) == outputs(fb_legacy))
    check("fallback: observations match", observations(fb_vm) == observations(fb_legacy))
    check("fallback: reported before execution", len(fb_ev) == 2 and
          all(e["fallback"] and e["vm_executions"] == 0 and "refused" in e["message"]
              for e in fb_ev), fb_ev)
    # Admitted pages still use the VM in fallback mode.
    adm = base / "fallback-admitted"
    setup(adm, '<b>$[page.title]</b>@content')
    _, adm_ev = run(adm, "fallback", "build", "--all")
    check("fallback: admitted page runs on VM", len(adm_ev) == 2 and
          all(e["vm_executions"] >= 1 and not e["fallback"] for e in adm_ev), adm_ev)

    # Runtime error ordering matches legacy when both a host expression and an
    # input directive would fail in different orders.
    err_l, err_v = base / "order-err-legacy", base / "order-err-vm"
    for root in (err_l, err_v):
        setup(root, "$[inject('data/missing.json')]@input('parts/missing.html')@content")
    lp, _ = run(err_l, "legacy", "build", "--all", ok=False)
    vp, _ = run(err_v, "vm", "build", "--all", ok=False)
    check("composition error order parity", lp.stderr == vp.stderr, (lp.stderr, vp.stderr))
    check("composition error order message", "inject: source is not readable" in vp.stderr, vp.stderr)

    # Diagnostic parity on an admitted expression error.
    diag_l, diag_v = base / "diag-legacy", base / "diag-vm"
    for root in (diag_l, diag_v):
        setup(root, "line1\n$[1/0]@content\n", pages=1)
    lp, _ = run(diag_l, "legacy", "build", "--all", ok=False)
    vp, _ = run(diag_v, "vm", "build", "--all", ok=False)
    check("diagnostic: legacy/vm stderr parity", lp.stderr == vp.stderr, (lp.stderr, vp.stderr))

    # Additional representative migration-template syntax contracts.
    extra_cases = [
        ("metadata-chain", '@if(name == "p0"){ZERO}else if(name == "p1"){ONE}else{OTHER}|$[title]|$[name]@content', None),
        ("pathto", "@pathto('p1')|@pathtofile('p0')@content", None),
        ("literal-value", "$[...]@content", None),
        ("literal-at", "Partials &amp; @input</a>@content", None),
        ("loop-metadata", "@for(x : ['a','b','c']){$[loop.index]:$[x]@if(!loop.last){,}}@content", None),
        ("json-directive", "@json(report, 'data/report.json')$[report.v]|@for(x : report.items){$[x]}@content", None),
        ("loop-indexed", "$[d := inject('data/report.json')]@for(g : d.sections){$[g[0]]=$[g[1]];}@content", None),
    ]
    for label, template, _ in extra_cases:
        legacy, vm = base / (label + "-legacy"), base / (label + "-vm")
        for root in (legacy, vm):
            setup(root, template, content="body-PAGE\n")
            write(root, "data/report.json", '{"v":"REPORT","items":["A","B"],"sections":[["Head","Value"]]}')
        run(legacy, "legacy", "build", "--all")
        vp, vev = run(vm, "vm", "build", "--all")
        check(f"{label}: bytes equal", outputs(vm) == outputs(legacy), (outputs(vm), outputs(legacy)))
        check(f"{label}: observations equal", observations(vm) == observations(legacy),
              (observations(vm), observations(legacy)))
        check(f"{label}: VM admitted", len(vev) == 2 and all(e["vm_executions"] >= 1 for e in vev), vev)
    # Lazy conditional/loop partials may declare template variables and read
    # loop metadata; separately compiled partials may shadow inherited names.
    lazy_cases = [
        ("lazy-vars", "@if(true){@input('parts/p.html')}@content", "body-PAGE\n", "$[y := 'hi']$[y]"),
        ("loop-partial-meta", "@for(x : ['a','b']){@input('parts/p.html')}@content", "body-PAGE\n", "$[loop.index]:$[x]"),
        ("partial-shadow", "@for(item : ['a','b']){@input('parts/p.html')}@content", "body-PAGE\n", "@for(item : ['c']){$[item]}"),
        ("partial-loop-restore", "@for(x : ['a','b']){@input('parts/p.html')|$[loop.index]}@content", "body-PAGE\n", "@for(y : ['c']){$[loop.index]:$[y]}AFTER:$[loop.index]"),
    ]
    for label, template, content, partial in lazy_cases:
        legacy, vm = base / (label + "-legacy"), base / (label + "-vm")
        for root in (legacy, vm):
            setup(root, template, content=content)
            write(root, "templates/parts/p.html", partial)
        run(legacy, "legacy", "build", "--all")
        _, vev = run(vm, "vm", "build", "--all")
        check(f"{label}: bytes equal", outputs(vm) == outputs(legacy), (outputs(vm), outputs(legacy)))
        check(f"{label}: observations equal", observations(vm) == observations(legacy),
              (observations(vm), observations(legacy)))
        check(f"{label}: VM admitted", len(vev) == 2 and all(e["vm_executions"] >= 1 for e in vev), vev)
    # A conditional @content inside an inserted page body is resolved lazily.
    legacy, vm = base / "lazy-content-legacy", base / "lazy-content-vm"
    for root in (legacy, vm):
        setup(root, "@content", content="@if(false){@content}OK\n")
    run(legacy, "legacy", "build", "--all")
    _, vev = run(vm, "vm", "build", "--all")
    check("lazy content: bytes equal", outputs(vm) == outputs(legacy), (outputs(vm), outputs(legacy)))
    check("lazy content: VM admitted", len(vev) == 2 and all(e["vm_executions"] >= 1 for e in vev), vev)
    # Selected unsupported lazy child executes after root VM work; fallback is
    # refused to avoid repeating potential host effects, as documented.
    legacy, vm = base / "lazy-selected-refusal-legacy", base / "lazy-selected-refusal-vm"
    for root in (legacy, vm):
        setup(root, "@if(true){@input('parts/p.html')}@content", pages=1)
        write(root, "templates/parts/p.html", "@script { return 1 }")
    run(legacy, "legacy", "build", "--all")
    p, sev = run(vm, "fallback", "build", "--all", ok=False)
    check("lazy selected refusal: fallback guarded", p.returncode != 0 and "template-directive-unadmitted" in p.stderr, p.stderr)
    check("lazy selected refusal: no silent fallback", sev and all(not e["fallback"] for e in sev), sev)

    # Selected deferred @content with unadmitted syntax also follows the
    # post-execution fallback refusal policy.
    legacy, vm = base / "lazy-content-refusal-legacy", base / "lazy-content-refusal-vm"
    for root in (legacy, vm):
        setup(root, "@if(true){@content}", pages=1, content="@script { return 1 }\n")
    run(legacy, "legacy", "build", "--all")
    p, sev = run(vm, "fallback", "build", "--all", ok=False)
    check("lazy content refusal: fallback guarded", p.returncode != 0 and "template-directive-unadmitted" in p.stderr, p.stderr)
    check("lazy content refusal: no silent fallback", sev and all(not e["fallback"] for e in sev), sev)
    # Same-template declaration reuse in @for is refused before execution, so
    # fallback still reproduces legacy output.
    legacy, vm = base / "json-shadow-legacy", base / "json-shadow-vm"
    for root in (legacy, vm):
        setup(root, "@json(x, 'data/x.json')@for(x : ['a']){$[x]}@content", pages=1, content="body-PAGE\n")
        write(root, "data/x.json", '{"k":1}')
    run(legacy, "legacy", "build", "--all")
    _, sev = run(vm, "fallback", "build", "--all")
    check("json shadow: fallback outputs match", outputs(vm) == outputs(legacy), (outputs(vm), outputs(legacy)))
    check("json shadow: fallback before execution", len(sev) == 1 and sev[0]["fallback"] and sev[0]["vm_executions"] == 0, sev)
    # Reserved declaration names are refused before execution.
    legacy, vm = base / "reserved-loop-legacy", base / "reserved-loop-vm"
    for root in (legacy, vm):
        setup(root, "$[loop := 'x']$[loop]@content", pages=1)
    run(legacy, "legacy", "build", "--all", ok=False)
    p, _ = run(vm, "vm", "build", "--all", ok=False)
    check("reserved loop assignment: VM refused", p.returncode != 0 and "template-value-unadmitted" in p.stderr, p.stderr)

    # @script remains a controlled fallback in fallback mode and matches legacy.
    sl, sv = base / "script-directive-legacy", base / "script-directive-vm"
    for root in (sl, sv):
        setup(root, "@script { return 1 }@content")
    run(sl, "legacy", "build", "--all")
    _, sev = run(sv, "fallback", "build", "--all")
    check("script directive: fallback outputs match", outputs(sv) == outputs(sl))
    check("script directive: fallback reported", len(sev) == 2 and all(e["fallback"] and e["vm_executions"] == 0 for e in sev), sev)


    # Multiline interpolations inside nested control blocks keep the legacy
    # block-indentation contract. The Smithsonian agent record line below is
    # the original collection interpolation with the migration's newline
    # workaround removed; exact bytes are pinned, not merely legacy/VM parity.
    record = {
        "sets": ["Peenemünde Technical Reports\n(Fort Bliss / Putkammer Collection)"],
        "lic": {"name": "CC0", "uri": "https://creativecommons.org/publicdomain/zero/1.0/"},
        "rid": "ID1", "edan": "e1", "src": "https://x", "guid": "g1",
    }
    smith_line = ('<section class="rights"><h2>Data and rights</h2><dl><dt>Metadata licence</dt>'
                  '<dd>@if(d.lic.uri){<a href="$[attr_escape(d.lic.uri)]" rel="license noopener noreferrer">'
                  '$[html_escape(d.lic.name)]</a>} else {$[html_escape(d.lic.name)]}</dd>'
                  '<dt>Record</dt><dd>$[html_escape(d.rid)] · $[html_escape(d.edan)]</dd>'
                  '<dt>Source</dt><dd><a href="$[attr_escape(d.src)]" rel="noopener noreferrer">'
                  'Authoritative upstream record</a></dd>@if(d.guid){<dt>GUID</dt>'
                  '<dd>$[html_escape(d.guid)]</dd>}</dl>@if(d.sets){<p class="sets">Collections: '
                  '@for(s : d.sets){<a href="/search?coll=$[attr_escape(s)]">$[html_escape(s)]</a> }'
                  '</p>}<p class="note">Unofficial experiment.</p></section>')
    smith_template = "$[d := inject('data/record.json')]\n" + smith_line + "\n@content\n"
    smith_indent = " " * 382
    smith_expected = (
        '\n<section class="rights"><h2>Data and rights</h2><dl><dt>Metadata licence</dt>'
        '<dd><a href="https://creativecommons.org/publicdomain/zero/1.0/" rel="license noopener noreferrer">'
        'CC0</a></dd><dt>Record</dt><dd>ID1 · e1</dd><dt>Source</dt>'
        '<dd><a href="https://x" rel="noopener noreferrer">Authoritative upstream record</a></dd>'
        '<dt>GUID</dt><dd>g1</dd></dl><p class="sets">Collections: '
        '<a href="/search?coll=Peenemünde Technical Reports\n' + smith_indent +
        '(Fort Bliss / Putkammer Collection)">Peenemünde Technical Reports\n' + smith_indent +
        '(Fort Bliss / Putkammer Collection)</a> </p><p class="note">Unofficial experiment.</p>'
        '</section>\nbody\n')
    for engine in ("legacy", "require"):
        root = base / ("smithsonian-" + engine)
        setup(root, smith_template, pages=1, content="body\n")
        write(root, "data/record.json", json.dumps(record, ensure_ascii=False))
        _, ev = run(root, engine, "build", "--all")
        check(f"smithsonian {engine}: exact bytes", outputs(root) == {"p0.html": smith_expected.encode()},
              outputs(root))
        if engine == "require":
            check("smithsonian require: VM executed", len(ev) == 1 and ev[0]["vm_executions"] >= 1 and
                  not ev[0]["fallback"], ev)

    s_value = "Peenemünde Technical Reports\n(Fort Bliss / Putkammer Collection)"
    exact_cases = [
        ("nested-inline", '<div class="x">@if(true){<p>@for(x : [1]){<span>'
                          '$[attr_escape(s)]|$[html_escape(s)]</span>}</p>}</div>',
         s_value,
         '<div class="x"><p><span>Peenemünde Technical Reports\n' + " " * 18 +
         '(Fort Bliss / Putkammer Collection)|Peenemünde Technical Reports\n' + " " * 18 +
         '(Fort Bliss / Putkammer Collection)</span></p></div>\nbody'),
        ("nested-blocks", '<div>\n  @if(true){\n    @for(x : [1,2]){\n      <p>$[s]</p>\n    }\n  }\n</div>',
         s_value,
         '<div>\n  <p>Peenemünde Technical Reports\n  (Fort Bliss / Putkammer Collection)</p>\n'
         '  <p>Peenemünde Technical Reports\n  (Fort Bliss / Putkammer Collection)</p>\n</div>\nbody'),
        ("crlf-tabs", '<div class="x">@if(true){<span>$[s]</span>}</div>', "A\r\n\tB\nC",
         '<div class="x"><span>A\r\n' + " " * 15 + '\tB\n' + " " * 15 + 'C</span></div>\nbody'),
        ("multiple-values", '<div class="x">@if(true){@for(x : [1,2]){$[s]|$[html_escape(s)];}}</div>',
         "A\nB",
         '<div class="x">A\n' + " " * 15 + 'B|A\n' + " " * 15 + 'B;A\n' + " " * 15 + 'B|A\n' +
         " " * 15 + 'B;</div>\nbody'),
        ("loop-iterations", '<div>@for(x : [1,2,3]){$[s]}</div>', "A\nB",
         '<div>A\n' + " " * 5 + 'BA\n' + " " * 5 + 'BA\n' + " " * 5 + 'B</div>\nbody'),
    ]
    for label, body, value, expected in exact_cases:
        legacy, vm = base / (label + "-legacy"), base / (label + "-vm")
        template = "$[d := inject('data/record.json')]$[s := d.s]" + body + "\n@content"
        for root in (legacy, vm):
            setup(root, template, pages=1, content="body\n")
            write(root, "data/record.json", json.dumps({"s": value}, ensure_ascii=False))
        run(legacy, "legacy", "build", "--all")
        _, ev = run(vm, "require", "build", "--all")
        check(f"{label}: legacy exact bytes", outputs(legacy) == {"p0.html": expected.encode()},
              outputs(legacy))
        check(f"{label}: VM exact bytes", outputs(vm) == outputs(legacy), outputs(vm))
        check(f"{label}: require executed VM", ev and all(e["vm_executions"] >= 1 and not e["fallback"] for e in ev), ev)

    # Targeted, incremental, full and clean builds keep the same bytes.
    build_legacy, build_vm = base / "smithsonian-build-legacy", base / "smithsonian-build-vm"
    for root in (build_legacy, build_vm):
        setup(root, smith_template, pages=2, content="body-PAGE\n")
        write(root, "data/record.json", json.dumps(record, ensure_ascii=False))
    run(build_legacy, "legacy", "build", "--all")
    _, initial_ev = run(build_vm, "require", "build", "--all")
    check("smithsonian builds: initial exact", outputs(build_vm) == outputs(build_legacy), outputs(build_vm))
    check("smithsonian builds: initial VM executed", initial_ev and all(
        e["vm_executions"] >= 1 and not e["fallback"] for e in initial_ev), initial_ev)
    changed = dict(record, sets=["Updated Collection\nSecond Line"])
    for root in (build_legacy, build_vm):
        write(root, "data/record.json", json.dumps(changed, ensure_ascii=False))
    run(build_legacy, "legacy", "build")
    _, inc_ev = run(build_vm, "require", "build")
    check("smithsonian builds: incremental parity", outputs(build_vm) == outputs(build_legacy), outputs(build_vm))
    check("smithsonian builds: incremental VM executed", inc_ev and all(
        e["vm_executions"] >= 1 and not e["fallback"] for e in inc_ev), inc_ev)
    run(build_legacy, "legacy", "build", "p0")
    _, target_ev = run(build_vm, "require", "build", "p0")
    check("smithsonian builds: targeted parity", outputs(build_vm) == outputs(build_legacy), outputs(build_vm))
    check("smithsonian builds: targeted VM executed", target_ev and all(
        e["vm_executions"] >= 1 and not e["fallback"] for e in target_ev), target_ev)
    run(build_legacy, "legacy", "build", "--all")
    _, full_ev = run(build_vm, "require", "build", "--all")
    check("smithsonian builds: full parity", outputs(build_vm) == outputs(build_legacy), outputs(build_vm))
    clean = base / "smithsonian-build-clean"
    shutil.copytree(build_vm, clean)
    for info in (clean / ".nift/public").glob("*.info.json"):
        info.unlink()
    for generated in (clean / "public").rglob("*"):
        if generated.is_file():
            generated.unlink()
    _, clean_ev = run(clean, "require", "build", "--all")
    check("smithsonian builds: clean parity", outputs(clean) == outputs(build_legacy), outputs(clean))
    check("smithsonian builds: clean VM executed", clean_ev and all(
        e["vm_executions"] >= 1 and not e["fallback"] for e in clean_ev), clean_ev)


    # Project-level template-engine configuration: persistent opt-in, env
    # override precedence, invalid-value diagnostics, unsupported fallback and
    # cache invalidation when the engine changes.
    def set_engine(root, engine):
        path = root / ".nift/config.json"
        cfg = json.loads(path.read_text())
        if engine is None:
            cfg["config"].pop("template-engine", None)
        else:
            cfg["config"]["template-engine"] = engine
        path.write_text(json.dumps(cfg))

    # setup() creates a modified-mode project; exercise config in all modes.
    for mode in ("modified", "hash", "hybrid", "hybrid-exp"):
        for engine, expect_vm in (("legacy", False), ("vm", True), ("vm-strict", True)):
            root = base / f"cfg-{mode}-{engine}"
            setup(root, "$[page.title]|@content", pages=1, content="body-PAGE\n")
            path = root / ".nift/config.json"
            cfg = json.loads(path.read_text())
            cfg["config"]["incremental-mode"] = mode
            cfg["config"]["template-engine"] = engine
            path.write_text(json.dumps(cfg))
            p, ev = run(root, "config", "build", "--all")
            check(f"config {mode} {engine}: build output", outputs(root)["p0.html"] == b"Title 0|body-0",
                  (outputs(root), p.stdout, p.stderr))
            check(f"config {mode} {engine}: VM usage", (len(ev) >= 1) == expect_vm, (p.stdout, p.stderr, ev))
    # Environment override wins in both directions.
    env_legacy = base / "cfg-env-legacy"
    setup(env_legacy, "$[page.title]|@content", pages=1)
    set_engine(env_legacy, "legacy")
    _, ev = run(env_legacy, "legacy", "build", "--all", env={"NIFT_VM_TEMPLATES": "require"})
    check("config env override: require enables VM", ev and all(e["vm_executions"] >= 1 for e in ev), ev)
    env_vm = base / "cfg-env-vm"
    setup(env_vm, "$[page.title]|@content", pages=1)
    set_engine(env_vm, "vm")
    _, ev = run(env_vm, "legacy", "build", "--all", env={"NIFT_VM_TEMPLATES": "0"})
    check("config env override: 0 disables VM", ev == [], ev)
    # vm falls back on admission refusal; vm-strict fails explicitly.
    unsupported = "@script { return 1 }@content"
    fb = base / "cfg-fallback"
    setup(fb, unsupported, pages=1)
    set_engine(fb, "vm")
    p, ev = run(fb, "config", "build", "--all")
    check("config vm: fallback output", outputs(fb)["p0.html"] == b"1body", outputs(fb))
    check("config vm: fallback reported", ev and ev[0]["fallback"] and ev[0]["vm_executions"] == 0, ev)
    strict = base / "cfg-strict-unsupported"
    setup(strict, unsupported, pages=1)
    set_engine(strict, "vm-strict")
    p, _ = run(strict, "config", "build", "--all", ok=False)
    check("config vm-strict: refusal diagnostic", p.returncode == 1 and
          "NIFT_VM_TEMPLATES refused" in p.stderr, p.stderr)
    # Invalid configured values are rejected by config loading.
    bad_cfg = base / "cfg-invalid"
    setup(bad_cfg, "@content", pages=1)
    set_engine(bad_cfg, "vmm")
    p, _ = run(bad_cfg, "config", "build", "--all", ok=False)
    check("config invalid: diagnostic", p.returncode == 1 and
          "template-engine must be legacy, vm or vm-strict" in p.stderr, p.stderr)
    # Switching engines invalidates existing page metadata for global and
    # targeted incremental builds, and switching back removes the marker.
    switch = base / "cfg-switch"
    setup(switch, "$[page.title]|@content", pages=2, content="body-PAGE\n")
    run(switch, "config", "build", "--all")
    info = switch / ".nift/public/p0.info.json"
    check("config switch: legacy metadata has no engine", "template-engine" not in info.read_text())
    set_engine(switch, "vm")
    _, ev = run(switch, "config", "build")
    check("config switch: global rebuild enters VM", ev and all(e["vm_executions"] >= 1 for e in ev), ev)
    check("config switch: metadata records vm", '"template-engine": "vm"' in info.read_text())
    set_engine(switch, "legacy")
    _, ev = run(switch, "config", "build", "p0")
    check("config switch: targeted rebuild leaves VM", ev == [], ev)
    check("config switch: metadata cleared", "template-engine" not in info.read_text())
    # The authoritative compact page-cache path is also engine-keyed.
    auth = base / "cfg-authoritative"
    setup(auth, "$[page.title]|@content", pages=8, content="body-PAGE\n")
    auth_env = {"NIFT_INFO_PACK_THRESHOLD": "8"}
    run(auth, "config", "build", "--all", env=auth_env)
    page_cache = auth / ".nift/public/page-cache.bin"
    check("config authoritative: compact cache created", page_cache.is_file())
    cache_before = page_cache.stat().st_mtime_ns
    set_engine(auth, "vm")
    p, ev = run(auth, "config", "build", env=auth_env)
    check("config authoritative: engine switch rebuilds", "page build metadata changed" in p.stdout, p.stdout)
    check("config authoritative: VM executed on rebuild", ev and all(
        e["vm_executions"] >= 1 for e in ev), ev)
    check("config authoritative: cache rewritten", page_cache.stat().st_mtime_ns != cache_before)
    p, ev = run(auth, "config", "build", env=auth_env)
    check("config authoritative: next no-op stays VM-off", ev == [] and "up to date" in p.stdout, (p.stdout, ev))

    # Content-only tracked pages (empty template path) must honor the selected
    # renderer and environment modes instead of taking the legacy-only refusal.
    for engine in ("vm", "vm-strict"):
        root = base / ("template-less-" + engine)
        setup(root, "$[page.title]|@content", pages=1, content="body-PAGE\n")
        tracked = json.loads((root / ".nift/tracked.json").read_text())
        tracked["tracked"][0]["template"] = ""
        write(root, ".nift/tracked.json", json.dumps(tracked))
        set_engine(root, engine)
        p, ev = run(root, "config", "build", "--all")
        check(f"template-less {engine}: build output", outputs(root)["p0.html"] == b"body-0\n", (p.stdout, p.stderr))
        check(f"template-less {engine}: VM executed", ev and all(e["vm_executions"] >= 1 and not e["fallback"] for e in ev), ev)
    for mode in ("fallback", "require"):
        root = base / ("template-less-env-" + mode)
        setup(root, "$[page.title]|@content", pages=1, content="body-PAGE\n")
        tracked = json.loads((root / ".nift/tracked.json").read_text())
        tracked["tracked"][0]["template"] = ""
        write(root, ".nift/tracked.json", json.dumps(tracked))
        set_engine(root, "legacy")
        p, ev = run(root, mode, "build", "--all")
        check(f"template-less env {mode}: build output", outputs(root)["p0.html"] == b"body-0\n", (p.stdout, p.stderr))
        check(f"template-less env {mode}: VM executed", ev and all(e["vm_executions"] >= 1 for e in ev), ev)

print(f"PASS v422 template VM ({CHECKS} checks)")

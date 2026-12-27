#!/usr/bin/env python3
"""v4.23 authoritative global-validation fast path contracts."""
import argparse, json, os, pathlib, resource, shutil, subprocess, sys, tempfile, time

AP = argparse.ArgumentParser()
AP.add_argument("--nift", default=os.environ.get("NIFT_BIN", str(pathlib.Path(__file__).resolve().parents[1] / "nift")))
ARGS = AP.parse_args()
if sys.platform == "win32":
    print("SKIP v423 authoritative fast validation: POSIX-only fast path")
    raise SystemExit(0)
NIFT = str(pathlib.Path(ARGS.nift).resolve())
BASE_ENV = dict(os.environ, NIFT_INFO_PACK_THRESHOLD="8", NIFT_VM_TEMPLATES="0")
CHECKS = 0

def check(label, ok, detail=""):
    global CHECKS
    CHECKS += 1
    if not ok:
        raise AssertionError(f"{label}: {detail}")

def write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)

def setup(root, count=40):
    cfg = {"config": {
        "content-dir": "content/", "content-ext": ".html", "output-dir": "public/",
        "output-ext": ".html", "default-template": "templates/template.html",
        "build-threads": 4, "incremental-mode": "modified", "optional-content": True}}
    write(root, ".nift/config.json", json.dumps(cfg))
    write(root, "templates/template.html", "<!-- legacy -->\n")
    tpl = """$[p := "generated/routes/" + page.name + ".json"]$[d := inject(p)]@input('templates/partials/a.html')@input('templates/partials/b.html')@input('templates/partials/c.html')$[d.t]|@content"""
    write(root, "templates/record.html", tpl)
    for part in ("a", "b", "c"):
        write(root, f"templates/partials/{part}.html", f"<{part}/>")
    tracked = []
    for i in range(count):
        name = f"p/{i}"
        tracked.append({"name": name, "title": f"T {i}", "template": "templates/record.html"})
        write(root, f"content/{name}.html", f"body{i}\n")
        write(root, f"generated/routes/{name}.json", json.dumps({"t": f"ctx{i}"}))
    write(root, ".nift/tracked.json", json.dumps({"tracked": tracked}))
    (root / "public").mkdir(exist_ok=True)

def run(root, *args, env=None, ok=True):
    e = dict(BASE_ENV)
    if env: e.update(env)
    p = subprocess.run([NIFT, *args], cwd=root, env=e, capture_output=True, text=True, timeout=120)
    if ok and p.returncode != 0:
        raise AssertionError(f"{' '.join(args)} rc={p.returncode}\n{p.stdout}\n{p.stderr}")
    if not ok and p.returncode == 0:
        raise AssertionError(f"{' '.join(args)} unexpectedly succeeded\n{p.stdout}\n{p.stderr}")
    return p

def fast(stderr):
    return "NIFT_AUTH_FAST_STATS path=fast" in stderr

def sidecar(root):
    return root / ".nift/public/authoritative-fast.bin"

def test_main(root):
    setup(root)
    run(root, "build", "--all")
    check("full: sidecar written", sidecar(root).is_file())
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("noop: fast path", fast(out.stderr), out.stderr)
    check("noop: up to date", "40 tracked files are up to date" in out.stdout, out.stdout)
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("status: fast path", fast(out.stderr), out.stderr)
    check("status: up to date", "all 40 tracked files are up to date" in out.stdout, out.stdout)

    # A content edit must still be detected and rebuilt exactly.
    content = root / "content/p/1.html"
    content.write_text(content.read_text() + "edited\n")
    out = run(root, "status")
    check("edit: status dirty", "1 of 40 tracked files need rebuilding" in out.stdout and "dependency changed: content/p/1.html" in out.stdout, out.stdout)
    out = run(root, "build")
    check("edit: rebuilt one", "1 file rebuilt successfully" in out.stdout, out.stdout)
    check("edit: output", "ctx1" in (root / "public/p/1.html").read_text() and "edited" in (root / "public/p/1.html").read_text())
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("edit: delta fast path", fast(out.stderr) and "delta_entries=1" in out.stderr, out.stderr)

    # Missing output is detected through the fast validation fallback.
    (root / "public/p/2.html").unlink()
    out = run(root, "status")
    check("missing-output: status", "1 of 40 tracked files need rebuilding" in out.stdout and "generated output is missing" in out.stdout, out.stdout)
    run(root, "build")
    check("missing-output: restored", (root / "public/p/2.html").is_file())

    # Tracking metadata change invalidates the source witness and rebuilds.
    tracked = json.loads((root / ".nift/tracked.json").read_text())
    tracked["tracked"][3]["title"] = "Renamed title"
    write(root, ".nift/tracked.json", json.dumps(tracked))
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("tracked-edit: no fast trust", not fast(out.stderr), out.stderr)
    check("tracked-edit: rebuilt", "1 file rebuilt successfully" in out.stdout, out.stdout)
    check("tracked-edit: output", "ctx3" in (root / "public/p/3.html").read_text())
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("tracked-edit: settled fast", fast(out.stderr), out.stderr)
    # Pending cleanup marker forces the normal loader so stale info files are swept.
    marker = root / ".nift/public/authoritative-metadata"
    stale = root / ".nift/public/p/0.info.json"
    write(root, ".nift/public/p/0.info.json", "{}")
    stale.chmod(0o444)
    marker.write_text("NIFT authoritative metadata pending-cleanup\n")
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("pending-cleanup: no fast trust", not fast(out.stderr), out.stderr)
    check("pending-cleanup: stale info swept", not stale.exists(), list((root / ".nift/public").rglob("*.info.json")))
    check("pending-cleanup: marker finalized", marker.read_text().strip() == "NIFT authoritative metadata v1", marker.read_text())

    # A malformed delta must not be blessed by a no-op build.
    p = root / "content/p/5.html"
    p.write_text(p.read_text() + "delta-edit\n")
    run(root, "build")
    delta = root / ".nift/public/page-cache-delta.bin"
    check("delta: created", delta.exists())
    delta.write_bytes(delta.read_bytes() + b"trailing-garbage")
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("delta-corrupt: no fast trust", not fast(out.stderr), out.stderr)
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("delta-corrupt: no fast trust on build", not fast(out.stderr), out.stderr)
    check("delta-corrupt: sidecar discarded", not sidecar(root).exists())
    delta.unlink()
    out = run(root, "build")
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("delta-corrupt: recovered fast path", fast(out.stderr), out.stderr)

    # Failed-page list must force full validation even after fast open.
    failed = root / ".nift/failed.json"
    failed.write_text(json.dumps({"failed": ["p/1"]}))
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("failed-list: no fast trust", not fast(out.stderr), out.stderr)
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("failed-list: no fast trust on build", not fast(out.stderr), out.stderr)
    check("failed-list: cleared after successful build", not failed.exists() or "failed" not in failed.read_text())

    # A corrupt sidecar only disables the fast path; ordinary validation works.
    sidecar(root).write_bytes(b"garbage")
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("sidecar: fallback still clean", not fast(out.stderr) and "all 40 tracked files are up to date" in out.stdout, out.stdout + out.stderr)
    run(root, "build")
    check("sidecar: rewritten by build", sidecar(root).stat().st_size > 100)

    # A corrupt page cache cannot be trusted by the fast path.
    cache = root / ".nift/public/page-cache.bin"
    raw = bytearray(cache.read_bytes()); raw[200] ^= 0xff; cache.write_bytes(bytes(raw))
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("corrupt-cache: no fast trust", not fast(out.stderr), out.stderr)
    check("corrupt-cache: rebuilt all", "40 files rebuilt successfully" in out.stdout, out.stdout)
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("corrupt-cache: recovered fast", fast(out.stderr), out.stderr)

    # A targeted edit updates the delta and must keep the next global check fast.
    p = root / "content/p/4.html"
    p.write_text(p.read_text() + "targeted\n")
    run(root, "build", "p/4")
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("targeted-edit: fast path retained", fast(out.stderr) and "all 40 tracked files are up to date" in out.stdout, out.stdout + out.stderr)

    # --strict on build disables and retires the authoritative fast path.
    out = run(root, "build", "--strict", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("build-strict: no fast path", not fast(out.stderr), out.stderr)
    check("build-strict: authoritative retired", not sidecar(root).exists() and not marker.exists())

    # Strict mode and incremental mode switches disable the fast path.
    out = run(root, "status", "--strict", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("strict: no fast path", not fast(out.stderr), out.stderr)
    cfg_path = root / ".nift/config.json"
    cfg = json.loads(cfg_path.read_text()); cfg["config"]["incremental-mode"] = "hash"; cfg_path.write_text(json.dumps(cfg))
    out = run(root, "build", "--all", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("mode-switch: authoritative retired", not sidecar(root).exists() and not (root / ".nift/public/authoritative-metadata").exists())
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("mode-switch: no fast path", not fast(out.stderr), out.stderr)

def test_overlay(root):
    setup(root)
    run(root, "build", "--all")
    mf = root / "add.jsonl"
    mf.write_text(json.dumps({"op": "add", "name": "p/new", "title": "New", "template": "templates/record.html"}) + "\n")
    run(root, "track", "--batch", str(mf))
    write(root, "content/p/new.html", "new\n")
    write(root, "generated/routes/p/new.json", json.dumps({"t": "newctx"}))
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("overlay: no fast path", not fast(out.stderr), out.stderr)
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("overlay: new page built", (root / "public/p/new.html").is_file() and "newctx" in (root / "public/p/new.html").read_text(), out.stdout + out.stderr)
    # A targeted edit creates a delta; global no-op validation covers the delta entry.
    t = root / "content/p/4.html"; t.write_text(t.read_text() + "targeted\n")
    run(root, "build", "p/4")
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("targeted-delta: global status clean", "all 41 tracked files are up to date" in out.stdout, out.stdout + out.stderr)
    check("targeted-delta: overlay keeps fast disabled", not fast(out.stderr), out.stderr)

def test_sharded(root):
    cfg = {"config": {
        "content-dir": "content/", "content-ext": ".html", "output-dir": "public/",
        "output-ext": ".html", "default-template": "templates/template.html",
        "build-threads": 8, "incremental-mode": "modified", "optional-content": True}}
    write(root, ".nift/config.json", json.dumps(cfg))
    write(root, "templates/template.html", "<!-- legacy -->\n")
    write(root, "templates/record.html",
          "$[p := 'generated/routes/' + page.name + '.json']$[d := inject(p)]@input('templates/partials/a.html')$[d.t]|@content")
    write(root, "templates/partials/a.html", "<a/>")
    tracked = []
    for i in range(160):
        name = f"r/{i % 160:02x}/{i}"
        tracked.append({"name": name, "title": f"T{i}", "template": "templates/record.html"})
        write(root, f"content/{name}.html", f"body{i}\n")
        write(root, f"generated/routes/{name}.json", json.dumps({"t": f"ctx{i}"}))
    write(root, ".nift/tracked.json", json.dumps({"tracked": tracked}))
    (root / "public").mkdir(exist_ok=True)
    run(root, "build", "--all")
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("sharded: fast path", fast(out.stderr) and "160 tracked files are up to date" in out.stdout, out.stdout + out.stderr)
    out = run(root, "status", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("sharded: status fast", fast(out.stderr) and "all 160 tracked files are up to date" in out.stdout, out.stdout + out.stderr)
    p = root / "content/r/9f/159.html"
    p.write_text(p.read_text() + "shard-edit\n")
    out = run(root, "build")
    check("sharded: edit rebuilt", "1 file rebuilt successfully" in out.stdout and "ctx159" in (root / "public/r/9f/159.html").read_text(), out.stdout)
    out = run(root, "build", env={"NIFT_AUTH_FAST_STATS": "1"})
    check("sharded: delta fast path", fast(out.stderr) and "delta_entries=1" in out.stderr, out.stderr)

def test_low_fd(root):
    setup(root, count=180)
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    soft = min(128, hard)
    def limit(): resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    for args in (["build", "--all"], ["build"], ["status"]):
        env = dict(BASE_ENV, NIFT_AUTH_FAST_STATS="1")
        p = subprocess.run([NIFT, *args], cwd=root, env=env, capture_output=True, text=True,
                           timeout=120, preexec_fn=limit)
        check(f"low-fd: {' '.join(args)} succeeds", p.returncode == 0, p.stdout + p.stderr)
        if args != ["build", "--all"]:
            check(f"low-fd: {' '.join(args)} up to date", "all 180 tracked files are up to date" in p.stdout or "180 tracked files are up to date" in p.stdout, p.stdout + p.stderr)

def main():
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="nift-v423-fast-"))
    try:
        for name, fn in (("main", test_main), ("overlay", test_overlay), ("sharded", test_sharded), ("lowfd", test_low_fd)):
            root = scratch / name; root.mkdir(); fn(root)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print(f"PASS v423 authoritative fast validation ({CHECKS} checks)")

if __name__ == "__main__":
    main()

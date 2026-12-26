# Independent verification review — Nift v4.22 tracking/cache RC (commit a2fecca2)

Worktree: `/home/nick/Repositories/nift/v422-work/dev`
Branch: `v4.22-r6`
HEAD: `a2fecca2` (`v4.22 fix cache upgrade, tracking validation and lazy template scopes`)
Binary tested: `/home/nick/Repositories/nift/v422-work/dev/nift`
(version `Nift v4.22.0`; mtime 21:16:23, newer than the latest modified source
file at 21:11:39, so it includes a2fecca2). Worktree `git status` remained clean.

Method: source inspection of a2fecca2 and the relevant current files, the
existing focused suites, and independent reproduction scripts written under
`/tmp/opencode/` (all project fixtures created under temp directories in
`TMPDIR=/var/tmp/nift-v422-cert`). No repository files were edited; the
unrelated worktree `/home/nick/Repositories/nift/v422-work/nift` was not
touched.

Scope note: commit a2fecca2 also changes the opt-in template VM/lexer. The
template VM focused suites were run as regression smoke tests (all passed), but
a full template-VM audit is outside this tracking/cache verification.

## Overall verdict

**GO for the prior tracking/cache findings, with one new MEDIUM edge-case
regression to fix (or explicitly accept) before tagging.** All four prior
HIGH/MEDIUM findings (#1–#4) and the prior read-lock documentation/behavior
finding (#5) are independently verified resolved. No previous HIGH finding
reproduces. One new MEDIUM regression was introduced by the fix: valid but
non-canonical tracked names (e.g. `x//y`, `./x`, `a\\b`) are now classified as
hard-invalid in the indexed mutation path, so they fail on indexed/large
projects even though the full loader/small projects accept them; via the
automation API this failure also leaves an orphan content file and an
in-memory tracked entry that is absent from `tracked.json`. The known
LOW/MEDIUM cross-platform portability residuals from prior finding #6 are
unchanged (not addressed by a2fecca2).

---

## Verification of prior findings

### Prior #1 (HIGH) — `mutate_tracking_registry` rejected `adds > current_count`

**Status: RESOLVED.** Guard now permits additions independent of current count
(`src/ProjectRead.cpp:2639-2641`):

```cpp
if (removes > current_count || adds > (1u << 27) ||
    current_count + adds < current_count || current_count + adds > (1u << 27))
    return unsupported_failure();
```

All lightweight mutation callers now inspect `unsupported` and fall back:
- CLI `track --batch`: `src/CLI.cpp:4144-4145`
- CLI single `track`: `src/CLI.cpp:4186-4191`
- CLI `untrack`/`rm`/`del`: `src/CLI.cpp:4262-4269`
- CLI `cp`/`mv`: `src/CLI.cpp:4385-4394`
- Automation `track`: `src/Automation.cpp:74-80`
- Automation `untrack`: `src/Automation.cpp:135-143`
- `ProjectInfo::save_tracking`: `src/ProjectInfo.cpp:1911-1921`

Independent reproductions passed:
- 8 tracked entries + `build --all` (V6 cache + `tracking-index.bin`), then
  `nift track --batch -` with 9 adds succeeds (rc 0), all 17 names present,
  overlay exists, all 9 content files created, `status` rc 0.
- 24 entries, `build --all`, untrack all 24 via CLI, registry empty but index
  retained; `nift track fresh/one ...` succeeds (rc 0), content created, overlay
  created.
- 8 entries, untrack all, batch add 5 succeeds.
- Unsupported→full fallback paths exercised with a non-simple template path
  (`templates/./t.html`) for CLI single track, CLI batch track, automation
  track, and `cp`/`mv`; all completed successfully and persisted the entry and
  content file. Subsequent `status`/`build`/`untrack` worked.

The committed regression test added in `tests/v422_tracking_overlay.py`
(batch grow 9→17, emptied-registry first add) passes (68 checks).

### Prior #2 (HIGH) — `cp`/`mv` and automation could persist a template-path conflict

**Status: RESOLVED.** Effective checks added:
- CLI `cp`/`mv` lightweight path: `src/CLI.cpp:4345-4348`
- CLI `cp`/`mv` full path: `src/CLI.cpp:4413-4416`
- Automation full/lightweight `track`: `src/Automation.cpp:57-61`
- `ProjectInfo::save_tracking` full-serialize fallback revalidates every entry:
  `src/ProjectInfo.cpp:1923-1928`
- Overlay mutation validation classifies template conflict as a hard invalid
  failure (no silent fallback): `src/ProjectRead.cpp:2628-2629`

Independent reproductions (all passed):
- Non-lightweight (1 entry) and lightweight (8 entries) projects with
  `output-dir: "templates/"` and template `templates/t.html`: `cp p/0 t` and
  `mv p/0 t` both return nonzero with "tracked template path cannot be the same
  as its content or output path"; `tracked.json` bytes unchanged; no orphan
  `content/t.html`; `status` rc 0.
- Content-path conflict variant (`content-dir: "templates/"`, `cp c/0 t`):
  rejected, registry unchanged, template file not overwritten.
- Automation `track("t","T","templates/t.html")` on both full and lightweight
  projects: returns `ok=false`, expected error message, registry unchanged, no
  orphan content file, `status` rc 0.
- `save_tracking` fallback for non-simple template uses full serialization and
  preserves fields; `cp`/`mv` with complex source entry (minify/content-ext/
  output-ext) also preserved fields and build outputs.

### Prior #3 (MEDIUM) — Real V5→V6 cache-hit upgrade wrote `source_hash = 0`

**Status: RESOLVED.** Fixes:
- `load_tracking` computes the streamed source hash when upgrading V2/V5
  (`src/ProjectRead.cpp:3219-3224`):
  `if (source_hash == 0) source_hash = filesystem::hash_path_streamed(path);`
  and only writes if both `source_hash` and `source_digest` are nonzero.
- `write_tracked_cache` now rejects a zero source hash as well
  (`src/ProjectRead.cpp:1255`).

Independent reproduction with a genuine V5 fixture + matching
`sidecar-cache.bin` (real cache-hit path):
- First `build p/1` accepted via `validation=full-digest`;
- resulting `tracked-cache.bin` version 6;
- stored base `source_hash` at header offset 24 nonzero;
- `.nift/public/tracking-index.bin` created;
- subsequent `track p/extra ...` created `tracked-overlay.bin` (stayed
  lightweight, cache version still 6); `build p/extra` produced `V:Extra|`;
- `status` rc 0.
- The updated committed `tests/v422_tracked_cache_compat.py` (17 checks)
  includes the sidecar fixture and the same assertions; passes.

### Prior #4 (MEDIUM) — Valid `tracked.json` with a field after `"tracked"` could not be mutated

**Status: RESOLVED for the overlay mutation path.** The mutation patcher no
longer walks backwards assuming `]` is the last token. It uses the parsed
`index.array_close` (`src/ProjectRead.cpp:2743-2766`) and preserves the full
tail after the array when appending entries
(`src/ProjectRead.cpp:2831-2834`), with structural mismatches reported as
`unsupported` for fallback (`2759`, `2765`, `2805`).

Independent reproductions (all passed):
- 8-entry project with
  `{"tracked":[...],"meta":{"k":"]}","z":1},"tail":"x"}`: `build --all`, add
  `extra/key` via lightweight overlay succeeds; JSON parses; both `meta` and
  `tail` preserved; overlay exists; `status` rc 0.
- Remove prefix/middle/suffix entries and remove all entries: valid JSON,
  metadata preserved, subsequent add after empty succeeds, `status` rc 0.
- Mixed batch (`remove`, `track`, `remove`, `track`) with keys both before and
  after `"tracked"`: applied and metadata preserved; `status` rc 0.

Residual (not the original failure): when overlay compaction triggers
(`NIFT_TRACKING_OVERLAY_MAX_OPS=8`, 9 adds), `reset_to_canonical_json`
(`src/ProjectRead.cpp:2544`, called at `2709`) drops unknown top-level keys
(observed keys become only `["tracked"]`). This is pre-existing canonical
compaction behavior rather than a2fecca2's ordering bug; normal overlay
mutations preserve the keys. See residual findings below.

### Prior #5 (LOW/MEDIUM) — Read paths created/locked `tracking.lock` with `O_RDWR|O_CREAT`; docs stale

**Status: RESOLVED (behavior and documentation).** `TrackingLock::acquire`
(`src/ProjectRead.cpp:2067-2075`) now, for readers (`!exclusive && create`),
first tries `O_RDONLY` (shared lock) on an existing lock; only on `ENOENT`
does it create/open `O_RDWR|O_CREAT` (closing the first-access race when the
tree is writable); if acquisition fails on a read-only tree, callers proceed
without a lock. Release notes updated at
`docs/evidence/release-4.22.0/release-notes-4.22.0.md:16-18` and now match the
implementation ("shares an existing lock read-only and creates it only when
absent and writable ... remaining usable on read-only trees").

Independent reproductions (all passed):
- Remove `tracking.lock` on a writable tree; `nift status` rc 0 and re-creates
  the lock.
- Missing lock + `.nift` mode 0555: `nift status` rc 0 and no lock created.
- Existing read-only lock (0444) + `.nift` mode 0555: `nift status` rc 0.

### Prior #6 (LOW/MEDIUM) — Cross-platform / large-file portability risks

**Status: NOT ADDRESSED by a2fecca2 (unchanged residual).** No changes in
a2fecca2 alter these paths; earlier commits only fixed some Windows compile /
narrow-open cases. Still present:
- Narrow `std::fopen(path.string().c_str(), ...)` / Windows path handling in
  streaming cache/delta code, e.g. `src/ProjectInfo.cpp:482,575,655,661,695,702`
  and `src/ProjectRead.cpp:1263`; 32-bit `long` `fseek`/`ftell` truncation on
  Windows/32-bit POSIX for caches >2 GiB, e.g.
  `src/ProjectInfo.cpp:602,664,689,697,704,1478-1480,1495-1496` and
  `src/ProjectRead.cpp:1313-1315,1330,1354-1362`.
- POSIX-only V6 cache/overlay/witness/streaming guards remain
  (`#ifndef _WIN32` throughout `ProjectRead.cpp`, e.g. 2943, 2979, 3006,
  3400, 3474, 3497, 3568); Windows still lacks the lightweight tracking path.
- Per-record 16 MiB cap remains in pack-delta read/write/append
  (`src/ProjectInfo.cpp:548,587,669`, `1u << 24`).
- No `fsync` on page-cache/tracked-cache temp rename/in-place delta paths;
  durability still relies on reader detection/rebuild.

Not verified on a native Windows build. These are unchanged from the prior
review and are not new regressions from a2fecca2.

---

## New / remaining findings (severity ranked)

### 1. MEDIUM — Indexed mutation rejects valid non-canonical tracked names; automation failure leaves orphan content and in-memory divergence

**Locations:**
- `src/ProjectRead.cpp:2626-2627` (validation classification)
- `src/ProjectRead.cpp:98-113` (`simple_tracked_name`)
- `src/ProjectRead.cpp:2630-2634` (other unsupported conditions remain
  `unsupported_failure`)
- `src/ProjectInfo.cpp:1908-1921` (`save_tracking` treats non-unsupported
  failures as hard errors)
- `src/Automation.cpp:91-99` (content file and `tracked` push happen before
  `save_tracking()` failure and are not rolled back)

a2fecca2 split name validation so `!valid_tracked_name || !simple_tracked_name`
returns `invalid_failure` (hard error) instead of `unsupported_failure`.
`simple_tracked_name` is a fast-path eligibility helper, not a validity rule:
it rejects repeated/empty path segments, `.` components, and backslashes, all
of which `valid_tracked_name` and the full JSON loader accept (on POSIX for
backslashes). Because the error is marked non-unsupported, callers do not fall
back and `save_tracking` completes the pending mutation as a hard failure.

**Reproduction** (independent, `NIFT_INFO_PACK_THRESHOLD=8`):
- Large indexed project (8 entries + `build --all`, cache/index present):
  ```
  nift track "x//y" Edge templates/t.html
  rc 1
  error: tracked name must stay inside the configured content/output directories
  ```
  Same for `./x`, `a/./b`, `a\b`. On a 1-entry (non-indexed) project the same
  `nift track "x//y" ...` returns rc 0, and the full loader accepts the entry
  (`status` rc 0), proving the name is valid to the project model.
- CLI `track --batch` adding `x//y` fails similarly; `cp p/0 "x//y"` succeeds
  because the full `cp` path full-serializes without treating the mutation as
  invalid `pending_tracking_mutations_` overlay path.
- Automation script:
  ```
  r := track("x//y", "Edge", "templates/t.html")
  print(r.ok)                 # false
  print(tracked().join(","))  # includes x//y
  print(status().join(","))   # includes x//y
  ```
  stderr: `error: tracked name must stay inside the configured content/output
  directories`; on-disk `tracked.json` does **not** contain `x//y`; orphan
  `content/x/y.html` is left behind, and the in-memory project reports the
  entry as tracked/outstanding for the rest of the script session.
- Pre-a2fecca2 behavior for automation/large indexed projects fell through
  `save_tracking` with `unsupported=true` and full-serialized the registry, so
  this path is a regression in a2fecca2's fallback design.

**Suggested fix:** Keep `!valid_tracked_name` as `invalid_failure`, but return
`unsupported_failure()` for `!simple_tracked_name` (mirroring the existing
handling of `!simple_relative_string(template_path)` at `2634`), so indexed
projects fall back to full serialization. Also prevalidate the name before the
automation path creates content, and consider rolling back a failed
`save_tracking()` in `automation_track` (`tracked.pop_back()` + remove created
file) to avoid orphan/divergent state on any future save failure.

### 2. LOW — `save_tracking` fallback revalidates only template conflicts, not duplicate path/name invariants

**Location:** `src/ProjectInfo.cpp:1923-1928`

The new fallback check covers `tracking_template_conflicts` (fixing the
reported template conflict persistence), but does not re-run duplicate
content/output-path or name validation before the full serializer. In-tree CLI
and automation callers pre-check these paths, so no CLI repro was found; this
remains a residual API/embedder risk noted in the prior review's suggested
direction ("validate equivalent invariants ... before filesystem/registry
mutation"). Low severity because the direct in-tree paths are now guarded.

### 3. LOW — Overlay compaction canonicalizes away unknown top-level keys

**Location:** `src/ProjectRead.cpp:2544` (`reset_to_canonical_json`), called
from `2692-2709` when overlay op/byte limits are exceeded.

Normal overlay add/remove/batch mutations now preserve fields after
`"tracked"` (prior #4 fixed). When compaction threshold is reached, the
canonical rewrite outputs only `{"tracked":[...]}`, dropping unknown top-level
fields. Repro: 8 entries with `{"tracked":[...],"meta":"keep","other":{"a":1}}`,
`NIFT_TRACKING_OVERLAY_MAX_OPS=8`, 9 adds → JSON keys become `["tracked"]`,
`meta`/`other` gone; `status` rc 0. This is pre-existing compaction behavior
(`reset_to_canonical_json` existed before a2fecca2), not a new regression; note
it if unknown top-level metadata is expected to survive compaction.

### 4. LOW — Committed test coverage gaps for the new fallback branches

- `tests/v422_tracking_overlay.py`'s new `cp`/`mv` template-conflict case uses a
  1-entry project (full path only); our lightweight 8-entry conflict case and
  automation conflict cases are not in the committed suite.
- No committed tests for the new `unsupported`→full fallback paths
  (`track` single/batch/automation/cp/mv), nor for the non-simple name
  regression above.
- `tests/v422_tracking_registry.py` still only exercises the full write path
  (default threshold); the overlay suite now covers lightweight batch/empty
  cases, which partially closes the prior test gap.

---

## Focused tests run (all with `TMPDIR=/var/tmp/nift-v422-cert`, `dev/nift`)

All passed:
- `tests/v422_tracked_cache_compat.py` — PASS (17 checks)
- `tests/v422_tracking_overlay.py` — PASS (68 checks)
- `tests/v422_tracking_registry.py` — PASS (29 checks)
- `tests/v422_targeted_validation.py` — PASS (52 checks)
- `tests/v421_delta_stress.py --builds 40` — PASS (26 checks)
- `tests/v421_targeted_scaling.py` — PASS (62 checks)
- `tests/v421_targeted_modes.py` — PASS (57 checks)
- `tests/v421_portability.py` — PASS (30 checks)
- `tests/v417_compact_cache_hardening.py` — PASS
- `tests/v419_consolidated_metadata.py` — PASS (163 checks)
- `tests/v422_template_vm.py` — PASS (149 checks)
- `tests/v422_template_emission.py` — PASS (20 checks)
- `tests/v422_template_plan.py` — PASS
- `tests/runtime2/tls_destructors.py --nift dev/nift` — PASS
- `tests/v44_automation_smoke.sh` — PASS

Independent verification script checks (`/tmp/opencode/verify_v422.py` plus
additional scripts for fallback aftermath, complex cp/mv, automation
conflict/failure, compaction): **73/73** checks passed in the main script;
all additional checks passed except the explicitly reported non-simple-name
regression and compaction metadata observation above.

## Bottom line

The a2fecca2 changes resolve the release-blocking tracking/cache defects from
the prior review: `adds > current_count` is fixed with real caller fallback,
template-path conflicts are blocked on `cp`/`mv`/automation (and revalidated on
save), genuine V5 cache hits upgrade to a valid nonzero-hash V6 cache with
index/overlay, trailing JSON properties survive overlay mutations, and read
locks/docs now match the intended shared/read-only-tree behavior. Fix (or
explicitly accept) the new MEDIUM non-simple-name classification regression
before tagging; the prior LOW/MEDIUM portability residuals remain open and
unchanged.

---

## Addendum — verification of commit `1835c348`

Worktree `/home/nick/Repositories/nift/v422-work/dev`, HEAD `1835c348`
(`v4.22 fix non-simple names, automation rollback and partial loop scopes`),
worktree clean; `dev/nift` (21:35:49) is newer than the changed sources
(21:34:24) and includes the fix. No repository files were modified.

### Status: new MEDIUM finding RESOLVED; no new HIGH/MEDIUM tracking regression found

**Code changes verified:**
- `src/ProjectRead.cpp:2626-2628`: `!valid_tracked_name` remains
  `invalid_failure`, while `!simple_tracked_name` now returns
  `unsupported_failure()`, so indexed projects fall back to full serialization
  for valid non-canonical names.
- `src/Automation.cpp:56`: rejects `!valid_tracked_name` before creating
  content.
- `src/Automation.cpp:92-103`: tracks `had_content`; on `save_tracking()`
  failure pops the in-memory tracked entry, clears pending mutations,
  invalidates the tracked index, and removes the content file only if it was
  newly created.

**Focused independent repros (all passed, `TMPDIR=/var/tmp/nift-v422-cert`,
`NIFT_INFO_PACK_THRESHOLD=8`, `dev/nift`):**
- Indexed 8-entry project (`build --all`, V6 cache/index present): CLI single
  `track` for `x//y`, `./x`, `a/./b`, and `a\b` all return rc 0, persist the
  name, and `status`/`build` succeed.
- `track --batch` with `b//one` and `b\two` succeeds and persists both.
- Automation `track("auto//name", ...)` returns `ok=true`, persists on disk,
  and creates `content/auto/name.html`.
- Automation rollback on forced save failure (`.nift/public` mode 0555):
  returns `ok=false`, removes the newly added entry from the in-memory
  `tracked()` list, removes the newly created content file, leaves
  `tracked.json` byte-unchanged, and leaves `status` clean after permissions
  are restored.
- Same save failure when destination content already exists: entry is removed
  from memory but pre-existing content file and its contents are preserved.
- Truly invalid name (`../escape`) is rejected before content creation; no
  orphan file created.

**Regression test runs (all passed):**
- `tests/v422_tracking_overlay.py` — 68 checks
- `tests/v422_tracked_cache_compat.py` — 17 checks
- `tests/v422_tracking_registry.py` — 29 checks
- `tests/v422_template_vm.py` — 157 checks (includes 1835c348's new loop/reserved-name cases)
- `tests/v44_automation_smoke.sh` — PASS
- Independent verification suite `/tmp/opencode/verify_v422.py` — 73/73 checks

**Residual note:** 1835c348 did not add committed tracking regression tests
for non-simple names or automation rollback (its only test change is in
`tests/v422_template_vm.py`), so the previously noted LOW test-coverage gap for
these specific paths remains; functionality is independently verified above.

**Updated verdict:** the new MEDIUM finding from the a2fecca2 verification is
resolved; no remaining HIGH/MEDIUM tracking findings were found. Release is
clear from this verification standpoint, with only the unchanged LOW/MEDIUM
portability residuals (#6) and minor test-coverage/compaction/API-revalidation
LOW notes remaining.

---

## Addendum — verification of commit `cd2ca255` (directory lock)

Worktree `/home/nick/Repositories/nift/v422-work/dev`, HEAD `cd2ca255`
(`v4.22 lock project metadata via .nift directory without creating lock files`),
read-only. `dev/nift` (22:24:14) is newer than the changed source
(`ProjectRead.cpp` 22:23:48). Pre-existing working-tree release-doc changes /
untracked evidence files were not touched. No repository files were modified by
this verification.

**Change verified:** POSIX `TrackingLock::acquire`
(`src/ProjectRead.cpp:2060-2074`) now opens the existing `.nift` directory
read-only and takes `flock(LOCK_SH/LOCK_EX)` on the directory fd instead of
`open`/`flock` on `.nift/tracking.lock`; no lock file is created. The working
release note (`docs/evidence/release-4.22.0/release-notes-4.22.0.md:16-19`)
now documents locking the `.nift` directory itself with zero lock-file
creation. (Windows branch at `src/ProjectRead.cpp:2075-2086` still uses
`tracking.lock`; unchanged POSIX portability scope.)

**Focused tests (all passed, `TMPDIR=/var/tmp/nift-v422-cert`, `dev/nift`):**
- `tests/zero_mutation_smoke.py` — ALL ZERO-MUTATION FAILURE TESTS PASSED
- Prebuilt `.build/project-state-parity` (linked after cd2ca255 source) — `project-state parity test passed`
- `tests/v422_tracking_overlay.py` — PASS (68 checks)
- `tests/v422_tracked_cache_compat.py` — PASS (17 checks)
- `tests/v422_tracking_registry.py` — PASS (29 checks)
- `tests/v422_targeted_validation.py` — PASS (52 checks)
- `tests/v422_template_vm.py` — PASS (157 checks)
- `tests/v44_automation_smoke.sh` — PASS
- Independent focused script `/tmp/opencode/verify_cd2ca255.py`: all checks
  passed:
  - status on a settled indexed project succeeds, creates no
    `.nift/tracking.lock`, and adds no new `.nift` files;
  - `.nift` chmod 0555 (read-only) with no lock file: `status` rc 0 and no lock
    file created; `track` after restoring permissions succeeds and creates no
    lock file;
  - 20 concurrent `track` processes plus 8 concurrent `status` loops: no
    errors, all 20 tracked entries persisted, no `tracking.lock`, subsequent
    `status`/`build --all` clean;
  - external `flock(LOCK_EX)` held on the `.nift` directory blocks both
    `nift status` and `nift track` until released (confirming the directory
    inode is actually the shared/exclusive serialization point); both then
    complete rc 0 with no `tracking.lock`.
- Prior 1835c348 repro rerun (`/tmp/opencode/verify_1835_repro.py`): all
  non-simple-name and automation-rollback checks still pass.

**Status:** no HIGH/MEDIUM tracking regressions found from cd2ca255; the
zero-mutation/read-only/read-lock and concurrent serialization claims are
independently verified on POSIX. Updated verdict remains GO from this
verification standpoint (unchanged LOW/MEDIUM portability residuals and LOW
test-coverage notes only).

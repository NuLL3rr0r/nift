# Independent engineering review — Nift v4.22 release candidate (tracking, caches, witnesses)

Review scope: worktree `/home/nick/Repositories/nift/v422-work/dev`, branch `v4.22-r6`, HEAD `0ca70e8d`.
Reviewed range `083914ca..0ca70e8d` plus recent v4.22 commits, focusing on
`src/ProjectRead.{h,cpp}`, `src/ProjectInfo.cpp`, `src/CLI.cpp`, related tests/Makefile.
No repository files were edited. Focused tests were run with
`TMPDIR=/var/tmp/nift-v422-cert` and the worktree's `nift` binary only.

## Overall verdict

**No-go for v4.22.0 as-is.** The design of V6 tracked cache, V5 fallback, source/page-cache
witnesses, transactional overlay and page-cache delta is sound overall and the new focused
suites pass, but there are multiple reproducible correctness defects in the v4.22 release
surface:

- `nift track --batch` (and single/other lightweight mutations) rejects valid additions when
  the number of added entries exceeds the current tracked count, including tracking the first
  entry after the registry becomes empty.
- `nift cp`/`mv` (full path) and the automation `track` full path can write a tracked
  registry with a template-path conflict, after which every project command fails to open it.
- A genuine V5→V6 cache upgrade on a real cache hit writes a V6 cache with `source_hash = 0`,
  disabling the tracking index/overlay/lightweight path until a later full rewrite.
- A valid `tracked.json` with a top-level field after `"tracked"` cannot be mutated (no
  fallback), even though the full loader accepts it.

Findings below are severity-ranked with exact locations and observed reproductions.

---

## Findings (severity ranked)

### 1. HIGH — `mutate_tracking_registry` rejects valid additions when `adds > current_count`

**Location:** `src/ProjectRead.cpp:2622`

```cpp
if (adds > current_count || removes > current_count + adds) return unsupported_failure();
```

`adds > current_count` is not a valid bound. It rejects any batch that adds more entries than
currently exist (e.g., 9 adds to an 8-entry registry), and it rejects the first add when the
registry is empty (`adds = 1 > current_count = 0`). The lightweight CLI paths call
`lightweight_mutate` directly and do not fall back to `run_full()` or inspect `unsupported`
(`src/CLI.cpp:4141-4146`, `4183-4186`, `4367-4371`; `src/Automation.cpp:68-70`), so the user
gets a hard failure:

```
error: could not write .nift/tracked.json
```

**Reproduced:**

1. Large/lightweight project (`NIFT_INFO_PACK_THRESHOLD=8`), 8 tracked entries, `build --all`
   (creates V6 cache + tracking-index). Run `nift track --batch -` with 9 `{"op":"track",...}`
   lines → exit 1, no entries added. With 8 adds or fewer it succeeds.
2. 24 tracked entries, `build --all`, `nift untrack p/0 ... p/23` (all removed via overlay;
   header `final_count == 0`). Then `nift track extra/x X templates/t.html` → exit 1,
   `error: could not write .nift/tracked.json`; entry not added. The project has tracking-index
   and overlay still enabled (`base_count == 24`), so it stays on the lightweight path and
   cannot add the first entry back.

Observed output:
```
batch add 9 to 8 rc 1 ... error: could not write .nift/tracked.json
track after empty rc 1 ... error: could not write .nift/tracked.json
```

**Impact:** Breaks the headline `nift track --batch` bulk-add workflow and makes an emptied
registry unable to accept a new tracked entry via lightweight tracking/automation. Also any
transient `unsupported` result from lightweight mutation is surfaced as a hard error instead
of falling back to the full path.

**Suggested direction:** Remove/replace the `adds > current_count` guard with a sane upper
bound (or only enforce `removes <= current_count` and overall count limits), and have CLI /
Automation fall back to full load/save when `mutate_tracking_registry` reports `unsupported`.

**Test gap:** `tests/v422_tracking_registry.py:133-142` runs with the default threshold and
only exercises the full-write path; no lightweight batch/empty-registry test exists.

---

### 2. HIGH — `cp`/`mv` full path and `automation_track` full path can persist a template-path conflict, bricking the project

**Location:**
- `src/CLI.cpp:4315-4455` (specifically no `tracking_template_conflicts` check before
  `project.tracked.push_back(destination)` at `4440` and `project.save_tracking()` at `4452`)
- `src/Automation.cpp:78-85` (no template-conflict check before push/save)
- Full loader rejects the resulting state at `src/ProjectRead.cpp:3152-3172`
- `src/ProjectInfo.cpp:1906-1918` (fallback after `unsupported` does not revalidate)
- CLI `track` single/batch does check this (`src/CLI.cpp:3967`, `4028`, `4107`, `4167`), and
  the lightweight `cp`/`mv` path rejects it indirectly through `mutate_tracking_registry`.

**Reproduction:**

Project config with `"output-dir":"templates/"`, one tracked page `a` whose template is
`templates/t.html`, then copy/rename it to a destination whose output path is the template:

```
TMPDIR=/var/tmp/nift-v422-cert python3 - <<'PY'
# (full setup in /tmp/repro_cp_template_conflict.py; key facts below)
# config: content-dir=content/, output-dir=templates/, default-template=templates/t.html
# tracked: [{"name":"a","title":"A","template":"templates/t.html"}]
# content/a.html exists
# run: nift build --all; nift cp a t; nift status
PY
```

Observed:
```
initial build rc 0
cp rc 0
tracked [{'name':'a',...}, {'name':'t','title':'A','template':'templates/t.html'}]
status rc 1
error: .nift/tracked.json: invalid tracked.json (tracked template path cannot be the same as its content or output path)
```

After `cp` returns success, every subsequent command (`status`, `build`, `track`, `untrack`)
fails because `load_tracking` rejects the file. The copied content file is created and left
behind; the registry cannot be repaired through the CLI.

The same missing check exists in `Automation.cpp::automation_track` for the non-lightweight
path: it creates the content file, appends to `project.tracked`, and calls `save_tracking()`.
The pending mutation is rejected as `unsupported` by `mutate_tracking_registry`, then
`save_tracking()` clears pending and writes the invalid in-memory vector through the full
serializer. On a lightweight project the mutation validation catches it (though the error is
generic and the copy cleanup path is only in CLI).

**Impact:** Project registry corruption/bricking from a normal command on a valid project.

**Suggested direction:** Validate `tracking_template_conflicts` (and equivalent invariants)
in both CLI `cp`/`mv` full path and `Automation.cpp` before filesystem/registry mutation;
also avoid silently falling back to full serialization on an `unsupported` mutation caused by
a semantic validation failure (distinguish "not incremental/applicable" from "invalid entry").

---

### 3. MEDIUM — Real V5→V6 cache-hit upgrade writes V6 with `source_hash = 0`, disabling index/overlay/lightweight tracking

**Location:** `src/ProjectRead.cpp:2965`, `2979`, `3181-3185`, `1273`, `1498`, `1836`, `1721`,
`1016-1019`

On a V5 cache loaded through the digest path (`source_hash` argument is literal `0` at
`2979`), `load_tracking` upgrades to V6 at `3181-3185` but passes the local `source_hash`
variable, which is still `0` because the hash-fallback block (`2986`) did not execute. The
writer only rejects `source_digest == 0` (`1255`), not `source_hash == 0`, and stores the zero
at header offset 24 (`1273`). Readers subsequently require a nonzero base source hash:

- `read_tracked_cache_identity` returns false if `base_source_hash == 0` (`1498`), so
  `ensure_tracking_index` never builds `tracking-index.bin`.
- `read_base_cache_header` returns false if `base_source_hash == 0` (`1836`), so
  `tracking_index_available` / `open_for_tracking_mutations` cannot enable lightweight
  tracking and mutations cannot create the overlay.

**Reproduced (the new compatibility test masks this):**

`tests/v422_tracked_cache_compat.py` creates a V5 fixture but never creates
`sidecar-cache.bin`. `sidecar_cache_all_empty_unchanged` (`1016-1019`, called at `1721`)
rejects the V5 cache, so the first build falls back to full parse and writes V6 with a
nonzero streamed hash. To reproduce a real cache hit, create `sidecar-cache.bin` first (run a
full `build --all` with valid tracked cache), then install the genuine V5 fixture and run
`nift status`:

```
TMPDIR=/var/tmp/nift-v422-cert python3 /tmp/repro_v5_realupgrade.py
```

Observed:
```
full parse 0
sidecar exists True
status 0 NIFT_TRACKED_STATS validation=full-digest
after status ver 6 hash 0x0 idx False
track rc 0 overlay False
```

A real V5 cache was accepted via the legacy digest and upgraded once to V6, but the resulting
V6 header has `source_hash = 0`, no `tracking-index.bin` is created, and the next `track`
falls back to a full JSON rewrite with no overlay (`overlay False`).

**Impact:** Compatibility/performance/feature regression on genuine v4.21 upgrades: V6 is
written in a state that `read_tracked_cache_identity`/`read_base_cache_header` consider
invalid, permanently disabling lightweight tracking/overlay until the next full tracked JSON
rewrite.

**Suggested direction:** In the upgrade path, compute or preserve the streamed source hash
(e.g. set `source_hash = filesystem::hash_path_streamed(path)` when zero, or carry the V5
header's stored hash), and make `write_tracked_cache` reject `source_hash == 0`. Extend the
compat test to create a sidecar-cache fixture so the V5 cache is actually reused and assert
`header[24] != 0`, `tracking-index.bin` exists, and `track` creates an overlay.

---

### 4. MEDIUM — Valid `tracked.json` with a field after `"tracked"` cannot be mutated (returns failure without fallback)

**Location:** `src/ProjectRead.cpp:2722-2727` (plus other structural returns such as
`2703`, `2705`, `2711`, `2767` that return `false` without marking `unsupported`)

The mutation patch assumes the tracked array close `]` is the last token before the root
`}`:

```cpp
std::size_t q = json_size; // backwards skip whitespace
if (q == 0 || d[q-1] != '}') ... return false;
...
if (q == 0 || d[q-1] != ']') ... return false;
```

The full loader accepts any top-level object containing the `"tracked"` array, including
extra keys after it. For such a file, `mutate_tracking_registry` fails at `2726` with
`unsupported == false`, so `ProjectInfo::save_tracking()` (`1908-1917`) returns failure
instead of falling back, and CLI lightweight paths return the generic mutation error.

**Reproduced:**

```
TMPDIR=/var/tmp/nift-v422-cert python3 /tmp/repro_extra_key.py
```

Project with 8 tracked entries, `tracked.json` containing
`{"tracked":[...],"meta":"x"}` (pretty JSON). Observed:

```
full rc 0
status rc 0
track rc 1 error: could not write .nift/tracked.json
contains False
```

Other shapes (`indent`, extra key before `"tracked"`) work; only keys after the array trigger
the backward-token assumption. `JSON` with trailing whitespace works; `{"tracked":[...],"extra":...}`
is valid JSON and accepted by `load_tracking`/`status`/`build`.

**Impact:** Valid projects with additional top-level metadata cannot be mutated with
`track`, `untrack`, `cp`, or `mv`; no fallback to full serialization occurs.

**Suggested direction:** Find the tracked array close by forward JSON parsing (or return
`unsupported_failure()` for any structural assumption mismatch so callers fall back to full
load/save). Ensure all structural failure returns in the overlay patcher distinguish
"unsupported layout" from hard I/O failures.

---

### 5. LOW/MEDIUM — Read paths create/lock `tracking.lock` with `O_RDWR|O_CREAT`; failure is silently ignored and release notes are stale

**Location:** `src/ProjectRead.cpp:2347`, `2356`, `2938`, `3544`, `2065-2071`;
release note claim at `docs/evidence/release-4.22.0/release-notes-4.22.0.md:16-17`

Every read path now calls `acquire(root, false, /*create=*/true)`. On POSIX `acquire` chooses
`O_RDWR` whenever `create` is true and adds `O_CREAT` (`2067-2069`), so:

- A read-only command creates `.nift/tracking.lock` (contrary to the release note "Read-side
  validation no longer creates a lock, avoiding first-access races").
- On a read-only `.nift` tree or a lock file without write permission, the read lock acquisition
  fails; all four call sites discard the return value (`(void)acquire(...)`), so the reader
  proceeds unlocked while a writer that can open the file would be serialized. The earlier
  commit `e2fd5575` made read-side acquisition creation-free (`create=false`), but `8d631dcf`
  reverted this without updating the release note.

Tests passed because `.nift` is writable in fixtures. This is a portability/behavior risk;
if the revert was intentional to close a first-access race, the release note must be updated
and readers should tolerate failure explicitly (or open read-only existing lock first, then
fall back to create).

---

### 6. LOW/MEDIUM — Cross-platform and large-file portability risks in new cache/delta paths

**Locations:**
- Narrow Windows paths/open: `src/ProjectInfo.cpp:482`, `574-575`, `654-661`, `695-704`,
  `1234`, `1453-1454`, `1505`; `src/ProjectRead.cpp:1262-1263`, `1362`
  (`std::fopen(path.string().c_str(), ...)`). On Windows Unicode/non-ANSI project paths fail
  to open at these points; existing `read_file_checked`/`native` helpers are portable, but
  these streaming paths are not.
- 32-bit `long` seek: `src/ProjectInfo.cpp:602`, `664`, `689`, `697`, `704`, `1495-1496`;
  `src/ProjectRead.cpp:1313`, `1322`/`1324` via `write_payload_at` fseek, `1330`, `1354`.
  `std::fseek`/`std::ftell` with `static_cast<long>` truncate on Windows (LLP64 long is
  32-bit) and 32-bit POSIX targets when caches exceed 2 GiB.
- POSIX-only features: V6 tracked-cache streaming/validation, tracking overlay, WAL recovery,
  tracking-index and source/page-cache witnesses are all behind `#ifndef _WIN32`
  (`ProjectRead.cpp:3530+`, `2941+`, `2088-2246`, `1489+`, `716-966` in ProjectInfo.cpp).
  On Windows `load_tracking` always reads/parses the whole registry, `mutate_tracking_registry`
  always returns `unsupported`, and targeted/large-project cache acceleration is unavailable.
  The new `test-v422-tracked-cache-compat.py` / overlay tests exit 77 on Windows, and the
  Makefile recipes do not translate exit 77 to skip (unlike the `V44_SKIP_77` pattern), so a
  Windows invocation of those targets fails if run.

Not verified on a native Windows build; these are code-path portability risks. `make test`
on Windows also already included other exit-77 tests, so the Makefile skip behavior may be a
pre-existing convention gap rather than a new regression.

**Additional portability/limit risks (remaining):**
- `read_pack_delta_entries` / `write_pack_delta_file` / `append_pack_delta_entries` reject any
  single compact record payload `> 16 MiB` (`ProjectInfo.cpp:548`, `587`, `669`), whereas the
  old compact-cache append path had no such per-record cap. A page with a very large
  dependency/requirement list could make metadata commit fail.
- No `fsync` on page-cache/tracked-cache temp files before rename, and the delta in-place
  append updates the file in place before rewriting the header (`ProjectInfo.cpp:635-718`);
  power loss can leave a torn delta/cache. Readers detect and conservatively rebuild, but
  "committed" metadata may not be durable. The page-cache witness is stat-bound, so in-place
  bit rot that does not update stats would bypass structural checks (mitigated by
  filesystems updating ctime/mtime on ordinary writes).

---

## Verified fixes / behavior confirmed working

Focused tests run (all passed):
- `tests/v422_tracked_cache_compat.py` — 13 checks
- `tests/v422_tracking_overlay.py` — 57 checks
- `tests/v422_targeted_validation.py` — 52 checks
- `tests/v421_delta_stress.py --builds 40` — 26 checks
- `tests/v421_targeted_scaling.py` — 62 checks
- `tests/v417_compact_cache_hardening.py`
- `tests/v419_consolidated_metadata.py` — 163 checks
- `tests/v422_tracking_registry.py` — 29 checks

Confirmed correct in code + tests:
- **V6 streaming checksum writer/reader agreement** (`TrackedFastHasher` vs
  `tracked_fast_hash`, `TrackedFastHasher` chunking equivalence; `ProjectRead.cpp:828-991`,
  `1291-1360`): refusals of corrupted/truncated caches and forced full validation tests pass.
- **Legacy V5 checksum/digest acceptance**: the legacy hash/digest paths
  (`ProjectRead.cpp:892-910`, `648-714`, `1556-1632`) are present and the V5 fixture's legacy
  digest was accepted in a real cache-hit run; the header-hash defect in finding #3 is
  separate.
- **V6/V5 read validation bounds, index block checksums, record checksums, bounded `pread`
  lookup, corrupt-index fallback** (`ProjectRead.cpp:1541-1725`, `3530-3869`): targeted
  scaling/validation tests and corruption cases pass.
- **Source validation witness + race window + `NIFT_TRACKED_FULL_VALIDATE` override**
  (`ProjectRead.cpp:717-799`, `1595-1622`, `3603-3642`): targeted validation suite passes,
  including metadata fast-path, same-size/timestamp-preserving edits, relocation/ctime, future
  generation rejection, corrupt witness and forced full validation.
- **Page-cache witness and streaming payload hash** (`ProjectInfo.cpp:880-966`,
  `1045-1163`, `1461-1516`): v419 witness test passes, including tamper/ctime invalidation
  and structural corruption rebuild.
- **Dirty page-cache delta preservation, bounded compaction, torn-tail/corruption recovery**
  (`ProjectInfo.cpp:467-718`, `1189-1211`, `1220-1266`, `1514-1516`): v417 hardening,
  v419 dirty-build preservation and v421 delta stress/faults pass; base cache inode/mtime and
  witness are preserved on dirty incremental builds.
- **Transactional tracking overlay/WAL recovery and concurrent disjoint mutations**
  (`ProjectRead.cpp:2087-2446`, `2569-2902`): v422 overlay suite passes crash points
  `after-wal`, `after-json`, `after-overlay`, rollback/commit semantics, prior overlay
  refresh, torn-WAL discard, corrupted overlay repair, compaction, re-add ordering, and
  concurrent track/status processes.
- **Template-path conflict checks in CLI `track`/`track --batch` and overlay mutation
  validation** (`CLI.cpp:3967`, `4028`, `4107`, `4167`; `ProjectRead.cpp:2615-2617`, `2508-2513`):
  pass in overlay tests; gap is `cp`/`mv`/automation documented in finding #2.
- **Makefile test wiring**: `test-v422-tracked-cache-compat` is in `test` and `.PHONY`
  (`Makefile:2521`, `3216-3217`); the test honors `NIFT_BIN`.

## Remaining correctness / portability risks

1. Lightweight mutation callers ignore the new `unsupported` output and do not fall back
   (finding #1/#4); a transient `unsupported` (source changed between lookup and mutation,
   layout assumption, etc.) becomes a hard user-visible error.
2. `ProjectInfo::save_tracking()` fallback after `unsupported` serializes the in-memory
   `tracked` vector without re-running loader invariants (template conflict, path conflict,
   valid names), allowing invalid registries via API paths (finding #2).
3. Windows lacks the entire V6/overlay/witness/streaming tracked fast path; POSIX-only cache
   behavior is not cross-platform parity, and narrow-path + 32-bit seek issues remain in the
   new page-cache/delta streaming code.
4. Delta durability/atomicity relies on readers detecting torn files; no `fsync` on temp
   renames or in-place append. Per-record 16 MiB delta cap is a new limit.
5. `tests/v422_tracked_cache_compat.py` does not exercise actual V5 cache reuse (no
   `sidecar-cache.bin` in fixture), and its corrupt-V5 test can pass through full fallback
   without proving the V5 checksum path; the "legacy witness digest" branch is not actually
   reached in the fixture flow. `tests/v422_tracking_registry.py` only exercises the full
   write path (default threshold), so lightweight batch/empty-registry cases and template
   conflict on `cp`/`mv` are untested.
6. Pre-existing/documented behavior: missing base `page-cache.bin` on a targeted build still
   returns the metadata commit failure path (output built, `.unfinished` retained for next
   repair); missing tracked cache falls back cleanly. Not a new delta regression but worth
   noting for release notes.

## Bottom line

The implementation and test suite show substantial hardening (V6/V5 checksum plumbing,
witnesses, transactional overlay, delta preservation all work in focused tests), but the
release candidate is **not ready to tag**. Findings #1 and #2 are direct, reproducible
functional failures of advertised v4.22 workflows and can leave a project registry invalid;
#3 leaves upgraded projects in a degraded non-overlay/non-indexed state; #4 blocks mutation
of valid registries. Fix these and add the missing focused regressions before release.

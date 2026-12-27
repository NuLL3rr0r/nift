# Nift v4.23 engineering campaign report

Date: 2026-12-27
Status: **engineering candidate in the working tree; not committed, tagged,
released, or published.** Published release remains v4.22.0. This report covers
the complete campaign through removal/overlay hardening and the first Linode
certification run; final full-suite/CI and release gates are still outstanding.

- Worktree: `/home/nick/Repositories/nift/v422-work/dev`
- Branch: `v4.22-r6`
- Base commit: `4f47369498bee44bf15e082c1a1b22917ea16815`
- Current Linux candidate binary (after global validation / directory-fd
  optimizations): SHA-256 `9fa575157334754b8feac42bf07a08517ee355db55956fb463b28ae2dd95e40f`
  (previous removal/overlay candidate `f2baf800…` is superseded)
- Earlier Linode certification candidate binary (before the final
  global-validation/directory-fd changes):
  SHA-256 `7514f69ad7db0cbe698d7350af92b66575e53ddd0bd0f8be2beff2b1f737585f`
- Baseline v4.22.0 Linux binary:
  SHA-256 `75cc40eff01de50e73e8717c4a6832d718be72adf5049c2fba69b43e845e792d`;
  Linode build: `c66d30692708c57baedabf40f70b583be6a802bf9c5fcd56c65e5398dd4845`

## 1. Summary

| Workstream | Result |
|---|---|
| FreeBSD reliability | All whole-file correctness paths now use validated POSIX descriptors for regular files (with stream fallback for special files); FreeBSD 14.5 focused suites and host_deps stress pass. Original failure not reproduced; root cause remains a hypothesis. |
| VM correctness | Smithsonian nested multiline indentation mismatch fixed at its scope/loop source; exact-byte regression tests pinned. |
| Template engine configuration | Project-level `template-engine` (`legacy` default, `vm`, `vm-strict`) implemented with env precedence, cache invalidation, CLI/build/project Engine coverage. |
| Hybrid consolidation | `hybrid` now uses the metadata-filtered implementation; `hybrid-exp` is an alias. Stamping correctness tightened with pre-read metadata capture, directory bypass, verified refresh and stamp-version migration. |
| Batch page additions | Default large-batch tracking no longer triggers full-registry materialization; 10M-entry local A/B: baseline 110.37 s for a 1,000-entry add after a 2,000-entry overlay vs candidate 60 ms; 5,000-entry add baseline exceeded 180 s vs candidate 240 ms. |
| Certification/docs | Focused Linux/FreeBSD/sanitizer/warning/lint validation, two independent review rounds, website/repository docs updated. Full release certification and native macOS/Windows runs remain outstanding. |
| Global incremental scaling | Directory-fd cache thrash fixed (256-shard Smithsonian workloads fell from 197,801 openat to 848 per 100k checks); authoritative global validation fast path avoids tracked-cache payload/vector materialisation for build/status. Controlled 1M synthetic no-op 4.70→1.77 s and RSS 282→114 MiB; 100k 0.51→0.26 s. Full 17M synthetic rerun remains outstanding (see `scaling/REPORT.md`). |

VM templating remains opt-in and legacy remains the default renderer and default
incremental mode (`modified`). No merge, commit, tag, publication or migration
repository change was made.

## 2. Changes and correctness fixes

### 2.1 Template engine configuration and embedded Engine

- `Config::template_engine`, config parsing and validation in
  `src/ProjectRead.cpp`; `FeatureFlags.h` maps environment override first
  (`0` legacy; `1`/`require` vm-strict; `fallback` vm), project config second,
  legacy default.
- `Parser` resolves the mode per render and applies it to composed templates and
  content-only tracked pages. Fallback mode remains pre-execution safe; strict
  mode reports `NIFT_VM_TEMPLATES refused`.
- Non-legacy engines are recorded in page metadata and in compact page-cache
  hash identity; engine changes force metadata/output rebuilds on global,
  targeted and authoritative compact-cache paths.
- Both `ProjectInfoHost` and the public embedded `ProjectHost` forward the
  configured engine; an `Engine` project test asserts `vm-strict` refusal on an
  unsupported template.

### 2.2 Hybrid mode safety and migration

The promotion from `hybrid-exp` to `hybrid` required tightening several stale
metadata paths found in independent review:

- **Pre-read stamp certification**: `ProjectInfo::read_shared_source` captures
  `DependencyStatus` before reading and stores it with cached bytes;
  `ProjectInfoHost` and `PageObserver` pass status captured before hashing to
  `RenderHost`; `RenderHost` never stats at observation time. `write_page_info`
  certifies a stamp only for regular files when observed metadata matches
  current metadata or a current content hash matches the rendered snapshot;
  otherwise it emits a 16-character sentinel.
- **Shared source hook race fixed**: a page reading cached old bytes after a
  post-build hook rewrote the source no longer certifies the new metadata for
  old content; the next build rebuilds the stale page.
- **Directory dependencies**: `DependencyStatus` now records
  `is_regular`/`is_directory`; stamps are bypassed and content hashes compared
  for directories/special files, so child edits change rebuild decisions.
- **Refresh safety**: metadata mismatch triggers a fresh content hash with
  stable before/after status; only that verified stamp is passed to compact
  overlay or legacy refresh. Unverified dependencies retain existing stamps or
  get the sentinel instead of being stat-stamped.
- **Version migration**: stamp encoding domain changed; v4.22 experimental
  hybrid-exp compact stamps are verified by hash once and refreshed without
  rebuilding unchanged output. Original pre-fingerprint hybrid metadata without
  stamps rebuilds safely once.
- `hybrid-exp` remains accepted; no separate implementation remains.

### 2.3 Smithsonian indent correctness

`rt/template_output.*` now computes indentation relative to the enclosing
block's scope start, and `rt/vm_report_template.cpp` tracks loop block depth and
passes scope start for thunk and non-thunk inserts. Exact-byte tests pin the
original Smithsonian nested line (legacy 382 spaces, previously VM 735), nested
if/for controls, CRLF/tabs, repeated expressions, loops, strict VM execution,
and full/incremental/targeted/clean builds.

### 2.4 Batch tracking additions and overlay v3

- `parse_overlay_ops` no longer keeps tombstones for newly added names.
- Mutation writes a net-delta overlay rather than concatenating history, so
  churn does not grow the overlay and additions do not force execution of all
  historical ops.
- Only explicit `NIFT_TRACKING_OVERLAY_MAX_OPS` / `..._BYTES` overrides trigger
  canonical full-base compaction; default week-to-week additions stay on overlay.
- Overlay v3 stores the live `array_close` offset authenticated in the payload
  hash; legacy v2 overlays remain readable (legacy payload hash and
  `appended_end` derivation) and upgrade on mutation. Forged `array_close`
  cannot redirect writes into JSON strings; crash/WAL hashes remain aligned;
  crash-recovery header refresh preserves the legacy version.
- Tests cover >2048-op batches, churn, removing the most recently added entry,
  forged offset, crash points, untouched base cache/index and targeted builds.

### 2.5 FreeBSD read reliability

- POSIX regular-file whole reads in `ParserObservation`, `FileSystem::hash_path_streamed`,
  and FreeBSD `WholeInput` use one validated descriptor; paths are pre-statted so
  special files stay on the stream path without a probing open. Raw opens use
  `O_CLOEXEC|O_NONBLOCK|O_NOCTTY`, revalidate with `fstat`, and preserve
  EINTR/short-read/EOF/limit/budget behavior.
- `host_fs_whole_input.h` was split from `host_fs_stream.h` to satisfy the
  per-file concern lint limit.
- Failure observation from the migration: parallel FreeBSD clean-vs-incremental
  oracle for `open()` returned an empty FNV-1a seed hash (`14695981039346656037`)
  while incremental output had the correct `O:open-2`. Baseline FreeBSD 14.5
  full runtime2 subset passed (91 PASS, 0 FAIL, 2 NOT RUN, 3 excluded) and
  1,600 stress-only baseline invocations did not reproduce it. Post-fix host_deps
  full stress passes on FreeBSD; root cause remains consistent with a
  stream/filebuf race but was not directly reproduced.

## 3. Performance measurements

Harness and raw JSON:
`docs/evidence/v423-campaign/gen_batch_fixture.py`,
`local_batch_bench.py`, `local-batch-10m-ab.json`,
`local-batch-10m-candidate.json`.

Fixture: local Linux, 20 logical CPUs, 61 GiB RAM; 10,000,000 tracked entries,
`tracked.json` 767,797,794 bytes, `tracked-cache.bin` 529,027,952 bytes,
`tracking-index.bin` 1,250,096 bytes, optional content, `/tmp` tmpfs; env
`NIFT_INFO_PACK_THRESHOLD=20000`, `NIFT_VM=0`, mode `modified`. Baselines v4.22.0
and candidate each refreshed their cache on a copy before mutation.

### 3.1 Baseline v4.22 vs candidate on 10M entries (fixed overlay sequence)

| Step | v4.22.0 baseline | v4.23 candidate |
|---|---:|---:|
| Add batch `pre/0..1999` on pristine base | 80 ms / 11.7 MiB | 90 ms / 11.6 MiB |
| Add batch `step/0..999` with 2,000 existing overlay ops | **110,370 ms / 3.0 GiB**, full compaction; overlay 0 ops | **60 ms / 11.9 MiB**, overlay 3,000 ops |
| Add batch `step5/0..4999` | **>180,000 ms timeout (rc=124)**, no overlay | **240 ms / 20.1 MiB**, overlay 8,000 ops / 575,484 bytes |

The v4.21 binary was ruled out for this comparison (it lacks `track --batch`);
the v4.22.0 release binary at `/home/nick/Repositories/nift/v422-work/nift/nift`
was used. Final candidate overlay writes v3 format.

### 3.2 Candidate add/remove scaling on pristine 10M entries (local)

| Operation | Wall | RSS | Overlay after |
|---|---:|---:|---|
| Add 1,000 | 46.8 ms | 10.7 MiB | 1,000 ops / 64,924 B |
| Remove those 1,000 | 24.2 ms | 10.7 MiB | 0 ops / 144 B |
| Add 5,000 | 211.4 ms | 19.2 MiB | 5,000 ops / 332,924 B |
| Remove those 5,000 | 63.7 ms | 21.2 MiB | 0 ops / 144 B |
| Add 10,000 | 392.2 ms | 30.9 MiB | 10,000 ops / 667,924 B |
| Remove those 10,000 | 135.2 ms | 36.1 MiB | 0 ops / 144 B |
| Remove 10,000 non-contiguous base entries | 393.0 ms | 26.2 MiB | 10,000 suppress ops |
| Add 5,000 + remove 5,000 mixed base/overlay | 217.6 / 137.9 ms | 23/25 MiB | 15,000 ops |

Initial pre-fix removal measurements were 64 ms / 993 ms / 3,674 ms for removing
1k / 5k / 10k appended entries (superlinear). Profiling isolated the cause to
`mutate_tracking_registry` scanning all following removed objects for every
removed span (O(n²) on a contiguous trailing batch). Span outcomes are now
resolved right-to-left with O(n) propagation; repeated 1,000-op add/remove
cycles were stable (add 46-55 ms, remove 23-29 ms). Overlay parsing, lookup maps
and net-delta reconstruction were also switched to reserved/string-view storage
and direct references, and bulk base-index lookups use a bounded in-memory copy
for large batches (>=65,536 names, <=16M base entries). Linode results follow.

Previous v4.22 Linode measurements (round 3) for reference: 10M track one
~18.9 ms candidate vs 77,218 ms v4.21; 10M batch delete 1,000 305 ms candidate;
linearly compacting overlay at 10M ~22.6 s. Those are historical v4.22 data;
no new Linode run was performed for this candidate.

### 3.3 Overlay-growth measurements

Local Linux, 1M tracked base pages, sequential net overlay sizes (overlay
scaling harness: `local-overlay-scaling-1m.json`; Linode wall times in the next
section):

| Net overlay ops | Overlay bytes | Targeted p0 build | Build new target | Further add 10 | Further remove 10 | Add batch reaching state |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0 | 573 ms / 228 MiB | - | - | - | - |
| 1,000 | 71,924 | 671 ms | 685 ms | 48 ms | 14 ms | 114 ms |
| 10,000 | 744,704 | 728 ms | 716 ms | 78 ms | 35 ms | 548 ms |
| 100,000 | 7,742,484 | 905 ms | 864 ms | 327 ms | 333 ms | 4.04 s |
| 1,000,000 | 80,420,264 | 3.19 s | 3.20 s | 5.63 s | 5.45 s | 45.6 s (900k add) / 2.0 GiB peak |

`try_load_tracking_overlay` previously rescanned a shared content directory once
per added entry (O(overlay entries × directory size)); directory scan results
are now cached per parent and template-conflict path checks are string-based.
This reduced 100k-overlay targeted build from >60 s to ~1.4 s, and 1M-overlay
targeted build from ~12 s to 3.2 s. The remaining 1M-overlay cost is linear
overlay parsing/loading; no auto-rewrite threshold was reintroduced. A
subsequent full mutation deliberately requesting maintenance compaction via
`NIFT_TRACKING_OVERLAY_MAX_OPS=1` on a 2M-entry tracked state took 8.16 s /
1.1 GiB and rewrote canonical JSON once; this remains opt-in and documented.
No default full-registry rewrite cliff is triggered by ordinary additions.

### 3.4 Linode performance certification (2026-12-27)

Two temporary Sydney Linodes were used: `g6-standard-6` (6 vCPU, 16 GiB) for
certification and `g6-standard-2` (2 vCPU, 4 GiB) for cross-machine transfer.
The account rejected `g6-dedicated-16` (plan limit), so the same standard class
used for prior v4.22 certification was selected. Both instances were deleted;
see `infrastructure.json` (estimated cost USD 0.19). Existing migration Linodes
were not touched. Baseline and candidate were built on the same host from
source; measured binary hashes are above.

**Batch tracking (10M tracked pages):**

| Workload | v4.22.0 | v4.23 candidate |
|---|---:|---:|
| Initial tracked-cache build (`build p/0`) | 75.97 s / 2.73 GiB | 62.98 s / 2.73 GiB |
| Add 2,000 to pristine (overlay 2,000) | 431.8 ms / 11.4 MiB | - (same operation exercised below) |
| Add 1,000 with 2,000 existing overlay | **122,210 ms / 2.86 GiB** (full compaction) | **217.5 ms / 10.4 MiB** (overlay) |
| Add 5,000 with overlay | **>180,000 ms timeout** | **1,080 ms / 18.5 MiB** (overlay) |
| Add 10,000 | - | **2,316 ms / 29.6 MiB** |
| Remove 1,000 appended | - | **39.2 ms / 10.5 MiB** |
| Remove 5,000 appended | - | **121.8 ms / 19.6 MiB** |
| Remove 10,000 appended | - | **224.4 ms / 33.1 MiB** |
| Remove 10,000 non-contiguous base entries | - | **1,632 ms / 25.5 MiB** |
| Add 5,000 + remove 5,000 mixed base/overlay | - | **1,231 / 469 ms** |

The baseline step-5,000 process was killed after the Python timeout recorded
180 s (its child was consuming CPU until cleanup); the timeout is a lower bound,
not a completed baseline time. Candidate removals scale near-linearly and the
previous O(n²) removal defect is eliminated.

**Website workloads (synthetic NHM-style pages, 100 to 1M pages, modified mode):**

| Scale | v4.22 full build | v4.23 full build | Output digest equal | v4.22 no-op median | v4.23 no-op median | v4.22 targeted edit (100k) | v4.23 targeted (100k) |
|---:|---:|---:|---|---:|---:|---:|---:|
| 100 | 24.5 ms | 22.1 ms | yes | 7.1 ms | 9.4 ms | 7.0 ms | 8.6 ms |
| 1,000 | 150.7 ms | 148.9 ms | yes | 16.3 ms | 15.9 ms | 13.0 ms | 8.9 ms |
| 10,000 | 1.57 s | 1.48 s | yes | 122.5 ms | 100.3 ms | 49.7 ms | 46.9 ms |
| 100,000 | 12.52 s | 10.60 s | yes | 158.5 ms | 156.1 ms | 12.4 ms | 6.8 ms |
| 1,000,000 (minimal) | 100.39 s / 532 MiB | 78.64 s / 558 MiB | yes | - | - | - | - |

At 100k, single edit on a content page was 415.8 -> 400.8 ms; shared template
change 10.56 -> 10.86 s; dirty-100 edit build 11.65 -> 11.45 s; batch add 1000
187.3 -> 189.9 ms; batch remove 1000 78.1 -> 26.6 ms. Full 1M times are single
samples run sequentially (baseline first); the 21.7% full-build advantage should
be treated as provisional pending interleaved repetition, while output parity is
exact.

**Workload template matrix (2,000 pages each, four modes; output digest all
equal):**

| Workload | v4.22 legacy | v4.22 VM (fallback) | v4.23 legacy | v4.23 VM (config) | VM result |
|---|---:|---:|---:|---:|---|
| minimal | 230 ms | 249 ms | 225 ms | 272 ms | 2000 VM pages |
| documentation | 282 ms | 269 ms | 258 ms | 286 ms | 2000 VM pages |
| content_heavy (64 KB/page) | 516 ms | **4,959 ms** | 495 ms | **4,781 ms** | 10x slower; 2000 VM pages |
| interactive (@script) | 225 ms | 216 ms | 242 ms | 237 ms | 2000 fallback pages |
| heterogeneous (0-64 KB) | 305 ms | 1,711 ms | 312 ms | 1,391 ms | 2000 VM pages |
| complex_nested | 299 ms | 267 ms | 559 ms (single sample) | 463 ms | 2000 VM pages |
| museum_catalogue | 283 ms | 278 ms | 291 ms | 311 ms | 2000 VM pages |
| shared_unique_deps | 241 ms | 295 ms | 243 ms | 313 ms | 2000 VM pages |

Content-heavy workloads confirm the prior finding: VM rendering remains much
slower on pages dominated by large content streams, so legacy remains the
default. Small workloads are near parity within run noise; complex_nested's
single 2k-page legacy sample needs repetition before treating it as a genuine
regression. VM fallback correctly handled the interactive script workload with
zero VM executions.

**Hybrid modes (10,000 pages, same Linode; full/no-op/touch/edit/shared/targeted/relocation):**

| Mode | Full | No-op median | Touch unchanged | Shared template change | 10 edits | Targeted | Relocation |
|---|---:|---:|---:|---:|---:|---:|---|
| v4.22 modified | 1.11 s | 120 ms | rebuild all 10k | rebuild all | 10 | 50 ms | rebuild all |
| v4.22 hash | 1.60 s | 438 ms | 0 rebuilt | 0 rebuilt | 10 | 57 ms | 0 rebuilt |
| v4.22 original hybrid | 1.45 s | 456 ms | rebuild all 10k | rebuild all | 10 | 65 ms | rebuild all |
| v4.22 hybrid-exp | 1.56 s | 160 ms | 0 rebuilt | 0 rebuilt | 10 | 52 ms | 0 rebuilt |
| v4.23 modified | 1.22 s | 119 ms | rebuild all | rebuild all | 10 | 50 ms | rebuild all |
| v4.23 hash | 1.51 s | 425 ms | 0 rebuilt | 0 rebuilt | 10 | 52 ms | 0 rebuilt |
| **v4.23 hybrid** | **1.46 s** | **164 ms** | **0 rebuilt** | **0 rebuilt** | **10** | **51 ms** | **0 rebuilt** |

Cross-machine: a clean 10k hybrid project built on Linode A was transferred to
Linode B at a different path, where `build` reported all 10,000 files up to date
(output digest unchanged; metadata refreshed). Editing `content/p/1.html` on B
rebuilt only `p/1` (375 ms). The cache and edited output transferred back to
Linode A at another path again reported 10,000 up to date (409 ms). Upgrade
from v4.22 original hybrid metadata safely invalidated/rebuilt all 10,000 pages;
upgrade from v4.22 hybrid-exp metadata rebuilt 0 pages and refreshed compact
stamps after 30,000 content hashes. Recommendation: **`hybrid` is suitable as
the recommended mode for collaborative/cross-machine and agent workflows**,
subject to the final release certification checklist; `modified` remains the
default for local working trees, and `hash` remains available for
unconditional content-hash validation.

## 3.5 Global incremental scaling investigation (v4.23 workstream)

Published full-corpus comparisons exposed a 12.7× settled no-op gap (NHM 7.20M:
11.72 s; Smithsonian 17.36M: 149 s; linear expectation ~28 s). The detailed
investigation, raw JSON and strace evidence are in
`docs/evidence/v423-campaign/scaling/REPORT.md`.

- **Root cause 1 — directory-fd cache thrash.** Smithsonian uses 256 shard
  directories per route/context/output tree. The old 64-entry LRU evicted each
  directory fd before reuse and did `openat`/`close` on nearly every unique
  dependency check: 100k synthetic project = **197,801 `openat` / 197,767
  `close`** before vs **848 / 814** after, with ~207k
  `newfstatat` checks (207,029 before / 207,815 final). NHM's flat directories require only 81/47 for 200k
  pages. This is an implementation scaling defect, not an inherent corpus cost.
- **Root cause 2 — metadata working-set pressure.** Smithsonian agent metadata
  is 1.46 GB tracked.json, 1.06 GB tracked-cache, 4.08 GB page-cache, 64.2 GB
  contexts and 87.1 GB public outputs on a 16 GiB host. The old global path
  read the full tracked-cache payload and materialised 17.36M TrackedInfo
  objects plus strings; NHM's smaller registry/cache fits comfortably.
- **Fix.** Directory-fd cache no longer evicts/opens when full and has an
  explicit 768-fd process budget (128/thread) with path-stat fallback. A
  read-only authoritative global validation fast path validates the tracked
  source witness without loading the tracked-cache payload or building
  TrackedInfo, streams page-cache records plus small delta overlays against
  dependency metadata/output snapshots, and is shared by `build` and `status`.
  Any dirty page, complex record, hook, overlay, strict/mode mismatch or
  invalid cache falls back to the original full validator.
- **Controlled results (g6-standard-6 shared-plan 6 vCPU/16 GiB Linode).** 1M synthetic
  Smithsonian-shaped no-op **4.702→1.771 s** (2.65×) and RSS **282→114 MiB**;
  status **4.350→1.777 s** and RSS **343→114 MiB**; 100k no-op **0.507→0.255 s**
  and RSS **39→22 MiB**; 200k NHM-shaped no-op **0.41–0.51→0.255 s** and RSS
  **82→34 MiB**. Cold 1M: 14.45→13.02 s; dirty one-page edit rebuilt exactly
  one page (2.58 s fallback) then returned to fast no-op in 1.42–1.47 s.
  cgroup `memory.max` sweeps 128 MiB–4 GiB showed new peak ~181 MB vs old
  426 MB; 32/64 GiB and a full 17M synthetic re-render were not practical on
  the available plan/time-box and remain required before claiming the
  aspirational 30 s/60 s full-scale targets. Linear 1M→17.36M projection for
  the new candidate is ~30.7 s (old linear ~81.6 s; observed old 149 s).
- **Test coverage.** New `tests/v423_authoritative_fast.py` (30 checks) plus
  re-run `v419_consolidated_metadata.py` (163), `v422_tracked_cache_compat.py`
  (17), `v422_targeted_validation.py` (52), `v421_targeted_modes.py` (57),
  `v421_portability.py` (30), `v422_tracking_overlay.py` (91),
  `v422_tracking_registry.py` (29), `hybrid_exp.py` (111),
  `v422_template_vm.py` (232): all PASS. Full release certification, exact
  syscall-budget fixtures and full-scale reruns remain outstanding.

## 4. Validation

Local Linux final source (unless noted):

- GCC and Clang warning gates: PASS (zero first-party warnings).
- `python3 tools/rt-lint.py src/rt`: PASS; `python3 tools/rt-lint.py --boundary`:
  PASS (846 files, 39 annotations; includes new header).
- Focused suites:
  - `tests/v422_template_vm.py` — **232 checks** (Smithsonian exact bytes,
    config/env/precedence, mode coverage, template-less pages, Engine config).
  - `tests/hybrid_exp.py` — **111 checks** (mode matrix, touches, preserved-mtime
    edits, relocation, targeted/global, legacy stamp upgrade, shared-cache hook
    race, directory dependency, stamp epoch).
  - `tests/v422_tracking_overlay.py` — **91 checks** (batch/churn/last-entry
    removal, large-bulk lookup, v3 authentication, forged array_close fallback,
    crashes, conflicts).
  - `tests/v422_template_emission.py` 20; `tests/v422_template_plan.py` PASS;
    `tests/v422_tracking_registry.py` 29; `tests/v422_targeted_validation.py` 52;
    `tests/v421_targeted_modes.py` 57; `tests/v421_portability.py` 30;
    `tests/v419_consolidated_metadata.py` 163;
    `tests/v422_tracked_cache_compat.py` 17.
  - `tests/runtime2/host_deps.py` PASS; `tests/build_recovery.py` 996 checks;
    `tests/build_recovery_random.py` 80 steps x 1 seed x 3 modes, 0 problems;
    `tests/crash_recovery_adversarial.py` PASS (modified/hash/hybrid);
    `tests/incremental_state_transitions_adversarial.py` PASS.
  - `make test-engine-project` PASS (added vm-strict Engine check);
    `make test-project-host` PASS.
- Focused ASan+UBSan final source (`make .build/nift-sanitize`;
  `detect_leaks=0`, `halt_on_error=1`): `v422_tracking_overlay.py` 91,
  `hybrid_exp.py` 111, `v422_template_vm.py` 232,
  `v422_tracking_registry.py` 29, `v422_targeted_validation.py` 52 — PASS.
- FreeBSD 14.5 (QEMU/KVM, clang 21.1.8; final rebuilt source):
  `host_deps.py` full (24 stress rounds), `v422_template_vm.py` 232,
  `hybrid_exp.py` 111, `v422_tracking_overlay.py` 91,
  `v421_targeted_modes.py` 57 — PASS.
- Linode (Ubuntu 24.04, g6-standard-6): same candidate suites
  (`v422_template_vm` 232, `hybrid_exp` 111, `v422_tracking_overlay` 87 —
  test file predates the local bulk test addition — tracking registry 29,
  targeted validation 52, host_deps) PASS; performance harnesses and raw JSON
  in `docs/evidence/v423-campaign/linode/`.
- Local full `make -j2 test-all` reached 800 PASS markers and hit a
  load-sensitive `test-serve` stop timeout while another job was compiling;
  `make test-serve` standalone passes 51/51. The sequential rerun reached
  `test-runtime2-rt-diff`, which exposed volatile machine-local `hybrid-stamps`
  values in `page-info`; rt-diff now normalizes only that JSON field value
  (all other page-info bytes remain byte-exact), with a selftest, and
  `test-runtime2-rt-diff` (824 entries, 0 differing) and its selftest pass.
  A clean full-suite rerun after the final release prep remains required.
Not completed: clean full `make test-all`/CI matrix, native macOS/Windows runs,
release-candidate version/notes/website publication, and final external review
sign-off. The full FreeBSD workflow and all applicable GitHub Actions must also
pass on the exact release candidate.

## 5. Independent review disposition

Review tracks ran read-only against the uncommitted diff; follow-up review
confirmed fixes and found one remaining embedded-host issue.

| Finding | Severity | Disposition |
|---|---|---|
| Hybrid shared cached source can stamp new metadata for old content | BLOCKER | Fixed: pre-read metadata capture + sentinel/verified refresh; regression test in `hybrid_exp.py`. |
| Template-less tracked pages refuse VM / fail config and env modes | HIGH | Fixed: pass engine mode in `render_unsettled`; tests for config vm/vm-strict and env require/fallback. |
| Overlay `array_close` unauthenticated; forged offset corrupts JSON | HIGH | Fixed: overlay v3 authenticates offset in payload hash; v2 compat retained; forged-offset test. |
| Directory dependency stamps miss child changes | MEDIUM/HIGH | Fixed: `DependencyStatus` type flags; nonregular deps always hash; regression test. |
| Special-file raw open before fstat changes FIFO/device semantics | MEDIUM | Fixed: pre-stat skips raw open for special files; POSIX raw open uses `O_NONBLOCK|O_NOCTTY`; size_t guard. |
| Sentinel/compact stamp empty token risk | LOW | Fixed: 16-char unavailable sentinel always written; refresh preserves/verified only. |
| Fast/slow readers disagree on empty `template-engine` | LOW | Fixed: empty treated as legacy consistently. |
| Unscoped non-thunk `TemplateInsert` indentation | LOW | Fixed: passes scope start. |
| Embedded `ProjectHost` ignored configured `template-engine` | MEDIUM/LOW | Found by follow-up review; fixed with override and `engine_project.cpp` vm-strict test. |

No unresolved confirmed defects from the review tracks remain in the reviewed
source at time of writing; final external review and full release certification
remain release prerequisites.

## 6. Outstanding limitations and next steps

1. Full regression (`make test-all`) and hosted CI matrix are not complete for
   this candidate. Run before any release.
2. Native macOS and Windows certification for config parsing, cache invalidation
   and POSIX/Windows metadata/freeBSD paths is not complete.
3. Linode certification covered website scales 100-1M, 10M tracking, template
   workloads and hybrid/cross-machine matrices. The 1M full-build single samples
   should be repeated interleaved before publication-level claims, and metadata
   RSS/storage/crash-recovery cross-machine measurements should be completed for
   the full v4.23 matrix.
4. Overlay growth is linear: a 1M-op overlay adds ~3.2 s to targeted opening
   and ~5.5 s to further 10-entry mutations on a 1M base; explicit maintenance
   compaction remains opt-in (`NIFT_TRACKING_OVERLAY_MAX_OPS`/`..._BYTES`) and
   was 8.16 s for 2M entries locally. Large 100k+ batch additions still pay
   per-name validation; no implicit full-registry rewrite cliff remains.
5. Website docs are updated in the sibling repository worktree but uncommitted
   and unpublished. Migration repositories and their active Linodes were not
   modified.
6. Do not merge, tag, release or make VM the default until the release checklist
   and independent sign-off are complete.

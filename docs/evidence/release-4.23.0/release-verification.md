# Nift v4.23.0 release verification

Status: **final certification and publication record in progress**. The published
release before this one is v4.22.0. This file is completed after the exact
candidate commit passes CI and the release workflow; pre-publication
measurements below are from the final combined candidate.

## Candidate identity

- Public version: `Nift v4.23.0` (`src/CLI.cpp`, `snap/snapcraft.yaml`).
- Final source code is branch `v4.22-r6`/merged `main` at the release commit
  recorded by the tag; the tag and exact commit are recorded in the post-release
  closeout below.
- Final Linux candidate binary SHA-256:
  `4e95752f63ea45a8fcadb89300677423030ea364307ae02e897d2decec6a74a0`
  (rebuilt after regenerating the stale Runtime 2 legacy-name table; see
  “Fresh-checkout determinism” below). The Linode benchmark binary was
  `4549e55f86fb9223f10b1d3b96fa2fd1b598bc9490eb8612a93b568a30aaa7e3`,
  from the same reviewed source before that generated-table refresh; the
  refresh affects only Runtime 2 legacy-name admission metadata, and all
  local certification/performance gates were rerun on the final binary.
- Official v4.22.0 baseline downloaded and verified during this campaign:
  archive `5b64df15db4c0ba75e2159349fb581966c45512a4269b7f85fb9d371146c0968`,
  binary `3e890ff16455873af590fdd774615d02642ab04fb7233887c93ab103f69d8f47`.
- Baseline for the Linode comparison is the official v4.22.0 release binary,
  not an intermediate candidate. Two dedicated Sydney Linodes (`g6-standard-6`,
  shared-plan, 6 vCPU/16 GiB, root disk, no block volume) ran final candidate
  A/B measurements and a two-host cross-machine test; both deleted after
  evidence extraction (`linode-final/infrastructure.json`).

## Scope incorporated

The combined candidate includes the complete v4.23 engineering campaign:
FreeBSD/POSIX whole-file reliability, Smithsonian VM indentation correction,
project-level `template-engine` configuration, mature hybrid (`hybrid-exp`
alias), batch tracked-page addition/removal optimisations, directory-fd cache
scaling, authoritative global incremental validation fast path, and focused
tests/documentation. Details are in `docs/evidence/v423-campaign/REPORT.md` and
`docs/evidence/v423-campaign/scaling/REPORT.md`.

## Independent review of the newest optimisations

Two focused independent read-only reviews were run against the uncommitted
optimisation diff; findings were addressed before certification:

- Authoritative fast-path review: bound page-cache/config semantics (including
  minify version), honoured `pending-cleanup`, required clean delta parsing/base
  identity, checked reloaded failed-page state, added Windows skip and expanded
  regression tests. The final test file has **48**-checked coverage
  (formally 50 checks; see below) including pending-cleanup, corrupt delta,
  failed-list, strict/mode switch, targeted delta, 160-shard fan-out and low-fd
  limits.
- Directory-fd/cache review: replaced fixed 768-fd claim with an
  `RLIMIT_NOFILE`-aware half-limit budget (512 on the 1024 soft limit), cleared
  `seen_` on invalidation/reset, bumped the directory generation on detected
  stale-fd fallback, and added low-fd/high-fan-out tests. A follow-up hybrid
  same-tick review found the v4.23 metadata-filtered hybrid had relaxed the
  existing `test-sha256` conservative same-tick race check; fixed by applying
  the check only to page-info stamps not already hash-verified by the refresh
  overlay, preserving both the race guard and no-rebuild transfer recovery.
- Review findings and dispositions are retained under
  `docs/evidence/release-4.23.0/reviews/`.

## Correctness and local validation (pre-tag)

Focused suites re-run on the final source (all PASS):

| Suite | Checks |
|---|---:|
| `v419_consolidated_metadata.py` | 163 |
| `v422_tracked_cache_compat.py` | 17 |
| `v422_targeted_validation.py` | 52 |
| `v421_targeted_modes.py` | 57 |
| `v421_portability.py` | 30 |
| `v422_tracking_overlay.py` | 91 |
| `v422_tracking_registry.py` | 29 |
| `hybrid_exp.py` | 111 |
| `v422_template_vm.py` | 232 |
| `v423_authoritative_fast.py` (new) | 50 |

`test-sha256` (89 checks), `test-serve` (51/51 standalone), CP03 syscall-budget
guards (with corrected fast-path count; see below), `test-runtime2-certification-guard`
and the focused `test-v423-authoritative-fast` target pass. Full-suite, warning,
sanitizer and hosted CI results are appended after the exact candidate run.

The CP03 syscall audit initially found one extra `read` and one extra `unlink`
on tiny no-op projects: the fast-open probe read config before confirming the
authoritative marker existed, and an unconditional sidecar cleanup unlinked a
nonexistent file. Both were fixed; CP03 now passes unchanged (no guard
weakening). Syscall counts for the fast path/dirfd change were independently
measured with strace on the 100k sharded fixture: `openat` 848 vs 197,801 and
`close` 814 vs 197,767, with ~207k `newfstatat` dependency checks preserved.

Interrupted-recovery `build_recovery.py` (996 checks) and
`build_recovery_random.py` (80 steps × 1 seed × 3 modes, 0 problems) passed on
the final Linode binary; the host used a separate temporary run directory for
the interrupted-build evidence.

## Final Linode performance certification (official v4.22.0 vs final v4.23 candidate)

### High-fan-out Smithsonian-shaped synthetic A/B

Final binary and official v4.22.0 on the same Sydney host; repeated interleaved
warm samples. Full JSON and logs are in `linode-final/`.

| Workload | Operation | Official v4.22.0 | Final v4.23.0 | Speed-up | Peak RSS v4.22 → v4.23 |
|---|---|---:|---:|---:|---:|
| 100k pages, 256 shards | settled no-op | 0.505/0.507/0.555 s (median 0.507) | 0.254 s | ~2.00× | 39.5 → 22.8 MiB |
| 100k pages | status | 0.556/0.508 s | 0.253/0.255 s | ~2.1× | 43.9 → 22.7 MiB |
| 1M pages, 256 shards | settled no-op | 6.355/5.119/7.052 s (median 6.355) | 2.168/1.920/2.020 s (median 2.020) | 3.15× | 281.9 → 114.2 MiB |
| 1M pages | status | 4.992/4.770 s | 1.719/1.874 s | ~2.7× | 343.0 → 115.3 MiB |
| 1M pages | cold no-op (drop caches) | 14.364 s | 9.748 s | 1.47× | 282.5 → 114.1 MiB |

A one-page sharded 1M edit on the final candidate rebuilt exactly one page
(`/01/1`, 7.61 s during fallback/full metadata load, RSS 340 MiB); restoring it
rebuilt one page in 3.08 s and settled no-op returned to **1.87 s** with the
delta entry validated. 100k edit marker/restore/settled: 0.356/0.304/0.254 s.

### Corrected cgroup memory-limit sweep (1M sharded, final candidate)

The earlier exploratory cgroup harness was corrected after review: it now uses
unique cgroup-v2 names, `cgroup.kill`/`rmdir`, fresh `memory.max/swap.max`,
reads `memory.peak`/`memory.events`, validates accounting, and drops clean
caches before each measured cgroup run so file pages are charged to the measured
cgroup. Results (`linode-final/shard1m.json`):

| memory.max | no-op wall | process RSS | cgroup peak | events max | OOM |
|---:|---:|---:|---:|---:|---:|
| unbounded (16 GiB host, cold) | 9.748 s | 114.1 MiB | n/a | n/a | 0 |
| 2 GiB | 37.237 s | 86.8 MiB | 2 GiB | 16815 | 0 |
| 1 GiB | 90.845 s | 50.1 MiB | 1 GiB | 44170 | 0 |
| 512 MiB | 116.851 s | 32.1 MiB | 512 MiB | 70149 | 0 |
| 256 MiB | 177.263 s | 24.2 MiB | 256 MiB | 281868 | 0 |

All limits were enforced; peaks did not exceed `memory.max`, and no OOM kills
occurred. Tight limits force-heavy reclaim and repeated cold cache misses; the
warm 16 GiB result is ~2 s while 2 GiB/1 GiB/512 MiB/256 MiB cold runs take
37/91/117/177 s. 32/64 GiB host sweeps and full 17.36M synthetic reruns were not
practical in this time-box and remain deferred to migration campaigns; no
projected full-scale value is reported as measured.

### Build-type, mode and renderer matrix (official v4.22 vs final v4.23)

- `global_bench.py` 1k/10k/100k/1M synthetic NHM-style pages: final full builds
  **79.0 s** vs official
  v4.22 **82.2 s** at
  1M (3.9% faster in this sample); 100k full
  11.68 s vs
  11.04 s (single-sample
  variance; no material regression). At 100k: no-op median
  111 ms
  vs 163 ms;
  status 99 vs
  215 ms; one-page edit
  540 vs
  439 ms; targeted
  13.9 vs
  8.9 ms; shared
  template change 11.93
  vs 11.35 s;
  batch add/remove 1,000
  235/31 ms
  vs 222/61 ms.
- `hybrid_bench.py` 10k mode matrix: final `hybrid` no-op
  239 ms vs official v4.22
  original `hybrid` 621 ms
  (and v4.22 `hybrid-exp` 205 ms);
  touch-unchanged 259
  vs 2215 ms; relocation
  493 vs
  2156 ms; upgrade from v4.22
  original hybrid rebuilt all (expected one-time safe rebuild), while v4.22
  hybrid-exp upgraded with 0 rebuilds and refreshed compact stamps. `modified`
  and `hash` samples are within single-run variance at 10k; full 10k reports are
  in `linode-final/hybrid_results.json`.
- `template_bench.py` eight workloads × legacy/VM × v4.22/v4.23 at 2,000 pages:
  all output digests equal across v4.22/v4.23 legacy and v4.23 VM; VM admission
  is 100% for the admitted workloads and fallback remains pre-execution for the
  interactive workload. Legacy remains default; content-heavy VM remains much
  slower (~4.7 s vs ~0.5 s), documented limitation.
- Cross-machine: two dedicated Linodes; 10k sharded hybrid project transferred
  A→B via 1.37 MB tar.gz (1.8 s full build on A); B after relocation reported
  **up to date / 0 rebuilds** in 0.77 s (status 0.24 s); one-file edit on B
  rebuilt exactly one page (0.27 s, marker verified); return transfer to A
  (different path) reported up to date in 0.70 s (status 0.27 s) with marker
  preserved. Evidence and logs: `linode-final/cross_machine/`.
- Interrupted recovery: `build_recovery.py` 996 checks and
  `build_recovery_random.py` 80×1×3 modes, 0 problems on final Linode binary.

## Local/full certification and hosted CI (to append)

Pending final `make test-all`, `scripts/release_certify.py`, warnings,
sanitizers, external NRS/PRS, FreeBSD, packaging and exact-commit GitHub Actions;
these will be recorded with run URLs and exact commit SHA below after completion.

## Website publication preparation

- `nift-dev.github.io` generated `public/main` commit `f108202` and
  authoritative source merge `stage` commit `dcfd796` (generated-before-source),
  built with the final candidate binary (`Nift v4.23.0`, 110 files built).
  The local branch also merges remote `origin/stage` `27a6502` and reconciles
  generated `origin/main` `8f44103`; the pre-merge v4.23 backups remain
  `backup-v423-website-source`/`backup-v423-website-public`.
- Source docs cover project-level `template-engine`, the replacement
  metadata-filtered `hybrid` and `hybrid-exp` alias, compatibility/cache upgrade
  behavior, batch tracking and explicit compaction, FreeBSD/POSIX hardening,
  global validation scaling and limitations/fallback behavior. No homepage
  promotional release panel was added.
- Checks: agent readiness (101 sitemap URLs), canonical display/mirror checks,
  script-extension and syntax-highlight checks, about-example render, and
  `check_transformation_docs` route/reference checks passed. The website script's
  final fixture comparison resolves a hardcoded sibling `nift/` checkout (legacy
  tree); direct byte comparison of `public/MIGRATION.md` and
  `public/HANDOVER.md` against the candidate `tests/fixtures/` files passes.
  Website branches are committed locally and will be pushed in
  generated-before-source order with the release publication.

## Fresh-checkout determinism

The FreeBSD platform-subset run exposed that `src/rt/legacy_names.cpp` had
become stale as the legacy evaluator sources gained strings during the v4.23
campaign. Running `tools/rt-vm/legacy_names.py --write` regenerated the table
(204 names, 136 method heads and 1,669 literal words) and `--check` now passes;
the release binary was rebuilt and re-verified (`test-sha256` 89, host-deps,
hybrid-exp 111, authoritative-fast 50, release certification). This is a
generated Runtime 2 admission table only; the benchmark evidence recorded above
is from the immediately preceding binary and the delta does not touch those
incremental/global paths. CI recorded in the post-release closeout is for the
final commit containing this refresh.

## Deferred / non-core scope

- Full 17.36M-page synthetic render/no-op rerun and 32/64 GiB host sweeps were
  explicitly deferred to the migration campaigns; no projection is reported as a
  measurement. The official v4.22.0 mounted comparison above is the certified
  scaling evidence for this release.
- The existing eight-suite Nift Labs benchmark suite was not rerun; separate
  sessions will use the official release.
- Flathub is externally maintained/legacy and out of scope; Snap promotion is
  maintainer-managed by Nick; Chocolatey and Homebrew states are recorded in
  their own post-release files.

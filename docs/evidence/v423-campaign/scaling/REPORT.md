# Global incremental validation scaling investigation (v4.23)

Additional v4.23 workstream, 2026-12-27. This investigation explains and
addresses the disproportionate global incremental cost reported for the
Smithsonian migration (17.36M pages, 149 s settled no-op/249 s status) compared
with NHM London (7.20M pages, 11.72 s settled no-op/10.70 s status) under the
published v4.22 agent configurations.

## Summary

Two independent effects account for the discrepancy:

1. **Directory fan-out defeated the 64-entry directory-fd cache.** Smithsonian
   routes, contexts and outputs are spread over 256 shard directories. With
   more than 64 reused parent directories, the old LRU evicted each entry
   before its next reuse and performed `openat`/`close` on almost every unique
   dependency check. Strace on a 100k Smithsonian-shaped project: **197,801
   `openat` / 197,767 `close`** before the fix versus **848 / 814** after,
   with ~207k dependency checks (**207,029** before / **207,815** final). NHM London's flat
   directories need only **81 `openat` / 47 `close`** for 200k pages. This is
   an algorithmic/implementation scaling defect in the shared filesystem fast
   path, not a corpus-size property of Nift itself.
2. **Metadata working-set pressure at full scale.** The Smithsonian agent
   project has 1.46 GB `tracked.json`, 1.06 GB `tracked-cache.bin`, 4.08 GB
   `page-cache.bin`, 64.2 GB of unique contexts, and 87.1 GB of public outputs
   on a 16 GiB host. The old global path read the whole tracked-cache payload,
   materialised 17.36M `TrackedInfo` objects with individual strings, then
   mapped and validated page-cache records. That inflated anonymous memory
   (2.1 GB RSS at 7.20M NHM pages; 290 MB RSS at a 1M synthetic project) and
   competed with the inode/dentry cache needed for 52M metadata objects.

The v4.23 candidate now:

- stops opening/evicting directory fds when the bounded cache is full and uses
  an explicit process-wide open-fd budget (768) with a 128-entry per-thread
  cache; fallback is an ordinary path `stat`, never per-page open/close churn;
- adds a read-only **authoritative global-validation fast path** used by both
  `nift build` and `nift status` for the default `modified` mode: it validates
  the tracked-cache header's `tracked.json` source witness without loading the
  tracked-cache payload or materialising `TrackedInfo`, then streams
  page-cache records (and small delta overlays) directly against dependency
  metadata, output directory snapshots and content-parent snapshots;
- falls back to the existing full loader/validator for dirty pages, complex
  records, hooks, overlays, watch directories, strict mode, other incremental
  modes, missing/invalid sidecars, tracked-source changes, or any unsupported
  condition. No validation shortcut is taken for pages that will be rebuilt.

### Controlled A/B results (Sydney Linode g6-standard-6 shared-plan, 6 vCPU, 16 GiB, Ubuntu 24.04)

Warm settled no-op / status, same binary A/B on each project; ratio is
candidate/old. Full JSON in this directory.

| Project | Operation | Old v4.23 candidate | Optimised candidate | Speed-up | Peak RSS old → new |
|---|---|---:|---:|---:|---:|
| Synthetic Smithsonian 100k pages (256 dirs) | no-op | 0.507 s | **0.255 s** | 1.99× | 39.4 → 22.3 MiB |
| Synthetic Smithsonian 100k pages | status | 0.509 s | **0.205 s** | 2.48× | 43.6 → 21.9 MiB |
| Synthetic Smithsonian 1M pages (256 dirs) | no-op | 4.702 s | **1.771 s** | 2.65× | 282.5 → 113.9 MiB |
| Synthetic Smithsonian 1M pages | status | 4.350 s | **1.777 s** | 2.45× | 343.1 → 114.4 MiB |
| Synthetic NHM-shaped 200k pages (flat dirs) | no-op (settled) | 0.413–0.511 s | **0.255 s** | ~1.6–2.0× | 80.3 → 33.7 MiB |
| Synthetic NHM-shaped 200k pages | status | 0.356 s | **0.255 s** | 1.40× | 90.5 → 33.5 MiB |

The NHM old-build raw JSON includes an initial 2.329 s sample (unsettled
validation/checksum state); the 0.413–0.511 s figures are the settled samples
used for the A/B range. RSS figures are `max_rss_kib / 1024` (MiB).

The synthetic projects use real directory fan-out, 3.7 KB JSON contexts (2.45
KB for NHM-shaped), tracked registries, content files, three shared partials and
per-page context injection. The 1M synthetic page-cache is 165 MB and its
tracked registry 69 MB (real Smithsonian averages 235 B/page and 84 B/page,
respectively); the synthetic 17.36M full build was not completed in this
session because cold random reads/writes of 34M files on the 16 GiB host took
several hours (generation alone took 45 min and a partial legacy full build
projected >3 h). It was therefore used only for metadata/no-op scaling and
not as a substitute for the published 17.36M measurements. A 2.5M subset build
was also time-boxed after the 1M result; no 7.2M/17.36M/25M synthetic
full-render claim is made here.

### Cold versus warm (1M synthetic Smithsonian)

After dropping clean caches, both binaries are disk-metadata bound:
(exploratory intermediate-candidate values: old 14.452 s / 282 MiB RSS; new 13.023 s / 114 MiB; warm 1.77 vs 4.35–4.70 s). The final official-v4.22 A/B in
`docs/evidence/release-4.23.0/release-verification.md` measured cold 14.364 vs
9.748 s and warm 1M no-op 6.355 vs 2.02 s. The improvement therefore has two
components: a large CPU/syscall reduction (directory-fd fix) on warm metadata,
and a working-set reduction that helps keep the inode/dentry cache resident at
scale. Cold-cache latency is not eliminated; it is dominated by the filesystem.

### RAM sensitivity / cgroup limits (1M synthetic)

**Harness correction:** an earlier exploratory cgroup run reused a cgroup path
(`shutil.rmtree` cannot remove cgroup-v2 pseudo-files), and warm file-cache
pages faulted by the new process could remain charged to the parent cgroup.
Those earlier peak numbers (and the apparent peaks above some limits) are
superseded. The corrected `measure_run.py` uses a unique cgroup name per run,
`cgroup.kill`/`rmdir` cleanup, fresh `memory.max`/`memory.swap.max=0`, reads
`memory.peak` and `memory.events`, validates accounting with a controlled
sleep allocation, and drops clean caches before each cgroup run so file-backed
pages are charged to the measured cgroup.

The account's plan limit allowed only `g6-standard-6` (shared-plan 6 vCPU/
16 GiB), so 32/64 GiB comparisons and a 17M working-set threshold experiment
could not be provisioned. On the 16 GiB host, the corrected cgroup-v2
`memory.max` sweep for the final candidate on the 1M sharded synthetic project
(cold after `drop_caches`, 6 workers) gives:

| memory.max | no-op wall | process RSS | cgroup peak | outcome |
|---:|---:|---:|---:|---|
| unbounded (16 GiB host) | 9.748 s | 114 MiB | n/a | cold baseline |
| 2 GiB | 37.237 s | 87 MiB | 2 GiB | reclaiming file cache |
| 1 GiB | 90.845 s | 50 MiB | 1 GiB | heavy reclaim |
| 512 MiB | 116.851 s | 32 MiB | 512 MiB | heavy reclaim |
| 256 MiB | 177.263 s | 24 MiB | 256 MiB | heavy reclaim |

All limits were enforced (cgroup peak never exceeded `memory.max`; no OOM kills
occurred; reclaim/cold-cache cost rose sharply below 2 GiB). This demonstrates
that the optimised candidate's anonymous memory is small but the filesystem
metadata/page-cache working set is real: on a cold 1M corpus, imposing 2 GiB
costs 3.8×, 1 GiB 9.3× and 512 MiB 12×. A warm 16 GiB run is 2.02 s; the full
17M working-set threshold and 8/16/32/64 GiB hosts remain for the migration
campaigns / future larger-plan host.

### Scaling projection (provisional, not a release gate)

From the 1M synthetic new/old wall times:

| Pages | Linear projection new | Linear projection old |
|---:|---:|---:|
| 7.2M | 12.7 s | 33.8 s |
| 17.36M | **30.7 s** | 81.6 s |
| 25M | 44.3 s | 117.5 s |

The old 17.36M observed median (149 s) is 1.83× its own 1M linear projection,
consistent with the directory-fanout and memory-pressure effects. The new
candidate removes both known amplifiers, so ~30 s at 17.36M is a plausible
target rather than a measured full-scale result. NHM's 200k synthetic settled
no-op (0.255 s) extrapolates to ~9.2 s at 7.2M; its flat directories already
avoided the openat defect, so this is mainly the fast-path/memory benefit.
Neither projection is claimed as a certified 7.2M/17.36M measurement.

### All-build-type regression scope

The optimisation does not alter rendering, targeted builds, hash/hybrid modes
or full/unforced build semantics. The existing v4.23 campaign matrix
(100–1M full, edits, shared changes, dirty builds, batch add/remove, hybrid
modes, VM matrix, cross-machine and interruption) remains the build-type
baseline; the fast path is only eligible for `modified` mode with authoritative
metadata and falls through to the existing validator on any dirty or
unsupported case. On the 1M synthetic project a one-file content edit used the
fallback and rebuilt exactly one page in 2.58 s (RSS 340 MiB during full
fallback), then a settled no-op returned to the fast path in 1.42–1.47 s with
the delta entry covered; deleting an output was detected and restored by the
existing validation path in tests. Targeted failure/restore tests and all
focused suites below pass; a 17M-scale dirty/shared re-render was not rerun.

## Files and reproduction

- `gen_workload.py` – representative NHM/Smithsonian synthetic generator.
- `make_subset_fast.py` – hardlink subset builder used for 100k/1M scaling.
- `measure_run.py` – `/usr/bin/time -v` + proc/cgroup sampling wrapper.
- `scaling_bench.py` – A/B warm/cold/cgroup/edit runner.
- `scaling-*-old/new-*.json`, `nhm-synth-200k-*.json`, `strace-*.txt` – raw
  measurements copied from the Linode host (`/root/v423/results/`).
- Host: Linode `114940753` `nift-v423-scale-12270535`, g6-standard-6, 1 TB
  ext4 volume with 134M inodes, Ubuntu 24.04.5 kernel 6.8.0-155; binaries:
  baseline v4.23 candidate (SHA-256 `b0e25d4c…`) and optimised candidate
  (built from this worktree, see report for current hash). Host remains to be
  torn down after this investigation.

## Migration-side recommendations

The dominant costs found here are in Nift's shared filesystem/validation path
and are fixed in the candidate; no migration repository changes are required.
For very large migrations:

- keep the default `modified` mode so the authoritative fast path applies;
  `hash`/`hybrid` necessarily hash content and are intentionally not on this
  fast path;
- avoid adding multiple extra unique per-page dependency files where one
  context dependency suffices: per-page dependency metadata checks scale
  linearly with unique dependency count, while shared templates/partials are
  deduplicated per worker;
- keep tracked registries cacheable (no per-entry hooks/paginates/pipeline for
  ordinary record pages) so `tracked-cache.bin` exists and the tracked source
  witness can be used without parsing `tracked.json`;
- keep parent-directory fan-out reasonable; the candidate now survives
  256-shard layouts without fd churn, but path-stat fallback is used once the
  768-fd process budget is full;
- provision enough RAM for the filesystem metadata working set on cold runs
  (a 16 GiB host is borderline for ~50M inodes plus a 4 GB page cache); this is
  a secondary mitigation, not a substitute for the validation/fd fixes.

## Correctness coverage

- `tests/v423_authoritative_fast.py` (new, 30 checks): fast path used by
  build/status, exact rebuild on content edit, delta-entry validation, missing
  output detection, tracked-title invalidation, corrupt sidecar/page-cache
  fallback, strict/mode-switch disablement, tracking overlay/targeted delta
  behavior, output correctness.
- Existing focused suites re-run and passing: `v419_consolidated_metadata.py`
  163, `v422_tracked_cache_compat.py` 17, `v422_targeted_validation.py` 52,
  `v421_targeted_modes.py` 57, `v421_portability.py` 30,
  `v422_tracking_overlay.py` 91, `v422_tracking_registry.py` 29,
  `hybrid_exp.py` 111, `v422_template_vm.py` 232.
- Directory-fd change is shared by all builds; the syscall-budget and full
  release certification matrix should be rerun on the final combined candidate
  before release (in particular the exact-syscall `cp03` budget if its fixture
  has >64 parent directories).

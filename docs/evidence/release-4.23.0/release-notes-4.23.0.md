# Nift v4.23.0 — Batch tracking scaling, VM configuration and mature hybrid

Nift v4.23.0 consolidates the experimental improvements introduced in v4.22
and removes two large-project bottlenecks exposed by migration workloads.
Public language, template syntax, filesystem, Runtime 2.0 default and C ABI
contracts are unchanged. Legacy template rendering remains the default and VM
templating remains opt-in.

## Highlights

- **Batch tracking no longer rewrites the registry on additions.** Tracking
  mutations now maintain a net-delta overlay and the old implicit 2,048-op
  full-registry compaction threshold no longer triggers an expensive rewrite.
  On a 10-million-entry Linode fixture, adding 1,000 pages with 2,000 existing
  overlay operations fell from **122.2 s / 2.86 GiB** in v4.22 to
  **217 ms / 10.4 MiB** in v4.23; adding 5,000 pages took **1.08 s** where
  v4.22 exceeded the 180 s bound. Additions and removals are near-linear at the
  measured batch sizes.
- **Removal scaling fixed.** Contiguous trailing removals had an O(n²) span
  scan; span outcomes are resolved once right-to-left. On the 10M fixture,
  removing 1,000 / 5,000 / 10,000 newly added entries measured **39 / 122 /
  224 ms**, and 10,000 non-contiguous base entries 1.63 s. Overlay parsing, bulk
  index lookup and net-delta reconstruction were also made cheaper.
- **Hybrid graduated from experiment.** The metadata-filtered implementation
  previously named `hybrid-exp` is now the standard `hybrid` mode;
  `hybrid-exp` remains a backwards-compatible alias. The implementation records
  metadata with the observed bytes, compares content hashes for directory
  dependencies, verifies any metadata mismatch before refreshing fingerprints,
  and safely re-verifies older experimental stamps or old pre-fingerprint
  hybrid metadata. On 10,000 pages, v4.23 `hybrid` no-op was 164 ms versus
  456 ms for v4.22 original hybrid; timestamp-only changes and relocation
  rebuild 0 pages, and the mode is recommended for teams and agents sharing
  caches across machines.
- **Project-level template-engine configuration.** `.nift/config.json` accepts
  `template-engine: "legacy" | "vm" | "vm-strict"`; legacy remains the default.
  `NIFT_VM_TEMPLATES` remains an explicit environment override
  (`0`, `1`/`require`, `fallback`) with higher precedence. Changing engines
  invalidates cached page metadata; the public embedded Engine honours the
  configured value. Content-only tracked pages now work under VM modes.
- **Smithsonian VM indentation corrected.** Nested multiline template
  interpolation now uses block-relative indentation matching the legacy
  renderer (382 spaces where the previous VM produced 735). Exact-byte tests
  cover nested conditionals/loops, CRLF/tabs, repeated values and
  full/incremental/targeted/clean/strict builds.
- **Global incremental validation scaling.** High-fan-out projects no longer
  churn directory descriptors when more than 64 parent directories are reused
  (Smithsonian 256-shard layouts: 197,801 `openat` checks per 100k synthetic
  pages before, 848 after). `build` and `status` share a read-only
  authoritative validation fast path that avoids loading the tracked-cache
  payload and materialising `TrackedInfo` for clean `modified` projects; any
  dirty/unsupported case falls back to the full validator. On the final
  official-v4.22.0-vs-v4.23.0 Linode comparison, a 1M Smithsonian-shaped
  sharded no-op settled at **6.36 s / 282 MiB** in v4.22.0 versus **2.02 s /
  114 MiB** in v4.23.0; status was **4.88 s / 343 MiB** versus **1.80 s /
  114 MiB**, and 100k no-op **0.505 s** versus **0.254 s**. Cold-cache
  1M no-op was 14.36 s versus 9.75 s; constrained cgroup memory sweeps showed
  the expected metadata/page-cache sensitivity without OOM. Full 17.36M-page
  synthetic reruns and 32/64 GiB host sweeps remain deferred to the migration
  campaigns (see `docs/evidence/release-4.23.0/release-verification.md` and
  `docs/evidence/v423-campaign/scaling/REPORT.md`).
- **FreeBSD/POSIX whole-file hardening.** Regular-file reads used by parser
  observations, dependency hashing and FreeBSD stream helpers use validated
  POSIX descriptors, while special files remain on stream semantics. Focused
  FreeBSD 14.5 suites pass; the original intermittent failure was not
  reproduced, so causality remains a documented hypothesis rather than a
  proven kernel defect.

## Important operational details

- Ordinary tracking batch additions stay on the delta overlay. Explicit
  maintenance compaction can still be requested with
  `NIFT_TRACKING_OVERLAY_MAX_OPS` / `NIFT_TRACKING_OVERLAY_MAX_BYTES`; it
  rewrites canonical `tracked.json` and rebuilds cache/index once, so schedule
  it deliberately. Overlay format v3 authenticates its live array-close offset
  in the payload hash; v2 overlays remain readable and upgrade on mutation.
- Very large overlays cost proportionally more to parse (local 1M-op overlay:
  ~3.2 s targeted open/build and ~5.5 s further ten-entry mutation on a 1M base;
  explicit compaction of 2M entries took 8.16 s). Normal project overlays are
  far smaller.
- `vm` mode falls back before execution for unsupported templates; `vm-strict`
  requires admission. Content-heavy workloads can still be much slower under
  the VM (64 KB/page: ~4.8 s vs ~0.5 s at 2,000 pages), so keep legacy unless a
  workload is benchmarked.
- Existing projects without `template-engine` or with `hybrid-exp` continue
  to work without configuration changes.

## Compatibility

- Existing `modified`, `hash`, and hybrid metadata is accepted or safely
  re-verified/refreshed. Original v4.22 hybrid metadata rebuilds once because
  it lacks fingerprints; v4.22 `hybrid-exp` metadata refreshes without
  rebuilding output.
- `track --batch` remains atomic and validates names, aliases, prerequisites
  and template paths. Interrupted tracking mutations recover through the
  existing WAL; overlay v3 preserves recovery checks.
- VM template output is byte-identical to legacy for admitted workloads in
  the certification matrix; fallback behavior remains pre-execution only.

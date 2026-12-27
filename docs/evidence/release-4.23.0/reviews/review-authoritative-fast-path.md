# Independent review — authoritative global validation fast path

Scope: uncommitted optimisation diff in `src/ProjectInfo.*`, `src/ProjectRead.*`,
`src/CLI.cpp`, new `tests/v423_authoritative_fast.py` and scaling evidence.
Reviewer: independent read-only subagent review on 2026-12-27.

Findings and dispositions:

1. HIGH — fast validator did not bind page-cache records/minify-version to source.
   Fixed: `minify::format_version` added to the fast-path config fingerprint,
   sidecar binds page-cache header/payload hashes and tracked source digest;
   tamper/corruption tests added. Fast path still relies on the sidecar written
   after complete validation; any mismatch falls back to the full validator.
2. MEDIUM-HIGH — fast open ignored `pending-cleanup` marker and skipped stale
   `.info.json` cleanup. Fixed: fast open requires the exact v1 marker and
   rejects `pending-cleanup`; regression test confirms normal sweep runs.
3. MEDIUM — delta validity/base identity not checked before sidecar trust/write.
   Fixed: `load_pack_delta_entries` records clean state; fast open, fast
   validator and sidecar writer require a clean delta parsed against the
   current base cache; malformed-delta test added.
4. MEDIUM — failed-page list may change after open. Fixed:
   `authoritative_fast_validate` rejects nonempty/dirty reloaded `failed_pages_`
   and falls back to the full validator; test added.
5. LOW-MEDIUM — tracking add/remove/rename overlay disables fast path.
   Accepted as intentional conservative fallback; fast path requires no overlay
   and a source/witness match. Existing normal path remains correct and tested.
6. LOW — Windows skip missing. Fixed: test skips on Windows and skip phrase is
   registered in `tests/runtime2/skip_phrases.tsv`.
7. LOW — missing regression coverage. Expanded to 50 checks covering
   pending-cleanup, corrupt delta, failed list, strict/mode switches, targeted
   delta retention, 160-shard fan-out, low-fd limits, corrupt sidecar/cache,
   output loss, tracked edits and overrides.
8. LOW — scaling report units/outlier. Corrected MiB conversions, documented the
   unsettled NHM old sample, and corrected the Linode description.

Follow-up review of the hybrid same-tick race interaction found a real conflict
between `test-sha256`'s conservative same-tick rule and the new metadata-filtered
overlay refresh. Fixed by applying the same-tick check only to page-info stamps
that were not hash-verified by the refresh overlay. `test-sha256` (89 checks)
and `hybrid_exp.py` (111 checks) both pass; cross-machine hybrid no-op/edit
round-trip is verified with one-page rebuild.

Verdict after fixes: **PASS for certification**, with the remaining explicit
deferrals (full 17.36M synthetic rerun; 32/64 GiB host sweep) documented.

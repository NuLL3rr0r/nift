# Independent review — directory-fd cache scaling fix

Scope: `src/FileSystem.cpp` `ThreadDirFdCache`/`CachedDirFd` and new fast-path
interaction. Reviewer: independent read-only subagent review on 2026-12-27.

Findings and dispositions:

1. HIGH — fixed 768 fd budget could exhaust a 1024 `RLIMIT_NOFILE` process with
   enough workers. Fixed: budget is now `min(768, max(1, soft_limit/2))`
   computed from `getrlimit(RLIMIT_NOFILE)` (512 on the 1024 soft limit), with
   per-thread cap 128 and ordinary path-stat fallback; low-fd regression test
   runs full/no-op/status at soft limit 128.
2. HIGH — stale directory fds could persist in sibling threads/after mutations.
   Fixed/investigated: detected stale-fd fallback bumps the global generation so
   sibling threads discard their caches; existing lifecycle opens/reopens clear
   all thread caches; `invalidate` removes the current entry and global
   generation forces others to clear on next lookup. Operation-level directory
   replacement is covered by existing recovery tests and normal path fallback.
3. MEDIUM — first-128-forever/`seen_` saturation. Fixed: `clear()` clears
   `seen_`; full `seen_` resets rather than permanently disabling promotion.
   No-eviction remains intentional to avoid the original 256-cycle open/close
   thrash; beyond cache capacity callers use ordinary path stat, never fd
   open/close churn.
4. MEDIUM — fast validator failed-page race (shared with fast-path review).
   Fixed as above.
5. MEDIUM — tracked-cache source witness lock failure/TOCTOU. Fixed:
   `validate_tracked_cache_source` fails on lock acquisition failure and
   re-verifies the tracked.json source stamp after validation.
6. MEDIUM — sidecar stale after targeted build. Fixed: successful targeted
   builds refresh the authoritative sidecar/delta state (or discard it when
   source/witness differs); test verifies fast path retained after targeted
   edit.
7. LOW — duplicate config diagnostics/no-op sidecar rewrite. Duplicate config
   diagnostics avoided for non-authoritative projects by checking the marker
   before `load_config`; sidecar rewrite is tiny and accepted.

Verdict after fixes: **PASS for certification**, with explicit low-fd/fan-out
and cross-platform (POSIX-only guarded, Windows skip) coverage. FreeBSD/Linux
hosted CI remain required before tag.

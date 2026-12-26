# Independent Review — Nift v4.22 Template VM / Template Cache

Worktree: `/home/nick/Repositories/nift/v422-work/dev`
Branch/commit: `v4.22-r6` @ `0ca70e8d`
Scope: template VM, template lexer/cache, `ParserTemplate.cpp`, `FeatureFlags.h`, lazy resolution, fallback, variable rollback, cycles/depth, thread-owned cache.
Method: source review + focused fixture runs using `dev/nift`, `TMPDIR=/var/tmp/nift-v422-cert` (no repository files modified).

## Verdict

**HOLD — do not release the v4.22 template-VM claims as-is.** The default legacy renderer is unaffected and the tracking/cache suites pass, but the opt-in template VM has high-severity correctness failures in the exact lazy `@input` / conditional-content area advertised for v4.22. These should be fixed (or the VM claims/feature explicitly withdrawn) before tagging.

## Findings (severity-ranked)

### 1. HIGH — Runtime lazy `@input` compilation grows the template-variable table after `template_globals_` is sized, causing `std::out_of_range`

Locations:
- `src/ParserVmTemplateGraph.cpp:503` sizes `template_globals_` once from `cache.variable_slot_count()` before execution.
- `src/ParserVmTemplateGraph.cpp:306` resolves a lazy child only during execution; `add()` calls `cache_.lookup()` -> `compile_template`, and `src/rt/template.cpp:167-168` appends new variable slots to the shared cache variable table.
- `src/rt/vm.h:165-166` `global_slot()` uses `options_.template_globals->at(slot)`, throwing `std::out_of_range` once a lazily compiled child accesses a newly assigned global slot.
- Related snapshot hazard: `src/ParserVmTemplateGraph.cpp:396-399` copies/restores the whole vector for child scope, which must also preserve/resize to the current variable-table count.

Reasoning: any in-template variable (`$[y := ...]`, loop binding, `@for` child, etc.) in a conditionally/loop-resolved partial allocates a slot after `template_globals_` has been allocated. First use always has `slot == old size`, so `at(slot)` throws; the exception is caught in `ParserVmTemplate.cpp:156-160` and reported as an internal failure, in both `require` and `fallback` modes.

Concrete repro (`/var/tmp/nift-v422-cert/repro_lazy_global.py`):
- Template: `@if(true){@input('parts/p.html')}@content`
- `templates/parts/p.html`: `$[y := 'hi']$[y]`
- Legacy: output `hibody0`, rc 0.
- VM `NIFT_VM_TEMPLATES=1` and `fallback`: rc 1, `NIFT_VM_TEMPLATES internal failure: vector::_M_range_check: __n (which is 0) >= this->size() (which is 0)`.
- Loop case `@for(x : ['a','b']){@input('parts/p.html')}@content` with `$[y := x]Y$[y]`: `__n (which is 2) >= this->size() (which is 1)`.

Fix direction: resize/ensure `template_globals_` to `cache_.variable_slot_count()` after every runtime `add()/prepare_nodes()` (before executing the child), and make scope restore preserve vector size / restore only the prior value prefix rather than shrinking the table.

### 2. HIGH — Cross-partial `loop` metadata is admitted/exported as an inherited variable but never populated in VM globals

Locations:
- `src/rt/template_lexer_control.cpp:212-214` adds `binding` and `loop` to `body_vars`, so child `@input` slots inherit `loop` in `slot_scopes`.
- `src/rt/template_lexer_control.cpp:192-213` generates the script loop and exports only `binding = __tl...`; `template_variables.insert(binding)` at line 206 never inserts/populates `loop`. The VM `for` loop's compiler-local `loop` metadata is not visible to separately compiled partials.
- `src/ParserVmTemplateGraph.cpp:294-296` compiles the lazy child with `loop` in `inherited_variables`; because `loop` is never written to `template_globals_`, a partial using `$[loop.index]` either hits Finding 1's out-of-range (first compile) or thereafter fails with `value has no member: index`.

Concrete repro (`/var/tmp/nift-v422-cert/repro_loop_names.py`, case `for-partial-loopmeta`):
- Template: `@for(x : ['a','b']){@input('parts/p.html')}@content`
- Partial: `$[loop.index]:$[x]`
- Legacy: `1:a2:bbody0`, rc 0.
- VM: rc 1 (`vector::_M_range_check` on first page; `templates/parts/p.html:1:6 value has no member: index` once the table has grown).

Fix direction: in addition to Finding 1 sizing, export the loop metadata object for each `@for` body into a template-variable slot (or bind `loop` explicitly in the generated script before lowering the body) so partials compiled separately can read it.

### 3. HIGH — `@content` inside unselected conditional / zero-trip loop is prepared eagerly and triggers false cycle/read admission errors

Locations:
- `src/ParserVmTemplateGraph.cpp:200-205` treats only `Input` slots with `slot.deferred` lazily; `Content` slots at `206-243` are always prepared (read frontmatter/content + `add()` child) during `prepare_nodes`.
- The lexer already marks nested slots with `deferred_context` (`src/rt/template_lexer_lower.cpp:205,215`; `src/rt/template.h:19`), but `prepare_slot` ignores it for `Content`.

Concrete repro (`/var/tmp/nift-v422-cert/repro_content_branch.py`):
- Template `@content`; content file `@if(false){@content}OK` (or `@for(x : []){@content}OK`).
- Legacy: rc 0, output `OK`.
- VM `NIFT_VM_TEMPLATES=1`/`require`: rc 1, `NIFT_VM_TEMPLATES refused: template-input-cycle` on the root template because eager preparation recursively adds the same content node while an ancestor content node is active. `fallback` succeeds only because admission falls back.

Fix direction: defer `Content` preparation like `Input` when `slot.deferred`, resolving/reading and adding the content child at the `insert_slot` execution point, and count deferred content slots in the `require_content` admission check (`src/ParserVmTemplateGraph.cpp:356`).

### 4. MEDIUM — `fallback` mode does not fall back when a *selected* lazy `@input` child is admission-refused

Locations:
- `src/ParserVmTemplateGraph.cpp:306-315` treats lazy child `add()`/`prepare_nodes()` failure as runtime (`failure.admission = false`, `slot_failed_ = true`).
- `src/ParserVmTemplate.cpp:144-146` only falls back when `statistics.executions == 0` and `failure.admission`; after the root VM has executed to reach the lazy input, fallback is refused by design.

Concrete repro (`/var/tmp/nift-v422-cert/repro_lazy_global.py`, case `lazy-selected-invalid-child`):
- Template: `@if(true){@input('parts/p.html')}@content`
- Partial: `@script { return 1 }`
- Legacy: rc 0, output `1body0`.
- VM `NIFT_VM_TEMPLATES=fallback`: rc 1 (`NIFT_VM_TEMPLATES refused: template-directive-unadmitted`, `fallback=false`, `vm_executions=1`).
- Same for a selected partial with nested loop shadow refusal (`repro_loop_names.py`, `for-partial-shadow`): legacy rc 0, VM `require` and `fallback` rc 1.
- This is consistent with the release-note sentence "fallback after VM execution has begun is refused to avoid duplicate host effects", but it is still a fallback-mode fidelity gap introduced by making these children lazy; decide explicitly whether the contract permits it and document/test it, or distinguish child-admission refusal from runtime execution errors.

### 5. LOW/MEDIUM — Over-broad loop-shadow refusal rejects safe partial shadowing

Location: `src/rt/template_lexer_control.cpp:180-182` refuses `variables.count(binding)`, and `variables` includes inherited variables from parent partials (`src/rt/template.cpp:67-68` copies `slot_scopes` into `variables`).
- Repro `repro_loop_names.py` case `for-partial-shadow`: parent `@for(item : ...){@input('parts/p.html')}`, partial `@for(item : ['c'])...`; legacy rc 0, VM refuses `template-for-header-unadmitted` at runtime.
- Nested same-template shadow refusal itself is verified and correct (see Fixes), but a partial's own top-level loop should be safe because `insert_slot` restores child template globals; consider refusing only same-template/active-loop shadowing if parity matters.

### 6. LOW — Reserved `loop` binding and reserved assignment names are not rejected in the template lexer

Location: `src/rt/template_lexer_control.cpp:180-182` checks `variables.count(binding)`, `binding == "page"`, `metadata_slot_key(binding)`, but not `binding == "loop"`/full `reserved_binding_name` (and `$[loop := ...]` in `template_lexer_lower.cpp:87-125` likewise does not check reserved names).
- `@for(loop : ['a','b']){...}` passes lowering and later fails with `template-expression:context:assignment-error` (legacy reports `@for binding 'loop' conflicts with built-in metadata`). Both fail, but admission/diagnostic parity is inconsistent and it relies on the compiler collision rather than admission refusal.

### 7. LOW — Unknown `NIFT_VM_TEMPLATES` values silently disable the VM

Location: `src/FeatureFlags.h:34-39` enables only exact `"1"`, `"require"`, `"fallback"`; `src/ParserVmTemplate.cpp:126-130` also rejects other non-null values, but the flag gate in `ParserTemplate.cpp:3637,3694` means typos such as `NIFT_VM_TEMPLATES=requre` silently run legacy instead of reporting invalid mode. This matches the documented three-mode surface but is a silent-misconfiguration risk.

### 8. LOW — Portability / thread-owned residuals

- `src/rt/thread_owned.h:31-38` uses `thread_local T value` on `_WIN32`, still registering a CRT TLS destructor (not glibc `__cxa_thread_atexit`); the "no TLS destructor registration" test/claim is only checked on POSIX (`tests/runtime2/tls_destructors.py` uses ELF `nm`/`readelf`).
- `tests/v422_template_vm.py` skips Windows (`sys.platform == "win32"`), so VM lazy resolution/cycle handling has no Windows coverage. Cycle comparison uses `path.generic_string()` and is case-sensitive; on case-insensitive filesystems it is bounded by the 4096-node/65-depth guards rather than hang, but may miss a same-file cycle until a guard.

## Verified fixes / working areas

- **Lazy `@path` resolution**: callback plumbing in `src/rt/vm.h:104-108`, `src/rt/vm_report_template.cpp:24-36`, `src/ParserVmTemplateGraph.cpp:404-448` works; unselected conditional/zero-loop `@path` neither resolves nor records requirements (`repro_lazy_global.py` conditional path cases pass), and 404 requirements now match legacy (`resolve_path` inserts before the 404 early returns at lines 81-82).
- **Conditional/loop `@input` lazy resolution**: `TemplateSlot.deferred` (`src/rt/template.h:19`), `deferred_context` propagation (`src/rt/template_lexer_lower.cpp:205,215`), `slot_state == 5` handling (`src/ParserVmTemplateGraph.cpp:200-204,372-374`) correctly skip unselected invalid/missing inputs and reuse selected loop-shared partials (`tests/v422_template_vm.py` passes 136 checks).
- **Deque lifetime safety**: `std::deque<Node>` (`src/ParserVmTemplateGraph.h:12,72`) keeps references to `node`, `node.values`, and `node.lazy_path` valid while nested lazy resolution appends nodes; `insert_slot` re-fetches `parent` after resolution (`src/ParserVmTemplateGraph.cpp:375-376`).
- **Cycle/depth guards**: active-path + execution-stack checks (`src/ParserVmTemplateGraph.cpp:123-132,297-305`) and bounded `ActiveGuard` (`322-330`) work; static/lazy cycle fixtures fail cleanly, and depth 63/64 pass while 65 fails, matching legacy (`repro_cycle_depth.py`).
- **Fallback admission classification + snapshot restore**: `Failure.admission` (`ParserVmTemplateGraph.h:25`, `ParserVmTemplate.cpp:144-145`) and `RenderResult` snapshots in `ParserTemplate.cpp:3638/3648,3695/3700` restore result state on admission fallback; fallback tests and policy-context paths pass.
- **Template-variable rollback on failed compile**: `src/rt/template.cpp:157-180` rolls back newly added names on both variable-limit and `compile_unit` failure, preserving existing slot indices; no remaining normal-return failure path mutates the table without rollback. (Minor residual: exception from `compile_unit`/allocation is not rollback-guarded.)
- **Nested loop shadow refusal**: `src/rt/template_lexer_control.cpp:181` correctly refuses same-template nested `@for(x){@for(x)}` (`repro_loop_names.py`, fallback matches legacy `cdcdbody0`), while sequential reuse of the same name is allowed.
- **VM mode handling**: `FeatureFlags.h:34-39` and `ParserVmTemplate.cpp:126-130` agree on `1|require|fallback`; fallback admitted pages still execute on VM, unadmitted pages report fallback before execution.
- **Thread-owned cache (POSIX)**: `nift::tls::owned<rt::TemplateCache>()` (`ParserVmTemplate.cpp:137`) is per-thread, no cross-thread unit sharing, and `runtime2/tls_destructors.py` confirms `dev/nift` imports no `__cxa_thread_atexit`.

## Focused test runs (all with `TMPDIR=/var/tmp/nift-v422-cert`, `dev/nift`)

- `tests/v422_template_vm.py` — PASS (136 checks)
- `tests/v422_template_emission.py` — PASS (20 checks)
- `tests/v422_template_plan.py` — PASS
- `tests/v422_targeted_validation.py` — PASS (52 checks)
- `tests/v422_tracked_cache_compat.py` — PASS (13 checks)
- `tests/v422_tracking_overlay.py` — PASS (57 checks)
- `tests/runtime2/tls_destructors.py --nift dev/nift` — PASS
- Custom repros: `repro_lazy_global.py`, `repro_loop_names.py`, `repro_content_branch.py`, `repro_cycle_depth.py`, `repro_path_fallback.py` (all under `/var/tmp/nift-v422-cert/`).

## Remaining correctness / portability risks

1. Fixing Finding 1 must also make `template_globals_` scope restoration non-shrinking, otherwise a lazy child compiled inside a static partial restores an older shorter vector and later iterations can throw again.
2. `compile_template` variable-table rollback is not exception-safe on allocation failure (harmless leak of names, but the rollback invariant is not maintained on throw).
3. Windows VM coverage is absent and `thread_owned.h` retains a CRT TLS destructor path there; template cache lifetime/ownership on Windows remains unverified by this review.
4. Cycle/depth path identity is spelling/case based (`generic_string()`), not filesystem-canonical; safe via bounded limits, but same-file alias resolution can differ from legacy diagnostics.
5. Fallback-mode lazy child admission refusals (Finding 4) need an explicit contract decision and regression coverage; currently `fallback` can fail where legacy succeeds for selected conditionals containing unsupported partial syntax.

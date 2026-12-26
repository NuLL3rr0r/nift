# Independent Verification Review — Nift v4.22 Template VM / Template Cache

Worktree: `/home/nick/Repositories/nift/v422-work/dev`  
HEAD: `a2fecca253c003e6392a5d5559b4e0dcb572ef7a` (working tree clean; no repository files modified)  
Prior review: `/home/nick/Repositories/nift/v422-work/reviews/review-template-vm.md`  
Method: source inspection of commit `a2fecca2` diff + focused tests and repros using `dev/nift` with `TMPDIR=/var/tmp/nift-v422-cert`, `NIFT_BIN=/home/nick/Repositories/nift/v422-work/dev/nift`. Full `test-all` was not run and `/home/nick/Repositories/nift/v422-work/nift` was not touched.

## Verdict

**HOLD — do not tag v4.22 as-is for the template-VM claims.** The original HIGH/MEDIUM defects are substantially fixed and all prior focused repros now behave as intended, but the fixes introduce new correctness regressions in the exact areas changed: cross-partial loop metadata restoration is still wrong inside a partial that contains its own loop (silent byte divergence in `require`/`1` mode), loop-shadow narrowing breaks `@json(x...)` followed by `@for(x...)` in both `require` and `fallback`, and deferred `@content` extends the post-execution fallback refusal to selected content that legacy renders successfully.

## New / remaining findings (severity-ranked)

### 1. HIGH — Partial-local `@for` does not restore inherited outer `loop` metadata for the rest of the partial

Locations:
- `src/rt/template_lexer_control.cpp:192-197` emits `__nift_loop_saveN = loop` only when `s.loop_depth > 0`.
- `src/rt/template_lexer_control.cpp:232-237` restores `__nift_loop_export` only under the same lexical `loop_depth > 0` condition.
- Separately compiled partials start with `loop_depth == 0` even when they inherit `loop` from a parent loop (`lower_fragment` propagates `loop_depth` only lexically: `src/rt/template_lexer_lower.cpp:216-217`; inherited `variables` are passed to `lower_for_control` but not consulted at line 193).
- The parent `insert_slot` scope restore (`src/ParserVmTemplateGraph.cpp:473-484`) restores metadata only after the whole partial returns, too late for statements after the partial's own loop.

Reasoning: Legacy treats a partial's top-level loop as nested in the inherited outer loop and restores the outer metadata after the loop. VM leaves the partial's last inner metadata in the shared `loop` slot for the rest of the partial. This produces silently wrong output with rc 0 in `require`/`1` mode.

Concrete repro (`/var/tmp/nift-v422-cert/repro_verify_fixes.py`, cases `partial-loop-restores-parent-loop`, `partial-before-inner-loop`, and `lazy-declares-loop-restore`):
- Template: `@for(x : ['a','b']){@input('parts/p.html')|$[loop.index]}@content`
- Partial `p.html`: `@for(y : ['c']){$[loop.index]:$[y]}AFTER:$[loop.index]`
- Legacy rc 0: `1:cAFTER:1|11:cAFTER:2|2body0`
- VM `NIFT_VM_TEMPLATES=1` rc 0: `1:cAFTER:1|11:cAFTER:1|2body0` (wrong `AFTER` on second outer iteration; also first iteration `AFTER` happens to be 1 by coincidence).
- Stronger case `partial-before-inner-loop` with partial `BEFORE:$[loop.index]@for(y : ['c','d']){$[loop.index]:$[y]}AFTER:$[loop.index]`:
  - Legacy: `BEFORE:11:c2:dAFTER:1BEFORE:21:c2:dAFTER:2body0`
  - VM: `BEFORE:11:c2:dAFTER:2BEFORE:21:c2:dAFTER:2body0`
- Same failure through a lazy `@if(true){@input(...)}` in parent loop (`lazy-declares-loop-restore`).

Fix direction: save/restore when an outer/inherited `loop` binding is visible, not only lexical `loop_depth > 0` (e.g., condition on `s.loop_depth > 0 || variables.count("loop")` in `lower_for_control`), and ensure save-slot names remain safely scoped per template/inheritance.

### 2. MEDIUM — Loop-shadow narrowing breaks same-template `@json` name reuse: VM runtime failure and broken `fallback`

Locations:
- `src/rt/template_lexer_control.cpp:180-181` changed shadow refusal from `variables.count(binding)` to `s.local_variables.count(binding)`.
- Same-template declarations are not added to `local_variables`: `@json(name, ...)` only inserts into `variables`/`out->template_variables` (`src/rt/template_lexer_control.cpp:264-276`); `$[name := ...]` likewise only updates `variables`/`template_variables` (`src/rt/template_lexer_lower.cpp:118-123`). Only loop bindings and `"loop"` are added to `local_variables` (`control.cpp:225-227`).

Reasoning: Before this commit, `@json(x, ...)` followed by `@for(x : ...)` was refused during preparation (so `fallback` could fall back). Now lowering succeeds, but compilation/execution fails at runtime with `cannot change binding type: x` after VM execution has begun, so both `require` and `fallback` fail. Legacy accepts and renders the loop.

Concrete repro (`/var/tmp/nift-v422-cert/repro_verify_fixes.py`, cases `shadow-json` and `json-then-loop-in-if`):
- Template: `@json(x, 'data/x.json')@for(x : ['a']){$[x]}@content` with `data/x.json = {"k":1}`
- Legacy rc 0 output: `abody0`
- VM `1` rc 1: `templates/template.html:1:29 cannot change binding type: x`
- VM `fallback` rc 1: same error, no fallback (`fallback=false`; stats showed execution had begun).
- Same failure when the loop is inside `@if(true){...}`.

Also note the intended partial-shadow case (`for-partial-shadow`: parent loop `item`, partial top-level loop `item`) now matches legacy (`ccbody0`) — that part of the fix works; the fix is over-narrow for same-template `@json` declarations. Fix direction: include same-template declared names in `local_variables` (or otherwise distinguish same-template declarations from inherited partial variables) and decide whether to support legacy shadowing or consistently admit-refuse before execution so `fallback` remains functional.

### 3. MEDIUM — Selected deferred `@content` refuses fallback after root execution for unadmitted content syntax

Locations:
- `src/ParserVmTemplateGraph.cpp:200-205` marks conditional/loop `@content` lazy (`slot_state = 6`, `lazy_content_slots_++`).
- `src/ParserVmTemplateGraph.cpp:380-389` resolves content at runtime and on `add()`/`prepare_nodes()` failure sets `failure.admission = false` and `slot_failed_ = true`.
- `src/ParserVmTemplate.cpp:144-146` permits fallback only when `statistics.executions == 0 && failure.admission`.

Reasoning: This is the same class as prior Finding 4, but newly introduced for selected `@content` by the deferred-content fix. Previously content slots were prepared eagerly before execution, so a selected conditional `@content` whose page body uses an unadmitted directive would fall back to legacy before `executions` incremented. Now the root VM executes to reach the selected branch and the admission refusal happens post-execution; `fallback` refuses and the build fails where legacy succeeds.

Concrete repro (`/var/tmp/nift-v422-cert/repro_verify_fixes.py`, cases `selected-lazy-content-script`, `selected-loop-content-script`):
- Template: `@if(true){@content}` (or `@for(x : ['a']){@content}`)
- Content `content/p0.html`: `@script { return 1 }`
- Legacy rc 0 output: `1`
- VM `1` rc 1: `content/p0.html:1:1 NIFT_VM_TEMPLATES refused: template-directive-unadmitted`
- VM `fallback` rc 1: same, with `vm_executions=1`, `fallback=false`.
- Note: unselected `@if(false){@content}OK` and zero-loop cases now pass (`repro_content_branch.py`), so the original Finding 3 repro is fixed; this is a new selected-content fallback regression.

Fix direction: either prepare selected-but-deferred content before execution when possible (defeating the unselected-branch fix), or explicitly decide/document that selected deferred content inherits the post-execution fallback-refusal policy and add regression coverage; at minimum update the release contract/tests for deferred `@content`, not only lazy `@input`.

### 4. LOW — Reserved assignment names still unguarded in the template lexer (prior Finding 6 residual)

Locations:
- `src/rt/template_lexer_lower.cpp:87-125` (assignment `$[name := expr]`): checks identifier/expression admission but never rejects reserved names (`loop`, `page`, metadata keys).
- `src/rt/template_lexer_control.cpp:180` now rejects `@for(loop ...)` via `binding == "loop"`, which is fixed; `@json(...)` already rejects `name == "loop"`/`"page"` at `control.cpp:264-265`.

Repro (`/var/tmp/nift-v422-cert/repro_verify_fixes.py`, cases `assign-loop`, `assign-page`, `assign-title`, `loop-then-assign-loop`):
- Template `$[loop := 'x']$[loop]@content`: legacy rc 1 (`declaration name is reserved: loop`); VM `1` and `fallback` rc 0 output `xbody0`.
- Template `$[page := 'x']$[page]@content`: legacy rc 1; VM rc 0 output `xbody0`.
- Template `$[title := 'x']$[title]@content`: legacy rc 1; VM rc 0 output `T0body0` (metadata rewrite also interacts).
- `@for(loop : ['a']){[$[loop]]}@content`: now both legacy and VM rc 1 (VM refuses `template-for-header-unadmitted`; legacy reports built-in metadata conflict — admission parity improved, diagnostic text still differs).

Status: prior Finding 6 partially resolved; reserved assignment names remain accepted by the VM where legacy rejects.

## Verification status of prior review findings

| Prior finding | Status at `a2fecca2` | Evidence |
|---|---|---|
| 1. HIGH — runtime lazy `@input` variable slots / `template_globals_` sizing + scope restore | **RESOLVED** | `sync_template_globals()` (`src/ParserVmTemplateGraph.cpp:329-332`) called after runtime `add()`/`prepare_nodes()` in `resolve_input_slot` (`:322`) and `resolve_content_slot` (`:391`); `execute()` clears and resyncs (`:588-589`); `insert_slot` restores only saved prefix and clears new tail (`:478-484`). `repro_lazy_global.py` cases now match legacy (`hibody0`, `YaYbbody0`, `a:1b:2body0`) with rc 0; nested lazy/static-partial loops also match. `v422_template_vm.py` passes 149 checks. |
| 2. HIGH — cross-partial `loop` metadata never populated | **ORIGINAL REPRO RESOLVED; new HIGH regression #1 above** | Loop export via `__nift_loop_export` alias (`src/rt/template.cpp:177-187`) and generated assignment (`template_lexer_control.cpp:218-221`); `repro_loop_names.py` `for-partial-loopmeta` and `repro_lazy_global.py` loop cases now match legacy (`1:a2:b` / `a:1b:2`). Fields `index/index0/first/last/length` and nested loops with partials match in focused tests. However partial-local loop restore after its own loop is still wrong (finding #1). |
| 3. HIGH — deferred `@content` in unselected branches / zero-trip loops | **ORIGINAL REPRO RESOLVED; new MEDIUM regression #3 above** | `prepare_slot` state 6 (`ParserVmTemplateGraph.cpp:200-205`), runtime `resolve_content_slot` (`:334-396`), insertion dispatch (`:448-453`), admission count `lazy_content_slots_` (`:432`). `repro_content_branch.py`: `false-self-content` and `false-loop-content-zero` now rc 0 outputs `OK` matching legacy; selected nested content fails both legacy/VM as before. But selected deferred content with unadmitted syntax breaks `fallback` (finding #3). |
| 4. MEDIUM — `fallback` refused for selected lazy `@input` child admission refusal | **RESOLVED BY EXPLICIT POLICY + REGRESSION TEST** | Behavior intentionally unchanged: `ParserVmTemplate.cpp:141-146` refuses retry after execution; documented in `docs/evidence/release-4.22.0/release-notes-4.22.0.md:39` (“fallback after VM execution has begun is refused to avoid duplicate host effects”); new test `tests/v422_template_vm.py:298-307` asserts nonzero and `fallback=false`; `repro_lazy_global.py` `lazy-selected-invalid-child` matches expected policy (VM/fallback rc 1, stats no fallback). Residual: same policy now also applies to selected deferred `@content` (finding #3), not covered by that test. |
| 5. LOW/MEDIUM — over-broad loop-shadow refusal | **ORIGINAL PARTIAL-SHADOW CASE RESOLVED; new MEDIUM regression #2 above** | `repro_loop_names.py` `for-partial-shadow` now legacy/VM/fallback all `ccbody0`; sequential reuse and nested same-template refusal preserved; `$[x :=]` then `@for(x)` matches legacy (`abody0`). New regression: `@json(x)` then `@for(x)` fails runtime/no-fallback (finding #2). |
| 6. LOW — reserved `loop` binding / reserved assignment names | **PARTIALLY RESOLVED** | `@for(loop...)` now explicitly refused (`template_lexer_control.cpp:180`); `$[loop := ...]`, `$[page := ...]`, `$[title := ...]` remain unguarded (`template_lexer_lower.cpp:87-125`) and VM succeeds where legacy rejects (finding #4). |
| 7. LOW — unknown `NIFT_VM_TEMPLATES` values silently disable VM | **UNCHANGED / not addressed** | `src/FeatureFlags.h:34-38` still enables only exact `1|require|fallback`; `ParserVmTemplate.cpp:126-130` agrees; typo modes still route legacy silently. Low-severity configuration risk remains. |
| 8. LOW — portability / thread-owned residuals | **UNCHANGED; POSIX check passes** | `tests/runtime2/tls_destructors.py --nift dev/nift` passes (“imports no __cxa_thread_atexit”); Windows coverage/skip and case-sensitive path identity unchanged. `compile_template` rollback still lacks exception guard around `compile_unit` (non-normal throw path), same residual as prior review; new rollback paths cover normal failure and variable-limit (`template.cpp:157-198`). |

## Focused test results (all with `TMPDIR=/var/tmp/nift-v422-cert`, `NIFT_BIN=/home/nick/Repositories/nift/v422-work/dev/nift`)

- `tests/v422_template_vm.py` — PASS (149 checks, up from 136; includes new lazy-vars, loop-partial-meta, partial-shadow, lazy-content, selected-refusal checks)
- `tests/v422_template_emission.py` — PASS (20 checks)
- `tests/v422_template_plan.py` — PASS
- `tests/v422_targeted_validation.py` — PASS (52 checks)
- `tests/v422_tracked_cache_compat.py` — PASS (17 checks)
- `tests/v422_tracking_overlay.py` — PASS (68 checks)
- `tests/runtime2/tls_destructors.py --nift dev/nift` — PASS
- `repro_lazy_global.py` — PASS/expected: lazy variable and loop partial cases match legacy; `lazy-selected-invalid-child` refuses VM/fallback as policy; conditional path cases match.
- `repro_loop_names.py` — PASS/expected except policy: `for-loop-name` fails both; `for-partial-shadow`, `for-partial-loopmeta`, sequential reuse match legacy; nested same-template refusal matches prior intentional VM limitation (fallback matches legacy).
- `repro_content_branch.py` — PASS: false branch/zero loop content now rc 0 `OK`; invalid selected cases fail both.
- `repro_cycle_depth.py` — PASS: cycle fails cleanly; depth 63/64 pass, 65 fails matching legacy.
- `repro_path_fallback.py` — PASS/expected: fallback snapshot/policy cases unchanged.
- `/var/tmp/nift-v422-cert/repro_verify_fixes.py` — new verification harness created under `/var/tmp` only; found regressions above (`partial-loop-restores-parent-loop`, `partial-before-inner-loop`, `lazy-declares-loop-restore`, `shadow-json`, `json-then-loop-in-if`, `selected-lazy-content-script`, `selected-loop-content-script`, reserved assignments).

## Other observations (pre-existing, not introduced by `a2fecca2`)

- `$[loop.index]` outside any loop (or in a partial inserted outside a loop) is refused by the VM lexer in `require` mode (`template-value-unadmitted`) while legacy emits a warning and the literal; `fallback` matches legacy. This is unchanged from the previous RC and was not among the dated findings.
- A template variable declared in page content (`@content$[z]` with content `$[z := 'Z']`) is still not visible to the static root template expression; legacy renders `Z`, VM `require` refuses and `fallback` matches. Pre-existing VM template/cache separation limitation.
- Nested same-template loop shadowing remains refused by VM while legacy renders it; prior review treated that refusal as intentional, and `fallback` still matches legacy.

## Recommended release action

1. Fix the inherited-`loop` save/restore condition in `template_lexer_control.cpp` and add cross-partial loop restoration regressions.
2. Decide the `@json`/same-template declaration vs `@for` shadow contract; at minimum restore `fallback` admission behavior and avoid runtime `cannot change binding type` failures on legacy-valid templates.
3. Cover selected deferred `@content` fallback refusal in the contract/tests (or resolve content before execution where safe).
4. Add reserved-name admission checks for `$[name := ...]` and retain the new `@for(loop...)` check.

---

# Addendum — Verification of commit `1835c348`

Worktree: `/home/nick/Repositories/nift/v422-work/dev`  
HEAD: `1835c3482d5d45ff58f9ced0d9d55714a71abdf7` (working tree clean; read-only verification, no repository files modified)  
Environment: `TMPDIR=/var/tmp/nift-v422-cert`, `NIFT_BIN=/home/nick/Repositories/nift/v422-work/dev/nift`; full `test-all` not run.

## Addendum verdict

**PASS for the template-VM findings in this review.** All four findings from the prior addendum are resolved as reported below; focused suites and repros pass with no new high/medium regression found. Two pre-existing/low policy residuals remain noted below.

## Resolution status of prior addendum findings

1. **HIGH — cross-partial loop metadata restoration: RESOLVED**
   - `src/rt/template_lexer_control.cpp:192-197,236` now computes `has_outer_loop = s.loop_depth > 0 || variables.count("loop")` and saves/restores `loop` whenever an inherited `loop` binding is visible; save-slot names include a source hash (`__nift_loop_save_<hash>_<depth>`).
   - `repro_verify_fixes.py`: `partial-loop-restores-parent-loop`, `loop-partial-after-own-loop`, `loop-metadata-fields-partial`, `nested-loop-with-partial`, `nested-loop-in-if-partial`, and `empty-partial-loop-preserves-parent-loop` now all byte-match legacy.
   - Additional verification cases: `lazy-declares-loop-restore` -> both `12AFTER:1L112AFTER:2L2body0`; `partial-before-inner-loop` -> both `BEFORE:11:c2:dAFTER:1BEFORE:21:c2:dAFTER:2body0`; nested-partial loop check matches legacy. New regression test `tests/v422_template_vm.py:277-278` (`partial-loop-restore`) passes.

2. **MEDIUM — `@json`/`@for` shadow pre-refusal/fallback: RESOLVED AS POLICY**
   - `@json` names are recorded in `local_variables` (`src/rt/template_lexer_control.cpp:281`) and template declarations likewise (`src/rt/template_lexer_lower.cpp:129`), so same-template declaration reuse is refused before execution.
   - `repro_verify_fixes.py` `shadow-json` and `json-then-loop-in-if`: VM `1` rc 1 with admission refusal (`vm_executions=0`); VM `fallback` rc 0 outputs `abody0` matching legacy.
   - Regression tests added at `tests/v422_template_vm.py:319-329` (`json-shadow` fallback outputs match and `vm_executions == 0`). Note: same-template `$[x := 1]@for(x...)` is now also pre-refused in `require` mode (`repro_loop_names.py` `for-partial-same-var`: legacy rc 0 `abody0`, VM rc 1, fallback rc 0 `abody0`), consistent with the new same-template pre-refusal policy and not a fallback regression.

3. **LOW — reserved assignment names: RESOLVED**
   - `src/rt/template_lexer_lower.cpp:105-108` rejects `page`, `loop`, `metadata_slot_key(name)`, and all `build-*` reserved names before lowering.
   - `repro_verify_fixes.py`: `assign-loop`, `assign-page`, `assign-title` now all legacy/VM/fallback rc 1 (previously VM rc 0); `loop-then-assign-loop` now fails; `assign-build-os` fails both. New test `tests/v422_template_vm.py:330-335` covers reserved `$[loop := ...]`.
   - `@for(loop...)` remains refused at `src/rt/template_lexer_control.cpp:180`; `repro_loop_names.py for-loop-name` fails both legacy/VM.

4. **MEDIUM — selected deferred `@content` policy docs/test: RESOLVED AS DOCUMENTED POST-EXECUTION POLICY**
   - Behavior is intentionally unchanged (`ParserVmTemplate.cpp:141-146`): selected `@if(true){@content}`/loop `@content` with unadmitted content syntax fails after VM execution begins and does not silently fallback; `repro_verify_fixes.py` `selected-lazy-content-script`/`selected-loop-content-script` remain VM `1` rc1 and fallback rc1 with `fallback=false`, `vm_executions=1`.
   - Regression tests added at `tests/v422_template_vm.py:309-318` (`lazy-content-refusal` fallback guarded/no silent fallback). Existing generic policy sentence `docs/evidence/release-4.22.0/release-notes-4.22.0.md:39` (“fallback after VM execution has begun is refused to avoid duplicate host effects”) covers it; no dedicated release-note sentence explicitly names deferred `@content` (documentation-only residual).

## Focused verification runs

- `tests/v422_template_vm.py` — PASS (157 checks; up from 149)
- `tests/v422_template_emission.py` — PASS (20 checks)
- `tests/v422_template_plan.py` — PASS
- `tests/v422_targeted_validation.py` — PASS (52 checks)
- `repro_verify_fixes.py` — PASS for all four resolved areas (loop restoration cases equal; shadow-json fallback equal; reserved assignments refuse; selected deferred content follows documented refusal policy)
- `repro_loop_names.py`, `repro_lazy_global.py`, `repro_content_branch.py`, `repro_cycle_depth.py`, `repro_path_fallback.py` — PASS/expected; only already-known policy refusals and pre-existing outside-loop/content-variable limitations remain.

## Remaining notes (not high/medium blockers)

- Same-template declaration reuse (`$[x := ...]@for(x...)`) is now pre-refused in `require` mode with legacy-matching `fallback`; this is a low policy tightening from `a2fecca2` (which had matched legacy in `require`) and matches the new same-template shadow refusal contract.
- Pre-existing residuals unchanged: `$[loop.index]` outside any loop and content-declared template variables are refused in `require` mode and match legacy via `fallback`.
- No new high/medium regression found in the `1835c348` template-VM changes.

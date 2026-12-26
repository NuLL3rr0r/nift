# Nift v4.22.0 release verification

Final pre-tag candidate commit: `fb45607e` (binary SHA-256 unchanged at
`75cc40ef...` across `cd2ca255`/`94a033d2`/`fb45607e`; `fb45607e` fixes only
cross-platform warning casts/void parameter and `94a033d2` pins Deep guards to
NRS runtime-2 `2eba2c7` while merging post-v4.21 main records). Baseline
released v4.21.0: `adce4c27` (annotated tag
`51c1ae1d108e765f7e4622263d8e318dabd32517`).

## Candidate and compatibility

- `Nift v4.22.0`, C++17/Make, legacy template renderer default.
- Opt-in additions: `NIFT_VM_TEMPLATES=1|require|fallback` and experimental
  `incremental-mode: "hybrid-exp"`; `nift track --batch <manifest|->`.
- V6 tracked metadata cache; genuine v4.21 V5 caches are accepted through the
  legacy checksum and source digest and upgraded once to V6 with a nonzero
  source hash, index and overlay support. v4.20 V2 upgrade remains supported.
- No public language, template syntax, filesystem or C ABI changes.

## Independent reviews

Two independent review tracks were run on the candidate and repeated after each
round of fixes; reports are in `docs/evidence/release-4.22.0/reviews/`.

- Tracking/cache review identified two blocking tracking defects, a real
  V5->V6 upgrade source-hash defect, valid-JSON extra-key mutation failure and
  read-lock behavior. All HIGH/MEDIUM items were fixed and independently
  re-verified; the follow-up non-simple-name and automation rollback finding was
  verified at `1835c348`, and the final `.nift` directory-lock change was
  independently verified at `cd2ca255` (project-state zero-mutation, read-only
  status, concurrent serialization and external LOCK_EX interlock).
- Template-VM review identified lazy-child variable sizing, cross-partial loop
  metadata, deferred `@content`, same-template shadow and reserved-name issues.
  Fixes were re-verified at `1835c348`; no unresolved HIGH/MEDIUM functional
  defects remain. Known residuals are the documented post-execution fallback
  refusal for selected lazy children, reserved-name pre-refusal parity, and
  unchanged Windows/POSIX cache-path portability limits.

## Local validation

Focused suites passed on the final source checkpoint (and re-run after fixes):

- `v422_template_vm.py` 157 checks; `v422_template_emission.py` 20;
  `v422_template_plan.py`; `v422_tracking_registry.py` 29;
  `v422_tracking_overlay.py` 68; `v422_targeted_validation.py` 52;
  `v422_tracked_cache_compat.py` 17; `hybrid_exp.py` 84.
- `v419_consolidated_metadata.py` 163; `v421_targeted_scaling.py` 62;
  `v421_delta_stress.py` 26 (1000 builds); `v421_targeted_modes.py` 57;
  `v421_portability.py` 30; `v417_compact_cache_hardening.py`.
- `python3 tools/rt-lint.py src/rt` and `--boundary` pass: 0 problems, 845 files.
- GCC and Clang warning gates: PASS (zero first-party warnings).
- Terminal `thread_local` / `__cxa_thread_atexit` TLS check: clean.
- NRS runtime-2 `2eba2c7` passed 95/95 contract modules with the final
  candidate binary (`NIFT_VM=0`, TMPDIR `/var/tmp/nift-v422-cert`); the added
  `contract/v422_batch_tracking_smoke.sh` passed. PRS `1da43659` passed 12/12
  modules against the final candidate (`NIFT_EXPECT_VERSION=4.22.0`); the
  hosted release pipeline independently rechecks the clean-source ecosystem.
- Full `make -j2 test-all` with `TMPDIR=/var/tmp/nift-v422-cert`,
  `NIFT_DEFER_LOAD_SENSITIVE=1`, `GOFLAGS=-buildvcs=false`: **PASS
  (rc=0; 7,935 PASS/SUITE-END markers; no make failures)**, including
  `test-runtime2-certification-guard` after registering the new Windows skip
  phrase. The executable built from final `fb45607e` is byte-identical
  (`75cc40ef...`) to the tested executable.
- Focused ASan/UBSan (`.build/nift-sanitize`, `detect_leaks=0`,
  `halt_on_error=1`): `v422_template_vm.py` 157, `v422_tracking_overlay.py`
  68, `v422_targeted_validation.py` 52, `v422_tracked_cache_compat.py` 17,
  `v422_tracking_registry.py` 29 and `v422_template_emission.py` 20 PASS
  (rebuilt and rerun after the final .nift directory-lock change).
- `make test-version-consistency`: PASS (standard, tag-mode, release-guard
  self-test). GCC and Clang `make test-warnings`: PASS.
- Release certification runner `scripts/release_certify.py` required list
  expanded with all seven v4.22 suites and run at the final checkpoint:
  PASS (37/37 suites; `release-cert-summary.json`).

## Linode final-candidate measurements

Dedicated Linode `114851960` (Sydney, g6-standard-6), final binary
SHA-256 `75cc40eff01de50e73e8717c4a6832d718be72adf5049c2fba69b43e845e792d`.
Raw JSON, logs, scripts and binary hashes are in
`docs/evidence/release-4.22.0/linode/` (`first_pass_ab_final_results.json`,
`global_scale_results.json`, logs and `binaries.sha256`).

Controlled 2M-page first-pass A/B (fresh hardlinked copy of the preserved
pristine corpus; all built counts reported 0 for incrementals):

| Step | v4.21.0 | v4.22.0 |
|---|---:|---:|
| full build | 533.6 s | 513.5 s |
| first incremental after full | 13.81 s | **10.53 s** |
| second (2.5 s later) | 5.18 s | **3.34 s** |
| settled (30 s later) | 5.57 s | **3.25 s** |

Clean global scale (median of three no-ops; paired same-node runs):

| Scale/workload | v4.21.0 | v4.22.0 |
|---|---:|---:|
| 100k full build | 18.20 s | 18.31 s |
| 100k first incremental | 256 ms | 212 ms |
| 100k settled no-op | 230 ms | **154 ms** |
| 100k status | 247 ms | **154 ms** |
| 100k one dirty page | 382 ms | **245 ms** |
| 100k ten dirty pages | 389 ms | **252 ms** |
| 100k targeted rebuild | 14 ms | **6 ms** |
| 1M full build | 238.9 s | 269.5 s |
| 1M first incremental | 6.36 s | **4.26 s** |
| 1M settled no-op | 2.45 s | **1.43 s** |
| 1M status | 2.44 s | **1.59 s** |
| 1M one dirty page | 4.10 s | **3.11 s** |
| 1M ten dirty pages | 4.23 s | **2.85 s** |
| 1M targeted rebuild | 50 ms | **9 ms** |

The final 1M full-build pair is a single-sample outlier (+13%) while the clean
round-5 controlled run was at parity (225.2 s vs 230.5 s, +2.3%); incremental
no-op/dirty/status steps were all substantially faster in the same final run.
Full raw samples are retained; no figures were averaged across nodes or
different binaries.

## Website publication preparation

- `nift-dev.github.io` generated `public/main` commit `a40fbe5`, authoritative
  source `stage` commit `cff22ac` (generated committed before source), built
  with the exact candidate `Nift v4.22.0` (`110 files built successfully`).
- Checks passed: transformation routes/metadata/20,247 local references,
  agent-readiness (101 sitemap URLs), canonical display, script extension,
  syntax highlight and about-example check. Optional Playwright
  `check_about_render.py` could not run (dependency absent in this environment).
- The `install` file is byte-identical to `public/install`; no installer change
  occurred since v4.21.0 (pre-tag public-installer rehearsal covers the live
  byte comparison). Website push follows the release publication sequence.

## Deferred/non-core scope

- The eight-suite `lab.nift.dev` competitive benchmark matrix remains the
  certified v4.19.0 series. No v4.22 competitor campaign was rerun in this core
  release window, so existing canonical URLs/data were left intact rather than
  mixing versions or fabricating refreshed figures. Nift v4.22 core
  measurements are recorded separately in this release evidence and the v4.21
  secondary suite is retained as historical evidence.
- Full-scale museum migration validation remains owned by the Smithsonian/NHM
  campaigns; core correctness was validated through the controlled synthetic
  and template-matrix fixtures and the external NRS/PRS contracts.

## Hosted exact-commit certification

Exact candidate commit `fb45607e4e402bb405615f393f30b00a02fb6f27` (tag
`v4.22.0` object `82a30bb34a7873063f24adfdeca061bfe9a7ff97` targets this
commit on `main`).

Release artifacts rehearsal 4.22.0: PASS — run 51983160051 — candidate SHA fb45607e4e402bb405615f393f30b00a02fb6f27

`scripts/check_release_certification.py --commit fb45607e... --require-rehearsal`
reported all required workflows plus rehearsal green on the exact commit.

| Required workflow | Run | Result |
|---|---:|---|
| Process hardening contracts | 51959080754 | success |
| Init targets | 51959023571 | success |
| Performance regression guards | 51959023589 | success |
| Hosted certification diagnostic | 51959023570 | success |
| Gate 6B bytes value semantics | 51959023578 | success (retried after macOS runner capacity cancellation) |
| Checkpoint 10 cross-platform equivalence | 51959023618 | success (retried after macOS runner capacity cancellation) |
| Stage-1B identity native certification | 51959023523 | success |
| Gate 6A-R vendored libffi | 51959084325 | success (after cross-platform warning fix) |
| v4.4/v4.5 cross-platform | 51959023549 | success |
| packaging matrix (build-only, non-publishing) | 51959023582 | success |
| Test integrity guards | 51959023564 | success (retried macOS aggregate after capacity cancellation; clean Linux test-all + load-sensitive + boundaries passed) |
| FreeBSD | 51959023566 | success after retry (first attempt hit pre-existing host_deps FreeBSD stress flake; local `--stress-only` and rerun passed) |
| Homebrew | 51959094993 | success (candidate source_commit; mac arm64 acquired after retry) |
| Snap | 51959087796 | success (non-publishing) |
| Deep guards | 51959091638 | success (NRS runtime-2 `2eba2c7` 95/95; package ecosystem 12/12; parser fuzz/lifecycle/watch/incremental gates) |
| Release artifacts rehearsal | 51983160051 | success |
| Release artifacts tag workflow | 51985943222 | success (publish + all public installer smokes) |

## Publication verification

- GitHub release: <https://github.com/nift-dev/nift/releases/tag/v4.22.0>;
  annotated tag `v4.22.0` object
  `82a30bb34a7873063f24adfdeca061bfe9a7ff97` targets
  `fb45607e4e402bb405615f393f30b00a02fb6f27` on `main`.
- Release workflow `51985943222` published five assets; downloads verified with
  published `SHA256SUMS`:
  - `5b64df15db4c0ba75e2159349fb581966c45512a4269b7f85fb9d371146c0968` `nift-4.22.0-linux-x86_64.tar.gz`
  - `92f873411e7b72632fceb33cc1bb8a769eccffe095568af2bc8c99b53c73e81b` `nift-4.22.0-macos-arm64.tar.gz`
  - `b9a6abd995cbe0e4260f4e36e798ff6f93d8ce8b4f4db9b1dd426a454cfe150f` `nift-4.22.0-macos-x86_64.tar.gz`
  - `47a49d9f5b7a5bf210ddb1dcf53e11748f144ca21be56e5cc25805dec112a2b8` `nift-4.22.0-windows-x86_64.zip`
  - `5b64df...` Linux archive extracts to `nift`, `README.md`, `LICENSE`,
    `THIRD_PARTY_NOTICES.md`; `nift version` reports `Nift v4.22.0`;
    `nift about`/`nift commands` work; `nift help` and unknown commands return
    nonzero with the `nift commands` diagnostic expected by policy.
- Website generated `public/main` `a40fbe5` and source `stage` `cff22ac` were
  pushed in that order; live <https://nift.dev/docs/installing> and
  `/docs/changelog` contain `v4.22.0`; live `/install` SHA-256
  `a98bdf72c2c5bd3aed0181f16e0361220b15cf02a2b96d183d98702be6d90708` matches
  repository `install` and `public/install`.
- Chocolatey: workflow `51988632143` validated `version=4.22.0`, built
  `nift.4.22.0.nupkg` (downloaded SHA-256
  `1395fc12b1a90bdd8518bddfd63cddbdb82b8558e72c328c3b35fc06be8adf7c`) and
  reported `nift.4.22.0.nupkg was pushed successfully to
  https://push.chocolatey.org/`. Public package page
  <https://community.chocolatey.org/packages/nift/4.22.0> returned HTTP 200;
  submission status is pending automated review, not yet approved.
- Linode dedicated instance `114851960` was deleted after evidence extraction.


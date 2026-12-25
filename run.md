2026-12-25T10:01:55-07:00  issue #2565  run 20261225T100155  dry_run=false
2026-12-25T10:01:58-07:00  branch: feat/2565-rewrite-embedded-value-objects-and-assoc
2026-12-25T10:01:59-07:00  fresh: new branch feat/2565-rewrite-embedded-value-objects-and-assoc off origin/main
2026-12-25T10:01:59-07:00  plan: claude-opus-5-6
#2565 is **eligible**, tier **hard** (Opus). It has no open decision and no blocking issue.

**Oracle:**
- `uv run pytest tests/upgrade tests/cli/test_upgrade_rewrite.py tests/cli/test_upgrade.py --sqlite` passes, with one test per acceptance criterion.
- `uv run protean test` passes.
- The diff leaves `src/protean/fields`, `src/protean/core` and the two test files the issue names unchanged.

The plan records eight assumptions for cases the issue does not cover. Most of them leave a form unchanged and report it. For example, two child lists that share one link are left, because the new form raises on them.

Plan: `/Users/subhashb/wspace/harness/runs/2565/20261225T100155/plan.md`
2026-12-25T10:05:02-07:00  tier=hard -> code model=claude-opus-5-6
2026-12-25T10:05:02-07:00  code: claude-opus-5-6
`protean upgrade` now rewrites `ValueObject`, `HasMany`, `HasOne` and `Reference` fields as annotations. The change is committed on `feat/2565-rewrite-embedded-value-objects-and-assoc` and is not pushed.

- **Stored links:** the command writes `via=` when the stored link name differs from `<parent>_id`. In the SQLite test, rows stored by the old classes load complete through the rewritten ones, for parents keyed by `isbn` and by `id`.
- **Parent and child lines:** a parent field and its child's link lines change together, or all stay with a finding that names the blocking line. When you run the command on one file of a pair, the pair loads only after you run it on the other file too.
- **References:** a `Reference` to another aggregate becomes a plain identifier field and gives a `REFERENCE_ATTRIBUTE_REMOVED` finding. Code that reads the old attribute, such as `order.buyer`, needs a change by hand.
- **Options that now take effect:** `main` ignored `validators`, `frozen` and `init` on both associations, and `min_length` and `max_length` on `HasMany`. The rewrite keeps them and the new field applies them. The reference page says so.
- **Migration guide:** it linked this issue for rewriting uses such as `order.shipping_address_city`. The issue covers only the declarations, so the guide now says to change those uses by hand.

**Tests:** the upgrade and CLI upgrade tests, ruff, mypy, the complexity check and the strict docs build pass. Against the old source, 159 of the 160 new tests fail; the other one guards against deleting too much. I did not run the full suite or the tests that need PostgreSQL.

**Known gap:** two `Reference` fields in one class with the same `referenced_as` would both take that name, and nothing checks for it. The implementation report lists this with the assumptions.

Done: committed the `protean upgrade` rewrite of value objects, associations and references, with tests, docs and `changes/2565.added.md` (#2565).
2026-12-25T10:38:47-07:00  quality (driver-run, the core tests the changes since the last gate can affect, with core and the adapter legs the diff touches once before the PR)
2026-12-25T10:45:35-07:00  quality: FAIL
2026-12-25T10:45:36-07:00  quality=FAIL -> fix 1/2
I fixed the three failing tests and corrected every claim the doc-claim check cited, in one commit. The final docs text still needs the gate's own check. My one allowed run cited 6 claims, and I corrected those by hand afterwards.

- **A bug behind one doc claim:** in a module with a `@shop.value_object` class and an unused `ValueObject` field import, the rewrite kept that import after the new base import. The field then took the base's name. `class_form.py` now removes the import, and the new test for it fails without the fix.
- **Adapter manifest:** `tests/adapters.toml` now lists `test_association_pass.py` under `sqlite`.
- **Code in strings:** the association test modules are now `.py` files in `tests/support/upgrade_trees/association_cases/`. I added no exemption.
- **Docs:** the table cells in `upgrade.md` use the pipe entity. I corrected the other cited claims in `upgrade.md`, the changelog line, docstrings and comments.

The upgrade tests (SQLite included) and the three tests that failed the gate pass, and 5 PostgreSQL tests were skipped. Ruff, mypy on `upgrade_rewrite` and the strict docs build pass. I did not run the full suite. The implementation report has a dated section for this pass.

Done: committed the quality-gate fixes for #2565, including the removal of an unused `ValueObject` field import in `protean upgrade`.
2026-12-25T11:01:58-07:00  quality after fix 1: FAIL
2026-12-25T11:01:58-07:00  quality=FAIL -> fix 2/2
Both claims in `q-docclaim.log` are corrected and committed as `a34e2b727`. The tests I ran, ruff, mypy on `upgrade_rewrite` and the strict docs build passed. I left the full suite to the quality gate.

**The two gate claims, both in `docs/reference/cli/upgrade.md`:**
- The rule about a `Reference` to a class that is not an aggregate now excludes a child entity's `Reference` to its parent.
- The `Index` rule now covers only a `Reference` to another aggregate.

**Five more claims:** I ran the doc-claim check after those two edits, and it cited five other claims. I corrected these too:
- The two `Reference` table rows now say the annotation is the type of the target's identifier.
- `upgrade.md` and two docstrings in `classes.py` now say the search for a quoted class name reads only top-level class statements.

**Not confirmed by the check:** I did not rerun it after those five edits, because the stage allows one run per pass. A run of `protean upgrade` on a sample project matched the new text for identifier types, nested classes and indexes.

No code behaviour changed, so I added no test. The implementation report has a section for this pass.

Done: Corrected seven documentation claims about `protean upgrade` for #2565 in `docs/reference/cli/upgrade.md` and `src/protean/upgrade_rewrite/classes.py`.
2026-12-25T11:11:43-07:00  quality after fix 2: FAIL
2026-12-25T11:11:43-07:00  only the doc-claim check still fails (4 finding(s)) -> opening the PR with them listed for review
2026-12-25T11:11:43-07:00  adversarial-review: claude-opus-5-6 (single pass)
The verdict on #2565 is **FINDINGS_REMAIN**: 4 high, 10 medium and 7 low findings. The branch is unchanged at `a34e2b727`.

## High findings
I reproduced each one by running the old form, the command and the new form.

1. **Lost link name:** when the pass does not recognise how the parent's identifier is written (`code = CODE`, or a re-exported `String`), it assumes `id`. The child column moves from `order_code` to `order_id` with no `via`. With the re-export, the run reports 0 forms left and exits 0. One review agent then loaded 0 of 1 stored children on SQLite with no error, after adding the missing column.
2. **Star-imported base:** `from bases import *` with `class Order(Keyed)` gives the same wrong link name.
3. **Index on a subclass:** a `Reference` on an abstract base is rewritten although a subclass indexes it. The run exits 0, and `domain.init()` then raises.
4. **Crash:** `Reference(Cust, referenced_as='cust-ref')` ends the whole run with a traceback, and no file is rewritten.

## Checks
| Check | Result |
|---|---|
| Revert-test | FAIL: 160 of 162 new tests went red |
| Named invariants | 9 of 15 held |
| Decision coverage | 4 rulings have no test |
| Exception paths | 1 of 1 raises as expected |

The two tests that stayed green need no change. Each one was the only test to fail when I broke the behaviour it guards.

## For the fix stage
- **Quoted names:** finding 8 touches a recorded decision. The issue says a quoted name follows its import, but `main` looks it up in the domain registry. The two differ when the import has an alias, and leaving that site unchanged satisfies both.
- **Agent-only evidence:** findings marked "Panel" were run by one review agent, and I did not repeat them.
- **Not run:** PostgreSQL, a replay of stored fact events, and the full test suite.

Done: Wrote the adversarial review for #2565 with verdict FINDINGS_REMAIN, in `/Users/subhashb/wspace/harness/runs/2565/20261225T100155/adversarial-review.md`.
2026-12-25T11:34:57-07:00  adversarial-review: FINDINGS_REMAIN
2026-12-25T11:34:57-07:00  adversarial-review findings -> one fix pass, then re-verify quality (no re-review)
Findings 1 to 20 of the adversarial review are fixed and committed, and finding 21 needed no change. The last doc claim is also settled, but I have not rerun the doc-claim check since fixing it.

- **Associations:** `protean upgrade` now leaves an association unchanged when the source does not settle its stored link. `upgrade.md` lists these cases.
- **Last doc claim:** the check cited the identity type of an `Identifier`. The framework refuses `identity_type` on `Identifier`, so the page was right. The code now reads `identity_type` and `increment` on `Auto` only, with a new test case.

**Checks**
- The upgrade and adapter manifest tests gave 1212 passed and 5 skipped. The skipped tests need PostgreSQL.
- Ruff, mypy on `upgrade_rewrite` and complexipy passed on the final code.
- The strict docs build and the tests that read the docs passed before the last code edit. No page has changed since.
- I did not run the full test suite, which the quality gate runs next.

**Weak spots**
- One of the 16 deliberate breaks I made in the new code was not caught by a test. I corrected that test but did not rerun that break.
- `protean upgrade --check` on this repo's `tests` and `docs_src` folders took about five minutes. On a sample of the tests, the old and new code took about the same time.

The report section for this pass is in `implementation-report.md`, with the assumptions I made.

Done: fixed the review findings and the last doc claim for #2565 in commits `16dba01a5` and `32d503bb0`, not pushed.
2026-12-25T12:04:27-07:00  quality after adversarial-review fix: FAIL
Rebasing (1/5)Rebasing (2/5)Rebasing (3/5)Rebasing (4/5)Rebasing (5/5)Successfully rebased and updated refs/heads/feat/2565-rewrite-embedded-value-objects-and-assoc.
2026-12-25T12:04:28-07:00  main moved since the branch was cut: rebased onto origin/main, no gate before the fix (the run before the PR tests the rebased code)
2026-12-25T12:04:28-07:00  quality FAIL after adversarial review fix -> one more targeted fix
The three doc claims that failed the quality gate are fixed and committed. The doc-claim check then found a fourth, which I also fixed. The tool allows one run per pass, so it has not checked that last fix.

- **Hidden names (two claims):** `protean upgrade` could name a new field `datetime`, which hid the module from later annotations in the class. It now leaves a `Reference` unchanged when its new field name matches one of these:
  - a name the new statements can use, such as `datetime`, `decimal` or `Any`
  - a name the module imports
  - a name another statement of the class body reads
- **Type of an `Identifier` (one claim):** an earlier commit had already fixed the code, and the gate was repeating the old finding. I clarified the table in `upgrade.md` and added a missing row for annotated identifiers.
- **Default of a `ValueObject` (the new claim):** `upgrade.md` said Protean 0.18 ignored it. Running both versions showed a different change:
  - Protean 0.18 used the default when `None` was passed or assigned.
  - The new field uses it when the argument is omitted.

**Checks**
- The upgrade tests gave 1093 passed and 5 skipped, and the skipped tests need PostgreSQL.
- Seven of the nine new test cases fail on the old source. The other two cover behaviour that was already right.
- The docs tests, strict docs build, ruff, mypy and complexipy passed.
- I did not run the full test suite, which the quality gate runs next.

**Weak spot:** the command reports no finding on a line where the `ValueObject` default changes. Only `upgrade.md` describes it.

Done: fixed the doc-claim findings for #2565 in commits `ccbc927b5` and `8c945e9f8`, not pushed.
2026-12-25T12:24:12-07:00  quality after 2nd fix: FAIL
2026-12-25T12:24:12-07:00  only the doc-claim check still fails (4 finding(s)) -> opening the PR with them listed for review
2026-12-25T12:24:12-07:00  selected suite: core, then the adapter legs the diff touches under the lock
2026-12-25T12:36:11-07:00  quality after the selected suite: FAIL
2026-12-25T12:36:11-07:00  quality=FAIL -> fix 1/2 (rerun)
The four doc-claim findings for #2565 are fixed. **The full suite will still fail on this machine**, because the SQL Server tests cannot connect.

**What needs you**
- The SQL Server ODBC driver cannot load OpenSSL here. A direct `pyodbc` connection with no Protean code fails the same way, so nothing on this branch can fix it.
- The likely cause is Homebrew's default `openssl` link, which points to 4.1.1. The driver asks for 1.0, 1.1 or 3.0, and 3.5.10 is also installed. I did not test that or change anything on the machine.

**What changed**
- **Docs:** I corrected four rules in `docs/reference/cli/upgrade.md`, and each now matches what the command does on sample modules.
- **Code bug:** the doc-claim check then cited three more claims, all from one bug. `protean upgrade` rewrote a `Reference` that an `Index` names only in `include=` or `where=`, so the index named a field that no longer existed. The command now leaves that `Reference` and reports it. It does the same when it cannot read which field an index names.

**Checks**
- The upgrade tests, the docs tests (except the one that runs every docs example), mypy, ruff, the complexity check and the strict docs build passed. Five tests that need PostgreSQL were skipped.
- The 10 new "must be left" test cases fail on the old code.
- I did not run the full suite.
- The doc-claim check allows one run per pass, so the quality gate will be the first to check the final text.

**Unexplained failure:** `test_a_change_during_the_run_leaves_no_maps` in `tests/test_test_map.py` failed once in the gate. It passed in all five of my runs, and this branch does not touch it.

Done: fixed the doc-claim findings and the `Index` bug for #2565 in commits `024b03c4f` and `f692444cb`, not pushed.
2026-12-25T13:01:03-07:00  quality after fix 1: FAIL
2026-12-25T13:01:03-07:00  quality=FAIL -> fix 2/2 (rerun)
The doc-claim finding for #2565 is fixed. **The quality gate's full suite will still fail on this machine**, because the SQL Server driver cannot load OpenSSL.

**What needs you**
- Homebrew's default `openssl` link points to 4.1.1, and the driver accepts only 1.0, 1.1 or 3.0. Make OpenSSL 3 available to the driver on this machine.
- I confirmed the cause by setting `DYLD_LIBRARY_PATH=/opt/homebrew/opt/openssl@3/lib` for single test processes. I changed nothing on the machine.
- With that setting, these SQL Server tests pass on this branch:
  - the conformance suite (685 passed, 19 skipped)
  - the SQL Server adapter tests (34 passed)
  - the docs example test for SQL Server
- I did not rerun the failed SQL Server tests outside those three groups.

**What changed**
- **Gate finding:** a code comment said the new form of a `ValueObject` takes `identifier`. It now says that a true `identifier` leaves the call unchanged. `upgrade.md` states the same rule for `ValueObject` and `Reference`, and I added a test case for `Reference`.
- **New findings:** the doc-claim check then cited four other sentences, two in `upgrade.md` and two in docstrings. I corrected all four. The command's behaviour did not change in this pass.

**Checks**
- The upgrade tests gave 1107 passed and 5 skipped.
- The docs tests gave 3465 passed and 114 skipped.
- Ruff, mypy on the upgrade code and the strict docs build passed.
- I ran the doc-claim check once, before correcting those four sentences, so the quality gate will be the first to check the final text.
- I did not run the full suite.

Done: fixed the doc-claim findings for #2565 in commits `f21161dac` and `4aa25e952`, not pushed, and confirmed the OpenSSL cause of the SQL Server failures.
2026-12-25T13:27:13-07:00  quality after fix 2: FAIL
2026-12-25T13:27:13-07:00  PARK: quality still FAIL after the selected suite and 2 fixes: the test suite
2026-12-25T13:27:14-07:00  moved #2565 to Needs Decision

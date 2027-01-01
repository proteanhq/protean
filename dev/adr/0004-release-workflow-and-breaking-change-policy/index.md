# ADR: Release Workflow and Breaking Change Policy

**Status:** Accepted

> Amended December 2026, see the amendments on patch releases in [Section 6](#6-pre-10-vs-post-10) and in Tier 2, the silent correctness bug exception, Hotfix Release, the SQLAlchemy precedent and "What hardens at 1.0".

**Date:** 2026-03-11

**Last updated:** 2026-12-22 (before 1.0, a patch release may carry a defect fix that changes documented behavior)

**Author:** Subhash Bhushan

**Applies to:** Protean Framework

**Supersedes:** None

______________________________________________________________________

## Context

Protean now has enough features and enough complexity that it is close to ready for production use. Development velocity has increased significantly with LLM-assisted workflows, compressing what used to be weeks of work into days. However, the release process has not kept pace. Releases are treated as heavyweight, batched events tied to epic completion, and are frequently blocked by open-ended validation from early adopters.

The specific friction that prompted this decision: Release R1 was feature-complete but remained unshipped while waiting for developers to validate against their existing codebases. Meanwhile, R2 development was implicitly blocked on shipping R1. That block created unnecessary coupling between development and release activities.

Additionally, there is no systematic approach to handling breaking changes. Releases are held back partly because Protean has no mechanism to communicate and manage API incompatibilities, so human validation substitutes for the missing system.

## Decision

We adopt a **release calendar** with a **tiered breaking change policy** and **theme-based roadmap planning**, as described below.

______________________________________________________________________

## 1. Release Philosophy

### Core Principles

Releases are cheap and decoupled from epic completion. Each minor has a target date. Work that is not ready when its release candidate is cut moves to the next minor, and no release waits for an epic to finish.

Version numbers are coordination signals, not milestones. A minor version (0.15 → 0.16) marks a scheduled release. A patch version (0.15.0 → 0.15.1) marks a set of fixes to the latest minor line.

Development and stabilization run in parallel. Completing an epic and shipping a release are independent activities. Work on the next set of features begins immediately, without waiting for the current release to go through validation.

### Release Cadence

Each minor has a target date in the first week of a quarter: January, April, July or October. The work for a minor is planned against that date and trimmed as it nears. The target is a plan. The maintainer moves it when the release needs more time, for example when a release candidate finds a problem. The milestone and the release notes carry the current target, so users can plan their upgrades.

Patch releases are cut between minors, from the `release/0.X.x` branch of the latest minor. Only the latest minor line receives patches. The last patch on a line is cut before the next minor, and fixes still open at that cut move to the next minor's milestone.

### Release Candidates

Each minor ships at least one release candidate.

1. When the milestone's work is done, `release/0.X.x` branches from `main`, and `0.X.0rc1` is published from the branch. `main` keeps taking work for the next minor.
1. The branch takes only fixes, through the backport label.
1. Protean's downstream projects run their test suites against the candidate.
1. A fix for a problem the candidate found ships in the next candidate.
1. The final release ships from the branch no sooner than two weeks after the last candidate.

`pip` installs a release candidate only on request, with `pip install --pre protean` or a pinned `protean==0.X.0rc1`.

**Rationale:** 0.16.0 shipped without a candidate. 0.16.1 followed a day later to restore two testing helpers that 0.16.0 had removed with no deprecation, which broke downstream test suites at import. A downstream suite run against a candidate catches that kind of break before users see it. CPython, Django and SQLAlchemy each publish a pre-release before a feature release.

An earlier version of this ADR dropped release candidates, because the candidate window held up `main` and brought no outside feedback. The release branch keeps `main` moving. Protean's own downstream suites give feedback that does not depend on outside users installing a pre-release.

______________________________________________________________________

## 2. Breaking Change Taxonomy

Not all breaking changes carry the same risk or require the same mitigation. We classify them into three tiers, each with a distinct handling strategy.

### Tier 1: Surface-Level Breaks

**What they are:** Renamed classes, moved imports, changed method signatures, removed configuration keys. These produce immediate and obvious errors (`ImportError`, `TypeError`) on startup.

**Detection:** Loud. Users discover them instantly.

**Mitigation: Deprecation warnings.**

Introduce the new API alongside the old. The old API emits a `DeprecationWarning` with a specific removal version. The deprecated path delegates to the new implementation.

Do not hand-roll `warnings.warn(...)`: use the reusable mechanism in `protean._deprecation`, so every deprecation cites a removal version in the same format and emits a per-version warning class (`RemovedInProtean020Warning`, etc.) that downstream projects can filter precisely.

```
from protean._deprecation import deprecated, warn_deprecated

# A whole callable that is going away — warns on every call, then delegates:
@deprecated(removal="0.17.0", alternative="Use new_method() instead.")
def old_method(self):
    return self.new_method()

# A single deprecated branch inside a still-supported function:
def run(self, debug=False):
    if debug:
        warn_deprecated("debug=True", removal="0.17.0", alternative="Use log_level.")
```

Each removal version maps internally to a `RemovedInProteanXXWarning` subclass of the public `protean.exceptions.ProteanDeprecationWarning` (itself a `DeprecationWarning`). The `@deprecated` decorator validates the version eagerly, so a typo fails at import. The inline `warn_deprecated` helper, by contrast, never raises on the live deprecated path: for an unregistered version it falls back to the base `ProteanDeprecationWarning`, so a consumer's program keeps running. When you promote the `ProteanDeprecationWarning` category to an error in CI (see the guidance below), every Protean deprecation your tests trigger raises an error. Filter by that category and not by module, because a decorated helper attributes its warning to the *caller's* module.

**Survival window:** A deprecated Stable name keeps working, with a warning, for at least two minor releases. A name deprecated in 0.N is removed in 0.N+2 at the earliest. Each deprecation declares its removal version in the `removal=` argument, and the same argument selects its warning class. The registry in `protean._deprecation` records the release that deprecated each name, and it refuses at import a removal version less than two minors later.

Two minors is the floor. A name that many users touch, such as a decorator option in every user's domain file, gets a later removal version. Each migration guide lists what its release removes.

The window applies to Stable names. A Provisional name may change in a minor release with a changelog notice, and an Internal name may change in any release. `docs/reference/stable-surface.md` defines the tiers.

### Tier 2: Behavioral Breaks

**What they are:** A method still exists with the same signature but does something different. For example, a repository method that previously returned `None` for missing entities now raises an exception, event handlers run in a different order, or validation rules are enforced at a different lifecycle point.

**Detection:** Silent. The user's code runs without errors but produces incorrect results. This is the most dangerous category.

**Mitigation: Explicit opt-in flags with eventual default flip.**

Introduce the new behavior behind a configuration flag. The old behavior remains the default.

```
class MyAggregate(BaseAggregate):
    class Meta:
        strict_validation = True  # New behavior, opt-in in v0.15
```

**Transition sequence:**

1. **Opt-in**: New behavior is available behind the flag. The default preserves the old behavior.
1. **Warn**: If the flag is not set explicitly, emit a warning naming the version the default changes in: "The default for `strict_validation` will change to `True` in v0.N+2. Set it explicitly to suppress this warning."
1. **Flip**: Change the default. Users who set the flag explicitly are unaffected.

Each step is a separate release, so a user who sets the flag when warned is never surprised. The maintainer picks the number of releases between the steps by judging how widely users rely on the behavior. No fixed number applies. Before 1.0, a minor release may change documented behavior without this sequence, as Section 6 states.

*Amended (December 2026, #2993): before 1.0, a patch release may also carry a defect fix that changes documented behavior without this sequence, as Section 6 states. The "3-version transition" in the two exceptions below means this three-step sequence, with no fixed number of releases between the steps.*

### Tier 3: Structural Breaks

**What they are:** Changes to persistence formats, event schemas, serialization conventions, or configuration structures that affect stored data or deployed infrastructure. For a framework with an event store, this is the highest-consequence category.

**Detection:** Varies, may be loud (deserialization errors) or silent (data read incorrectly under a new schema).

**Mitigation: Versioned schemas and documented migration paths.**

For any change that affects how data is persisted or read:

1. Version the internal schema or format explicitly.
1. Document the exact migration steps in the release's upgrade notes.
1. Where feasible, provide a migration script or CLI command.

In the short term (pre-1.0), a clear "Upgrade Notes" section in each release is sufficient. Post-1.0, invest in automated migration tooling analogous to Django's `manage.py migrate` or Alembic.

### Summary Table

| Tier       | Example                                   | Detection                 | Mitigation                                      | Before removal                       |
| ---------- | ----------------------------------------- | ------------------------- | ----------------------------------------------- | ------------------------------------ |
| Surface    | Renamed class, moved import               | Immediate error           | `DeprecationWarning` naming the removal version | At least two minor releases          |
| Behavioral | Changed return value, reordered execution | Silent incorrect behavior | Opt-in flag → warning → default flip            | At least one warned release per step |
| Structural | Event schema change, config format change | Varies                    | Versioned schema + migration docs               | Case-by-case                         |

### Exception: Operational Defaults

The Tier-2 transition path has a narrow exception for **operational defaults**: values that tune infrastructure behaviour (connection pool sizes, bound ports, timeout thresholds, retention windows) without changing any public API signature or method semantics. These may be flipped in a single release when **all** of the following hold:

1. The previous value remains available via a config key in `domain.toml`. Operators can restore old behaviour declaratively without touching code.
1. The flip is documented as a Tier-2 change in the release notes with an explicit opt-out recipe.
1. Failures caused by the new value are observable and non-silent, typically a domain validator warning (e.g. `LOW_POOL_SIZE`) or a logged runtime warning on first use.

This exception exists because operational defaults carry a different kind of risk from API breaks. A wrong operational default causes a visible failure (connection exhaustion, port collision) and does not silently produce incorrect results. Operators who tuned these values already set the keys explicitly. The 3-version transition would add work and give little extra safety.

Epic 5.1 applied this exception to two shipped changes: the SQLAlchemy pool defaults for `pool_size`/`max_overflow` went `2/5 → 5/10` (#794), and the Engine health server binds port 8080 by default (#795). Both carry opt-out paths in `domain.toml` and non-silent failure modes (pool warning, port-collision log entry).

### Exception: Silent Correctness Bug

A second narrow exception to the Tier-2 transition path applies when the "old behaviour" being changed was never an intentional contract but a **silent correctness bug**, code that ran without error yet produced incorrect or unsafe results (reads executed inside a UnitOfWork, events double-processed, a validation that never fired). Such behaviour may be rejected outright in a single release (no opt-in flag, no warning window) when **all** of the following hold:

1. The prior behaviour violated a documented or clearly-implied contract; no correct program should have depended on it.
1. The failure is **loud and immediate**, typically an `IncorrectUsageError` at `domain.init()` or on startup, carrying a message that names the fix, rather than a silent change of results.
1. The migration is mechanical and unambiguous (usually a one-line edit), so the loud failure is self-resolving.
1. A transition window would not help: keeping the old path alive would either *perpetuate the incorrect result* or *silently change semantics*, itself a Tier-2 silent break, the most dangerous category.

An opt-out is offered only when a legitimate use of the old behaviour may exist; where none does, the mechanical migration is the only path forward.

This exception exists for the same reason as the one for operational defaults: a loud, immediate, mechanically-fixable failure carries none of the danger the 3-version transition is designed to absorb. A transition window here would *prolong* incorrect behaviour and would not protect against it. The exception is deliberately narrow. It covers bugs and leaves out disliked-but-intentional API. The author of the change must show that the old behaviour was never a contract.

Behaviour that stores or accepts invalid state always falls under this exception. A save that writes a row the aggregate's own invariants reject, and a field declaration that accepts a bound the IR cannot write, are two examples. The fix raises in the next minor release, and it ships with an entry in that release's migration guide. A raise at runtime meets condition 2 when its message names the fix.

*Amended (December 2026, #2993): before 1.0, a silent correctness fix may also ship in a patch release. Its upgrade step then goes in the migration guide for that minor, under the patch version, as Section 6 states.*

Several changes have used this exception. For multi-worker event-store double-processing (#1089), the server now refuses to start, with an `--allow-event-store-multiworker` opt-out for the rare legitimate case. `@handle` on a Query Handler method (#1104) now raises `IncorrectUsageError` at `domain.init()` naming `@read`, with no opt-out, since a stateless read must never run in a UnitOfWork. [ADR-0055](https://docs.proteanhq.com/dev/adr/0055-filter-an-aggregate-by-its-childs-fields/index.md) applies the exception to writes through a child entity's repository. Reads through that repository skip the deprecation period under Section 6.

### Exception: Security Fixes

When a Stable name exposes a security vulnerability, the fix may remove or change the name before the two-minor window ends, in the release that carries the fix. The release notes and the migration guide give the replacement, and name the vulnerability once it is disclosed.

______________________________________________________________________

## 3. Compatibility Checking

### `protean check` CLI Command

Build a lightweight CLI command that scans a user's domain definitions and reports:

- Usage of deprecated APIs with their removal version
- Configuration keys that have changed or been renamed
- Aggregate or entity declarations using old-style patterns
- Behavioral flags that will have their defaults changed in an upcoming version

`protean check` is a Protean-specific equivalent of `python -W all` that is easier to find and to use. It replaces the manual exercise of "validate my app against this version" with a 30-second command.

### CI Integration Guidance

Recommend that users add the following to their test configuration:

```
# pytest.ini or pyproject.toml
[tool:pytest]
filterwarnings =
    error::protean.exceptions.ProteanDeprecationWarning
```

This turns Protean deprecation warnings into test failures, ensuring users catch deprecated usage during development rather than after a breaking release. Scope the filter to the `ProteanDeprecationWarning` **category**, not to a `:protean.*` **module**: a `@deprecated`-decorated helper attributes its warning to the caller's module, so a module filter would silently miss exactly those sites. (If you want to fail on every library's deprecations, and not only Protean's, use the broader `error::DeprecationWarning` instead.)

Use pytest's `filterwarnings` (or a programmatic `warnings.filterwarnings(..., category=ProteanDeprecationWarning)`) for this, and avoid the interpreter's `-W`/`PYTHONWARNINGS`, because the command-line form resolves a warning category at startup, before third-party packages are importable. It therefore accepts only built-in categories like `DeprecationWarning` and rejects `protean.exceptions.ProteanDeprecationWarning` with "invalid module name".

______________________________________________________________________

## 4. Release Lifecycle

### Standard Release

1. Work merges into `main` through the normal PR workflow.
1. Every PR that touches a public API answers: **does this break existing usage?**
1. No, merge and continue.
1. Yes. Classify the tier and apply the appropriate mitigation in the same PR.
1. Each PR adds a changelog fragment in `changes/`.
1. When the minor's work is done, branch `release/0.X.x` from `main` and publish `0.X.0rc1` from it, as the Release Candidates section describes.
1. No sooner than two weeks after the last candidate, publish `0.X.0` from `release/0.X.x`.

**Before its tag is pushed, every release passes CI and the nightly suite on the commit it tags.** Candidates, final minors and patches are all checked on their `release/0.X.x` branch.

### Releases That Remove

A removal ships in an ordinary minor. There is no separate release type for it; what matters is that nobody is surprised.

1. Pre-announce: "v0.X.0 will remove the APIs deprecated in v0.Y.x. Test with the `ProteanDeprecationWarning` category promoted to an error to identify affected code."
1. Make the removals, and only of things whose declared removal version has arrived.
1. Document every removal in the changelog with a migration path.

Batching removals into one release is a courtesy worth keeping, because users then plan for one upgrade instead of many.

A release that removes something is the only kind that intentionally breaks user code, and only code that ignored its warnings. Label and communicate those clearly.

### Hotfix Release

For bugs discovered after a minor ships:

1. Fix on `main` through normal PR workflow.
1. Cherry-pick the fix to the corresponding `release/0.X.x` branch. When the fix merges, the `Backport` workflow opens the cherry-pick PR if the fix PR or the issue it closes carries the patch milestone (such as `0.15.1`), while that milestone is open and the `release/0.X.x` branch exists. Setting the milestone on the issue after the merge opens the cherry-pick PR at that point. A `backport release/0.X.x` label on the PR does the same for a fix with no milestone. The author of a fix for a patch writes its migration note under the patch version in that minor's guide. Both branches have that file, so the note does not conflict. If the cherry-pick conflicts elsewhere, the `Backport` workflow opens the PR as a draft, and the maintainer resolves the conflict.
1. At the patch cut, tag a patch version (e.g., `v0.15.1`) on the release branch.
1. Publish to PyPI.

Patch releases need no ceremony. The changelog entry on the release branch is the documentation. The release branch pattern keeps minor-version consumers on a stable line even while `main` continues to move.

*Amended (December 2026, #2993): before 1.0, a defect fix that changes documented behavior also needs a **Breaking** changelog entry and an upgrade step in the migration guide, as Section 6 states.*

______________________________________________________________________

## 5. Communication

### CHANGELOG.md

The changelog is the primary release artifact. It is maintained continuously (not written at release time) and organized by release version with the following sections:

- **Added**: New features and capabilities
- **Changed**: Behavioral changes (always note if a flag or opt-in is involved)
- **Deprecated**: Items marked for future removal, with the target removal version
- **Removed**: Items deleted in this release, each with its migration path
- **Fixed**: Bug fixes
- **Upgrade Notes**: Explicit steps users need to take, especially for Tier 2 and Tier 3 changes

### Migration Guides

For releases with Tier 2 or Tier 3 breaking changes, and before 1.0 for releases that change a Stable name, signature or documented behavior without a deprecation period or a behavior flag, publish a standalone migration guide in the documentation. The guide opens with a checklist of the steps to run before upgrading. It gives each change one row in a change table: what changed, the error or symptom a user sees, and the fix.

A change where the user runs steps against existing state, such as a column conversion or a data migration, gets its own section in place of a row. That section should:

- Explain what changed and why
- Provide before/after code examples
- Reference `protean check` for automated detection
- Estimate the effort required to migrate

______________________________________________________________________

## 6. Pre-1.0 vs. Post-1.0

The policies in this ADR apply to the current pre-1.0 phase, with one exception. Before 1.0, a minor release may change a Stable name, signature or documented behavior without a deprecation period or a behavior flag, and the migration guide for that release lists each such change and its fix. Protean deprecates a name first where a shim is practical, and every deprecation keeps the two-minor window from Section 2. The contract below applies from 1.0. No release or date is set for 1.0. The goal is to build the habits and tooling now, so that the process is mature by 1.0.

*Amended (December 2026, #2993): a second pre-1.0 exception covers patch releases. Before 1.0, a patch release may carry a defect fix that changes documented behavior. The changelog marks each such entry **Breaking**, and the migration guide for that minor gives the upgrade step under the patch version. Only the latest minor line receives patches, so holding such a fix for the next minor would leave every user on the defect until then.*

### The post-1.0 model: deprecation-managed, not strict SemVer

At 1.0 Protean adopts a **deprecation-managed** model for the 1.x series, in the style of Django, Rails, and SQLAlchemy rather than strict semantic versioning.

**The contract, in one sentence:** Code that runs warning-free on 1.N runs unmodified on 1.N+1.

That is the promise users can plan against, and it is deliberately stated in terms of warnings rather than version numbers. Every removal is preceded by at least two minor releases that warned about it and named the release it was going away in. Users enforce the contract mechanically in CI with the category filter from Section 3:

```
# pyproject.toml
[tool.pytest.ini_options]
filterwarnings = ["error::protean.exceptions.ProteanDeprecationWarning"]
```

A user who does that has turned "will my upgrade break?" into a test run. (Filter on the **category**, not on a `:protean.*` module pattern: a `@deprecated`-decorated helper attributes its warning to the caller's module, so a module filter misses exactly those sites. Section 3 covers this.)

**What each version position means:**

- **Patch** (1.2.0 → 1.2.1) never changes API, except for a security fix. Bug fixes only.
- **Minor** (1.2 → 1.3) carries change: new features, new deprecations, Tier 2 flag flips, Tier 3 schema changes with shipped migrations, and **the removal of anything already deprecated**. A minor may break code that ignored its warnings. It may not break code that had none.
- **Majors are eras**, not accumulated breakage.

**The deprecation window is two minor releases.** A name deprecated in 1.4 still works, with a warning, in 1.5, and goes in 1.6 at the earliest. Each deprecation still declares its own removal version and gets a dedicated warning class (`@deprecated(removal="0.20.0")` → `RemovedInProtean020Warning`). Until 0.19.0, `protean check` read those declarations for the deprecations it had a rule for. The window sets only the earliest version a deprecation may declare.

The invariant that a removal is never in the same release as its deprecation still holds, and the window adds to it. A user who skips one minor, going from 1.3 to 1.5, still sees the warning in 1.5 before 1.6 removes the name. CPython and Django both keep a deprecated feature for at least two releases.

A user who skips more than one minor can miss the warning. After 0.19.0, `protean check` has a rule for no deprecation, so the migration guide for each skipped minor lists what it removes.

### Why not strict SemVer

Strict SemVer says breaking changes only in majors. For a framework, that rule produces one of two bad outcomes. Which one you get depends only on the maintainers' temperament:

**Burn majors on trivia.** The first time a badly-named parameter needs correcting, you either ship 2.0 for it or you do not fix it. Version numbers stop carrying information: 4.0 might mean a rearchitecture or a renamed keyword argument, and users cannot tell without reading the notes. The major version no longer tells users how much changed.

**Or petrify.** More commonly, the cost of a major becomes so high that nothing is ever corrected. Mistakes stay in the API permanently. This failure is the more likely one for Protean, because the framework is opinionated. Protean is *supposed* to guide users toward correct patterns. To do that, the maintainers must be able to change a pattern that turned out wrong.

The deprecation-managed model separates the two questions SemVer conflates. "Is this safe to upgrade?" is answered by the warning-free contract, continuously, per release. "Has the nature of the project changed?" is answered by the major version. A user with a clean warning log upgrades minors without reading anything. A major means the boundary of what Protean claims to do has moved.

**What a major is reserved for.** A major marks a shift in the declared scope boundary, and a pile of small breaks does not justify one. Concretely, a major is for a change in the security posture (what Protean will hold and protect on the user's behalf). It is also for a change in the concurrency model, such as cluster-safe multi-worker operation, which changes the deployment contract rather than a signature. These are shifts a user must think about, not mechanically patch.

### Precedent: this is the SQLAlchemy model, and we already ship half of it

The closest precedent is **SQLAlchemy**, and Django is a weaker match. SQLAlchemy describes its scheme as a "modified semantic versioning scheme". It states plainly that point releases are fully compatible, and that minor releases are "typically backwards compatible within the range of not-previously-deprecated APIs, with some risk of non-backwards compatibility."

Its upgrade mechanism is the one adopted here, almost exactly:

- **A per-version deprecation warning class**: SQLAlchemy emits `RemovedIn20Warning`; Protean already emits `RemovedInProtean020Warning` and friends from `protean._deprecation`. This was built before the policy was written down, so the policy ratifies existing code and proposes no new work.
- **Warning-free means upgrade-safe**: SQLAlchemy's stated strategy is that once an application runs on 1.4 with the deprecation flags on and emits no 2.0 warnings, it is cross-compatible with 2.0. That is our contract sentence, arrived at independently and validated by a project with a far larger blast radius than ours.
- **An early-warning switch**: SQLAlchemy gates next-major warnings behind `SQLALCHEMY_WARN_20=1` so users opt into seeing them before they are due. `protean check` can play that role for a deprecation it has a rule for, without requiring the code path to execute. After 0.19.0 it has a rule for none.
- **Opt-in flags for behavioral change**: SQLAlchemy's `future=True` let 1.4 users run 2.0 semantics early. That is exactly our Tier 2 flag sequence.

We follow SQLAlchemy's version scheme: **breaking changes ship in minors**, patches change no API, and majors are reserved for a categorical shift. We differ on the deprecation window. SQLAlchemy may remove a deprecated API in the next minor, and its minors come about once a year. Protean's minors come every quarter, so Protean keeps a deprecated name for two minors.

*Amended (December 2026, #2993): for Protean, "patches change no API" applies in full from 1.0. Before 1.0, it holds except for the defect fixes that Section 6 allows, which change documented behavior. The quarter is the target date for each minor, as Release Cadence states. The 2026 minors did not all ship on it.*

The one place we promise **more** is the contract itself. SQLAlchemy accepts "some risk of non-backwards compatibility" in a minor even outside previously-deprecated APIs. We do not: a minor may remove a deprecated API, but it may not break code that was running warning-free. We can afford the stricter promise because our public API is smaller and younger, and because the per-deprecation removal targets make the promise checkable.

An earlier draft of this section reserved removals for "cleanup releases" and fixed a two-minor survival window. The cleanup release was dropped as a distinction without a difference: it was a minor that had been announced, and writing it down produced a contradiction between this ADR and the reference page within a day. The two-minor window was dropped as redundant with the removal version each deprecation declares, and later restored. A declared version can still be the next minor, and only a floor protects a user who skips a release.

### What hardens at 1.0

The taxonomy and its three exceptions (operational defaults, silent correctness bugs, security fixes) carry over unchanged, as do the invariant that a removal is never in the same release as its deprecation and the two-minor window. Two items are already in force: the guarantees specification is part of the API, apart from the section `docs/reference/guarantees.md` marks Interim, and `docs/reference/stable-surface.md` enumerates the public surface in three tiers. Three things become stricter:

- **The pre-1.0 exception ends**: A Stable name, signature or documented behavior changes only through deprecation or a behavior flag. *Amended (December 2026, #2993): the patch exception in Section 6 ends at 1.0 too.*
- **Tier 3 migration tooling becomes mandatory** where it was optional before. A persistence or event-schema change ships with a migration or it does not ship.
- **A deprecation may not ship without a `protean check` rule that detects it**: The warning and the detector ship in the same release, so the mechanical upgrade path exists from the moment the deprecation does.

**What stays the same at 1.0:**

- The tiered breaking change taxonomy.
- The theme-based roadmap organization.
- The principle that releases are cheap and decoupled from epic completion.

### Related open question

Issue #841 tracks a separate question: how a developer *acknowledges* an intentional breaking change in their own domain. This is the inverse problem, where user code declares "yes, I meant to change this". That question belongs to the same policy but concerns a different actor. Nothing in this section depends on its outcome.

______________________________________________________________________

## Consequences

### Positive

- Development velocity is no longer gated on release validation.
- Early adopters have a clear, systematic path for handling upgrades.
- The deprecation system creates a paper trail that builds trust.
- A target date for each minor lets users plan upgrades, and patches between minors keep fixes from waiting for the next minor.
- A release candidate lets downstream test suites find a break before the final release.
- The roadmap reflects strategic intent rather than release scheduling, reducing pressure to batch features.

### Negative

- More releases means more changelog discipline. Every PR must include a changelog entry.
- The tiered deprecation system adds overhead to PRs that touch public APIs.
- `protean check` is an additional tool to build and maintain.
- A feature that misses its minor's release candidate waits up to a quarter for the next one.
- Each minor's work stops at least two weeks before the final release, while the candidate is tested.
- A deprecated Stable name stays at least two quarters, so a wrong name takes longer to correct.
- Frequent releases may tire users who prefer stability ("update fatigue"). If needed, mitigate it after 1.0 with LTS versions.

### Risks

- Without strong CI, frequent releases could ship regressions. **Mitigation:** Invest in test coverage and automated publishing before increasing release cadence.
- Deprecation warnings may go unnoticed if users don't run tests with appropriate warning filters. **Mitigation:** clear documentation on CI configuration, and a migration guide per minor that lists its removals.

______________________________________________________________________

## References

- [Keep a Changelog](https://keepachangelog.com/)
- [Semantic Versioning](https://semver.org/)
- [Python Deprecation Warning Documentation](https://docs.python.org/3/library/warnings.html)
- [Django Deprecation Timeline](https://docs.djangoproject.com/en/stable/internals/deprecation/): An example of the opt-in flag pattern
- [Rust Release Process](https://forge.rust-lang.org/release/process.html): An example of the release train model
- [VS Code Iteration Plans](https://github.com/microsoft/vscode/wiki/Iteration-Plans): An example of theme-based planning with continuous delivery

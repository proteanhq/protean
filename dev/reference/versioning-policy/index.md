# Versioning policy

This page states what a Protean version number promises you, so you can decide how much attention an upgrade needs.

Read it before you assume strict semantic versioning. Protean does not use it, and the difference matters when you plan upgrades.

______________________________________________________________________

## The contract

**Code that runs warning-free on 1.N runs unmodified on 1.N+1.**

That is the whole promise, and it is stated in terms of warnings rather than version numbers on purpose. From 1.0, Protean tells you about every upcoming removal ahead of time, through a `DeprecationWarning`. If you are not seeing any, the next minor version will not break you.

The corollary matters just as much: if you *are* seeing deprecation warnings and you ignore them, a future minor will break you. The warnings are the mechanism, not a courtesy.

Before 1.0

The contract applies from 1.0, and no release or date is set for 1.0. Before 1.0, a minor release may also change a Stable name, signature or documented behavior without a deprecation period or a behavior flag. The migration guide for that release lists each such change and its fix. Protean deprecates a name first where a shim is practical, and every deprecation keeps the two-minor window under [Removals](#removals).

Before 1.0, a patch release may carry a defect fix that changes documented behavior. The changelog marks each such entry **Breaking**, and the migration guide for that minor gives the upgrade step under the patch version.

## Enforce it in CI

Do not read release notes hoping to spot what applies to you. Make the contract a test failure:

```
# pyproject.toml
[tool.pytest.ini_options]
filterwarnings = [
    "error::protean.exceptions.ProteanDeprecationWarning",
]
```

Now "will this upgrade break us?" is answered by running your test suite. A green suite on 1.N means 1.N+1 is a version-number change and nothing else.

Set the filter in the pytest configuration. Python's `-W` option cannot select a Protean warning class. Python prints `Invalid -W option ignored: invalid module name: 'protean.exceptions'` and runs without the filter.

The warnings reach you only for code your tests run. Since 0.19.0, `protean check` holds no rule for a framework deprecation, so it reports none of them.

______________________________________________________________________

## What each version position means

| Position  | Example       | What it may contain                                                                                                                                                                                                                                                         |
| --------- | ------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Patch** | 1.2.0 → 1.2.1 | From 1.0, bug fixes only. Never an API change, except a security fix. Before 1.0, the same rule holds with one exception: a defect fix may change documented behavior, as [Before 1.0](#the-contract) states.                                                               |
| **Minor** | 1.2 → 1.3     | Where change lands: new features, new deprecations, behavior flags flipped after their warning release, schema changes with shipped migrations, and the removal of anything already deprecated. May break code that ignored its warnings. May not break code that had none. |
| **Major** | 1.x → 2.0     | A shift in what Protean claims to do. See below.                                                                                                                                                                                                                            |

### Removals

A deprecated API keeps working, with a warning, for at least two minor releases. An API deprecated in 1.4 still works in 1.5 and goes in 1.6 at the earliest. **Every deprecation names the version it will be removed in**, and says so in the warning:

```
ProteanDeprecationWarning: old_method() is deprecated. Use new_method()
instead. Will be removed in v1.6.0.
```

Two minors is the minimum. An API that many applications use gets a later removal version. A removal is never in the same release as its deprecation.

One exception applies. When an API exposes a security vulnerability, the fix may remove or change it sooner, in the release that carries the fix. The release notes and the migration guide give the replacement.

If you skip releases, read each migration guide

The warnings reach you only if you run the versions that emit them. Going from 1.3 to 1.5 still shows you the warning for an API that 1.6 removes. Going from 1.3 to 1.6 can miss it. Each [migration guide](https://docs.proteanhq.com/dev/guides/migration/index.md) lists what its release deprecates and removes.

### How this compares to SQLAlchemy

SQLAlchemy also uses a "modified semantic versioning scheme" and the same warning-driven upgrade path. In both projects, an application that runs clean under the deprecation warnings is ready for the next series. Protean uses per-version warning classes for the same reason SQLAlchemy does.

Both projects follow the same pattern. Breaking changes arrive in minor versions, majors are kept for a categorical shift, and patches change no API. For Protean, the patch rule applies in full from 1.0. Before 1.0, a defect fix in a patch may change documented behavior.

The two projects differ on the deprecation window. SQLAlchemy may remove a deprecated API in the next minor, and its minors come about once a year. Protean's minors come more often, so it keeps a deprecated API for at least two minors. Each minor has a target date in the first week of a quarter, as [ADR-0004](https://docs.proteanhq.com/dev/adr/0004-release-workflow-and-breaking-change-policy/#release-cadence) states. The 2026 minors shipped on 10 April (0.15.0), 29 June (0.16.0), 4 August (0.17.0) and 21 October (0.18.0).

Protean also differs from SQLAlchemy in its contract. SQLAlchemy allows "some risk of non-backwards compatibility" in a minor even outside previously-deprecated APIs. From 1.0, Protean does not: a minor may remove a deprecated API, but it may not break code that was running warning-free. That is the whole point of the contract at the top of this page.

### Majors are eras, not accumulated breakage

A major version does not mean "we saved up breaking changes." It means Protean's scope has changed: a change in the security posture (what Protean holds and protects for you), or a change in the concurrency and deployment model. Those are shifts you need to think about rather than mechanically patch.

A renamed parameter will never cost you a major upgrade. Nor will it be left permanently wrong to avoid one.

______________________________________________________________________

## Supported releases

Only the latest minor line receives security and bug-fix patches. When a new minor ships, the previous line stops receiving them. [`SECURITY.md`](https://github.com/proteanhq/protean/blob/main/SECURITY.md#supported-versions) lists the supported versions.

______________________________________________________________________

## Why not strict semantic versioning

Strict SemVer says breaking changes only in majors. For a framework, that produces one of two outcomes, and neither is good for you.

Either the project spends majors on trivial changes, so the version number stops carrying information. A 4.0 release might be a rearchitecture or a renamed keyword argument, and you cannot tell which without reading the notes. Or, far more commonly, majors become so expensive that nobody corrects anything. Early mistakes then stay in the API permanently.

The deprecation-managed model separates two questions that SemVer answers with one number:

- **"Is this safe to upgrade?"** is answered continuously, by your own warning log, per release.
- **"Has this project changed what it does?"** is answered by the major version.

You get a mechanical, checkable answer to the first question, and a major version that carries real information for the second.

The full reasoning is in [ADR-0004](https://github.com/proteanhq/protean/blob/main/docs/adr/0004-release-workflow-and-breaking-change-policy.md).

______________________________________________________________________

## What the contract covers

The promise applies to the **Stable** tier of Protean's public surface. [Stable surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md) lists exactly which imports, element bases, class keywords, config keys, and CLI commands are covered. It also lists which are **Provisional** (usable and documented, may change in a minor with a changelog notice), and which are **Internal** and carry no promise at all.

Two further points define what the promise covers:

- **Documented guarantees are part of the API**: Weakening a guarantee in [Consistency & delivery guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md) is a breaking change even when no signature changes. A method that quietly stops being idempotent has broken the contract as surely as one that was renamed.
- **Internal names are not covered**: Reaching into `protean.core.*` internals or underscore-prefixed attributes may break in any release, including a patch.

______________________________________________________________________

## How breaking changes are handled

When a break is unavoidable, it is classified and mitigated by type:

| Type           | What it looks like                                   | How you find out                                                                                         |
| -------------- | ---------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| **Surface**    | A renamed class, a moved import, a changed signature | An immediate `ImportError` or `TypeError`, preceded by a `DeprecationWarning` naming the removal version |
| **Behavioral** | Same signature, different behavior                   | A config flag, defaulting to the old behavior, then a warning minor, then the flip                       |
| **Structural** | Persistence format, event schema, serialization      | A versioned schema and a shipped migration, plus upgrade notes                                           |

Behavioral changes get the most ceremony because they are the most dangerous: your code keeps running and produces different results. From 1.0, before any default changes, you always get a release where the new behavior is opt-in. You then get a release that warns you if you have not chosen a behavior.

There are two deliberate exceptions, both documented in ADR-0004: operational defaults (timeouts, pool sizes, retry counts) may change in a minor with a changelog note, and a silent correctness bug is fixed rather than preserved behind a flag.

______________________________________________________________________

## Related reading

- [Stable surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md): What is covered by the contract, tier by tier.
- [Consistency & delivery guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md): The behavioral contract per port and adapter.
- [Migration guides](https://docs.proteanhq.com/dev/guides/migration/index.md): Version-specific upgrade steps.

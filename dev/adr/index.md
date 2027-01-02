# Architecture Decision Records

This directory contains Architecture Decision Records (ADRs) for the Protean framework.

## What are ADRs?

An Architecture Decision Record captures a single architectural decision along with its context and consequences. ADRs are short documents that record why we made a particular choice at a particular time. Future contributors read them to learn why the system works the way it does, in addition to what it does.

The practice was introduced by Michael Nygard in his blog post [Documenting Architecture Decisions](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions).

## Why Protean uses ADRs

Protean is an opinionated DDD framework with a growing IR-based "domain compiler" architecture. Many of our decisions involve trade-offs between DDD purity, developer ergonomics, and tooling extensibility. We record these decisions so that contributors do not reopen questions we have already settled. New contributors read the records to learn the reasons behind the framework's design.

## Naming convention

ADRs are numbered sequentially with four-digit zero-padded prefixes and kebab-case titles:

```
NNNN-short-kebab-title.md
```

Examples:

- `0001-monotonic-integer-event-versioning.md`
- `0003-one-ir-document-per-bounded-context.md`

ADR-0000 is reserved for the guiding principles document. It is not a decision record itself but a meta-document that captures the principles governing all Protean architectural decisions.

## Status lifecycle

Each ADR has one of the following statuses:

- **Proposed**: Under discussion, not yet committed to.
- **Accepted**: The decision has been made and is in effect. An Accepted ADR has no open questions.
- **Deprecated**: The decision is no longer relevant (technology changed, feature removed).
- **Superseded by ADR-XXXX**: Replaced by a newer decision.

Status changes are recorded by editing the ADR's `**Status:**` line and its row in the index below. The original ADR is never deleted; it remains as historical context.

## An ADR states each decision with its reason

An ADR follows `TEMPLATE.md`.

- It records one decision, or a few decisions that stand or fall together. A decision that someone could reopen on its own gets its own ADR.
- The title is a short imperative verb phrase that names the decision, such as "Serve SQLite and PostgreSQL through provider `sql`". The section headings are the template's labels.
- Each decision is a numbered item under Decision that opens with a full sentence stating it. A few bullets may follow, then one or two sentences of reason. A decision never gets a heading of its own. A reader who missed the discussion follows it on one read. Terms the reader already knows get no explanation.
- Context states the problem and the facts that shaped the decision. The state before the decision reads "Before this decision, ...".
- Consequences has two lists, **Positive:** and **Negative:**. The Negative list names what the decision costs.
- Each alternative is a list item: the option in bold as a sentence, then "Rejected:" and the reason.
- A dependency names the capability the decision needs, under an optional Dependencies heading.

## An ADR stays true for as long as it stands

When a decision stops being true, a new ADR supersedes it. Until then, every sentence in it holds. So an ADR leaves out:

- Time words: "today", "currently", "already", "for now", "for this release", "once X lands", "later". A future change is written as a rule that always holds, such as "any replacement must pass the same conformance suite".
- Open questions and open work. Questions go to issues, and an ADR is Accepted only after they are answered.
- Plans: which issue or pull request does what, in what order, or what holds during a migration. Plans belong in issues.
- Issues and epics as the source of a decision. The ADR itself states the decision and its reason. An issue link can serve as evidence, such as a bug report that shows the problem.
- Lists of names: method signatures, record fields, module lists and file trees. Names belong in docstrings and reference pages. A name appears in an ADR when the decision is about that name.
- Counts of code facts, such as the number of methods on a class. The next change makes them wrong.
- Sentences about the ADR itself, such as "The tables below list...".

## Referencing ADRs

In code comments:

```
# See ADR-0001 for why we use monotonic integers, not semver
```

In commit messages:

```
Implement event upcaster chain (ADR-0001)
```

In other ADRs, reference by number: "as established in ADR-0003."

## Template

See `TEMPLATE.md` in the `adr/` directory for the ADR template.

## Current ADRs

| #                                                                                                                       | Title                                                                                | Status                                                                                                                       |
| ----------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------- |
| [0000](https://docs.proteanhq.com/dev/adr/0000-guiding-principles/index.md)                                             | Guiding Principles                                                                   | Accepted                                                                                                                     |
| [0001](https://docs.proteanhq.com/dev/adr/0001-monotonic-integer-event-versioning/index.md)                             | Monotonic Integer Event Versioning                                                   | Accepted                                                                                                                     |
| [0002](https://docs.proteanhq.com/dev/adr/0002-event-publication-visibility/index.md)                                   | Event Publication Visibility                                                         | Accepted                                                                                                                     |
| [0003](https://docs.proteanhq.com/dev/adr/0003-one-ir-document-per-bounded-context/index.md)                            | One IR Document per Bounded Context                                                  | Accepted                                                                                                                     |
| [0004](https://docs.proteanhq.com/dev/adr/0004-release-workflow-and-breaking-change-policy/index.md)                    | Release Workflow and Breaking Change Policy                                          | Accepted                                                                                                                     |
| [0005](https://docs.proteanhq.com/dev/adr/0005-ir-first-schema-generation/index.md)                                     | IR-First Schema Generation                                                           | Accepted                                                                                                                     |
| [0006](https://docs.proteanhq.com/dev/adr/0006-standard-json-schema-with-x-extensions/index.md)                         | Standard JSON Schema with X-Extensions                                               | Accepted                                                                                                                     |
| [0007](https://docs.proteanhq.com/dev/adr/0007-domain-scoped-opentelemetry-providers/index.md)                          | Domain-Scoped OpenTelemetry Providers                                                | Accepted                                                                                                                     |
| [0008](https://docs.proteanhq.com/dev/adr/0008-centralized-telemetry-gateway-and-traceparent-bridging/index.md)         | Centralized Telemetry Gateway and TraceParent Bridging                               | Accepted                                                                                                                     |
| [0009](https://docs.proteanhq.com/dev/adr/0009-concurrent-event-processing-strategy/index.md)                           | Concurrent Event Processing Strategy                                                 | Accepted                                                                                                                     |
| [0010](https://docs.proteanhq.com/dev/adr/0010-logging-overhaul-and-wide-event-architecture/index.md)                   | Logging Overhaul and Wide Event Architecture                                         | Accepted                                                                                                                     |
| [0011](https://docs.proteanhq.com/dev/adr/0011-engine-shutdown-and-resource-lifecycle-contract/index.md)                | Engine Shutdown and Resource Lifecycle Contract                                      | Accepted                                                                                                                     |
| [0012](https://docs.proteanhq.com/dev/adr/0012-health-check-architecture/index.md)                                      | Health Check Architecture                                                            | Accepted                                                                                                                     |
| [0013](https://docs.proteanhq.com/dev/adr/0013-optimistic-concurrency-and-claim-contract/index.md)                      | Optimistic Concurrency and Claim Contract                                            | Accepted                                                                                                                     |
| [0014](https://docs.proteanhq.com/dev/adr/0014-aggregate-metadata-decorator-params-over-meta-class/index.md)            | Aggregate Metadata via Decorator Parameters                                          | Accepted                                                                                                                     |
| [0015](https://docs.proteanhq.com/dev/adr/0015-event-store-append-as-durable-anchor/index.md)                           | Event-Store Append as the Durable Anchor in the Commit Sequence                      | Accepted                                                                                                                     |
| [0016](https://docs.proteanhq.com/dev/adr/0016-breadth-first-synchronous-event-dispatch/index.md)                       | Breadth-First Synchronous Event Dispatch                                             | Superseded by [ADR-0053](https://docs.proteanhq.com/dev/adr/0053-run-each-sync-event-handler-under-its-event/index.md)       |
| [0017](https://docs.proteanhq.com/dev/adr/0017-consume-side-idempotency-for-projectors/index.md)                        | Consume-Side Idempotency for Projectors                                              | Accepted                                                                                                                     |
| [0018](https://docs.proteanhq.com/dev/adr/0018-type-safety-strategy/index.md)                                           | Type-safety adoption strategy                                                        | Accepted                                                                                                                     |
| [0019](https://docs.proteanhq.com/dev/adr/0019-check-engine-determinism-boundary-and-behavioral-substrate/index.md)     | Check-engine determinism boundary and a behavioral analysis substrate                | Accepted                                                                                                                     |
| [0020](https://docs.proteanhq.com/dev/adr/0020-dependency-floor-policy/index.md)                                        | Dependency Floor Policy                                                              | Accepted                                                                                                                     |
| [0021](https://docs.proteanhq.com/dev/adr/0021-uuid-identity-is-a-string-in-python/index.md)                            | A uuid identity is a string in Python                                                | Accepted                                                                                                                     |
| [0022](https://docs.proteanhq.com/dev/adr/0022-pre-persist-aggregate-enricher/index.md)                                 | Pre-Persist Aggregate Enricher for Lifecycle/Audit Fields                            | Accepted                                                                                                                     |
| [0023](https://docs.proteanhq.com/dev/adr/0023-query-api-conformance-contract-and-capability-tiers/index.md)            | Query API Conformance Contract and Capability Tiers                                  | Accepted                                                                                                                     |
| [0024](https://docs.proteanhq.com/dev/adr/0024-event-store-read-position-contract/index.md)                             | Event Store Read Position Contract                                                   | Accepted                                                                                                                     |
| [0025](https://docs.proteanhq.com/dev/adr/0025-all-subscription-gap-safety/index.md)                                    | Gap-Safe Checkpointing for `$all` Subscriptions                                      | Accepted                                                                                                                     |
| [0026](https://docs.proteanhq.com/dev/adr/0026-max-length-bounds-the-sanitized-value/index.md)                          | Sanitized String Values Satisfy Their Field's Length Bounds                          | Accepted                                                                                                                     |
| [0027](https://docs.proteanhq.com/dev/adr/0027-unit-of-work-is-a-real-transaction/index.md)                             | The Unit of Work is a Real Database Transaction                                      | Accepted                                                                                                                     |
| [0028](https://docs.proteanhq.com/dev/adr/0028-partition-per-key-sequential-processing/index.md)                        | Partition-Per-Key Sequential Processing (`sequential_by`)                            | Accepted                                                                                                                     |
| [0029](https://docs.proteanhq.com/dev/adr/0029-runtime-dependency-boundary-and-extras/index.md)                         | Runtime Dependency Boundary and Feature Extras                                       | Accepted                                                                                                                     |
| [0030](https://docs.proteanhq.com/dev/adr/0030-canonical-project-layout/index.md)                                       | Canonical Generated Project Layout                                                   | Accepted                                                                                                                     |
| [0031](https://docs.proteanhq.com/dev/adr/0031-handlers-persist-or-call-out/index.md)                                   | A Handler Method Persists or Calls Out, Never Both                                   | Accepted                                                                                                                     |
| [0032](https://docs.proteanhq.com/dev/adr/0032-annotation-file-for-the-event-model/index.md)                            | Annotation File for the Event Model Renderer                                         | Accepted                                                                                                                     |
| [0033](https://docs.proteanhq.com/dev/adr/0033-change-plan-versioned-structural-contract/index.md)                      | ChangePlan is a Versioned Structural Contract                                        | Accepted                                                                                                                     |
| [0034](https://docs.proteanhq.com/dev/adr/0034-project-manifest/index.md)                                               | Derived Project Manifest                                                             | Accepted                                                                                                                     |
| [0035](https://docs.proteanhq.com/dev/adr/0035-generation-gap-seam/index.md)                                            | Generation-Gap Seam Between Generated Wiring and Hand-Owned Logic                    | Accepted                                                                                                                     |
| [0036](https://docs.proteanhq.com/dev/adr/0036-configurable-graceful-drain-window/index.md)                             | Configurable Graceful Drain Window                                                   | Accepted                                                                                                                     |
| [0037](https://docs.proteanhq.com/dev/adr/0037-idempotent-file-projection/index.md)                                     | Idempotent Managed Files and the `dx` State File                                     | Accepted                                                                                                                     |
| [0038](https://docs.proteanhq.com/dev/adr/0038-canonical-field-style-for-mypy-strict/index.md)                          | Canonical field-declaration style for mypy-strict domains                            | Superseded by [ADR-0050](https://docs.proteanhq.com/dev/adr/0050-annotation-states-the-type-field-states-the-rules/index.md) |
| [0039](https://docs.proteanhq.com/dev/adr/0039-dx-pack-ships-as-package-data/index.md)                                  | Ship the developer-experience pack as package data                                   | Accepted                                                                                                                     |
| [0040](https://docs.proteanhq.com/dev/adr/0040-schema-evolution-ladder/index.md)                                        | The Schema-Evolution Ladder                                                          | Accepted                                                                                                                     |
| [0041](https://docs.proteanhq.com/dev/adr/0041-textual-event-model-grammar-over-ir/index.md)                            | Textual Event-Model Grammar over the IR                                              | Accepted                                                                                                                     |
| [0042](https://docs.proteanhq.com/dev/adr/0042-subscription-owns-retry-and-dead-lettering/index.md)                     | The Subscription Owns Retry and Dead-Lettering                                       | Accepted                                                                                                                     |
| [0043](https://docs.proteanhq.com/dev/adr/0043-typed-query-dispatch/index.md)                                           | Typed query dispatch through a generic query base                                    | Accepted                                                                                                                     |
| [0044](https://docs.proteanhq.com/dev/adr/0044-custom-field-extension-contract/index.md)                                | The custom-field extension point is a public `Custom` factory                        | Superseded by [ADR-0050](https://docs.proteanhq.com/dev/adr/0050-annotation-states-the-type-field-states-the-rules/index.md) |
| [0045](https://docs.proteanhq.com/dev/adr/0045-handle-only-the-errors-you-expect/index.md)                              | Handle only the errors you expect                                                    | Accepted                                                                                                                     |
| [0046](https://docs.proteanhq.com/dev/adr/0046-one-aggregate-instance-per-unit-of-work/index.md)                        | One aggregate instance per Unit of Work                                              | Accepted                                                                                                                     |
| [0047](https://docs.proteanhq.com/dev/adr/0047-mypy-plugin-subclasses-decorated-elements/index.md)                      | The mypy plugin makes a decorated element a subclass of its base                     | Superseded by [ADR-0051](https://docs.proteanhq.com/dev/adr/0051-declare-an-element-with-a-class-statement/index.md)         |
| [0048](https://docs.proteanhq.com/dev/adr/0048-sql-event-store/index.md)                                                | Protean stores events in SQLite and PostgreSQL through SQLAlchemy                    | Accepted                                                                                                                     |
| [0049](https://docs.proteanhq.com/dev/adr/0049-adapter-ports-as-protocols/index.md)                                     | An adapter port is a Protocol of adapter operations, wrapped by a framework service  | Accepted                                                                                                                     |
| [0050](https://docs.proteanhq.com/dev/adr/0050-annotation-states-the-type-field-states-the-rules/index.md)              | The annotation states a field's type, and `field()` states its constraints and roles | Accepted                                                                                                                     |
| [0051](https://docs.proteanhq.com/dev/adr/0051-declare-an-element-with-a-class-statement/index.md)                      | Declare an element with a class statement that names its base                        | Accepted                                                                                                                     |
| [0052](https://docs.proteanhq.com/dev/adr/0052-track-in-place-changes-to-list-and-dict-fields/index.md)                 | Track in-place changes to list, dict and set fields                                  | Accepted                                                                                                                     |
| [0053](https://docs.proteanhq.com/dev/adr/0053-run-each-sync-event-handler-under-its-event/index.md)                    | Run each synchronous handler with its event as the current message                   | Accepted                                                                                                                     |
| [0054](https://docs.proteanhq.com/dev/adr/0054-refuse-field-changes-outside-apply-on-event-sourced-aggregates/index.md) | Refuse a field change outside `@apply` on an event-sourced aggregate                 | Accepted                                                                                                                     |
| [0055](https://docs.proteanhq.com/dev/adr/0055-filter-an-aggregate-by-its-childs-fields/index.md)                       | Filter an aggregate by its child's fields                                            | Accepted                                                                                                                     |
| [0056](https://docs.proteanhq.com/dev/adr/0056-keep-records-with-an-unset-field-in-a-negated-filter/index.md)           | Keep records with an unset field in a negated filter                                 | Accepted                                                                                                                     |

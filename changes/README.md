# Changelog Fragments

Each PR drops a fragment file here. At epic completion, `/changelog` assembles
them into `CHANGELOG.md` and deletes the fragments.

## Naming

```
<issue-number>.<category>.md
```

- **issue-number**: GitHub issue number (e.g., `752`)
- **category**: One of `added`, `changed`, `deprecated`, `removed`, `fixed`, `security`

A single issue may have multiple fragments if it spans categories (e.g., `752.added.md` and `752.deprecated.md`).

## Content

One or two lines, written from the user's perspective:

```markdown
Add deprecation lifecycle (`deprecated={"since": "0.15", "removal": "0.18"}`) for domain elements and fields
```

A fragment is a draft. `/changelog` rewrites it to the shipped style when it
assembles the release: one sentence of 75 to 300 characters, a scope tag such as
`[CLI]` or `[Event store]` at the front, the issue number at the end, exact
command and flag names kept, and the mechanism cut. Writing the fragment that
way already saves the rewrite. The style, the scope tags and the release-time
rules are set out in
[Writing the Changelog](https://docs.proteanhq.com/project/contributing/changelog/),
and 0.18.0 in `CHANGELOG.md` is the worked example.

## Breaking changes

A fragment that announces a break must say so. Its `**Migration:**` line links
the migration row or section for that break:

```markdown
**Breaking.** `checks.subscriptions` in the `/readyz` response is now an object
instead of an integer. Anything parsing it as a number needs updating.

**Migration:** [/readyz reports an object](https://docs.proteanhq.com/guides/migration/v0-17/#readyz-reports-an-object-where-it-reported-a-number)
```

`tests/test_changelog_fragments.py` enforces both halves: a declared break needs
the `**Migration:**` line, and the anchor it names has to exist in that guide,
as a heading or as a row id.

### The migration guide entry

A break gets one row in the change table of that release's migration guide.
The row has three cells:

- What changed, in bold, with the row anchor as an attribute-list id.
- The error or symptom a user sees after upgrading, and nothing else.
- The fix, with a link to the reference page for current behaviour.

```markdown
| **Choices must match the field's type**{#choices-must-match-the-fields-type} | A choice of another type raises `IncorrectUsageError` when Protean creates the class. | Give each choice the field's type. The [`choices` reference](../../reference/fields/arguments.md#choices) explains the type check. |
```

In an anchor that holds `__`, write each underscore as `\_`, as in
`{#the-port-modules-and-proteaninfra-declare-\_\_all\_\_}`. python-markdown
otherwise reads `__` as bold markup and drops the id.

The row anchor is the fragment's `**Migration:**` link target. A break gets a
`##` section instead of a row only when the user runs steps against existing
state, such as converting a column or backfilling data. In that case, link the
section's heading anchor. The section states the change and the steps.

Current behaviour, such as an edge case or an interaction with another feature,
goes on the reference page that owns the topic. When the page does not state it
yet, add it in the same PR. The fix cell or the section links that page. A change
that leaves no current behaviour to document, such as a removal, needs no link.

These rules cover every new row and section in the 0.19 guide and in every later
guide.

The 0.18 guide has no change table. A break in a later 0.18.x release gets a
`###` section in `v0-18.md`, under that release's `## Changes in 0.18.x` heading,
even when the user runs no steps against existing state. The section states the
change and the steps, and links the reference page for current behaviour.

The `**Migration:**` line belongs to the fragment, not to the shipped entry. At
assembly it becomes a link in the release's `### Upgrade Notes` block, and the
entry keeps only its `**Breaking.**` marker.

**Keep the category honest.** A behaviour change that is genuinely a bug fix
stays under `fixed`; the `**Breaking.**` marker is what stops an upgrader
skimming past it. Do not move a fix to `changed` just to signal risk.

This matters because it has already gone wrong: in the 0.17.0 audit the
`/readyz` change was correctly identified as breaking and correctly written up
here, and still never reached the migration guide, because the handoff was
manual.

## Changes with no issue number

Most fragments are named for their issue. A change that landed without one (the
Apache-2.0 relicense, for example) may use a lowercase slug instead:
`license.changed.md`.

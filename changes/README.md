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

From 0.19 on, each entry of a migration guide is a file of its own in
`changes/migration/v0-NN/`. The docs build puts the entries on the page
`docs/guides/migration/v0-NN.md`. Add a file, and leave the page as it is, so
two pull requests that add entries do not conflict. The files stay in the repo
after the release.

The file name is the anchor that the entry publishes, and the anchor is the
fragment's `**Migration:**` link target.

A break gets one row in a change table. A row in a file named
`a-choice-of-another-type-raises.md` looks like this:

```markdown
---
table: fields
---
**A choice of another type raises**

A choice of another type raises `IncorrectUsageError` when Protean creates the class.

---fix---

Give each choice the field's type.
The [`choices` reference](../../reference/fields/arguments.md#choices) explains the type check.
```

The row has three parts:

- What changed, in bold.
- The error or symptom a user sees after upgrading, and nothing else.
- The fix, with a link to the reference page for current behaviour.

Put an empty line after the bold text, and the line `---fix---` before the fix.
Each part is one paragraph. Write one sentence per line. The build joins the
lines of each part into one table cell. Write a `|` as `&#124;`, inside a `<code>` tag when it is code.

A break gets a `##` section instead of a row only when the user runs steps
against existing state, such as converting a column or backfilling data. The
section states the change and the steps. A section in a file named
`convert-the-price-column.md` looks like this:

```markdown
---
section: true
checklist: migrate-data
---
## Convert the price column

A `Decimal` field gets a `NUMERIC` column. Run these statements before you deploy.
```

The file name of a section is the anchor of its heading. A heading that holds
HTML declares its anchor, as in `## Heading {#anchor}`.

| Field | Value |
| --- | --- |
| `table` | The table of a row: `persistence`, `ir-and-schemas`, `cli`, `domain-model`, `fields`, `server`, `testing` or `adapter-authors`. |
| `section` | `true` for a section. |
| `checklist` | The step of the upgrade checklist that links the entry. The 0.19 guide has `migrate-data`. |
| `checklist_text` | The text of the checklist link, when it differs from the title of the entry. |
| `order` | A number that places the entry on the page. Leave it out of a new entry. An entry with no `order` follows the ordered ones. |

Write links relative to `docs/guides/migration/`. To read the built page, run
`uv run python hooks/migration_guide.py docs/guides/migration/v0-19.md`. A test
failure in the guide names a line of that output.

Current behaviour, such as an edge case or an interaction with another feature,
goes on the reference page that owns the topic. When the page does not state it
yet, add it in the same PR. The fix cell or the section links that page. A change
that leaves no current behaviour to document, such as a removal, needs no link.

These rules cover every new entry in the 0.19 guide and in every later guide.

The 0.18 guide has no change table and no entry files. A break in a later 0.18.x release gets a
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

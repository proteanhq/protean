# The skill-hardening bar

Every teaching skill in the pack is held to this bar. A skill passes when all of
the following hold.

- **Correct against the current API.** The prose and the code match the
  framework version the pack ships inside. No renamed decorator, no removed
  argument, no behavior the current code no longer has.
  `tests/dx/test_skill_snippets.py` runs the fenced `python` blocks in
  `SKILL.md` and `references/*.md`. The blocks of one file run in order in one
  namespace. After the last block, every domain the file registers elements on
  must initialize. A block that is not meant to run (a signature, a partial
  method, a wrong example shown on purpose) starts with a `# fragment` line, and
  the test skips it. Put a wrong example and its correct version in separate
  blocks, so the correct one runs. Do not mark a block as a fragment to hide an
  error: a file that fails goes on the test's allowlist until it is fixed. A file
  whose blocks are all fragments runs nothing and passes. The prose is still a
  read against the code.
- **Runnable examples.** Each example is a `domain.py` in its own folder under
  `assets/`. Every example builds a real domain and initializes against the
  installed framework. `tests/dx/test_examples.py` runs all of them, so a broken
  example fails the test run. Two kinds of file under `assets/` are no example.
  The test scaffolds of `generate-test-scaffold` are pytest projects, and
  `tests/dx/test_scaffold_tests_pass.py` runs them. The relay module `app.py` of
  `extract_bounded_context_after` drives its two domains, and
  `tests/dx/test_extract_bounded_context_example.py` runs it.
  Assets that show a problem on purpose are exempt from the next check: each
  `domain.py` in a folder whose name ends in `_before`, and
  `saga_before_unclosed/domain.py`, `audit_sample_codebase/domain.py` and
  `projection_field_validation/missing_identifier/domain.py`. `tests/dx/test_asset_diagnostics.py` runs `check` on every other asset
  and fails on any validation error, any warning or error outside the four
  completeness codes, or a domain whose IR does not build, unless the asset and
  code are on its allowlist.
- **Valid frontmatter.** The frontmatter parses as YAML, `name` equals the
  skill's folder name, and the description is at most 1,024 characters. Quote a
  description that contains `: `. `tests/dx/test_skill_frontmatter.py` checks
  this.
- **Resolving references.** Every internal reference a skill makes resolves: each
  `../<name>/SKILL.md` cross-link points at a bundled skill, each `references/*.md`
  page and each `.py` file under `assets/` the skill names exists, and no example
  asset or reference page is left unlinked. `tests/dx/test_pack_integrity.py` checks this.
- **A verify step.** The recipe links `references/verify-with-check.md`, the one
  shared instruction to run `check` and resolve what it reports.
  `tests/dx/test_pack_integrity.py` checks the link.
- **Declared diagnostic codes.** A skill that teaches a coded convention declares
  the codes under `metadata.diagnostic_codes` in its frontmatter, in the
  block-list form. The seed skill `protean-overview` is the shape to match.
  `tests/dx/test_diagnostic_codes.py` checks that every declared code is a real
  diagnostic code and that every skill the reverse index names exists.

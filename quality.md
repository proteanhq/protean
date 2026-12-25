# Quality — #2565 (driver-run, deterministic)
- **Verdict:** FAIL
- core suite: 520 passed, 171 skipped, 20 warnings in 93.22s (0:01:33)
- mypy: Success: no issues found in 284 source files
- ruff (changed): All checks passed!
- format (changed): 94 files already formatted
- source-string lint: blocks=0
0 warns=4
- doc-claim: PASS
- full matrix: FAIL (a fix after a red full run: its failed tests only)
- patch coverage: not run (affected: patch coverage runs with the full suite only; Codecov checks it on the PR)

2026-12-26T04:14:23-07:00  issue #2856  run 20261226T041423  dry_run=false
2026-12-26T04:14:25-07:00  branch: feat/2856-refuse-an-init-false-value-object-field
2026-12-26T04:14:26-07:00  fresh: new branch feat/2856-refuse-an-init-false-value-object-field off origin/main
2026-12-26T04:14:27-07:00  plan: claude-opus-5-6
**#2856: decision card, no code to write yet.** Tier is mechanical. No oracle can pass as written, because criteria 7 and 8 contradict #2542, which merged in #2874.

- **Already fixed:** I ran the issue's inputs at 02c780c61. `from_dict` no longer raises the `TypeError`, and every error arrives in one `ValidationError`.
- **Cause:** #2874 merged about five hours after the issue's last edit. It removed the flattened value object key, so `addr_reference` now gets `Pass addr=Addr(...) instead`.
- **Question on the card:** close the issue as fixed by #2874 (option A), or keep it only to give an `init=False` key its own message (option B). The card recommends option A. Option B drops criteria 7 and 8.

The plan is in `/Users/subhashb/wspace/harness/runs/2856/20261226T041423/plan.md`.
2026-12-26T04:15:31-07:00  DECISION surfaced on #2856: Should we close this issue as fixed by #2874, or keep it to give an `init=False` value object key its own message?
2026-12-26T04:15:31-07:00  PARK: decision surfaced: Should we close this issue as fixed by #2874, or keep it to give an `init=False` value object key its own message?
2026-12-26T04:15:33-07:00  moved #2856 to Needs Decision

# Plan: #2856 Refuse an `init=False` value object field given to `from_dict` as a shadow key

- **Eligible:** STOP: Since #2874 merged, `from_dict` reports `addr_reference` in the combined `ValidationError` as `Pass addr=Addr(...) instead`, and criteria 7 and 8 here expect the flattened key behaviour that #2874 removed, so we need to decide whether to close this issue as fixed by #2874 or keep it to give an `init=False` key its own message.
- **Tier:** mechanical
- **Oracle:** none that can pass as written, because criteria 7 and 8 contradict #2542. Under option B: `uv run pytest tests/aggregate/test_aggregate_initialization.py tests/entity/test_entity_from_dict.py tests/projections/test_projection_basics.py`, `uv run mypy src/protean`, then `uv run protean test`.
- **PR body:** none

## Decision needed: Should we close this issue as fixed by #2874, or keep it to give an `init=False` value object key its own message?
Context: This issue was last edited on 2026-12-21, a few hours before #2874 merged. #2874 removed the flattened value object key (a key such as `addr_city` that sets one field of `addr`). The constructor now refuses every such key with a `ValidationError`, and `from_dict` merges that error with the others. The `TypeError` this issue reports no longer occurs. Criterion 7 (`addr_city` builds the value object) and criterion 8 (`Order(name="a", addr_reference="R-1")` raises `TypeError`) can no longer hold. Criteria 1 to 6 differ from `main` only in the message text.
Example: On `main` at 02c780c61, `Order.from_dict({"name": "a", "addr_reference": "R-1", "_x": 1})` raises one `ValidationError` with `addr_reference: Pass addr=Addr(...) instead` and `_x: is an internal key, and from_dict does not take it`. Option A keeps that output. Option B changes the `addr_reference` message to ``is an `init=False` field, and from_dict does not take it``.
Settled: #2542 (merged in #2874 on 2026-12-22 UTC) and ADR-0050, decision 8, remove the flattened key, and #2542 says the error names the object form. The 2026-12-21 entry in this issue keys the error by the key the caller sent, which `main` already does, and picks the `init=False` message, which `main` does not use here. `from_dict` has not shipped in a release.
Options:
  A. Close this issue as fixed by #2874: a flattened key gets the same message from the constructor and from `from_dict`, whichever value object field it names. A caller who follows the message and passes `{"addr": {"reference": "R-1"}}` then gets the `init=False` message under `addr.reference`.
  B. Keep the issue for the message alone, and drop criteria 7 and 8: `from_dict` reports a flattened key of an `init=False` field with the `init=False` message, so the caller learns in one step that the field takes no value. `from_dict` and the constructor then give different messages for the same key, and `from_dict` needs its own lookup of flattened names.

Undo: A easy to undo, because we can reopen the issue; B easy to undo until 0.19.0 ships, because the message is unreleased, and a visible message change after that.
Recommendation: A, because the lost errors and the escaping `TypeError` are fixed, and the message on `main` follows the #2542 ruling for every flattened key. This changes if callers need to learn from the first error that the field is `init=False`.

## Approach

Under option A there is no code change. The issue closes with a pointer to #2874.

Under option B, `_refuse_keys` in `src/protean/utils/from_dict.py` also refuses a key that names a stored column of an `init=False` value object field, with `INIT_FALSE_KEY_MESSAGE`, keyed by the key in the input. The other flattened keys still reach the constructor and keep the `Pass addr=Addr(...) instead` message. `_value_object_shadow_names`, which the issue names, no longer exists. `stored_columns` and `is_flattened_name` in `src/protean/fields/embedded.py` are the current helpers.

Results of the issue's inputs at 02c780c61, from a script run against registered classes:

- Criteria 1, 4, 5 and 6: `ValidationError` under `addr_reference` or `ship_code`, with `Pass <field>=<Class>(...) instead`.
- Criterion 2: one `ValidationError` with `name` and `addr_reference`.
- Criterion 3: one `ValidationError` with `_x` and `addr_reference`. This criterion checks only the keys, so it passes today.
- Criterion 7: `ValidationError` under `addr_city`.
- Criterion 8: `ValidationError` under `addr_reference`.

## Files to change

Option B only:

- `src/protean/utils/from_dict.py`: the extra refusal in `_refuse_keys`.
- `docs/reference/domain-elements/object-model.md`: the `init=False` entry under "Refused input".
- `tests/aggregate/test_aggregate_initialization.py`, `tests/entity/test_entity_from_dict.py`, `tests/projections/test_projection_basics.py`: the tests below.
- `changes/2856.changed.md`: the fragment, if the change needs one beside `changes/2550.added.md`.

## Test plan

Option B only:

- Criteria 1 to 6 as tests.
- Negative: `addr_city` keeps `Pass addr=Addr(...) instead` from `from_dict`. The existing test `test_rejects_a_value_object_column_name_as_the_constructor_does` covers it.
- Negative: `Order(name="a", addr_reference="R-1")` keeps the constructor's `ValidationError`.

## Risks / watch-for

Option B only:

- A declared field, a `Reference` link name and a class attribute are never flattened keys. `_flattened_value_object_field` in `src/protean/core/entity.py` holds that rule, and the new lookup must match it.
- Both field forms need the check: `ValueObject(Addr)` and `addr: Addr | None`.
- `is_flattened_name` also matches the fields of a nested value object. A deeper name such as `address_location_latitude` needs a decided message when an inner field is `init=False`.
- Commands, events, queries and value objects do not refuse flattened keys through this path, so their `from_dict` output must stay the same.

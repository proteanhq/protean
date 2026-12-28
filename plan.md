# Plan: #3081 Refuse a projection key shorter than an authored aggregate id

- **Eligible:** STOP: #3141 already removed this problem on `main`: under the decision in #2570, `generate_slice_plan` raises `SliceGeneratorError` for every aggregate that declares its own `id`, whatever the projection key's `max_length`, so the reproduction here now raises, and criterion 3 asks us to accept a slice that #2570 refuses; I propose that we close this issue as fixed by #3141.
- **Tier:** mechanical
- **Oracle:** none that can pass. Criterion 3 contradicts the ruling in #2570 and the merged test `test_aggregate_declaring_its_own_identifier_raises`.
- **PR body:** none

## Approach

No code change.

- The Decisions entry on #3081 is dated 2026-12-25. #3141 (closes #2570) merged on 2026-12-26 and changed the code that the entry describes.
- The #2570 Decisions block says "A model aggregate that declares `id` or `<slug>_id` is refused", because the generator owns the aggregate's identifier. `_validate_aggregate_id` in `src/protean/scaffold/slice_generator.py` applies it, and `_validate` calls it before `_validate_read_side`.
- The generated aggregate now declares `order_id: OrderId = auto(identifier=True)`. The `id: String(identifier=True)` line of 255 characters, which the 255 bound came from, is no longer generated.
- A check for 255 in `_validate_projection_key` could never run, because the aggregate is refused first.

Probe at HEAD (`5c3fea19c`), calling `generate_slice_plan` on an Order slice with an explicit projection, under the default identity settings:

| Aggregate declares `id` | Key `max_length` | Result |
| --- | --- | --- |
| yes | 35, 40, 254, 255, 300, none | raises: "The aggregate 'Order' declares 'id'. ... Drop 'id' from the model." |
| no | 35 | raises the existing message that names 36 |
| no | 36, 40 | succeeds, and the key keeps its bound |

Against the acceptance criteria:

1. The error is raised. Its message names the aggregate's `id`, and does not name the projection, `order_id` or 255.
2. Same as criterion 1. The message does not mention 36.
3. Contradicted by #2570. The slice is refused.
4. Holds at HEAD.
5. `test_aggregate_declaring_its_own_identifier_raises`, `test_projection_key_that_holds_the_aggregate_id_is_accepted` (bound 36 and no bound) and `test_projection_key_too_short_for_the_aggregate_id_raises` (bound 35) cover the current behaviour in `tests/scaffold/test_slice_generator.py`.

## Files to change

None.

## Test plan

None.

## Risks / watch-for

- Implementing criterion 3 would mean accepting an aggregate that declares `id` again, which reverses the #2570 decision and changes public behaviour.

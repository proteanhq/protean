# Undeclared business rules

A business rule is declared when an `@invariant`, a field option such as `min_value` or `transitions`, a field validator or a handler option such as `timeout` states it. Any other rule is undeclared: it holds only as long as nobody edits the code that keeps it. `protean ir diff` compares declarations, so it cannot report that an undeclared rule was removed.

`protean check` has no rule for this category, because its rules report facts and this category needs judgement. Read the code yourself.

## Find the rules

1. Run `protean ir show --domain=<module>` and list the rules it already declares: invariants, field options, validators and handler options. `protean ir show` and `protean ir diff` omit `idempotent`, so read that option on each subscriber and projector class. It declares the rule only within the limits under [Choose the declaration](#choose-the-declaration). A required field on a command or an event declares that the value is present. A field `rows: list[str]` also refuses an empty list. It accepts one with `field(min_length=0)` or `field(default_factory=list)`.
2. For each aggregate, read its class, its entities and value objects, and every domain service, handler, subscriber, process manager, application service and helper function that changes it. Read a query or a projection only when one of these uses its result to decide something.
3. Write each rule you find as one sentence in the domain's own words, with the file and line of the code that keeps it. Look for all of these forms:
   - a condition before a `raise`
   - an early `return`, a `continue`, or a query that decides to skip the work
   - a value held inside a limit, for example with `min()` or `max()`
   - a value worked out from a table, a rate, a threshold or a constant
   - a value that only grows, only shrinks or never changes
   - a value that no two objects share
   - a record that every change writes
   - an order of steps across handlers or process manager steps
   - several changes that are saved together or not at all
   - a step that undoes an earlier one, and what it has to restore
   - a rule that a text states: a docstring, a comment, or the app's own README, CLAUDE.md, AGENTS.md or docs folder
   - a field whose stated purpose no code carries out, such as an idempotency key that nothing compares
4. Trace each undo step and each stated rule through the code it calls. Then look for a second path to the same state: another command, route, message or method that skips the check.
5. Leave out a rule from step 1. An invariant that refuses the change declares the rule, also when another line checks it first. Leave out code that protects something other than the business: the shape of a payload or an old event, a missing record, logging, a stand-in for an outside service. A check against a repeated message can also keep a business rule, such as one account per customer. Report that rule. A signature or role check keeps a business rule when it decides who may make a change.

Report only a rule you can point to: a line of code that keeps it, or a line of text that states it. A name in a list of choices is no such line.

Report one rule per entry. Guards that keep the same rule in several places share an entry, and each guard's line goes under **Where**. Time stamps that every change writes share one entry per aggregate. When one declaration covers several rules, give each rule its own entry and write the declaration once.

## Decide what keeps the rule

- **Code**: every path keeps it. Name the code.
- **Stated only**: a docstring or comment states it, no path breaks it, and nothing would refuse a change that does.
- **Broken**: a path that exists today leads to a state that breaks it, or code refuses a step that a text describes. Give the input, the wrong result, and which path reaches it:
  - **From outside**: an API request, a message from another domain, a scheduled job, a second delivery of any message or event, or a process that stops halfway.
  - **From code only**: a command sent directly, or a public method that other code in the app can call, even when none does today. A rule that only the API schema checks is broken this way.
- **Texts disagree**: two texts give opposite answers for the same case, and the code follows one of them. Quote both. The user decides which one is right.

Several faults can sit on one path. When the first one stops the code before it reaches the second, report both and say which one hides the other.

For a repeated command or message, say which rule applies: the repeat must fail, or it must change nothing. The first needs a guard that raises. The second needs an early return before the event is raised.

## Choose the declaration

| The rule is about | Declare it as |
| --- | --- |
| The state of one object after any change | `@invariant.post` on the aggregate, entity or value object |
| A state in which nothing about the object may change | `@invariant.pre` on the aggregate |
| The limit or format of one value | A field option such as `field(min_value=1)`, or a validator in `field(validators=[...])`. Put it on a field that every path writes. A limit on a command's field covers only that command |
| A value that no two objects share | `field(unique=True)`. A `str` field also needs a `max_length`. Protean refuses it on an event-sourced aggregate and its entities. There, keep a check in the handler and name the rule in a test. A change to a saved object has a limit, described below |
| A value that never changes after the object is created | `field(frozen=True)`. It also refuses a first value on a field that was created as `None`. For a value that a later step sets once, keep a guard and name the rule in a test. On a field of an entity, it does not stop the removal of that entity. For that, freeze the aggregate's field that holds the entity or the list. A frozen list also refuses new entries. For a list that only grows, freeze the entity's fields and name "no entry is removed" in a test. An `@apply` method can still write a frozen field |
| A message that must count once | `idempotent=True` on the subscriber or projector, which skips a repeated message while Protean keeps the record of its first delivery. The limits are below. Event handlers and process managers have no such option. There, and for a new message about the same order, keep a check in the code and name the rule in a test |
| Which status may follow which | `status: OrderStatus = field(default=OrderStatus.PENDING, transitions={...})`. `transitions` needs an Enum class as the annotation. It leaves two cases undeclared, described below |
| Several aggregates in one operation | An invariant on the domain service |
| Which method runs, or an argument it gets | No declaration. Keep the guard, and name the rule in a test |
| How a value is worked out, or what a flow must do | No declaration, unless the result can be stated as an invariant. Name the rule in a test |

- **An invariant sees the object's state only.** Do not suggest one for a rule about which method runs.
- **`@invariant.post` runs after every field assignment.** An aggregate method that sets two fields the invariant compares needs `with atomic_change(self):` around both assignments. `@invariant.pre` needs the same: after the first assignment closes the object, the second one is refused. `atomic_change` takes an aggregate only. When an entity method sets the two fields, open the block in the aggregate method that calls it.
- **`@invariant.pre` on an entity refuses every change in the aggregate.** One closed line of an order then blocks the order and its other lines. For a rule about one entity, keep a guard in the entity's methods and name the rule in a test. On a value object, `@invariant.pre` never runs.
- **An `@invariant.post` on an event-sourced aggregate also runs when the aggregate loads.** An aggregate whose state after the last event breaks a new invariant stops loading. Check the stored streams before you add one. An `@invariant.pre` does not run on load.
- **`transitions` leaves two cases undeclared.** An object can be created in any status. An `atomic_change` block is checked only from the status at its start to the status at its end. When the rule covers one of these cases, keep a guard for it and name it in a test.
- **`unique=True` is checked when a new object is saved.** When the code loads a saved object, changes the field to a duplicate value and passes the object to `repository.add()`, Protean checks only a value object field. For any other field, a SQL database refuses the save, and the memory and Elasticsearch databases store the duplicate. There, keep a check in the handler. Run a test of such a change on a SQL database.
- **`idempotent=True` has limits.** A subscriber needs a message id at `metadata.headers.id` in the payload, and a payload without one fails. `domain.init()` refuses an idempotent subscriber whose database has `managed = false`. An idempotent subscriber cannot save new events of an event-sourced aggregate, unless the event store shares the database's transaction. This covers a direct `repository.add()` and a command that the subscriber processes synchronously. A projector runs on every delivery when a cache stores the projection, when the projection's database has `managed = false`, or when the event has no message id. `protean idempotency cleanup` deletes delivery records older than 7 days by default, and a message delivered again after that runs again. In each of these cases, keep a check in the code and name the rule in a test.
- **`idempotent=True` fully covers only the writes to the SQL database that stores the delivery record.** That database saves the writes and the record in one transaction, and refuses a second record for the same message. Elasticsearch has no transactions, so a write stays when a failure comes before the record is saved, and the next delivery writes again. On the memory and Elasticsearch databases, two deliveries that overlap can both write. On every database, the transaction leaves out a call to an outside service, a write to another database, and a command sent with `domain.process` to an event store that does not share the transaction. Each of these can happen twice. Report the rule as undeclared in these cases, and make the effect itself safe to repeat, for example with the message id as the outside service's idempotency key.
- **A move to the same status** is refused on a plain assignment, unless the status is in its own target list. It passes inside `atomic_change` and in the `@apply` methods of an event-sourced aggregate. Keep the guard there when a repeat must fail, also for a move that the transition map already covers.
- **A guard on a positive amount** fits two rows. When every path writes the amount to one field, declare the limit there, such as `field(min_value=1)` for a whole number. Keep the guard when its error must come before the change.
- **A partly declared rule** is undeclared for the part left over. `card: Card | None = None` limits an aggregate to one card and lets a second card replace the first. "The first card stays" needs its guard.

## Report each rule

- **Rule**: one sentence
- **Where**: `file.py:line`
- **Kept by**: the code that keeps it, or "stated only", "broken from outside", "broken from code only" or "texts disagree"
- **Declare as**: a row of the table above, with the declaration written out, or "test only"

| Severity | When |
| --- | --- |
| HIGH | Broken from outside |
| MEDIUM | Broken from code only, texts disagree, or a rule that holds today and has a declaration available |
| LOW | A rule that holds today and that only a test can name |

## Prove a declaration

Do this when the user asks for the fix.

1. Add the declaration and run the app's tests. They pass.
2. Write a test that breaks the rule. It fails without the declaration and passes with it.
3. Remove the old check only when that test still passes without it.

For a broken rule, first write a test that shows the fault, and run it on the Protean version the app has installed. Reading the code is not proof, and Protean versions differ: up to 0.18.2, an `@apply` method can move an entity's status against its transition map, and later versions refuse that move.

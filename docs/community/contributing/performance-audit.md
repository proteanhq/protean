# Performance Audit

`make perf-audit` ranks the places where Protean does more work than an
operation needs. Run it now and then, for example before a release or after a
change to entities, repositories or the engine. It blocks nothing, and it
changes no framework code.

## Running it

The audit needs PostgreSQL and Redis. `make up` starts both.

```shell
make perf-audit
make perf-audit ARGS="--only 'Save a new aggregate'"
make perf-audit ARGS="--backend memory --backend sqlite"
make perf-audit ARGS="--jobs 8"
```

Use servers that hold only development data. Each process creates a PostgreSQL
database named `perf_audit_` and its process number, and drops it afterwards. A
process that is killed leaves its database behind. In Redis, each process deletes
the keys whose name holds `perf`, `audit` and its process number in that order.

The report goes to `.perf-audit/report.md` and `.perf-audit/report.json`. When an
earlier report exists, the new one compares the runs that finished in both. It
marks each new cause and lists the causes that are gone.

## How it measures

The audit counts work, because a count is the same on a busy machine and on an
idle one. For each operation it counts the Python lines executed, the rounds of
each loop, the calls made, and the statements and Redis commands sent. The cost
of a library call goes to the Protean function that made it.

Each operation runs at four sizes, and most use 8, 16, 32 and 64. The size can
be the number of children, of rows stored, of events in a stream, or of handlers
that have nothing to do with the operation. The audit compares the four counts
to see how the cost grows. Two checks use time: CPU time that the line count
does not explain is slow work inside C code, and elapsed time that is not CPU
time is a sleep or a lock.

## Reading the report

A cause is a function or an operation. The report lists each cause once per
kind, with the operation where it costs most.

| Kind | What it means |
|---|---|
| Items missing | The operation covers fewer than 150 items when it is given 150, and raises no error. |
| Over its statement budget | The operation sends over twice the statements that a hand-written version would. `PRAGMA` and `BEGIN` are left out. |
| Grows with something unrelated | The cost should stay flat and does not, such as a load that slows down as other rows are added. |
| Grows faster than its input | The cost should be linear and is higher, such as quadratic. |
| Time growth inside C code | CPU time grows faster than the counts, so C code such as a sort or a copy may do the extra work. |
| Repeated work | A call gives the same result in every operation, so the result could be worked out once per class or per domain. |
| Done twice | One operation calls a function again with the same input. A call that returns another number or string is left out. |
| Cache never read | Every call adds an entry to a cache and none finds one. |
| Statement per item | One statement is sent for each item where one for all could do. |
| Duplicate statement | The same select is sent again with the same values. |
| Count after select | A `count(*)` follows a select on the same table. |
| No usable index | PostgreSQL has no index for the filter, so it reads the whole table. |
| No index for the order | PostgreSQL sorts every match to return a few rows. |
| Blocks the event loop | A database or Redis call runs on the engine's event loop. |
| Waits | The operation sleeps or waits for a lock. Only the memory backend is checked, since a database call also waits. |
| Left behind | Objects stay in memory after the operation ends. |
| Busy at rest | An engine with no message waiting keeps sending statements. |
| Held up by a failure | A message behind a failing one waits over half a second. |
| Slow at low load | An idle engine takes over 100 ms to handle one new message. |

A cause is a candidate to check. Some costs protect a promise that Protean makes.
For example, a version check needs its own statement, and a select before an
insert can catch a duplicate identity. Read the code and its tests before you
change it.

After a fix, run the audit again and check that the cause is under "gone". Then
time the operation before and after the change, in alternating runs. The audit
shows that work was removed, and only a timing shows how much a user gains.

## What it does not find

- Cost in an operation with no scenario. MySQL, SQL Server, Elasticsearch and
  Message DB have none.
- Time spent waiting on a database, on Redis or on a network.
- Problems that need several engines or many clients at once.
- A slow constant: an operation that runs too many lines at every size. The table
  at the end of the report gives the line counts, so compare them with a simpler
  operation.

## Adding a scenario

Scenarios are functions in `scripts/perf_audit/scenarios.py`. Each one takes a
backend and a size, and returns a domain and an operation:

```python
@scenario("Load one aggregate", axis="rows stored", expect="flat", backends=DATABASES)
def load_by_rows(backend: str, n: int) -> tuple[Domain, Operation]:
    domain, model = shop_domain(backend)
    repo = domain.repository_for(model.Order)
    with domain.domain_context():
        orders = [repo.add(model.make()) for _ in range(n)]
    return domain, Operation(lambda _: repo.get(orders[0].id))
```

- `axis` names what the size counts, and `expect` says whether the cost should be
  `flat` or `linear` in it.
- `needs` gives the number of statements a hand-written version would send at size
  `n`.
- `Operation(prepare=...)` builds the input before each run. Its cost is left out.
- `Operation(handled=...)` returns how many items the result covers. The audit
  then checks the operation with 150 items.

# Moving Between Event Stores

## The Problem

An application often starts on one event store and later needs another. A
team starts on the `sql` store in a SQLite file, then moves to `message_db` on
PostgreSQL.

Changing the `[event_store]` provider in `domain.toml` points the domain at an
empty store. Event-sourced aggregates then load as if they were never created,
and every subscription starts again from the first message.

Two parts of the old store must not be copied as they are:

- **Global positions.** Each store numbers its messages across the whole store.
  The new store numbers the copied messages again. The copy leaves out the
  subscription streams, and a PostgreSQL sequence can leave gaps. The `memory`
  and `message_db` stores also give each snapshot row a global position. A
  subscription's saved position is a global position, so it has no meaning in
  the new store.
- **Subscription state.** Each subscription keeps its read position in a
  `position-<subscriber>-<category>` stream. A subscription that failed on a
  message also writes `failed-*` and `recovery-*` streams. These records point
  at global positions in the old store.

The `memory` store keeps its events in the memory of one process. A separate
script cannot read them, so this pattern does not move a `memory` store.

---

## The Pattern

Copy the events and commands stream by stream, and rebuild the subscription
positions in the new store.

1. Keep the server running until every subscription has processed every
   message, and every failed message has succeeded on a retry or has been
   replayed or purged from the dead letter queue.
2. Stop every process that writes to the store: the server, the API and any
   worker. On a clean stop, the server writes each subscription's position.
3. Check that `protean subscriptions status` shows a lag of 0 for every
   event-store subscription to a category that holds messages. A subscription
   to `$all` can show a higher lag when it has caught up, and so can one whose
   handler sets `source_stream`. The script checks the position of both.
4. Read the old store in global order, and write each event and command to the
   same stream in the new store, at the same stream position.
5. Point every subscription at the last message in the new store.

Stream positions carry over unchanged, because each stream starts at 0 and has
no gaps in every store. An aggregate's version is its stream position, so
optimistic concurrency keeps working on the copied aggregates.

Once the subscriptions have caught up, they have no messages left to process in
the old store. In the new store, their position is the last message, so they
process only the messages written after the move.

---

## How Protean Supports It

`domain.event_store.read_all("$all")` returns every message in the store in
global order, page by page. It leaves out snapshot rows. A snapshot holds an
aggregate's state at one version, and the repository rebuilds that state from
the copied events.

Each message's metadata holds its stream name, its type and its stream
position. The script writes the message back with
`expected_version=position - 1`. The new store raises `ExpectedVersionError`
when the stream does not already hold every earlier message, so the copy stops
at the first message that would land at a different position.

The script calls `_write_message` on the event store. `EventStore` has no
public method that writes a stored message as it is. The server writes each
subscription's `Read` position message through the same method.

The new store stamps each row with the time of the copy. Each message's
`headers.time` keeps the time of the original write. A temporal query,
`repository.get(id, as_of=...)`, reads the row time. On the new store it finds
no events before the move, and it returns an aggregate's full state for any
time after the move.

---

## Applying the Pattern

[Move to Another Event Store](../guides/change-state/move-event-store.md) gives the
steps and the script:

- **Pending work:** Clear the dead letter queue in
  [Finish the pending work](../guides/change-state/move-event-store.md#finish-the-pending-work).
- **Configuration:** Name the new store in `[event_store]` in
  [Point the configuration at the new store](../guides/change-state/move-event-store.md#point-the-configuration-at-the-new-store).
- **New store:** Create the tables in
  [Prepare the new store](../guides/change-state/move-event-store.md#prepare-the-new-store).
- **Lag check:** Stop the move when a subscription has messages left to process, in
  [Check that every subscription has caught up](../guides/change-state/move-event-store.md#check-that-every-subscription-has-caught-up).
- **Failed messages:** Stop the move while a failed message is not resolved or purged, in
  [Check that no failed message is left](../guides/change-state/move-event-store.md#check-that-no-failed-message-is-left).
- **Messages:** Write each message at its old stream position in
  [Copy the events and commands](../guides/change-state/move-event-store.md#copy-the-events-and-commands).
- **Subscriptions:** Write the new subscription positions in
  [Move each subscription to the end](../guides/change-state/move-event-store.md#move-each-subscription-to-the-end).
- **Run:** Move a SQLite `sql` store to Message DB in
  [Run the move](../guides/change-state/move-event-store.md#run-the-move).
- **Pending work after the switch:** Return to the old store and clear it in
  [Clear pending work the script finds](../guides/change-state/move-event-store.md#clear-pending-work-the-script-finds).
- **Failed run:** Clear the new store before a second run in
  [Run the move again after a failure](../guides/change-state/move-event-store.md#run-the-move-again-after-a-failure).
- **Snapshots:** Create snapshots in the new store in
  [Write the snapshots](../guides/change-state/move-event-store.md#write-the-snapshots).

---

## Anti-Patterns

### Copying the subscription position streams

A copied `position-*` stream holds a global position from the old store. When
the new store numbers its messages differently, the subscription skips
messages or processes them twice.

### Moving while the application runs

A handler or an API request that writes during the copy adds a message to the
old store after the script has read past it. The new store never receives
that message.

### Copying a store with failed messages

A subscription that resumes in the new store has no `failed-*` record of the
messages it could not process. Those messages stay unprocessed.

---

## When Not to Use

- **A new application with no events yet.** Change the configuration and
  start.
- **Moving one database's data to another database with the same store.** Copy
  the database with its own tools, such as `pg_dump`. Every position stays the
  same, so the subscriptions need no change.

---

## Summary

| Part of the old store | What the script does |
|-----------------------|----------------------|
| Events and commands | Copies them to the same stream, at the same stream position |
| Message ids and metadata | Copies them unchanged |
| Row write times | The new store stamps each row with the time of the copy |
| Snapshots | Leaves them behind. The new store writes them on load, or with `protean snapshot create` |
| `position-*` streams | Writes one new `Read` message at the new store's last global position |
| `failed-*` and `recovery-*` streams | Leaves them behind. Stops the move while a failed message is not resolved or purged |

---
section: true
order: 430
checklist: migrate-data
---
## Event handler and projector categories get the domain prefix

**Behaviour change, event handlers that set `stream_category` or
`source_stream`, and projectors that set `stream_categories`.** Protean now
prefixes each of these values with the domain name when the value has no `::`.
In a domain named `ecommerce`, `stream_category="all_orders"` registers as
`ecommerce::all_orders`, which is the category an aggregate with
`stream_category="all_orders"` writes to. Two values stay as written: `$all`,
and a value that already contains `::`, such as `billing::invoice`.

An aggregate's category follows a different rule. Protean prefixes it even
when it contains `::`, so an aggregate with `stream_category="billing::invoice"`
in a domain named `ecommerce` writes to `ecommerce::billing::invoice`. To read
that aggregate, a handler names `ecommerce::billing::invoice` or uses
`part_of`.

The handler and the projector now read the same streams on the memory store
and on Message DB. Before, Message DB delivered nothing to a bare category, and
the memory store delivered the events because its category match was looser.
A bare `source_stream` never matched before, because the origin stream in an
event's metadata always carries the domain prefix.

The category also names the handler's position stream
(`position-<Handler>-<category>`) and its dead-letter stream
(`<category>:dlq`). A handler with a bare category finds no stored position under
the prefixed name, so at its first start after the upgrade it reads the
category from the first event. On Message DB, the handler never received these
events before, so it now handles every event the category already holds. Check
that its side effects are safe to run for past events before you deploy. The
positions and dead-letter messages stored under the bare name stay where they
are.

A handler that read streams written without a domain prefix, for example by a
producer outside Protean, can no longer name them with a bare value. Subscribe
it to `$all` and filter the events in the handler, or consume the stream with
a [subscriber](../consume-state/subscribers.md).

Code that compares `meta_.stream_category` to a bare string compares it to the
prefixed value:

```python
# fragment
assert OrderReportHandler.meta_.stream_category == "ecommerce::all_orders"
```

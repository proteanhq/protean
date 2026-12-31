# Finding the seam

The boundary between the two contexts is usually already in the code, though
nothing names it. These signals show where it is.

## The signals

### A circular cluster dependency

Two aggregate clusters hold identity references at each other, forming a cycle.
`Order` points at its `Shipment`, `Shipment` points back at its `Order`. `check`
reports this as `CIRCULAR_CLUSTER_DEPENDENCY`, once per cluster in the cycle.

A cycle means neither cluster can be understood, loaded, or changed on its own.
That is the clearest sign the two belong in separate contexts, each owning its
own side and learning about the other's changes across a boundary.

### Fields that hold another aggregate's identity

An aggregate links to another by a field of its identity type, such as
`order_id: OrderId`. `check` reports nothing for a link in one direction. One such
link is normal inside a single context. Many links between two groups of
aggregates show a seam.

### Two languages

The strongest signal is not in the code. When the same word means two things,
you have two contexts. An "order" in sales is a customer's intent to buy; an
"order" in fulfilment is a picking-and-packing job. When one team says "ship" and
the other says "dispatch" for the same act, or when a field matters to one group
and is dead weight to the other, the boundary is already drawn in the language.

## Sorting the aggregates

Once you see the seam, sort each aggregate onto one side of it. Ask which
context's language owns the aggregate and which context changes it. `Order`,
`Cart`, and `Payment` speak sales; `Shipment`, `Pick`, and `Manifest` speak
fulfilment. An aggregate that seems to belong to both is usually two aggregates
under one name, and the split is the moment to separate them.

The references crossing the seam are the work list for the rewrite. Each one
becomes an event published by the owning context and consumed by the other. See
[event integration across the seam](event-integration.md).

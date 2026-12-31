---
section: true
order: 450
checklist: migrate-data
---
## A Unit of Work refuses the work of another domain

A Unit of Work started under one domain's context joined an open Unit of Work of
another domain. Both domains' repositories then shared one database session per
provider name, and a row could land in the other domain's database.

`TransactionError` is now raised in these cases:

- A Unit of Work starts under one domain's context inside an open Unit of Work
  of another domain.
- A repository of one domain reads or writes inside an open Unit of Work of
  another domain. Event-sourced and projection repositories raise too.
- `add()` runs with no Unit of Work open, on a repository of a domain other than
  the active one. `add()` starts its Unit of Work in the active domain.
- An aggregate that is not event-sourced reads the stored children of a child
  entity field inside an open Unit of Work of another domain. The aggregate
  reads them when it is built or loaded, also when a DAO from `outside_uow()`
  loads it. A list of child entities, such as `list[OrderItem]`, reads nothing when the
  constructor receives its children. A single child entity, such as
  `OrderItem | None`, reads nothing when the constructor receives its child or
  `None`.
- `rebuild_projection()` or `rebuild_all_projections()` of one domain runs inside
  an open Unit of Work of another domain.
- A synchronous event handler of one domain sends a synchronous command under
  another domain's context. In 0.18 the command's rows went to the right
  database when the event handler had used no repository of its own domain. The
  event handler runs after the commit, so the first domain's rows are already
  stored when the error is raised.

```python
# fragment
with sales.domain_context():
    with UnitOfWork():
        sales.repository_for(Order).add(order)
        with billing.domain_context():
            with UnitOfWork():
                billing.repository_for(Invoice).add(invoice)
# TransactionError: Domain 'Billing' cannot work inside a UnitOfWork started in
# domain 'Sales'. Run each domain's work in its own domain context, outside the
# other domain's UnitOfWork.
```

End the first domain's Unit of Work before the second domain's work starts:

```python
# fragment
with sales.domain_context():
    with UnitOfWork():
        sales.repository_for(Order).add(order)

with billing.domain_context():
    with UnitOfWork():
        billing.repository_for(Invoice).add(invoice)
```

The two Units of Work are separate transactions. When the second one fails, the
first one stays committed.

The Unit of Work of a command handler or an event handler starts in the active
domain. Move the other domain's work out of the handler. Nested Units of Work of
one domain still join the outermost one.

A synchronous command is stored in its domain's event store before its handler's
Unit of Work starts. When that Unit of Work raises `TransactionError`, the stored
command stays there, and no handler runs it later. Send the command again outside
the other domain's Unit of Work.

Rows and events written before the upgrade stay where they are. If your code ran
one of these cases, look in each domain's database for rows of the other domain.
Events of an event-sourced aggregate could go to the other domain's event store,
so look there too.

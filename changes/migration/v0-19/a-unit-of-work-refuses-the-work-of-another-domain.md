---
section: true
order: 450
checklist: migrate-data
---
## A Unit of Work refuses the work of another domain

A Unit of Work started under one domain's context joined an open Unit of Work of
another domain. Both domains' repositories then shared one database session per
provider name, and a row could land in the other domain's database.

Protean now raises `TransactionError` when a Unit of Work, a repository or a projection
rebuild of one domain works inside an open Unit of Work of another domain.
[`TransactionError`](../../reference/exceptions.md#transactionerror) lists each case.

One case also raises when the event handler uses no repository of its own domain: a
synchronous event handler of one domain sends a synchronous command under another
domain's context. In 0.18, the rows of that command went to the right database. The
event handler runs after the commit, so the first domain's rows are already stored when
Protean raises the error.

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

Move the other domain's work out of a command handler or an event handler. Nested Units
of Work of one domain still join the outermost one.

When the handler of a synchronous command raises this `TransactionError`,
[no handler runs the stored command later](../../reference/exceptions.md#transactionerror). Send the
command again outside the other domain's Unit of Work.

Rows and events written before the upgrade stay where they are. If your code ran
one of these cases, look in each domain's database for rows of the other domain.
Events of an event-sourced aggregate could go to the other domain's event store,
so look there too.

# Retrieve Aggregates

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to load an [aggregate](../domain-definition/aggregates.md) and how to query
for a list of them. To learn what a repository is for, see
[Repositories](../../concepts/building-blocks/repositories.md).

## Get an aggregate by its identity

Pass the identity to the repository's `get()`:

```python hl_lines="19 23"
--8<-- "guides/change-state/001/domain.py:full"
```

1.  Identity is explicitly set to **1**.

```shell hl_lines="1"
In [1]: domain.repository_for(Person).get("1")
Out[1]: <Person: Person object (person_id: 1)>
```

`get()` raises `ObjectNotFoundError` when no aggregate has that identity.

## Load the sample data {#sample-data}

The examples below query this `Person` aggregate:

```python hl_lines="7-10"
--8<-- "guides/change-state/005/domain.py:full"
```

Activate the domain and add six people:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:seed"
```

In your application, put each query in a method of a
[custom repository](./repositories.md#defining-a-custom-repository), and call it on
`self` instead of `repository`.

## Find one aggregate by its fields {#find_by}

Pass one or more field values to `find_by()`:

```shell
In [1]: person = repository.find_by(age=36, country="CA")

In [2]: person.name
Out[2]: 'Jane Doe'
```

`find_by()` raises `ObjectNotFoundError` when nothing matches, and
`TooManyObjectsError` when more than one aggregate matches.

## Find the matches {#find}

Import `Q`, and pass a condition to `find()`:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:import_q"
```

```shell
In [1]: results = repository.find(Q(country="CA"))

In [2]: results.total
Out[2]: 5

In [3]: [p.name for p in results.items]
Out[3]: ['John Doe', 'Jane Doe', 'Baby Doe', 'Boy Doe', 'Girl Doe']
```

Join two conditions with `&` to require both:

```shell
In [1]: results = repository.find(Q(country="CA") & Q(age__gte=18))

In [2]: [p.name for p in results.items]
Out[2]: ['John Doe', 'Jane Doe']
```

`find()` returns a [`ResultSet`](../../reference/api/queryset.md#resultset). It holds at
most 100 items, unless the aggregate sets another `limit`. Its `total` counts every
match. [Page through results](#pagination) shows how to get the rest.

## Check that a match exists {#exists}

Pass a condition to `exists()`:

```shell
In [1]: repository.exists(Q(country="US"))
Out[1]: True

In [2]: repository.exists(Q(country="UK"))
Out[2]: False
```

It returns `False` when nothing matches, and raises no error. It takes joined
conditions too:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:exists_method"
```

## Build a query {#queryset}

Start from the repository's `query` when you need to sort, page or count. It returns a
[`QuerySet`](../../reference/api/queryset.md):

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:queryset"
```

To query a projection, start from
[`domain.view_for(ProjectionClass).query`](../consume-state/projections.md#querying-projections)
instead.

### Filter and exclude records {#filter-and-exclude}

Call `filter()` to keep the records that match every condition. Call `all()` to run
the query:

```shell
In [1]: people = repository.query.filter(age__gte=18, country="CA").all().items

In [2]: [person.name for person in people]
Out[2]: ['John Doe', 'Jane Doe']
```

Call `exclude()` to drop the records that match:

```shell
In [1]: people = repository.query.exclude(country="US").all().items

In [2]: [person.name for person in people]
Out[2]: ['John Doe', 'Jane Doe', 'Baby Doe', 'Boy Doe', 'Girl Doe']
```

With several conditions, `exclude()` drops a record that matches any one of them.
`exclude(country="US", age__gte=18)` drops every person in the US and every adult. To
drop only the adults in the US, [negate a `Q` object](#not).

On every database, `exclude(country="US")` keeps a person with no `country`. To get only
people with a `country`, add a filter on `isnull`:

```python
--8<-- "guides/change-state/retrieve-aggregates/007/domain.py:with_a_value"
```

### Chain calls {#chaining-operations}

Each call returns a new QuerySet and leaves the original as it was, so you can chain
calls:

```shell
In [1]: adults_in_ca = repository.query.filter(age__gte=18).filter(country="CA").order_by("name").all().items

In [2]: [f"{person.name}, {person.age}" for person in adults_in_ca]
Out[2]: ['Jane Doe, 36', 'John Doe, 38']
```

[Lazy evaluation and caching](../../concepts/internals/query-system.md#lazy-evaluation-and-caching)
explains when a chain reads the database.

### Name the query in a repository {#using-querysets-in-repository-methods}

Give each query a method with a name from your domain:

```python hl_lines="5 9-12"
# fragment
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:repository"
```

## Choose a lookup {#filtering-criteria}

Add a lookup to a field name after two underscores. A field name alone means `exact`:

```shell
In [1]: repository.query.filter(name__contains="Doe").all().total
Out[1]: 5

In [2]: repository.query.filter(age__gt=10, age__lt=40).all().total
Out[2]: 3

In [3]: repository.query.filter(name__in=["John Doe", "Jane Doe"]).all().total
Out[3]: 2
```

[Lookups](../../reference/api/queryset.md#lookups) lists every lookup. To match an item
in a list field, pass a list to `contains`, as in `tags__contains=["a"]`. Not every
database can run a lookup on a list, set or dict field. A lookup that the database does
not register raises `NotImplementedError`.
[Lookup support](../../concepts/internals/query-system.md#lookup-support-across-adapters)
gives the result of each other case for your database.

Use `isnull` for a field that may be unset:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/002/domain.py:article"

--8<-- "guides/change-state/retrieve-aggregates/002/domain.py:isnull"
```

### Filter on a value object {#filtering-on-a-value-object}

Name an attribute of a value object by its path: the field name, two underscores, and
the attribute name. `filter()`, `exclude()`, `order_by()`, `only()`, `find_by()` and
`F` all take a path:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/006/domain.py:shipment"

--8<-- "guides/change-state/retrieve-aggregates/006/domain.py:path"
```

Use the names of the domain. A stored name, such as `destination_city` or a
[renamed column](database-models.md#renaming-a-stored-column), raises `KeyError`, and
the message gives the name to use. An unknown name and a whole value object raise
`KeyError` too.

### Filter child entities by their parent

Name the parent of a child entity by its link. For `items: list[OrderItem]` on `Order`,
the link is `order_id`, whatever the identifier of `Order` is called. When the field
sets `via`, take the name from the table in
[The name of a link in a query](../../reference/fields/association-fields.md#link-name-in-a-query).

### Compare two fields with `F` {#comparing-two-fields-with-f}

Wrap a field's name in `F` to compare with that field instead of a literal value:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/002/domain.py:import_f"
--8<-- "guides/change-state/retrieve-aggregates/002/domain.py:notification"

--8<-- "guides/change-state/retrieve-aggregates/002/domain.py:field_reference"
```

Use `F` with `exact`, `gt`, `gte`, `lt` or `lte` on the memory adapter and SQL
databases. `iexact`, `contains`, `startswith` and `endswith` on a text field also take
it. `F` takes a field name, and no arithmetic such as `F("a") + 1`. On Elasticsearch it
raises `NotImplementedError`.

## Combine conditions with `Q` {#complex-queries-with-q-objects}

Import `Q`:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:import_q"
```

Join conditions with `&` to require all of them:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:q_and"
```

Join them with `|` to match any of them:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:q_or"
```

Nest them with parentheses:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:q_nested"
```

You can pass `Q` objects and keyword arguments together. A record must match all of
them:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:q_mixed"
```

### Negate a condition {#not}

Put `~` before a `Q` object to drop the records that match it:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:q_not"
```

`~` negates the whole expression that it wraps:

- `~(Q(country="US") | Q(country="CA"))` matches people in neither country.
- `~(Q(country="US") & Q(age__gte=18))` matches everyone except adults in the US.
  `~Q(country="US", age__gte=18)` means the same.

On every database, `~Q(country="US")` also matches a person with no `country`. Join
`Q(country__isnull=False)` with `&` to leave them out.
[Negated conditions](../../reference/api/queryset.md#negated-conditions) states the full
rule.

## Reuse criteria {#composable-query-functions}

When several places need the same criteria, write a function that returns a `Q` object:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:import_q"
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:import_datetime"
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:functions"
```

Combine the functions with `&`, `|` and `~`:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:compose"
```

Pass them to `filter()` when you need to sort or page:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:queryset"
```

Call them in a custom repository's methods:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:repository"
```

### Check the same rule in memory {#structuring-as-specifications}

Start with functions that return a `Q`. Write a
[specification](https://martinfowler.com/apsupp/spec.pdf) class only when you also need
to test one loaded aggregate against the rule. For example, you query for overdue
orders, and an event handler checks whether one order is overdue. Start with a base
class:

```python
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:import_abc"
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:import_q"
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:specification"
```

Write one class for each rule:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:concrete_specifications"
```

Pass `to_query()` to `find()` to query the database. Call `is_satisfied_by()` to check
an aggregate in memory:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/003/domain.py:use_specifications"
```

## Sort results {#sorting-results}

Pass a field name to `order_by()`. Put `-` before the name for descending order:

```shell
In [1]: people = repository.query.order_by("-age").all().items

In [2]: [(person.name, person.age) for person in people]
Out[2]:
[('John Roe', 41),
 ('John Doe', 38),
 ('Jane Doe', 36),
 ('Girl Doe', 11),
 ('Boy Doe', 8),
 ('Baby Doe', 3)]
```

Pass a list to sort by several fields:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:order_by_fields"
```

[Sort order of empty fields](../../reference/adapters/database/index.md#sort-order-of-empty-fields)
states where a record with an empty field goes.

## Page through results {#pagination}

A query returns at most 100 records by default. Call `limit()` to set another limit for
one query, or pass `None` for no limit:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:limit"
```

To change the default for every query on an aggregate, set `limit` on the class:

```python hl_lines="2"
# fragment
--8<-- "guides/change-state/retrieve-aggregates/004/domain.py:limit"
```

Call `offset()` with `limit()` to fetch one page:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:get_page"
```

Read the page details from the result:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:pagination"
```

Call `to_dict()` to get the items and the page details together:

```shell
In [1]: result = repository.query.all()

In [2]: result
Out[2]: <ResultSet: 6 items>

In [3]: result.to_dict()
Out[3]:
{'offset': 0,
 'limit': 100,
 'total': 6,
 'page': 1,
 'page_size': 100,
 'total_pages': 1,
 'has_next': False,
 'has_prev': False,
 'items': [<Person: Person object (id: 84cac5ae-8272-4936-aa45-9342abe05513)>,
  <Person: Person object (id: aec03bb7-a97d-4722-9e10-fa5c324aa69b)>,
  <Person: Person object (id: 0b6314e9-e9b0-4456-bf04-1b0e05af1bf2)>,
  <Person: Person object (id: 1be4b9cd-deb0-4c07-bdfc-b2dba119f7a0)>,
  <Person: Person object (id: c5730eb0-9638-4d9d-8617-c2b3270be859)>,
  <Person: Person object (id: 4683a592-ffd5-4f01-84bc-02401c785922)>]}
```

The QuerySet has the same page details, and reading one runs the query:

```shell
In [1]: query = repository.query.filter(country="CA").order_by("age")

In [2]: query.total
Out[2]: 5

In [3]: query.first.name
Out[3]: 'Baby Doe'

In [4]: query.last.name
Out[4]: 'John Doe'
```

### Skip the total {#fetching-items-without-a-total}

Pass `with_total=False` to `all()` when you need only the items. On a SQL database this
saves the second query that counts the matches:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:with_total"
```

Do not read `total` from that result. On the memory and SQL databases it holds the
number of items on the page.

## Count matches {#counting-matches}

Call `count()` when you need only the number of matches. The database counts them, and
Protean builds no aggregates:

```shell
In [1]: repository.query.filter(country="CA").count()
Out[1]: 5
```

`count()` also works on a query with `only()`.

## Fetch some of the fields {#projecting-fields-with-only}

Pass field names to `only()` when you do not need whole aggregates, for example in an
export:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:only"
```

You get read-only [`Record`](../../reference/api/queryset.md#record) objects. Each one
holds the fields you named and the identifier:

```shell
In [1]: record = repository.query.only("name").all().first
In [2]: record.name
Out[2]: 'John Doe'
In [3]: record.id          # the identifier is always fetched
Out[3]: '8c2e...'
In [4]: record["name"]     # item access works too
Out[4]: 'John Doe'
```

Name every field that you read. A field that you did not name raises an error, and so
does setting a value:

```python
# fragment
record = repository.query.only("name").all().first
record.age          # AttributeError: 'age' was not fetched
record.name = "X"   # NotSupportedError: Records are read-only
```

Leave out `only()` when you call `update()` or `delete()`. Both raise
`NotSupportedError` with it.

## Update or delete in bulk {#bulk-operations}

### Update the matches {#update}

Load the matches, call a method on each aggregate, and save it with
`repository.add()`. The aggregate then checks its invariants and raises its events.

!!! warning "Deprecated in 0.18.0, removed in 0.20.0"
    `update()` sets fields without calling a method of the aggregate, so the events
    of the change are never raised. A call emits `RemovedInProtean020Warning`. See the
    [migration note](../migration/v0-18.md#daoupdate-and-querysetupdate-are-deprecated).

Existing code may still call `update()`. It changes at most 100 matches, unless the
aggregate sets another `limit`, and returns the number it changed. Call `limit(None)`
first to change every match, or up to 10,000 matches on Elasticsearch:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:update"
```

### Delete the matches {#delete}

Call `delete()` on a filtered query. It loads each match, deletes it, and returns the
number it deleted:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:delete"
```

One call deletes at most 100 matches, unless the aggregate sets another `limit`. Call
`limit(None)` first to delete every match, or up to 10,000 matches on Elasticsearch:

```python
# fragment
repository.query.filter(country="CA").limit(None).delete()
```

## Fix stored data that fails a check {#checks-on-load}

A load runs the field checks and the `post` invariants. When you tighten a rule, or a
script writes to the database directly, a stored record can break a check. The load
then raises `ValidationError`:

```shell
In [1]: repository.get("1")
ValidationError: {'name': ['String should have at most 50 characters']}
```

1. Find the field in the error. For a `post` invariant, the key is the one that the
   invariant uses.
2. Write a data migration that corrects every stored row that breaks the rule.
3. Run the migration, then load the aggregate again.

[Rebuild mode](../../reference/domain-elements/object-model.md#rebuild-mode) lists the
checks that a load runs. For an event-sourced aggregate, see
[Snapshots](./snapshots.md).

## Run a raw query {#raw-queries}

Use `raw()` when the QuerySet methods cannot express a query. Write the query in the
language of the database: SQL on a SQL database, and a JSON string on the memory
database:

```python
--8<-- "guides/change-state/retrieve-aggregates/001/domain.py:raw"
```

On a SQL database, write a placeholder such as `:name` for each value that a user
supplies, and pass the values in a dict as the second argument.
[`QuerySet.raw`][protean.core.queryset.QuerySet.raw] lists what `raw()` ignores and
raises.

!!! warning
    A raw query ties your code to one kind of database.

## Add an index for a frequent query {#query-performance}

Declare an index on the aggregate for the fields that a frequent query filters and
sorts on:

```python
# fragment
--8<-- "guides/change-state/retrieve-aggregates/005/domain.py:index"
```

This index serves `filter(country="US").order_by("-age")`. See
[Declaring Indexes](../domain-definition/indexes.md) for the steps, and
[Index Aggregates for Query Paths](../../patterns/index-aggregates-for-query-paths.md)
to choose what to index.

---

!!! seealso "See also"
    **Concept overview:** [Repositories](../../concepts/building-blocks/repositories.md): The role of repositories in DDD and how Protean implements the pattern.

    **Related guides:**

    - [Repositories](./repositories.md): Define custom repositories with domain-named query methods.
    - [Persist Aggregates](./persist-aggregates.md): Save and update aggregates through repositories.
    - [Declaring Indexes](../domain-definition/indexes.md): Index the fields your queries filter and sort on.

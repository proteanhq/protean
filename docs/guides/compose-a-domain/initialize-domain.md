# Initialize the domain

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

The domain is initialized by calling the `init` method.

```python
--8<-- "guides/compose-a-domain/initialize-domain/001/domain.py:init"
```

## `Domain.init()`

When you call `init`, Protean does the following:

### 1. Traverse the domain model

By default, Protean traverses the directory structure under the domain file
to discover domain elements. You can control this behavior with the `traverse`
flag:

```python
--8<-- "guides/compose-a-domain/initialize-domain/002/domain.py:init-without-traversal"
```

If you choose to not traverse, Protean will not be able to detect domain
elements automatically. ***You are responsible for registering each element
with the domain explicitly***.

### 2. Construct the object graph

Protean constructs a graph of all elements registered with a domain and
exposes them in a registry.

```python hl_lines="23-32"
--8<-- "guides/compose-a-domain/016/domain.py:full"
```

### 3. Initialize dependencies

`domain.init()` connects to the underlying infra, tests access, and makes the
infra available to the rest of the system.

By default, a protean domain is configured to use in-memory replacements for
infrastructure, like databases, brokers, and caches. They are useful for
testing and prototyping. But for production purposes, you will want to choose
a database that actually persists data.

```python hl_lines="5-8 10"
--8<-- "guides/compose-a-domain/017/domain.py:full"
```

In the example above, the domain activates an SQLite database repository and
makes it available for domain elements for further use.

Refer to [Configuration handling](../../reference/configuration/index.md) to understand the different ways to configure
the domain.

### 4. Validate Domain Model

In the final part of domain initialization, Protean performs additional setup
tasks on domain elements. Protean also runs checks to confirm that the domain
model is specified correctly.

Examples of checks include:

1. Resolving references that were specified as Strings, like:

```python
# fragment
--8<-- "guides/compose-a-domain/initialize-domain/003/domain.py:string-reference"
```

1. Setting up Aggregate clusters and their shared settings. Protean uses the
object graph it constructed earlier to apply the same settings, like the stream
category and database provider, to all elements under an aggregate.

1. Constructing a map of command and event types to reference when processing
incoming messages later.

1. Running checks that confirm the domain structure is valid.

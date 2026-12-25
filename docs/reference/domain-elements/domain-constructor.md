# Domain Constructor

The `Domain` class is the central composition root of a Protean application.
It registers domain elements, loads configuration, and initializes and shuts
down adapters.

```python
--8<-- "reference/domain-elements/domain-constructor/001/domain.py:constructor"
```

## Parameters

### `root_path`

**Type:** `str | None` &nbsp; **Default:** `None`

The path to the folder containing the domain file. Used for finding
configuration files and traversing domain element modules.

Resolution priority:

1. Explicit `root_path` parameter if provided
2. `DOMAIN_ROOT_PATH` environment variable if set
3. Auto-detection of caller's file location
4. Current working directory as last resort

Works under all execution contexts: standard scripts, Jupyter/IPython
notebooks, REPL, and frozen/PyInstaller applications.

```python
--8<-- "reference/domain-elements/domain-constructor/002/domain.py:explicit"
```

```python
--8<-- "reference/domain-elements/domain-constructor/003/domain.py:environment"
```

```python
--8<-- "reference/domain-elements/domain-constructor/004/domain.py:auto"
```

### `name`

**Type:** `str` &nbsp; **Default:** `""` (the caller's module name)

The name of the domain, used in event type construction, logging, and
stream naming.

```python
--8<-- "reference/domain-elements/domain-constructor/005/domain.py:explicit"
```

```python
--8<-- "reference/domain-elements/domain-constructor/006/domain.py:default"
```

### `config`

**Type:** `dict | None` &nbsp; **Default:** `None`

An optional configuration dictionary. With `config`, Protean reads no
configuration file. It merges the dictionary over the default configuration
and applies the `PROTEAN_ENV` overlay. It leaves `${VAR}` placeholders as
literal text.

Without `config`, Protean searches for a configuration file. The search starts
at the domain's [`root_path`](#root_path) and covers that folder and its two
parent folders. In each folder it takes the first of `.domain.toml`,
`domain.toml` and `pyproject.toml` that exists.

```python
# fragment
--8<-- "reference/domain-elements/domain-constructor/008/domain.py:config"
```

See [Configuration](../configuration/index.md) for the full list of
configuration parameters.

### `identity_function`

**Type:** `Callable | None` &nbsp; **Default:** `None`

A custom function to generate identities for domain objects. Required when
`identity_strategy` is set to `"function"` in configuration.

`Domain.init()` raises `ConfigurationError` when an `identity_function` is
passed, the domain's `identity_strategy` is not `"function"`, and no `Auto`
field uses the function. An `Auto` field uses it when the field sets
`identity_strategy="function"` and has no `identity_function`, `default` or
`default_factory`.

```python
--8<-- "reference/domain-elements/domain-constructor/007/domain.py:identity_function"
```

On the `function` strategy with the `string` identity type, `Domain.init()`
raises `ConfigurationError` for a concrete aggregate, entity or database-backed
projection that relies on the added `id`. Declare that element's identifier
with the length the function returns, such as
`id: str = field(identifier=True, max_length=14, default_factory=generate_id)`.

# Domain Constructor

The `Domain` class is the central composition root of a Protean application. It registers domain elements, loads configuration, and initializes and shuts down adapters.

```
from protean import Domain

domain = Domain(
    root_path=None,
    name=None,
    config=None,
    identity_function=None,
)
```

## Parameters

### `root_path`

**Type:** `str | None`   **Default:** `None`

The path to the folder containing the domain file. Used for finding configuration files and traversing domain element modules.

Resolution priority:

1. Explicit `root_path` parameter if provided
1. `DOMAIN_ROOT_PATH` environment variable if set
1. Auto-detection of caller's file location
1. Current working directory as last resort

Works under all execution contexts: standard scripts, Jupyter/IPython notebooks, REPL, and frozen/PyInstaller applications.

```
# Explicit root path
domain = Domain(root_path="/path/to/domain")
```

```
# Using environment variable
# export DOMAIN_ROOT_PATH="/path/to/domain"
domain = Domain()  # Will use DOMAIN_ROOT_PATH
```

```
# Auto-detection (uses the directory of the file where Domain is instantiated)
domain = Domain()
```

### `name`

**Type:** `str`   **Default:** `""` (the caller's module name)

The name of the domain, used in event type construction, logging, and stream naming.

```
# Explicit name
domain = Domain(name="ecommerce")
```

```
# Default name (uses module name)
domain = Domain()  # If in module 'my_app', name will be 'my_app'
```

### `config`

**Type:** `dict | None`   **Default:** `None`

An optional configuration dictionary. With `config`, Protean reads no configuration file. It merges the dictionary over the default configuration and applies the `PROTEAN_ENV` overlay. It leaves `${VAR}` placeholders as literal text.

Without `config`, Protean searches for a configuration file. The search starts at the domain's [`root_path`](#root_path) and covers that folder and its two parent folders. In each folder it takes the first of `.domain.toml`, `domain.toml` and `pyproject.toml` that exists.

```
# fragment
import os

from protean import Domain

domain = Domain(
    config={
        "identity_strategy": "uuid",
        "databases": {
            "default": {
                "provider": "postgresql",
                "database_uri": os.environ.get(
                    "DATABASE_URL", "postgresql://user:pass@localhost/db"
                ),
            }
        },
    }
)
```

See [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md) for the full list of configuration parameters.

### `identity_function`

**Type:** `Callable | None`   **Default:** `None`

A custom function to generate identities for domain objects. Required when `identity_strategy` is set to `"function"` in configuration.

`Domain.init()` raises `ConfigurationError` when an `identity_function` is passed, the domain's `identity_strategy` is not `"function"`, and no `Auto` field uses the function. An `Auto` field uses it when the field sets `identity_strategy="function"` and has no `identity_function`, `default` or `default_factory`.

```
def generate_id():
    return "custom-id-" + str(random.randint(1000, 9999))


domain = Domain(
    config={"identity_strategy": "function"},
    identity_function=generate_id,
)
```

On the `function` strategy with the `string` identity type, `Domain.init()` raises `ConfigurationError` for a concrete aggregate, entity or database-backed projection that relies on the added `id`. Declare that element's identifier with the length the function returns, such as `id: str = field(identifier=True, max_length=14, default_factory=generate_id)`.

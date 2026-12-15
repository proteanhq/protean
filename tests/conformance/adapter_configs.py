"""The configuration each conformance run uses for an adapter in this repository.

The conformance plugin and ``protean test`` both read this table, so it lists
each adapter and target once.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from tests.shared import (
    ELASTICSEARCH_URI,
    MARIADB_URI,
    MESSAGE_DB_URI,
    MSSQL_URI,
    MYSQL_URI,
    POSTGRES_PSYCOPG2_URI,
    POSTGRES_URI,
    REDIS_URI,
)

# A working configuration for each built-in adapter in this repository's
# Docker services, keyed by port and name. The name is the adapter's
# registered name, or a target: a second configuration of a registered
# adapter, whose ``provider`` names that adapter.
BUILTIN_ADAPTER_CONFIGS: dict[tuple[str, str], dict[str, Any]] = {
    ("database", "memory"): {"provider": "memory"},
    ("database", "postgresql"): {
        "provider": "postgresql",
        "database_uri": POSTGRES_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
    # The same provider on psycopg2, the fallback driver.
    ("database", "postgresql_psycopg2"): {
        "provider": "postgresql",
        "database_uri": POSTGRES_PSYCOPG2_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
    ("database", "elasticsearch"): {
        "provider": "elasticsearch",
        "database": "elasticsearch",
        "database_uri": ELASTICSEARCH_URI,
    },
    # A file per process, as for the sql event store below.
    ("database", "sqlite"): {
        "provider": "sqlite",
        "database_uri": "sqlite:///"
        + str(
            Path(tempfile.gettempdir()) / f"protean-conformance-sqlite-{os.getpid()}.db"
        ),
    },
    ("database", "mssql"): {
        "provider": "mssql",
        "database_uri": MSSQL_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
    ("database", "mysql"): {
        "provider": "mysql",
        "database_uri": MYSQL_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
    # The mysql provider on MariaDB, under the "mariadb" dialect name.
    ("database", "mariadb"): {
        "provider": "mysql",
        "database_uri": MARIADB_URI,
        "pool_size": 1,
        "max_overflow": 2,
    },
    ("broker", "inline"): {"provider": "inline"},
    # Redis database numbers differ from the other Redis-backed suites, so this
    # run does not read keys another suite left behind.
    ("broker", "redis"): {"provider": "redis", "URI": f"{REDIS_URI}/8", "TTL": 300},
    ("broker", "redis_pubsub"): {
        "provider": "redis_pubsub",
        "URI": f"{REDIS_URI}/11",
        "TTL": 300,
    },
    ("cache", "memory"): {"provider": "memory", "TTL": 300},
    ("cache", "redis"): {"provider": "redis", "URI": f"{REDIS_URI}/15", "TTL": 300},
    ("event_store", "memory"): {"provider": "memory"},
    ("event_store", "message_db"): {
        "provider": "message_db",
        "database_uri": MESSAGE_DB_URI,
    },
    # A file per process, so two runs on one machine do not share a store.
    # The PostgreSQL run passes its database_uri in --adapter-config.
    ("event_store", "sql"): {
        "provider": "sql",
        "database_uri": "sqlite:///"
        + str(
            Path(tempfile.gettempdir()) / f"protean-conformance-sql-{os.getpid()}.db"
        ),
    },
}


def provider_of(port: str, name: str) -> str:
    """Return the registered adapter ``name`` runs on: its own, or a target's."""
    return BUILTIN_ADAPTER_CONFIGS.get((port, name), {}).get("provider", name)

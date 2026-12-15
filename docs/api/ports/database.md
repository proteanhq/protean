# DatabasePort

The database Ports are the contract a database adapter implements.
Every database adapter implements `DatabasePort`. Two sub-protocols add members
for a capability flag:

- `RawQueryDatabasePort` adds `raw()`. An adapter that declares
  `DatabaseCapabilities.RAW_QUERIES` implements it.
- `SchemaMigrationDatabasePort` adds `metadata` and `schema_migrator()`. An
  adapter that declares `DatabaseCapabilities.SCHEMA_MIGRATIONS` implements it.

Protean wraps each adapter in the `Database` service, and
`domain.databases[name]` returns the service. The service refuses an adapter
that declares one of the two flags without subclassing its sub-protocol.

See [Database Adapters](../../reference/adapters/database/index.md) for
concrete adapter configuration, and
[Custom Database Adapters](../../reference/adapters/database/custom-databases.md)
to write one.

::: protean.port.database.DatabasePort
    options:
      show_root_heading: false

## RawQueryDatabasePort

::: protean.port.database.RawQueryDatabasePort
    options:
      show_root_heading: false

## SchemaMigrationDatabasePort

::: protean.port.database.SchemaMigrationDatabasePort
    options:
      show_root_heading: false

## DatabaseCapabilities

::: protean.port.database.DatabaseCapabilities
    options:
      show_root_heading: false

## DatabaseHealth

::: protean.port.database.DatabaseHealth
    options:
      show_root_heading: false

## SessionProtocol

::: protean.port.database.SessionProtocol
    options:
      show_root_heading: false

## SchemaMigrator

::: protean.port.database.SchemaMigrator
    options:
      show_root_heading: false

## PoolStats

::: protean.port.health.PoolStats
    options:
      show_root_heading: false

## Database

::: protean.infra.database.Database
    options:
      show_root_heading: false

## DatabaseModelPort

::: protean.port.database.DatabaseModelPort
    options:
      show_root_heading: false

## DAOPort

An adapter's DAO class implements `DAOPort`, and subclasses the optional DAO
ports whose flags its database declares.

::: protean.port.dao.DAOPort
    options:
      show_root_heading: false

## RawQueryDAOPort

::: protean.port.dao.RawQueryDAOPort
    options:
      show_root_heading: false

## InsertIfAbsentPort

::: protean.port.dao.InsertIfAbsentPort
    options:
      show_root_heading: false

## NativeClaimPort

::: protean.port.dao.NativeClaimPort
    options:
      show_root_heading: false

## ClaimCandidatesPort

::: protean.port.dao.ClaimCandidatesPort
    options:
      show_root_heading: false

## BoundedDeletePort

::: protean.port.dao.BoundedDeletePort
    options:
      show_root_heading: false

## HoldBack

::: protean.port.dao.HoldBack
    options:
      show_root_heading: false

## DAO

Protean wraps each adapter DAO in the `DAO` service. A repository holds the
service as `_dao`.

::: protean.infra.dao.DAO
    options:
      show_root_heading: false

## LookupPort

::: protean.port.dao.LookupPort
    options:
      show_root_heading: false

::: protean.port.dao.REQUIRED_LOOKUPS
    options:
      show_root_heading: true

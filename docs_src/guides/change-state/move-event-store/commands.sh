# --8<-- [start:dead_letters]
protean eventstore dlq list --domain=my_app
# --8<-- [end:dead_letters]

# --8<-- [start:lag]
protean subscriptions status --domain=my_app
# --8<-- [end:lag]

# --8<-- [start:tables]
protean db setup --domain=my_app
# --8<-- [end:tables]

# --8<-- [start:ddl]
protean eventstore ddl --domain=my_app
# --8<-- [end:ddl]

# --8<-- [start:snapshots]
protean snapshot create --domain=my_app
# --8<-- [end:snapshots]

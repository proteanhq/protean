# --8<-- [start:setup]
protean db setup --domain my_domain
# --8<-- [end:setup]

# --8<-- [start:server]
protean --log-level DEBUG server --domain=my_domain
# --8<-- [end:server]

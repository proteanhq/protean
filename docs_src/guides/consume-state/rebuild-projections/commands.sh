# --8<-- [start:migrate]
protean db migrate --domain=my_app.ordering -m "change order summary"
# --8<-- [end:migrate]

# --8<-- [start:upgrade]
protean db upgrade --domain=my_app.ordering
# --8<-- [end:upgrade]

# --8<-- [start:rebuild]
protean projection rebuild --domain=my_app.ordering --projection=OrderSummary
# --8<-- [end:rebuild]

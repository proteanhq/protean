# --8<-- [start:dry_run]
python migrate_loyalty_tiers.py --dry-run
# --8<-- [end:dry_run]

# --8<-- [start:migrate]
python migrate_loyalty_tiers.py
# --8<-- [end:migrate]

# --8<-- [start:lag]
# Primary -- lag should stay near 0
redis-cli XINFO GROUPS crm::customer

# Backfill -- lag grows during the batch, then drains
redis-cli XINFO GROUPS crm::customer:backfill
# --8<-- [end:lag]

# --8<-- [start:groups]
redis-cli XINFO GROUPS crm::customer:backfill
# --8<-- [end:groups]

# --8<-- [start:dead_letters]
redis-cli XRANGE crm::customer:backfill:dlq - + COUNT 5
# --8<-- [end:dead_letters]

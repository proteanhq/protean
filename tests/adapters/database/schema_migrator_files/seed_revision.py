"""A migration script that inserts one ``product`` row."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    table = sa.table("product", sa.column("name", sa.String))
    op.execute(table.insert().values(name="lamp"))


def downgrade():
    pass

"""widen product name"""

# --8<-- [start:copy_from]
import sqlalchemy as sa
from alembic import op

revision = "b68c1605d74a"
down_revision = "897f0b6e51e6"

product_before = sa.Table(
    "product",
    sa.MetaData(),
    sa.Column("name", sa.String(length=50), nullable=True),
    sa.Column("price", sa.Integer(), nullable=True),
    sa.Column("id", sa.String(length=36), autoincrement=False, nullable=False),
    sa.Column("_version", sa.Integer(), nullable=True),
    sa.PrimaryKeyConstraint("id"),
    sa.UniqueConstraint("id"),
)


def upgrade() -> None:
    with op.batch_alter_table("product", copy_from=product_before) as batch_op:
        batch_op.alter_column(
            "name",
            existing_type=sa.String(length=50),
            type_=sa.String(length=100),
            existing_nullable=True,
        )


# --8<-- [end:copy_from]
def downgrade() -> None:
    with op.batch_alter_table("product") as batch_op:
        batch_op.alter_column(
            "name",
            existing_type=sa.String(length=100),
            type_=sa.String(length=50),
            existing_nullable=True,
        )

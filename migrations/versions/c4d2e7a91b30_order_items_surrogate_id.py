"""order_items: surrogate id primary key, unique (order_id, product_id)

Revision ID: c4d2e7a91b30
Revises: 8e38db3435b8
Create Date: 2026-12-20 21:00:00.000000

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c4d2e7a91b30"
down_revision = "8e38db3435b8"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("order_items_pkey", "order_items", type_="primary")
    # SERIAL fills the existing rows, so the column can be NOT NULL right away
    op.execute("ALTER TABLE order_items ADD COLUMN id SERIAL PRIMARY KEY")
    op.create_unique_constraint(
        "uq_order_items_order_id_product_id", "order_items", ["order_id", "product_id"]
    )


def downgrade():
    op.drop_constraint(
        "uq_order_items_order_id_product_id", "order_items", type_="unique"
    )
    op.drop_column("order_items", "id")  # drops its primary key and sequence too
    op.create_primary_key("order_items_pkey", "order_items", ["order_id", "product_id"])

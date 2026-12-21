"""Add optional public condition facts to products.

Revision ID: 20261220_0006
Revises: 20261219_0005
"""
from alembic import op
import sqlalchemy as sa

revision = "20261220_0006"
down_revision = "20261219_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("products") as batch:
        batch.add_column(sa.Column("condition", sa.String(20), nullable=True))
        batch.add_column(sa.Column("condition_notes", sa.Text(), nullable=True))
        batch.create_check_constraint("ck_products_condition", "condition IS NULL OR condition IN ('new', 'second_hand')")


def downgrade() -> None:
    with op.batch_alter_table("products") as batch:
        batch.drop_constraint("ck_products_condition", type_="check")
        batch.drop_column("condition_notes")
        batch.drop_column("condition")

"""Establish Alembic baseline pending approved business schema.

Revision ID: 20261219_0001
Revises:
Create Date: 2026-12-19
"""
from typing import Sequence, Union

revision: str = "20261219_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # No business DDL: confirmed schema source documents were not present.
    pass


def downgrade() -> None:
    pass


"""Add profile name and catalog delivery ETA.

Revision ID: 72ad1f4a9c10
Revises: 380d6886cdb3
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "72ad1f4a9c10"
down_revision: Union[str, Sequence[str], None] = "380d6886cdb3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("name", sa.String(length=200), nullable=True))
    op.add_column(
        "restaurants",
        sa.Column("delivery_eta_minutes", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("restaurants", "delivery_eta_minutes")
    op.drop_column("users", "name")

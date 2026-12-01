"""add shift sort_order

Revision ID: a3c5e7f9b1d4
Revises: d7f2a4c6e8b1
Create Date: 2026-12-01 12:00:00.000000

shift_definitions.sort_order: the display order of a location's shifts, which a scheduler sets
from the board. Existing rows get 0, so every location keeps its time order until someone reorders.
Adds only; no rows change.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3c5e7f9b1d4'
down_revision: Union[str, Sequence[str], None] = 'd7f2a4c6e8b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add shift_definitions.sort_order (0 for every existing shift)."""
    op.add_column(
        'shift_definitions',
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
    )


def downgrade() -> None:
    """Drop shift_definitions.sort_order."""
    op.drop_column('shift_definitions', 'sort_order')

"""add shift divider and color

Revision ID: b4d6f8a0c2e3
Revises: a3c5e7f9b1d4
Create Date: 2026-12-01 18:00:00.000000

shift_definitions.divider_below and shift_definitions.color: the line the board draws under a
shift and its background colour, which a scheduler sets from the board. Existing rows get 'auto'
(the board's old rule) and no colour, so every location looks as before until someone changes it.
Adds only; no rows change.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b4d6f8a0c2e3'
down_revision: Union[str, Sequence[str], None] = 'a3c5e7f9b1d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add shift_definitions.divider_below ('auto' for every existing shift) and color (null)."""
    op.add_column(
        'shift_definitions',
        sa.Column('divider_below', sa.String(length=10), nullable=False, server_default='auto'),
    )
    op.add_column(
        'shift_definitions',
        sa.Column('color', sa.String(length=6), nullable=True),
    )


def downgrade() -> None:
    """Drop shift_definitions.color and divider_below."""
    op.drop_column('shift_definitions', 'color')
    op.drop_column('shift_definitions', 'divider_below')

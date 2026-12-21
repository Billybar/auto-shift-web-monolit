"""add position fairness: location_weights.position_fairness

Revision ID: d8a0c2e4f6b9
Revises: c6f8a0b2d4e7
Create Date: 2026-12-21 18:00:00.000000

The new weight position_fairness (2) splits the shifts outside an employee's primary role among the
employees who can take them, in proportion to their targets, over the previous week and this one.
Every existing location gets the default, so the rule is on everywhere, as weekend_fairness is.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd8a0c2e4f6b9'
down_revision: Union[str, Sequence[str], None] = 'c6f8a0b2d4e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'location_weights',
        sa.Column('position_fairness', sa.Integer(), server_default='2', nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('location_weights', 'position_fairness')

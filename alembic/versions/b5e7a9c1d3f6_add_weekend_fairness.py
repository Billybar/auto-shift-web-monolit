"""add weekend fairness: location_weights.weekend_fairness and employee_settings.weekend_pref

Revision ID: b5e7a9c1d3f6
Revises: a4d6f8b0c2e5
Create Date: 2026-12-19 22:00:00.000000

Weekend shifts (Friday evening / night, Saturday morning / evening) pay more, so auto-assign splits
them evenly over the last 4 weeks and this one. The server defaults fill every existing row: the
weight 2 turns the split on for every location, and 'normal' is the neutral level for every employee.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b5e7a9c1d3f6'
down_revision: Union[str, Sequence[str], None] = 'a4d6f8b0c2e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

weekend_preference = sa.Enum('not_interested', 'normal', 'very_interested', name='weekendpreference')


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'location_weights',
        sa.Column('weekend_fairness', sa.Integer(), server_default='2', nullable=False),
    )
    weekend_preference.create(op.get_bind(), checkfirst=True)
    op.add_column(
        'employee_settings',
        sa.Column('weekend_pref', weekend_preference, server_default='normal', nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('employee_settings', 'weekend_pref')
    weekend_preference.drop(op.get_bind(), checkfirst=True)
    op.drop_column('location_weights', 'weekend_fairness')

"""add double_shift_pref to employee_settings

Revision ID: e7a9c1d3f5b6
Revises: d6f8b0c2e4a5
Create Date: 2026-12-19 12:00:00.000000

Whether an employee may work 2 shifts in one work day (e.g. a morning and that night), still at
least MIN_REST apart: 'not_allowed', 'normal' (a short rest between them gets the location's
rest_gap fine) or 'dont_care' (no fine). Existing rows get 'not_allowed' (today's behaviour)
through server_default. Hand-written, like the previous preference migration: autogenerate also
picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7a9c1d3f5b6'
down_revision: Union[str, Sequence[str], None] = 'd6f8b0c2e4a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

double_shift_preference = sa.Enum(
    'not_allowed', 'normal', 'dont_care', name='doubleshiftpreference',
)


def upgrade() -> None:
    """Upgrade schema."""
    double_shift_preference.create(op.get_bind(), checkfirst=True)
    op.add_column(
        'employee_settings',
        sa.Column('double_shift_pref', double_shift_preference, server_default='not_allowed', nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('employee_settings', 'double_shift_pref')
    double_shift_preference.drop(op.get_bind(), checkfirst=True)

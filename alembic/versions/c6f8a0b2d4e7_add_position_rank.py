"""add position rank: employee_positions.rank replaces is_primary, and location_weights.other_position

Revision ID: c6f8a0b2d4e7
Revises: b5e7a9c1d3f6
Create Date: 2026-12-21 12:00:00.000000

Each role an employee holds is now ranked primary, secondary or other. Every primary link stays
primary and every other link becomes secondary, so auto-assign keeps its current results (a non-primary
role cost secondary_position before, and a secondary one costs the same now). The new weight
other_position (6) prices a shift in a role ranked other. The partial unique index keeps at most one
primary per employee, now on rank = 'primary'.

The downgrade turns rank back into is_primary: the "other" marks set after the upgrade are lost
(they become plain non-primary roles).
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c6f8a0b2d4e7'
down_revision: Union[str, Sequence[str], None] = 'b5e7a9c1d3f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

position_rank = sa.Enum('primary', 'secondary', 'other', name='positionrank')


def upgrade() -> None:
    """Upgrade schema."""
    position_rank.create(op.get_bind(), checkfirst=True)
    op.add_column(
        'employee_positions',
        sa.Column('rank', position_rank, server_default='secondary', nullable=False),
    )
    op.execute("UPDATE employee_positions SET rank = 'primary' WHERE is_primary")
    op.drop_index('uix_employee_primary_position', table_name='employee_positions')
    op.create_index(
        'uix_employee_primary_position', 'employee_positions', ['employee_id'],
        unique=True, postgresql_where=sa.text("rank = 'primary'"),
    )
    op.drop_column('employee_positions', 'is_primary')

    op.add_column(
        'location_weights',
        sa.Column('other_position', sa.Integer(), server_default='6', nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('location_weights', 'other_position')

    op.add_column(
        'employee_positions',
        sa.Column('is_primary', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    )
    op.execute("UPDATE employee_positions SET is_primary = true WHERE rank = 'primary'")
    op.drop_index('uix_employee_primary_position', table_name='employee_positions')
    op.create_index(
        'uix_employee_primary_position', 'employee_positions', ['employee_id'],
        unique=True, postgresql_where=sa.text('is_primary'),
    )
    op.drop_column('employee_positions', 'rank')
    position_rank.drop(op.get_bind(), checkfirst=True)

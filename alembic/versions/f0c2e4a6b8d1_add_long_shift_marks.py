"""add long shift marks

Revision ID: f0c2e4a6b8d1
Revises: e9b1d3f5a7c8
Create Date: 2026-12-28 12:00:00.000000

- weekly_long_shifts: an employee agrees to stretch a board row on a date to a 12-hour shift.
- employee_default_long_shifts: the same in the employee's default week (board row x day of week).

New tables only; no existing row changes. Hand-written: the app's startup create_all may already
have created either table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f0c2e4a6b8d1'
down_revision: Union[str, Sequence[str], None] = 'e9b1d3f5a7c8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table('weekly_long_shifts'):
        _create_weekly_long_shifts()
    if not inspector.has_table('employee_default_long_shifts'):
        _create_employee_default_long_shifts()


def _create_weekly_long_shifts() -> None:
    op.create_table(
        'weekly_long_shifts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('employee_id', sa.Integer(), nullable=False),
        sa.Column('group_id', sa.Integer(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(
            ['employee_id'], ['employees.id'], name='fk_weekly_long_shifts_employee_id', ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['group_id'], ['constraint_groups.id'], name='fk_weekly_long_shifts_group_id', ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('employee_id', 'group_id', 'date', name='uix_weekly_long_shift_employee_group_date'),
    )
    for column in ('id', 'employee_id', 'group_id', 'date'):
        op.create_index(op.f(f'ix_weekly_long_shifts_{column}'), 'weekly_long_shifts', [column], unique=False)


def _create_employee_default_long_shifts() -> None:
    op.create_table(
        'employee_default_long_shifts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('employee_id', sa.Integer(), nullable=False),
        sa.Column('group_id', sa.Integer(), nullable=False),
        sa.Column('day_of_week', sa.Integer(), nullable=False),
        sa.CheckConstraint('day_of_week BETWEEN 0 AND 6', name='ck_default_long_shift_day_of_week'),
        sa.ForeignKeyConstraint(
            ['employee_id'], ['employees.id'],
            name='fk_employee_default_long_shifts_employee_id', ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['group_id'], ['constraint_groups.id'],
            name='fk_employee_default_long_shifts_group_id', ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'employee_id', 'group_id', 'day_of_week', name='uix_default_long_shift_employee_group_day'
        ),
    )
    for column in ('id', 'employee_id', 'group_id'):
        op.create_index(
            op.f(f'ix_employee_default_long_shifts_{column}'), 'employee_default_long_shifts', [column], unique=False
        )


def downgrade() -> None:
    """Downgrade schema. The marks are lost."""
    # Dropping a table drops its indexes
    op.drop_table('employee_default_long_shifts')
    op.drop_table('weekly_long_shifts')

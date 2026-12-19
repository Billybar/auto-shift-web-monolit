"""add location_rules.limit_weekend_streak

Revision ID: a4d6f8b0c2e5
Revises: f3c5e7a9b1d4
Create Date: 2026-12-19 20:00:00.000000

A second location rule: at most 3 weekends in a row (Friday evening / night, Saturday morning /
evening). The server default (false, no limit) fills every existing row, so nothing changes until a
scheduler turns it on. Hand-written, like the previous migrations: autogenerate also picks up
unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4d6f8b0c2e5'
down_revision: Union[str, Sequence[str], None] = 'f3c5e7a9b1d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # The app's startup create_all may already have built location_rules with the column
    columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('location_rules')}
    if 'limit_weekend_streak' not in columns:
        op.add_column(
            'location_rules',
            sa.Column('limit_weekend_streak', sa.Boolean(), server_default=sa.false(), nullable=False),
        )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('location_rules', 'limit_weekend_streak')

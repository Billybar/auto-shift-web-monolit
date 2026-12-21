"""add users.reset_otp_attempts

Revision ID: e9b1d3f5a7c8
Revises: d8a0c2e4f6b9
Create Date: 2026-12-21 20:00:00.000000

Counts the wrong guesses of a user's current password-reset code; after 5 the code is cleared, so
it can't be guessed by trying every 6-digit number. Every existing user starts at 0.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e9b1d3f5a7c8'
down_revision: Union[str, Sequence[str], None] = 'd8a0c2e4f6b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'users',
        sa.Column('reset_otp_attempts', sa.Integer(), server_default='0', nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('users', 'reset_otp_attempts')

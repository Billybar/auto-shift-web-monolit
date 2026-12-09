"""add yalam_post_links

Revision ID: c5e7a9b1d3f4
Revises: b4d6f8a0c2e3
Create Date: 2026-12-09 12:00:00.000000

The schedule export to Yalam: yalam_post_links says which of a location's shifts (and roles) each Yalam
post (עמדה) holds. Adds only; no rows change. The table may already exist, created by the app's
startup create_all before this migration ran.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c5e7a9b1d3f4'
down_revision: Union[str, Sequence[str], None] = 'b4d6f8a0c2e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    if sa.inspect(op.get_bind()).has_table('yalam_post_links'):
        return
    op.create_table(
        'yalam_post_links',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('location_id', sa.Integer(), nullable=False),
        sa.Column('yalam_site_id', sa.Integer(), nullable=False),
        sa.Column('yalam_site_name', sa.String(), nullable=False),
        sa.Column('shift_id', sa.Integer(), nullable=False),
        sa.Column('position_id', sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(
            ['location_id'], ['locations.id'], name='fk_yalam_post_links_location_id', ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['shift_id'], ['shift_definitions.id'], name='fk_yalam_post_links_shift_id', ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['position_id'], ['positions.id'], name='fk_yalam_post_links_position_id', ondelete='CASCADE'
        ),
        sa.UniqueConstraint(
            'location_id', 'yalam_site_id', 'shift_id', 'position_id',
            name='uq_yalam_post_links_post_shift_position', postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index('ix_yalam_post_links_id', 'yalam_post_links', ['id'])
    op.create_index('ix_yalam_post_links_location_id', 'yalam_post_links', ['location_id'])
    op.create_index('ix_yalam_post_links_shift_id', 'yalam_post_links', ['shift_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_yalam_post_links_shift_id', table_name='yalam_post_links')
    op.drop_index('ix_yalam_post_links_location_id', table_name='yalam_post_links')
    op.drop_index('ix_yalam_post_links_id', table_name='yalam_post_links')
    op.drop_table('yalam_post_links')

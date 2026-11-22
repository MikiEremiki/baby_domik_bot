"""rev_33: add theater_event_materials table

Revision ID: a1b2c3d4e5f6
Revises: d29fa36553ae
Create Date: 2026-11-22 22:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "a1b2c3d4e5f6"
down_revision = "d29fa36553ae"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'theater_event_materials',
        op.column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        op.column('theater_event_id', sa.BigInteger(), sa.ForeignKey('theater_events.id'), nullable=False),
        op.column('title', sa.String(255), nullable=True),
        op.column('description', sa.Text(), nullable=True),
        op.column('image_url', sa.String(), nullable=False),
        op.column('sort_order', sa.Integer(), nullable=False, server_default='0'),
        op.column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        op.column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
    )
    op.create_index('ix_theater_event_materials_theater_event_id', 'theater_event_materials', ['theater_event_id'])


def downgrade() -> None:
    op.drop_index('ix_theater_event_materials_theater_event_id')
    op.drop_table('theater_event_materials')

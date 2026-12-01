"""rev_33: add theater_event_materials table

Revision ID: 7c9e2f4a6b81
Revises: d29fa36553ae
Create Date: 2026-11-22 22:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "7c9e2f4a6b81"
down_revision = "d29fa36553ae"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'theater_event_materials',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('theater_event_id', sa.BigInteger(), sa.ForeignKey('theater_events.id'), nullable=False),
        sa.Column('title', sa.String(255), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('image_url', sa.String(), nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
    )
    op.create_index('ix_theater_event_materials_theater_event_id', 'theater_event_materials', ['theater_event_id'])
    op.add_column(
        'theater_events',
        sa.Column('materials_footer_text', sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('theater_events', 'materials_footer_text')
    op.drop_index('ix_theater_event_materials_theater_event_id')
    op.drop_table('theater_event_materials')

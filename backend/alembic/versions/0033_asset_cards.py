"""资产卡：跨项目复用的角色 / 场景 / 道具设定。

资产库里的 `assets` 是「一张图」，资产卡是「一个设定」：名字、类型、英文视觉描述、
设定图、音色绑在一起，并且不归属某一个项目（project_id 为空 = 全局卡）。
换一集时按名解析可以回退到卡片上取设定图，不必重出。

Revision ID: 0033_asset_cards
Revises: 0032_shot_dialogue_edited
Create Date: 2026-12-20
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0033_asset_cards"
down_revision = "0032_shot_dialogue_edited"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asset_cards",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("category", sa.String(20), nullable=False, server_default=""),
        sa.Column("visual", sa.Text(), nullable=False, server_default=""),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("image_asset_id", sa.Integer(), nullable=True),
        sa.Column("voice_asset_id", sa.Integer(), nullable=True),
        sa.Column("voice_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("locked", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("project_id", "name", name="uq_asset_cards_project_name"),
    )
    op.create_index("ix_asset_cards_name", "asset_cards", ["name"])
    op.create_index("ix_asset_cards_project_id", "asset_cards", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_asset_cards_project_id", table_name="asset_cards")
    op.drop_index("ix_asset_cards_name", table_name="asset_cards")
    op.drop_table("asset_cards")

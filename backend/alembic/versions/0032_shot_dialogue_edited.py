"""镜头工作台：手改台词（project_shots.dialogue_edited）。

分镜表重解析（按镜补跑、整图运行、第一次打开工作台）都会把每镜的台词按分镜表重写一遍，
用户在工坊里改过的那句会被冲掉。加一个「这句是人改的」标记：重解析时跳过它，
直到用户在弹窗里点「复原」。

Revision ID: 0032_shot_dialogue_edited
Revises: 0031_workflow_templates
Create Date: 2026-12-01
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0032_shot_dialogue_edited"
down_revision = "0031_workflow_templates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "project_shots",
        sa.Column(
            "dialogue_edited", sa.Boolean(), nullable=False, server_default=sa.text("0")
        ),
    )


def downgrade() -> None:
    op.drop_column("project_shots", "dialogue_edited")

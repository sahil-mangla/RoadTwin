"""Detection.model_version: which weights produced each detection

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-02

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("detection", sa.Column("model_version", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("detection", "model_version")

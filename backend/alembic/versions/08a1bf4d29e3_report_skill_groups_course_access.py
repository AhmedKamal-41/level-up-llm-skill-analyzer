"""Optional requirement groups on new plans and verified access information on courses."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "08a1bf4d29e3"
down_revision: str | None = "f6a8b0c2d4e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("requirement_groups", JSONB(), nullable=True))
    op.add_column("courses", sa.Column("access_type", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("courses", "access_type")
    op.drop_column("plans", "requirement_groups")

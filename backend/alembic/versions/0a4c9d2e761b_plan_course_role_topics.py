"""Save course-to-role evidence at analysis time for new reports."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "0a4c9d2e761b"
down_revision: str | None = "08a1bf4d29e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("course_role_topics", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("plans", "course_role_topics")

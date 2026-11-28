"""Save the selected course explanations with the analysis that produced them."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision: str = "19b5e307d24a"
down_revision: str | None = "0a4c9d2e761b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("course_reasons", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("plans", "course_reasons")

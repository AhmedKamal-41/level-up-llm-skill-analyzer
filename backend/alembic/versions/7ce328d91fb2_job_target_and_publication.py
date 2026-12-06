"""Save the user's target level and the posting's estimated level and opening date."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.job_experience import classify_job_experience

revision: str = "7ce328d91fb2"
down_revision: str = "4d53a0c62e91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("job_postings", sa.Column("experience_level", sa.String(), nullable=True))
    op.add_column(
        "job_postings", sa.Column("first_published_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Existing rows retain the source text, but only have its last update date.
    # The next successful board refresh fills in first_published_at from the employer.
    jobs = sa.table(
        "job_postings",
        sa.column("id", sa.Uuid()),
        sa.column("title", sa.String()),
        sa.column("jd_text", sa.String()),
        sa.column("experience_level", sa.String()),
    )
    db = op.get_bind()
    select_page = sa.select(jobs.c.id, jobs.c.title, jobs.c.jd_text).order_by(jobs.c.id).limit(250)
    page = select_page
    while rows := db.execute(page).all():
        updates = []
        for row in rows:
            level = classify_job_experience(row.title, row.jd_text)
            if level is not None:
                updates.append({"posting_id": row.id, "level": level})
        if updates:
            db.execute(
                jobs.update()
                .where(jobs.c.id == sa.bindparam("posting_id"))
                .values(experience_level=sa.bindparam("level")),
                updates,
            )
        page = select_page.where(jobs.c.id > rows[-1].id)
    op.add_column("users", sa.Column("target_experience", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "target_experience")
    op.drop_column("job_postings", "first_published_at")
    op.drop_column("job_postings", "experience_level")

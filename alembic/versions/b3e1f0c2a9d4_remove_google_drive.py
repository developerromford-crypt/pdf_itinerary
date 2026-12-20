"""remove Google Drive and backup tables; destination mappings keep region + PDF template only

Revision ID: b3e1f0c2a9d4
Revises: 7829a4d8709b
Create Date: 2026-12-01 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b3e1f0c2a9d4"
down_revision: Union[str, Sequence[str], None] = "7829a4d8709b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "destination_mappings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("country_or_keyword", sa.String(length=120), nullable=False),
        sa.Column("region_name", sa.String(length=60), nullable=False),
        sa.Column("pdf_template", sa.String(length=60), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_destination_mappings_id"), "destination_mappings", ["id"], unique=False)
    op.create_index(
        op.f("ix_destination_mappings_country_or_keyword"), "destination_mappings", ["country_or_keyword"], unique=True
    )
    # Keep any custom country -> region/template rows staff added
    op.execute(
        "INSERT INTO destination_mappings (country_or_keyword, region_name, pdf_template, created_at) "
        "SELECT country_or_keyword, region_name, pdf_template, created_at FROM drive_folder_mappings"
    )
    op.drop_table("drive_files")
    op.drop_table("drive_folder_mappings")
    op.drop_table("backup_logs")


def downgrade() -> None:
    raise NotImplementedError("Google Drive support was removed; restore from an earlier database copy instead.")

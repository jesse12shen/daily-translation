"""match players on issuer + subject

Players now sign in through a separate auth service, so they're identified by the ID token's
issuer ("iss") and subject ("sub") instead of a single auth_id. Existing dev sign-ins
("dev:<email>") become issuer "dev" with the email as subject.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("player", schema=None) as batch_op:
        batch_op.add_column(sa.Column("auth_issuer", sa.String(length=255), nullable=False, server_default="dev"))
        batch_op.add_column(sa.Column("email", sa.String(length=255), nullable=True))
        batch_op.drop_index("ix_player_auth_id")

    op.execute(
        "UPDATE player SET email = substr(auth_id, 5), auth_id = substr(auth_id, 5) WHERE auth_id LIKE 'dev:%'"
    )

    with op.batch_alter_table("player", schema=None) as batch_op:
        batch_op.create_unique_constraint("uq_player_issuer_subject", ["auth_issuer", "auth_id"])


def downgrade() -> None:
    # Only dev players map back cleanly; others keep their subject as auth_id.
    with op.batch_alter_table("player", schema=None) as batch_op:
        batch_op.drop_constraint("uq_player_issuer_subject", type_="unique")
    op.execute("UPDATE player SET auth_id = 'dev:' || auth_id WHERE auth_issuer = 'dev'")
    with op.batch_alter_table("player", schema=None) as batch_op:
        batch_op.create_index("ix_player_auth_id", ["auth_id"], unique=True)
        batch_op.drop_column("email")
        batch_op.drop_column("auth_issuer")

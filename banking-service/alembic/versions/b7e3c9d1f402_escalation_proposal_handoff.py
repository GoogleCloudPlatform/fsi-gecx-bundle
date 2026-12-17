# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Proposal close-out on human escalation and one pending row per handoff room.

Adds the requesting support session, the proposal reference and the
allowlisted handoff summary recorded in the escalation transaction, and a
partial unique index so a handoff room has at most one PENDING escalation.

No grants: new columns inherit the table's existing grants, and the database
lifecycle reconcile job (scripts/database_lifecycle.py) owns schema access.
"""
from alembic import op
import sqlalchemy as sa

import utils.database

revision = "b7e3c9d1f402"
down_revision = "a3f8c1d5e902"
branch_labels = None
depends_on = None

SCHEMA = "operations"
TABLE = "support_escalations"
PENDING_ROOM_INDEX = "uq_support_escalations_pending_room"
HANDOFF_CHECK = "ck_support_escalations_proposal_handoff"
_PENDING_PREDICATE = "status = 'PENDING'"


def _refuse_duplicate_pending_rooms(bind):
    duplicate = bind.execute(
        sa.text(
            """
            SELECT room_name
            FROM operations.support_escalations
            WHERE status = 'PENDING'
            GROUP BY room_name
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce one PENDING escalation per handoff room while a room "
            "has several. Keep the newest PENDING row for each room and mark the "
            "others ABANDONED (UPDATE operations.support_escalations SET "
            "status = 'ABANDONED' WHERE id IN (...)), then retry the migration."
        )


def upgrade():
    # Offline SQL generation cannot query; the unique index still fails closed.
    if not op.get_context().as_sql:
        _refuse_duplicate_pending_rooms(op.get_bind())
    op.add_column(
        TABLE,
        sa.Column("support_session_id", sa.String(length=255), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        TABLE,
        sa.Column("proposal_id", utils.database.UniversalUUID(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        TABLE,
        sa.Column("proposal_handoff", sa.JSON(none_as_null=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_check_constraint(
        HANDOFF_CHECK,
        TABLE,
        "proposal_id IS NULL OR proposal_handoff IS NOT NULL",
        schema=SCHEMA,
    )
    op.create_index(
        PENDING_ROOM_INDEX,
        TABLE,
        ["room_name"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text(_PENDING_PREDICATE),
        sqlite_where=sa.text(_PENDING_PREDICATE),
    )


def downgrade():
    op.drop_index(PENDING_ROOM_INDEX, table_name=TABLE, schema=SCHEMA)
    op.drop_constraint(HANDOFF_CHECK, TABLE, schema=SCHEMA, type_="check")
    op.drop_column(TABLE, "proposal_handoff", schema=SCHEMA)
    op.drop_column(TABLE, "proposal_id", schema=SCHEMA)
    op.drop_column(TABLE, "support_session_id", schema=SCHEMA)

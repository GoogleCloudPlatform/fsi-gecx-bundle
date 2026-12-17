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

import importlib.util
from pathlib import Path

from models.synthetic_schedule import SyntheticScheduledEventSchema
from utils.database import _sqlite_attach_statements


def _load_data_generator_schedule_model():
    module_path = (
        Path(__file__).parents[2] / "data-generator" / "scheduler" / "database.py"
    )
    spec = importlib.util.spec_from_file_location(
        "data_generator_scheduler_database_contract", module_path
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SyntheticScheduledEvent


def _column_contract(table) -> dict[str, tuple[str, bool]]:
    return {
        column.name: (str(column.type), column.nullable) for column in table.columns
    }


def _index_contract(table) -> set[tuple[str, tuple[str, ...], bool]]:
    return {
        (index.name, tuple(column.name for column in index.columns), index.unique)
        for index in table.indexes
    }


def _unique_contract(table) -> set[tuple[str | None, tuple[str, ...]]]:
    return {
        (constraint.name, tuple(column.name for column in constraint.columns))
        for constraint in table.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }


def test_data_generator_runtime_mapping_matches_alembic_schema_contract() -> None:
    runtime_model = _load_data_generator_schedule_model()
    schema_table = SyntheticScheduledEventSchema.__table__
    runtime_table = runtime_model.__table__

    assert schema_table.schema == runtime_table.schema == "operations"
    assert _column_contract(schema_table) == _column_contract(runtime_table)
    assert _index_contract(schema_table) == _index_contract(runtime_table)
    assert _unique_contract(schema_table) == _unique_contract(runtime_table)


def test_alloydb_migration_chain_and_baseline_have_no_deployment_side_effects() -> None:
    versions = sorted(
        Path(__file__).parents[1].joinpath("alembic", "versions").glob("*.py")
    )

    assert [path.name for path in versions] == [
        "2ea57c78ba89_alloydb_unified_baseline.py",
        "7c4f2a9d1e63_canonical_journal_and_outbox_relay.py",
        "91d7b4a6c2ef_runtime_neutral_action_proposals.py",
        "a3f8c1d5e902_credit_product_customer_terms.py",
        "a81d2c7f490b_bank_decision_binding.py",
        "b7e3c9d1f402_escalation_proposal_handoff.py",
        "b92e3d8a601c_versioned_playbook_repository.py",
        "c3a91f2b7d44_one_active_proposal_per_session.py",
        "c5d1e8f2a417_credit_limit_decisioning.py",
        "d8e2f6a910bc_money_currency_invariants.py",
        "e1a7c4d2b9f0_playbook_change_requests.py",
        "e4b7c9a12f63_preferred_support_locale.py",
        "f5c8d2e7a104_expand_support_locales.py",
        "f6d9e3f8b205_italian_support_locale.py",
        "f7e0f4a9c306_proposal_definition_identity.py",
    ]
    migrations = {path.name: path.read_text() for path in versions}
    baseline = migrations["2ea57c78ba89_alloydb_unified_baseline.py"]
    assert "down_revision: Union[str, Sequence[str], None] = None" in baseline
    for forbidden in (
        "cloudsql",
        "cloudsqlsuperuser",
        "CREATE ROLE",
        "GRANT ",
        "CREATE PUBLICATION",
        "pg_create_logical_replication_slot",
    ):
        assert forbidden not in baseline

    journal_migration = migrations["7c4f2a9d1e63_canonical_journal_and_outbox_relay.py"]
    assert 'down_revision: Union[str, Sequence[str], None] = "2ea57c78ba89"' in journal_migration
    assert "ck_account_ledger_positive_amount" in journal_migration
    assert "outbox_relay_checkpoint" in journal_migration

    proposal_migration = migrations["91d7b4a6c2ef_runtime_neutral_action_proposals.py"]
    assert 'down_revision: Union[str, Sequence[str], None] = "7c4f2a9d1e63"' in proposal_migration
    assert "action_proposals" in proposal_migration
    assert "uq_action_proposals_scope_idempotency" in proposal_migration

    active_proposal_migration = migrations["c3a91f2b7d44_one_active_proposal_per_session.py"]
    assert 'down_revision: Union[str, Sequence[str], None] = "91d7b4a6c2ef"' in (
        active_proposal_migration
    )
    assert "uq_action_proposals_active_session" in active_proposal_migration
    assert "HAVING COUNT(*) > 1" in active_proposal_migration
    assert "FROM operations.action_proposals" in active_proposal_migration
    repository_migration = migrations["b92e3d8a601c_versioned_playbook_repository.py"]
    assert 'down_revision = "a81d2c7f490b"' in repository_migration
    assert "playbook_revisions" in repository_migration
    assert "reject_published_playbook_mutation" in repository_migration
    assert any(
        statement.endswith(" AS operations;")
        for statement in _sqlite_attach_statements("/tmp/migration.db")
    )


def test_current_schema_head_is_reconciled_before_banking_deploy() -> None:
    repository_root = Path(__file__).parents[2]
    expected_head = "b7e3c9d1f402"
    from alembic.script import ScriptDirectory

    assert ScriptDirectory(
        str(repository_root / "banking-service" / "alembic")
    ).get_current_head() == expected_head
    cloudbuild = repository_root.joinpath(
        "banking-service", "cloudbuild-publish-deploy.yaml"
    ).read_text()
    terraform_job = repository_root.joinpath(
        "deployment", "terraform", "cloud_run_v2.tf"
    ).read_text()
    release_script = repository_root.joinpath(
        "deployment", "scripts", "run_alloydb_release.sh"
    ).read_text()

    assert f'_EXPECTED_ALEMBIC_REVISION: "{expected_head}"' in cloudbuild
    assert "gcloud run jobs update banking-db-reconcile" in cloudbuild
    assert "gcloud run jobs execute banking-db-reconcile" in cloudbuild
    assert f'value = "{expected_head}"' in terraform_job
    assert "voice_release_metadata.py inspect" in release_script
    assert "EXPECTED_ALEMBIC_REVISION=\"$(" in release_script
    assert ".database.alembic_heads" in release_script


def _render_migration_sql(function_name: str) -> str:
    import io

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = (
        Path(__file__).parents[1]
        / "alembic/versions/c5d1e8f2a417_credit_limit_decisioning.py"
    )
    spec = importlib.util.spec_from_file_location("credit_limit_decisioning", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    buffer = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": buffer}
    )
    module.op = Operations(context)
    getattr(module, function_name)()
    assert module.down_revision == "e1a7c4d2b9f0"
    return buffer.getvalue()


def test_credit_limit_decisioning_migration_is_schema_qualified_and_reversible() -> None:
    upgrade = _render_migration_sql("upgrade")
    assert (
        "ALTER TABLE cards.credit_accounts ADD COLUMN last_limit_increase_at "
        "TIMESTAMP WITH TIME ZONE" in upgrade
    )
    assert (
        "ALTER TABLE kyc.user_credit_profiles ADD COLUMN income_confirmed_at "
        "TIMESTAMP WITH TIME ZONE" in upgrade
    )
    assert "ALTER TABLE kyc.user_credit_profiles ADD COLUMN income_source VARCHAR(32)" in upgrade
    assert "NOT NULL" not in upgrade
    assert "ck_user_credit_profiles_income_confirmation_pair" in upgrade
    assert "(income_confirmed_at IS NULL) = (income_source IS NULL)" in upgrade
    assert "'SEEDED', 'CUSTOMER_STATED', 'DOCUMENT_VERIFIED'" in upgrade

    downgrade = _render_migration_sql("downgrade")
    for statement in (
        "DROP CONSTRAINT ck_user_credit_profiles_income_confirmation_pair",
        "DROP CONSTRAINT ck_user_credit_profiles_income_source",
        "ALTER TABLE kyc.user_credit_profiles DROP COLUMN income_source",
        "ALTER TABLE kyc.user_credit_profiles DROP COLUMN income_confirmed_at",
        "ALTER TABLE cards.credit_accounts DROP COLUMN last_limit_increase_at",
    ):
        assert statement in downgrade


def test_credit_limit_decisioning_columns_match_the_runtime_models() -> None:
    from models.credit_card import CreditAccount
    from models.kyc import UserCreditProfile

    accounts = _column_contract(CreditAccount.__table__)
    profiles = _column_contract(UserCreditProfile.__table__)
    assert accounts["last_limit_increase_at"] == ("DATETIME", True)
    assert profiles["income_confirmed_at"] == ("DATETIME", True)
    assert profiles["income_source"] == ("VARCHAR(32)", True)
    assert {
        constraint.name
        for constraint in UserCreditProfile.__table__.constraints
        if constraint.__class__.__name__ == "CheckConstraint"
    } >= {
        "ck_user_credit_profiles_income_source",
        "ck_user_credit_profiles_income_confirmation_pair",
    }


def _load_escalation_handoff_migration():
    path = (
        Path(__file__).parents[1]
        / "alembic/versions/b7e3c9d1f402_escalation_proposal_handoff.py"
    )
    spec = importlib.util.spec_from_file_location("escalation_proposal_handoff", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "a3f8c1d5e902"
    return module


def _render_escalation_handoff_sql(function_name: str) -> str:
    import io

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = _load_escalation_handoff_migration()
    buffer = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": buffer}
    )
    module.op = Operations(context)
    getattr(module, function_name)()
    return buffer.getvalue()


def test_escalation_handoff_migration_is_schema_qualified_and_reversible() -> None:
    upgrade = _render_escalation_handoff_sql("upgrade")
    for statement in (
        "ALTER TABLE operations.support_escalations ADD COLUMN support_session_id VARCHAR(255)",
        "ALTER TABLE operations.support_escalations ADD COLUMN proposal_id",
        "ALTER TABLE operations.support_escalations ADD COLUMN proposal_handoff JSON",
        "ADD CONSTRAINT ck_support_escalations_proposal_handoff "
        "CHECK (proposal_id IS NULL OR proposal_handoff IS NOT NULL)",
        "CREATE UNIQUE INDEX uq_support_escalations_pending_room ON "
        "operations.support_escalations (room_name) WHERE status = 'PENDING'",
    ):
        assert statement in upgrade
    assert "NOT NULL" not in upgrade.replace("IS NOT NULL", "")
    assert "GRANT " not in upgrade

    downgrade = _render_escalation_handoff_sql("downgrade")
    for statement in (
        "DROP INDEX operations.uq_support_escalations_pending_room",
        "DROP CONSTRAINT ck_support_escalations_proposal_handoff",
        "ALTER TABLE operations.support_escalations DROP COLUMN proposal_handoff",
        "ALTER TABLE operations.support_escalations DROP COLUMN proposal_id",
        "ALTER TABLE operations.support_escalations DROP COLUMN support_session_id",
    ):
        assert statement in downgrade


def test_escalation_handoff_upgrade_refuses_duplicate_pending_rooms() -> None:
    from types import SimpleNamespace

    import pytest

    module = _load_escalation_handoff_migration()
    applied = []
    bind = SimpleNamespace(
        execute=lambda _query: SimpleNamespace(first=lambda: ("dup-room",))
    )
    module.op = SimpleNamespace(
        get_context=lambda: SimpleNamespace(as_sql=False),
        get_bind=lambda: bind,
        add_column=lambda *args, **kwargs: applied.append(args),
    )

    with pytest.raises(RuntimeError, match="mark the others ABANDONED"):
        module.upgrade()
    assert applied == []


def test_escalation_columns_match_the_runtime_model() -> None:
    from models.support import Escalation

    columns = _column_contract(Escalation.__table__)
    assert columns["support_session_id"] == ("VARCHAR(255)", True)
    assert columns["proposal_id"][1] is True
    assert columns["proposal_handoff"] == ("JSON", True)
    assert ("uq_support_escalations_pending_room", ("room_name",), True) in (
        _index_contract(Escalation.__table__)
    )

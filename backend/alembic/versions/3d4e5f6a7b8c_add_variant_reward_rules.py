"""Add immutable reward rules to tournament variants.

Revision ID: 3d4e5f6a7b8c
Revises: 2c3d4e5f6a7b
Create Date: 2026-10-12 00:00:00.000000
"""

import hashlib
import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from alembic import op

revision: str = "3d4e5f6a7b8c"
down_revision: str | None = "2c3d4e5f6a7b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_REWARD_RULES = (
    {"place": 1, "chips_amount": 40_000, "validity_days": 7},
    {"place": 2, "chips_amount": 30_000, "validity_days": 7},
    {"place": 3, "chips_amount": 20_000, "validity_days": 7},
)


def upgrade() -> None:
    connection = op.get_bind()
    variants = _variant_rows(connection)
    new_fingerprints = _upgrade_fingerprints(connection, variants)
    _validate_fingerprint_uniqueness(variants, new_fingerprints)

    op.create_table(
        "variant_reward_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("variant_id", sa.Integer(), nullable=False),
        sa.Column("place", sa.Integer(), nullable=False),
        sa.Column("chips_amount", sa.Integer(), nullable=False),
        sa.Column("validity_days", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("place > 0", name="ck_variant_reward_rules_place_positive"),
        sa.CheckConstraint(
            "chips_amount > 0",
            name="ck_variant_reward_rules_chips_amount_positive",
        ),
        sa.CheckConstraint(
            "validity_days > 0",
            name="ck_variant_reward_rules_validity_days_positive",
        ),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["tournament_variants.id"],
            name="fk_variant_reward_rules_variant_id_tournament_variants",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_variant_reward_rules"),
        sa.UniqueConstraint(
            "variant_id",
            "place",
            name="uq_variant_reward_rules_variant_place",
        ),
    )
    op.create_index(
        "ix_variant_reward_rules_variant_id",
        "variant_reward_rules",
        ["variant_id"],
    )

    for variant in variants:
        variant_id = int(variant["id"])
        if not bool(variant["is_legacy_unknown"]):
            for rule in DEFAULT_REWARD_RULES:
                connection.execute(
                    sa.text(
                        "INSERT INTO variant_reward_rules "
                        "(variant_id, place, chips_amount, validity_days, created_at, updated_at) "
                        "VALUES (:variant_id, :place, :chips_amount, :validity_days, "
                        "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"variant_id": variant_id, **rule},
                )
        connection.execute(
            sa.text("UPDATE tournament_variants SET fingerprint = :fingerprint WHERE id = :id"),
            {"fingerprint": new_fingerprints[variant_id], "id": variant_id},
        )


def _upgrade_fingerprints(
    connection: sa.Connection,
    variants: list[dict[str, Any]],
) -> dict[int, str]:
    new_fingerprints: dict[int, str] = {}
    for variant in variants:
        variant_id = int(variant["id"])
        if bool(variant["is_legacy_unknown"]):
            new_fingerprints[variant_id] = _fingerprint({"legacy_unknown": True})
            continue
        config = _variant_config(connection, variant)
        prize_places = {int(rule["place"]) for rule in config["prize_rules"]}
        missing = {1, 2, 3} - prize_places
        if missing:
            raise RuntimeError(
                f"Variant {variant_id} cannot receive historical reward rules; "
                f"missing prize places {sorted(missing)}"
            )
        config["reward_rules"] = list(DEFAULT_REWARD_RULES)
        new_fingerprints[variant_id] = _fingerprint(_canonical_data(config, include_rewards=True))
    return new_fingerprints


def downgrade() -> None:
    connection = op.get_bind()
    variants = _variant_rows(connection)
    old_fingerprints: dict[int, str] = {}
    for variant in variants:
        variant_id = int(variant["id"])
        reward_rules = [
            {
                "place": int(row["place"]),
                "chips_amount": int(row["chips_amount"]),
                "validity_days": int(row["validity_days"]),
            }
            for row in connection.execute(
                sa.text(
                    "SELECT place, chips_amount, validity_days FROM variant_reward_rules "
                    "WHERE variant_id = :variant_id ORDER BY place"
                ),
                {"variant_id": variant_id},
            ).mappings()
        ]
        expected = [] if bool(variant["is_legacy_unknown"]) else list(DEFAULT_REWARD_RULES)
        if reward_rules != expected:
            raise RuntimeError(
                f"Cannot downgrade variant {variant_id}: its reward rules are not "
                "representable by the previous global reward contract"
            )
        if bool(variant["is_legacy_unknown"]):
            old_fingerprints[variant_id] = _fingerprint({"legacy_unknown": True})
        else:
            old_fingerprints[variant_id] = _fingerprint(
                _canonical_data(_variant_config(connection, variant), include_rewards=False)
            )

    _validate_fingerprint_uniqueness(variants, old_fingerprints)
    for variant_id, fingerprint in old_fingerprints.items():
        connection.execute(
            sa.text("UPDATE tournament_variants SET fingerprint = :fingerprint WHERE id = :id"),
            {"fingerprint": fingerprint, "id": variant_id},
        )
    op.drop_index("ix_variant_reward_rules_variant_id", table_name="variant_reward_rules")
    op.drop_table("variant_reward_rules")


def _variant_rows(connection: sa.Connection) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in connection.execute(
            sa.text(
                "SELECT id, tournament_type_id, knockout_enabled, knockout_points, "
                "big_knockout_enabled, big_knockout_points, supports_bonus_points, "
                "common_prize_multiplier, is_legacy_unknown "
                "FROM tournament_variants ORDER BY id"
            )
        ).mappings()
    ]


def _variant_config(connection: sa.Connection, variant: dict[str, Any]) -> dict[str, Any]:
    variant_id = int(variant["id"])
    operations = [
        {
            "kind": str(row["operation_kind"]),
            "fee_rub": int(row["fee_rub"]),
            "chips": int(row["chips"]),
            "position": int(row["position"]),
        }
        for row in connection.execute(
            sa.text(
                "SELECT link.operation_kind, link.position, operation.fee_rub, operation.chips "
                "FROM variant_operations AS link "
                "JOIN economy_operations AS operation "
                "ON operation.id = link.economy_operation_id "
                "WHERE link.variant_id = :variant_id "
                "ORDER BY link.operation_kind, link.position, link.id"
            ),
            {"variant_id": variant_id},
        ).mappings()
    ]
    prize_rules = [
        {
            "place": int(row["place"]),
            "coefficient": Decimal(str(row["coefficient"])),
            "multiplier": Decimal(str(row["multiplier"])),
        }
        for row in connection.execute(
            sa.text(
                "SELECT place, coefficient, multiplier FROM variant_prize_rules "
                "WHERE variant_id = :variant_id ORDER BY place"
            ),
            {"variant_id": variant_id},
        ).mappings()
    ]
    return {
        "operations": operations,
        "prize_rules": prize_rules,
        "knockout_enabled": bool(variant["knockout_enabled"]),
        "knockout_points": variant["knockout_points"],
        "big_knockout_enabled": bool(variant["big_knockout_enabled"]),
        "big_knockout_points": variant["big_knockout_points"],
        "supports_bonus_points": bool(variant["supports_bonus_points"]),
        "common_prize_multiplier": variant["common_prize_multiplier"],
    }


def _canonical_data(config: dict[str, Any], *, include_rewards: bool) -> dict[str, Any]:
    operations = config["operations"]
    entry = next(item for item in operations if item["kind"] == "entry")
    addon = next((item for item in operations if item["kind"] == "addon"), None)
    rebuys = sorted(
        (item for item in operations if item["kind"] == "rebuy"),
        key=lambda item: item["position"],
    )
    data = {
        "bonus_points_enabled": config["supports_bonus_points"],
        "economy": {
            "addon": (
                {"chips": addon["chips"], "fee_rub": addon["fee_rub"]}
                if addon is not None
                else None
            ),
            "entry": {"chips": entry["chips"], "fee_rub": entry["fee_rub"]},
            "rebuys": [
                {
                    "chips": item["chips"],
                    "fee_rub": item["fee_rub"],
                    "position": item["position"],
                }
                for item in rebuys
            ],
        },
        "knockouts": {
            "big": {
                "enabled": config["big_knockout_enabled"],
                "points": (
                    _decimal(config["big_knockout_points"])
                    if config["big_knockout_enabled"]
                    else None
                ),
            },
            "regular": {
                "enabled": config["knockout_enabled"],
                "points": (
                    _decimal(config["knockout_points"]) if config["knockout_enabled"] else None
                ),
            },
        },
        "prize_points": {
            "common_multiplier": _decimal(config["common_prize_multiplier"]),
            "places": [
                {
                    "coefficient": _decimal(rule["coefficient"]),
                    "multiplier": _decimal(rule["multiplier"]),
                    "place": rule["place"],
                }
                for rule in sorted(config["prize_rules"], key=lambda rule: rule["place"])
            ],
        },
    }
    if include_rewards:
        data["rewards"] = [
            {
                "chips_amount": rule["chips_amount"],
                "place": rule["place"],
                "validity_days": rule["validity_days"],
            }
            for rule in sorted(config["reward_rules"], key=lambda rule: rule["place"])
        ]
    return data


def _validate_fingerprint_uniqueness(
    variants: list[dict[str, Any]], fingerprints: dict[int, str]
) -> None:
    seen: set[tuple[int, str]] = set()
    for variant in variants:
        key = (int(variant["tournament_type_id"]), fingerprints[int(variant["id"])])
        if key in seen:
            raise RuntimeError(
                "Reward-rule fingerprint backfill would create a duplicate variant configuration"
            )
        seen.add(key)


def _fingerprint(data: dict[str, Any]) -> str:
    canonical_json = json.dumps(
        data,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def _decimal(value: Any) -> str:
    normalized = Decimal(str(value)).normalize()
    if normalized == 0:
        normalized = Decimal("0")
    return format(normalized, "f")

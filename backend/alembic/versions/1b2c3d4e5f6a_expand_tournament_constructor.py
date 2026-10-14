"""Expand tournament constructor schema and backfill immutable variants.

Revision ID: 1b2c3d4e5f6a
Revises: 0a1b2c3d4e5f
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import sqlalchemy as sa

from alembic import op

revision: str = "1b2c3d4e5f6a"
down_revision: str | None = "0a1b2c3d4e5f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TYPE_FAMILIES = {
    "bounty": ("bounty", 1),
    "bounty_v2": ("bounty", 2),
    "bounty_v3": ("bounty", 3),
    "classic": ("classic", 1),
    "classic_v2": ("classic", 2),
    "classic_v3": ("classic", 3),
    "freezeout": ("freezeout", 1),
    "freezeout_v2": ("freezeout", 2),
    "deep_stack": ("deep_stack", 1),
    "deep_stack_v2": ("deep_stack", 2),
    "satellite": ("satellite", 1),
    "satellite_v2": ("satellite", 2),
    "double_double": ("double_double", 1),
    "mystery_bounty": ("mystery_bounty", 1),
    "boss_bounty": ("boss_bounty", 1),
    "legacy_unknown": ("legacy_unknown", 1),
    "white_party": ("white_party", 1),
    "freeroll": ("freeroll", 1),
    "main_ko": ("main_ko", 1),
    "slow_blinds": ("slow_blinds", 1),
    "black_party": ("black_party", 1),
    "month_main": ("month_main", 1),
    "mystery_quest": ("mystery_quest", 1),
}

FAMILY_PRESENTATION = {
    "bounty": ("Bounty", "B", "bounty_v3"),
    "classic": ("Классика", "C", "classic"),
    "freezeout": ("Freezeout", "F", "freezeout_v2"),
    "deep_stack": ("Deep Stack", "D", "deep_stack_v2"),
    "satellite": ("Satellite", "S", "satellite_v2"),
    "double_double": ("Double Double", "DD", "double_double"),
    "mystery_bounty": ("Mystery Bounty", "MB", "mystery_bounty"),
    "boss_bounty": ("Boss Bounty", "BB", "boss_bounty"),
    "legacy_unknown": ("Неопределенный турнир", "?", "legacy_unknown"),
    "white_party": ("White Party Tournament", "WP", "white_party"),
    "freeroll": ("Freeroll", "FR", "freeroll"),
    "main_ko": ("MAIN KO", "MK", "main_ko"),
    "slow_blinds": ("Slow Blinds", "SB", "slow_blinds"),
    "black_party": ("Black Party", "BP", "black_party"),
    "month_main": ("Month Main Tournament", "MM", "month_main"),
    "mystery_quest": ("Mystery Quest", "MQ", "mystery_quest"),
}

SCORING_V1_CODES = {
    "bounty",
    "classic",
    "freezeout",
    "double_double",
    "mystery_bounty",
    "boss_bounty",
}

EXPECTED_FINGERPRINTS = {
    "bounty": "986ae73e017646066e04166ba556bba1fe6e042f8ee6c5e9d5d6514dd863f557",
    "classic": "1ad4834679a8ca40093a32e112702d3f7c58de386ec54027c0ace072e366913b",
    "freezeout": "44f67702ecc95b6cfacc630d427454ab1dfd9f243356a6d7d92916845a0a648e",
    "double_double": "60c202f411b73a706deb2642286f8364ed20c4214799da04fe9a8fb472b5eca9",
    "mystery_bounty": "a2bd6731a75ab12913f6699c03c341b4f0ee4c969fe7a1be6abe148087be25fe",
    "boss_bounty": "986ae73e017646066e04166ba556bba1fe6e042f8ee6c5e9d5d6514dd863f557",
    "bounty_v2": "27245335f8a94f46f33a692cbfd177ad839d8f8fb706c22f9417f6db9980eff8",
    "classic_v2": "60dff338a537cdbb2f22d76a6189c2c3c5fb6ebebdae52f621e6b052e8609bc3",
    "freezeout_v2": "82a25e3b689114b1a1f91d567c7955e323e6660633f96eeb670fbfeadf6783da",
    "deep_stack": "86a12eeef9fc81caca3ae2213e3cee4814a9415d1c18ae2aaac43986d24d9ad1",
    "white_party": "64ec2c296d008ed0a7fb2c09fbf2cd98a829e246902a8bdcb5a153101423702c",
    "bounty_v3": "77b4608e9aea94d16015db0d635f60170560737cdc5d9f6c98ca9edfb60a5d5b",
    "freeroll": "bf0b709a4b44bd40dfdb5633cc6cf87b1d12ba78b432c5a0a53453d7cc40572d",
    "deep_stack_v2": "9e49df623c6c41b2b0c63898d2b07777a0a8f58aa5136a19c2a1c1c6adc8ae1c",
    "main_ko": "23a14207811dec97d0ab1e1e871705bb9366e539549ec54b5141f2f4296c2e46",
    "slow_blinds": "f555cfade95d2e71724be99bb2b807d332f67f5c581cdf23360d9b25d4c8c085",
    "satellite": "c88f1a3e766eea45d8b6ad64c13e1f8a2166c41141fa81a3c31101ab55fa6353",
    "black_party": "64ec2c296d008ed0a7fb2c09fbf2cd98a829e246902a8bdcb5a153101423702c",
    "month_main": "84bb3bd4d454ffcc90ab8340504f93949ae4cf209a887ed64f4eae4531ea5c09",
    "satellite_v2": "de83687bd23e0c98020728ee7791da7f9c166c44c7980773acbf9ec11a868dcd",
    "mystery_quest": "c3766a59dcf4f4a6785b55b7f5b7ec650d0ec25d96173730f55992dc1a6bb747",
    "classic_v3": "0df75bfcfb2cd673bb4fa94ea051c7a88f8406fb436c106d9986872c94cb5595",
}

LEGACY_FINGERPRINT = "01a789b34b2f4d6fc2e94dbd2e10f04abd24a635f61c753c9d252cd876b716f1"
KNOWN_ALTERNATE_FINGERPRINTS = {
    # Fresh migration history and the verified production snapshot differ for these
    # formats because controlled maintenance changed production type configuration.
    # Preserve the factual source configuration, but accept only both audited states.
    "double_double": {
        "46e71e610eaac9f9892d7985ab2c1e9bcd7b36fcbb6253c8fce388dc3da7a797",
    },
    "bounty_v2": {
        "a21b0fd14d10e05bf0bc8cbfa7a93f218362eb4995d05d692186b92a474b1905",
    },
    "classic_v2": {
        "ef6abfdd984922ec9e5cd8887f0b19e9a3925ddbbc751df74f1efb20805eb530",
    },
    "freezeout_v2": {
        "ed702785fcdbd72110792a3f0b2edb2e840622b6f78485ae7c8098de6bc7e740",
    },
    "deep_stack": {
        "e972f48b8f0c753cf3638405cbad78983f6bc7c894c9f8a1be624fedf064ce36",
    },
    "classic_v3": {
        "0272dac8c320380cb4d3525a2ee5dfed0e0fc5bf2f0f0c4f0b3279c1713f1442",
    },
}


def upgrade() -> None:
    connection = op.get_bind()
    source_types = _load_and_validate_source_types(connection)
    scoring = _load_scoring_profiles(connection)
    configs = _load_and_validate_configs(connection, source_types, scoring)
    _create_schema()
    _backfill(connection, source_types, configs)


def downgrade() -> None:
    with op.batch_alter_table("tournaments") as batch_op:
        batch_op.drop_constraint(
            "fk_tournaments_variant_id_tournament_variants",
            type_="foreignkey",
        )
        batch_op.drop_index("ix_tournaments_variant_id")
        batch_op.drop_column("variant_id")

    op.drop_table("variant_prize_rules")
    op.drop_table("variant_operations")
    op.drop_table("economy_operations")
    op.drop_table("tournament_variants")
    op.drop_table("constructor_tournament_types")


def _create_schema() -> None:
    op.create_table(
        "constructor_tournament_types",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("calendar_prefix", sa.String(length=8), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(trim(name)) > 0", name="ck_constructor_tournament_types_name_nonempty"
        ),
        sa.CheckConstraint(
            "length(trim(calendar_prefix)) > 0",
            name="ck_constructor_tournament_types_calendar_prefix_nonempty",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_constructor_tournament_types"),
    )
    op.create_index(
        "uq_constructor_tournament_types_active_calendar_prefix",
        "constructor_tournament_types",
        ["calendar_prefix"],
        unique=True,
        sqlite_where=sa.text("is_archived = 0"),
    )
    op.create_table(
        "tournament_variants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tournament_type_id", sa.Integer(), nullable=False),
        sa.Column("legacy_tournament_type_id", sa.Integer(), nullable=True),
        sa.Column("variant_number", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("knockout_enabled", sa.Boolean(), nullable=False),
        sa.Column("knockout_points", sa.Numeric(12, 2), nullable=True),
        sa.Column("big_knockout_enabled", sa.Boolean(), nullable=False),
        sa.Column("big_knockout_points", sa.Numeric(12, 2), nullable=True),
        sa.Column("supports_bonus_points", sa.Boolean(), nullable=False),
        sa.Column("common_prize_multiplier", sa.Numeric(12, 6), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False),
        sa.Column("is_legacy_unknown", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "variant_number > 0", name="ck_tournament_variants_variant_number_positive"
        ),
        sa.CheckConstraint(
            "length(fingerprint) = 64", name="ck_tournament_variants_fingerprint_sha256_length"
        ),
        sa.CheckConstraint(
            "common_prize_multiplier >= 0",
            name="ck_tournament_variants_common_prize_multiplier_nonnegative",
        ),
        sa.CheckConstraint(
            "(knockout_enabled = 0 AND knockout_points IS NULL) OR "
            "(knockout_enabled = 1 AND knockout_points >= 0)",
            name="ck_tournament_variants_knockout_points_match_enabled",
        ),
        sa.CheckConstraint(
            "(big_knockout_enabled = 0 AND big_knockout_points IS NULL) OR "
            "(big_knockout_enabled = 1 AND big_knockout_points >= 0)",
            name="ck_tournament_variants_big_knockout_points_match_enabled",
        ),
        sa.ForeignKeyConstraint(
            ["tournament_type_id"],
            ["constructor_tournament_types.id"],
            name="fk_tournament_variants_tournament_type_id_constructor_tournament_types",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["legacy_tournament_type_id"],
            ["tournament_types.id"],
            name="fk_tournament_variants_legacy_tournament_type_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tournament_variants"),
        sa.UniqueConstraint(
            "tournament_type_id", "variant_number", name="uq_tournament_variants_type_number"
        ),
        sa.UniqueConstraint(
            "tournament_type_id", "fingerprint", name="uq_tournament_variants_type_fingerprint"
        ),
        sa.UniqueConstraint(
            "legacy_tournament_type_id",
            name="uq_tournament_variants_legacy_tournament_type_id",
        ),
    )
    op.create_index(
        "ix_tournament_variants_tournament_type_id",
        "tournament_variants",
        ["tournament_type_id"],
    )
    op.create_index(
        "ix_tournament_variants_legacy_tournament_type_id",
        "tournament_variants",
        ["legacy_tournament_type_id"],
    )
    op.create_table(
        "economy_operations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=6), nullable=False),
        sa.Column("fee_rub", sa.Integer(), nullable=False),
        sa.Column("chips", sa.Integer(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('entry', 'rebuy', 'addon')",
            name="ck_economy_operations_economy_operation_kind_values",
        ),
        sa.CheckConstraint("fee_rub >= 0", name="ck_economy_operations_fee_rub_nonnegative"),
        sa.CheckConstraint("chips > 0", name="ck_economy_operations_chips_positive"),
        sa.PrimaryKeyConstraint("id", name="pk_economy_operations"),
        sa.UniqueConstraint(
            "kind", "fee_rub", "chips", name="uq_economy_operations_kind_fee_chips"
        ),
        sa.UniqueConstraint("id", "kind", name="uq_economy_operations_id_kind"),
    )
    op.create_table(
        "variant_operations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("variant_id", sa.Integer(), nullable=False),
        sa.Column("economy_operation_id", sa.Integer(), nullable=False),
        sa.Column("operation_kind", sa.String(length=6), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("position > 0", name="ck_variant_operations_position_positive"),
        sa.CheckConstraint(
            "operation_kind IN ('entry', 'rebuy', 'addon')",
            name="ck_variant_operations_variant_operation_kind_values",
        ),
        sa.CheckConstraint(
            "operation_kind = 'rebuy' OR position = 1",
            name="ck_variant_operations_singleton_operation_position",
        ),
        sa.ForeignKeyConstraint(
            ["economy_operation_id", "operation_kind"],
            ["economy_operations.id", "economy_operations.kind"],
            name="fk_variant_operations_operation_kind",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["tournament_variants.id"],
            name="fk_variant_operations_variant_id_tournament_variants",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_variant_operations"),
        sa.UniqueConstraint(
            "variant_id",
            "operation_kind",
            "position",
            name="uq_variant_operations_variant_kind_position",
        ),
    )
    op.create_index(
        "ix_variant_operations_economy_operation_id",
        "variant_operations",
        ["economy_operation_id"],
    )
    op.create_index(
        "ix_variant_operations_variant_id",
        "variant_operations",
        ["variant_id"],
    )
    op.create_table(
        "variant_prize_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("variant_id", sa.Integer(), nullable=False),
        sa.Column("place", sa.Integer(), nullable=False),
        sa.Column("coefficient", sa.Numeric(12, 6), nullable=False),
        sa.Column("multiplier", sa.Numeric(12, 6), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("place > 0", name="ck_variant_prize_rules_place_positive"),
        sa.CheckConstraint(
            "coefficient >= 0", name="ck_variant_prize_rules_coefficient_nonnegative"
        ),
        sa.CheckConstraint("multiplier >= 0", name="ck_variant_prize_rules_multiplier_nonnegative"),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["tournament_variants.id"],
            name="fk_variant_prize_rules_variant_id_tournament_variants",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_variant_prize_rules"),
        sa.UniqueConstraint("variant_id", "place", name="uq_variant_prize_rules_variant_place"),
    )
    op.create_index(
        "ix_variant_prize_rules_variant_id",
        "variant_prize_rules",
        ["variant_id"],
    )
    with op.batch_alter_table("tournaments") as batch_op:
        batch_op.add_column(sa.Column("variant_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_tournaments_variant_id", ["variant_id"])
        batch_op.create_foreign_key(
            "fk_tournaments_variant_id_tournament_variants",
            "tournament_variants",
            ["variant_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def _load_and_validate_source_types(connection: sa.Connection) -> dict[str, dict[str, Any]]:
    rows = connection.execute(
        sa.text("SELECT id, code, name, description, is_creatable FROM tournament_types")
    ).mappings()
    source = {str(row["code"]): dict(row) for row in rows}
    expected_codes = set(TYPE_FAMILIES)
    if set(source) != expected_codes:
        raise RuntimeError(
            "Tournament constructor backfill requires the exact known old type set; "
            f"missing={sorted(expected_codes - set(source))}, "
            f"unexpected={sorted(set(source) - expected_codes)}"
        )
    return source


def _load_scoring_profiles(connection: sa.Connection) -> dict[int, dict[str, Any]]:
    rows = [
        dict(row) for row in connection.execute(sa.text("SELECT * FROM scoring_configs")).mappings()
    ]
    profiles: dict[int, dict[str, Any]] = {}
    expected = {
        1: ("0.45", "0.25", "0.15", "0.1", "0.05", 15, 60, None, None),
        2: ("0.45", "0.3", "0.2", "0.15", "0.1", 15, 60, 30, 100),
    }
    for profile_number, values in expected.items():
        matches = [row for row in rows if _scoring_values(row) == values]
        if len(matches) != 1:
            raise RuntimeError(
                f"Expected exactly one content-matched scoring profile v{profile_number}; "
                f"found {len(matches)}"
            )
        profiles[profile_number] = matches[0]
    return profiles


def _load_and_validate_configs(
    connection: sa.Connection,
    source_types: dict[str, dict[str, Any]],
    scoring: dict[int, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    configs: dict[str, dict[str, Any]] = {}
    for code, source_type in source_types.items():
        if code == "legacy_unknown":
            economy_count = connection.execute(
                sa.text(
                    "SELECT COUNT(*) FROM tournament_economy_configs "
                    "WHERE tournament_type_id = :type_id"
                ),
                {"type_id": source_type["id"]},
            ).scalar_one()
            if economy_count != 0:
                raise RuntimeError("legacy_unknown unexpectedly has economy configuration")
            configs[code] = {
                "fingerprint": LEGACY_FINGERPRINT,
                "legacy": True,
            }
            continue

        profile_number = 1 if code in SCORING_V1_CODES else 2
        profile = scoring[profile_number]
        _validate_tournament_scoring_bindings(
            connection,
            source_type_id=int(source_type["id"]),
            expected_scoring_id=int(profile["id"]),
            code=code,
        )
        config = _load_config(connection, int(source_type["id"]), profile)
        fingerprint = _fingerprint(config)
        accepted_fingerprints = {
            EXPECTED_FINGERPRINTS[code],
            *KNOWN_ALTERNATE_FINGERPRINTS.get(code, set()),
        }
        if fingerprint not in accepted_fingerprints:
            raise RuntimeError(
                f"Unexpected full configuration for tournament type {code!r}: "
                f"expected one of {sorted(accepted_fingerprints)}, got {fingerprint}"
            )
        config["fingerprint"] = fingerprint
        config["legacy"] = False
        configs[code] = config
    return configs


def _validate_tournament_scoring_bindings(
    connection: sa.Connection,
    *,
    source_type_id: int,
    expected_scoring_id: int,
    code: str,
) -> None:
    unexpected = connection.execute(
        sa.text(
            "SELECT id, scoring_config_id FROM tournaments "
            "WHERE tournament_type_id = :type_id AND scoring_config_id != :scoring_id"
        ),
        {"type_id": source_type_id, "scoring_id": expected_scoring_id},
    ).all()
    if unexpected:
        raise RuntimeError(
            f"Tournament type {code!r} is bound to unexpected scoring configs: {unexpected}"
        )


def _load_config(
    connection: sa.Connection,
    source_type_id: int,
    scoring: dict[str, Any],
) -> dict[str, Any]:
    rule_rows = (
        connection.execute(
            sa.text("SELECT * FROM tournament_type_rules WHERE tournament_type_id = :id"),
            {"id": source_type_id},
        )
        .mappings()
        .all()
    )
    economy_rows = (
        connection.execute(
            sa.text("SELECT * FROM tournament_economy_configs WHERE tournament_type_id = :id"),
            {"id": source_type_id},
        )
        .mappings()
        .all()
    )
    if len(rule_rows) != 1 or len(economy_rows) != 1:
        raise RuntimeError(f"Type id {source_type_id} requires exactly one rule and economy row")
    rule = dict(rule_rows[0])
    economy = dict(economy_rows[0])
    rebuys = [
        dict(row)
        for row in connection.execute(
            sa.text(
                "SELECT rebuy_order, fee, stack FROM tournament_rebuy_configs "
                "WHERE tournament_type_id = :id ORDER BY rebuy_order, id"
            ),
            {"id": source_type_id},
        ).mappings()
    ]
    if [int(row["rebuy_order"]) for row in rebuys] != list(range(1, len(rebuys) + 1)):
        raise RuntimeError(f"Type id {source_type_id} has invalid rebuy ordering")

    mode = str(rule["knockout_mode"])
    knockout_enabled = mode in {"small", "small_big", "main_ko"}
    big_knockout_enabled = mode in {"small_big", "main_ko"}
    knockout_points = None
    big_knockout_points = None
    if mode == "main_ko":
        knockout_points = scoring["knockout_main_points"]
        big_knockout_points = scoring["knockout_main_final_points"]
    elif knockout_enabled:
        knockout_points = scoring["knockout_small_points"]
        if big_knockout_enabled:
            big_knockout_points = scoring["knockout_big_points"]

    special_places = (
        json.loads(str(rule["prize_place_multiplier_places"]))
        if rule["prize_place_multiplier_places"]
        else []
    )
    if not isinstance(special_places, list) or any(
        not isinstance(place, int) for place in special_places
    ):
        raise RuntimeError(f"Type id {source_type_id} has invalid prize multiplier places")
    place_set = set(special_places)
    prize_rules = [
        {
            "place": place,
            "coefficient": Decimal(str(scoring[f"place_{place}_coefficient"])),
            "multiplier": (
                Decimal(str(rule["prize_place_multiplier"])) if place in place_set else Decimal("1")
            ),
        }
        for place in range(1, 6)
    ]
    operations = [
        {
            "kind": "entry",
            "fee_rub": int(economy["entry_fee"]),
            "chips": int(economy["entry_stack"]),
            "position": 1,
        },
        *[
            {
                "kind": "rebuy",
                "fee_rub": int(row["fee"]),
                "chips": int(row["stack"]),
                "position": int(row["rebuy_order"]),
            }
            for row in rebuys
        ],
        {
            "kind": "addon",
            "fee_rub": int(economy["addon_fee"]),
            "chips": int(economy["addon_stack"]),
            "position": 1,
        },
    ]
    return {
        "operations": operations,
        "prize_rules": prize_rules,
        "knockout_enabled": knockout_enabled,
        "knockout_points": (Decimal(str(knockout_points)) if knockout_points is not None else None),
        "big_knockout_enabled": big_knockout_enabled,
        "big_knockout_points": (
            Decimal(str(big_knockout_points)) if big_knockout_points is not None else None
        ),
        "supports_bonus_points": bool(rule["supports_bonus_points"]),
        "common_prize_multiplier": Decimal(str(rule["points_multiplier"])),
    }


def _backfill(
    connection: sa.Connection,
    source_types: dict[str, dict[str, Any]],
    configs: dict[str, dict[str, Any]],
) -> None:
    family_ids: dict[str, int] = {}
    for family, (name, prefix, description_source) in FAMILY_PRESENTATION.items():
        mapped_codes = [code for code, value in TYPE_FAMILIES.items() if value[0] == family]
        archived = not any(bool(source_types[code]["is_creatable"]) for code in mapped_codes)
        if family == "legacy_unknown":
            archived = True
        result = connection.execute(
            sa.text(
                "INSERT INTO constructor_tournament_types "
                "(name, description, calendar_prefix, is_archived, created_at, updated_at) "
                "VALUES (:name, :description, :prefix, :archived, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "name": name,
                "description": source_types[description_source]["description"],
                "prefix": prefix,
                "archived": archived,
            },
        )
        family_ids[family] = int(result.lastrowid)

    operation_ids: dict[tuple[str, int, int], int] = {}
    old_type_to_variant: dict[int, int] = {}
    for code, (family, variant_number) in TYPE_FAMILIES.items():
        config = configs[code]
        variant_result = connection.execute(
            sa.text(
                "INSERT INTO tournament_variants "
                "(tournament_type_id, legacy_tournament_type_id, variant_number, "
                "fingerprint, knockout_enabled, "
                "knockout_points, big_knockout_enabled, big_knockout_points, "
                "supports_bonus_points, common_prize_multiplier, is_archived, "
                "is_legacy_unknown, created_at, updated_at) "
                "VALUES (:type_id, :legacy_type_id, :number, :fingerprint, "
                ":ko_enabled, :ko_points, "
                ":bko_enabled, :bko_points, :bonus, :common_multiplier, :archived, "
                ":legacy, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "type_id": family_ids[family],
                "legacy_type_id": source_types[code]["id"],
                "number": variant_number,
                "fingerprint": config["fingerprint"],
                "ko_enabled": config.get("knockout_enabled", False),
                "ko_points": _optional_decimal(config.get("knockout_points")),
                "bko_enabled": config.get("big_knockout_enabled", False),
                "bko_points": _optional_decimal(config.get("big_knockout_points")),
                "bonus": config.get("supports_bonus_points", False),
                "common_multiplier": _decimal(config.get("common_prize_multiplier", Decimal("1"))),
                "archived": not bool(source_types[code]["is_creatable"]),
                "legacy": config["legacy"],
            },
        )
        variant_id = int(variant_result.lastrowid)
        old_type_to_variant[int(source_types[code]["id"])] = variant_id

        for operation in config.get("operations", []):
            key = (
                str(operation["kind"]),
                int(operation["fee_rub"]),
                int(operation["chips"]),
            )
            operation_id = operation_ids.get(key)
            if operation_id is None:
                operation_result = connection.execute(
                    sa.text(
                        "INSERT INTO economy_operations "
                        "(kind, fee_rub, chips, is_archived, created_at, updated_at) "
                        "VALUES (:kind, :fee, :chips, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {"kind": key[0], "fee": key[1], "chips": key[2]},
                )
                operation_id = int(operation_result.lastrowid)
                operation_ids[key] = operation_id
            connection.execute(
                sa.text(
                    "INSERT INTO variant_operations "
                    "(variant_id, economy_operation_id, operation_kind, position, "
                    "created_at, updated_at) "
                    "VALUES (:variant_id, :operation_id, :kind, :position, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {
                    "variant_id": variant_id,
                    "operation_id": operation_id,
                    "kind": key[0],
                    "position": operation["position"],
                },
            )
        for prize_rule in config.get("prize_rules", []):
            connection.execute(
                sa.text(
                    "INSERT INTO variant_prize_rules "
                    "(variant_id, place, coefficient, multiplier, created_at, updated_at) "
                    "VALUES (:variant_id, :place, :coefficient, :multiplier, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {
                    "variant_id": variant_id,
                    "place": prize_rule["place"],
                    "coefficient": _decimal(prize_rule["coefficient"]),
                    "multiplier": _decimal(prize_rule["multiplier"]),
                },
            )

    for old_type_id, variant_id in old_type_to_variant.items():
        connection.execute(
            sa.text(
                "UPDATE tournaments SET variant_id = :variant_id "
                "WHERE tournament_type_id = :old_type_id"
            ),
            {"variant_id": variant_id, "old_type_id": old_type_id},
        )
    _validate_backfill_counts(connection, configs)


def _validate_backfill_counts(
    connection: sa.Connection,
    configs: dict[str, dict[str, Any]],
) -> None:
    expected_operations = {
        (str(item["kind"]), int(item["fee_rub"]), int(item["chips"]))
        for config in configs.values()
        for item in config.get("operations", [])
    }
    expected_counts = {
        "constructor_tournament_types": 16,
        "tournament_variants": 23,
        "economy_operations": len(expected_operations),
        "variant_operations": 137,
        "variant_prize_rules": 110,
    }
    for table_name, expected in expected_counts.items():
        actual = connection.execute(sa.text(f"SELECT COUNT(*) FROM {table_name}")).scalar_one()
        if actual != expected:
            raise RuntimeError(
                f"Unexpected {table_name} count after backfill: expected {expected}, got {actual}"
            )
    unmapped = connection.execute(
        sa.text("SELECT COUNT(*) FROM tournaments WHERE variant_id IS NULL")
    ).scalar_one()
    if unmapped:
        raise RuntimeError(f"Tournament constructor backfill left {unmapped} tournaments unmapped")


def _scoring_values(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        *(_decimal(row[f"place_{place}_coefficient"]) for place in range(1, 6)),
        row["knockout_small_points"],
        row["knockout_big_points"],
        row["knockout_main_points"],
        row["knockout_main_final_points"],
    )


def _fingerprint(config: dict[str, Any]) -> str:
    canonical_json = json.dumps(
        _canonical_data(config),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def _canonical_data(config: dict[str, Any]) -> dict[str, Any]:
    operations = config["operations"]
    entry = next(item for item in operations if item["kind"] == "entry")
    addon = next((item for item in operations if item["kind"] == "addon"), None)
    rebuys = sorted(
        (item for item in operations if item["kind"] == "rebuy"),
        key=lambda item: item["position"],
    )
    return {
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


def _decimal(value: Any) -> str:
    normalized = Decimal(str(value)).normalize()
    if normalized == 0:
        normalized = Decimal("0")
    return format(normalized, "f")


def _optional_decimal(value: Any) -> str | None:
    return _decimal(value) if value is not None else None

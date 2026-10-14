from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.models.enums import database_enum
from app.db.models.mixins import TimestampMixin
from app.domain.tournament_constructor import EconomyOperationKind


class ConstructorTournamentType(TimestampMixin, Base):
    __tablename__ = "constructor_tournament_types"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    calendar_prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="name_nonempty"),
        CheckConstraint(
            "length(trim(calendar_prefix)) > 0",
            name="calendar_prefix_nonempty",
        ),
        Index(
            "uq_constructor_tournament_types_active_calendar_prefix",
            "calendar_prefix",
            unique=True,
            sqlite_where=text("is_archived = 0"),
        ),
    )


class TournamentVariant(TimestampMixin, Base):
    __tablename__ = "tournament_variants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tournament_type_id: Mapped[int] = mapped_column(
        ForeignKey("constructor_tournament_types.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    legacy_tournament_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("tournament_types.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    variant_number: Mapped[int] = mapped_column(Integer, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    knockout_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    knockout_points: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    big_knockout_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    big_knockout_points: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    supports_bonus_points: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    common_prize_multiplier: Mapped[Decimal] = mapped_column(
        Numeric(12, 6),
        default=Decimal("1"),
        nullable=False,
    )
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_legacy_unknown: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    tournament_type: Mapped[ConstructorTournamentType] = relationship(lazy="selectin")

    __table_args__ = (
        CheckConstraint("variant_number > 0", name="variant_number_positive"),
        CheckConstraint("length(fingerprint) = 64", name="fingerprint_sha256_length"),
        CheckConstraint(
            "common_prize_multiplier >= 0",
            name="common_prize_multiplier_nonnegative",
        ),
        CheckConstraint(
            "(knockout_enabled = 0 AND knockout_points IS NULL) "
            "OR (knockout_enabled = 1 AND knockout_points >= 0)",
            name="knockout_points_match_enabled",
        ),
        CheckConstraint(
            "(big_knockout_enabled = 0 AND big_knockout_points IS NULL) "
            "OR (big_knockout_enabled = 1 AND big_knockout_points >= 0)",
            name="big_knockout_points_match_enabled",
        ),
        UniqueConstraint(
            "tournament_type_id",
            "variant_number",
            name="uq_tournament_variants_type_number",
        ),
        UniqueConstraint(
            "tournament_type_id",
            "fingerprint",
            name="uq_tournament_variants_type_fingerprint",
        ),
        UniqueConstraint(
            "legacy_tournament_type_id",
            name="uq_tournament_variants_legacy_tournament_type_id",
        ),
    )


class EconomyOperation(TimestampMixin, Base):
    __tablename__ = "economy_operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[EconomyOperationKind] = mapped_column(
        database_enum(EconomyOperationKind, "economy_operation_kind"),
        nullable=False,
    )
    fee_rub: Mapped[int] = mapped_column(Integer, nullable=False)
    chips: Mapped[int] = mapped_column(Integer, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "kind IN ('entry', 'rebuy', 'addon')",
            name="economy_operation_kind_values",
        ),
        CheckConstraint("fee_rub >= 0", name="fee_rub_nonnegative"),
        CheckConstraint("chips > 0", name="chips_positive"),
        UniqueConstraint(
            "kind",
            "fee_rub",
            "chips",
            name="uq_economy_operations_kind_fee_chips",
        ),
        UniqueConstraint("id", "kind", name="uq_economy_operations_id_kind"),
    )


class VariantOperation(TimestampMixin, Base):
    __tablename__ = "variant_operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("tournament_variants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    economy_operation_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    operation_kind: Mapped[EconomyOperationKind] = mapped_column(
        database_enum(EconomyOperationKind, "variant_operation_kind"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["economy_operation_id", "operation_kind"],
            ["economy_operations.id", "economy_operations.kind"],
            ondelete="RESTRICT",
            name="fk_variant_operations_operation_kind",
        ),
        CheckConstraint("position > 0", name="position_positive"),
        CheckConstraint(
            "operation_kind IN ('entry', 'rebuy', 'addon')",
            name="variant_operation_kind_values",
        ),
        CheckConstraint(
            "operation_kind = 'rebuy' OR position = 1",
            name="singleton_operation_position",
        ),
        UniqueConstraint(
            "variant_id",
            "operation_kind",
            "position",
            name="uq_variant_operations_variant_kind_position",
        ),
    )


class VariantPrizeRule(TimestampMixin, Base):
    __tablename__ = "variant_prize_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("tournament_variants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    place: Mapped[int] = mapped_column(Integer, nullable=False)
    coefficient: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    multiplier: Mapped[Decimal] = mapped_column(
        Numeric(12, 6),
        default=Decimal("1"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint("place > 0", name="place_positive"),
        CheckConstraint("coefficient >= 0", name="coefficient_nonnegative"),
        CheckConstraint("multiplier >= 0", name="multiplier_nonnegative"),
        UniqueConstraint(
            "variant_id",
            "place",
            name="uq_variant_prize_rules_variant_place",
        ),
    )


class VariantRewardRule(TimestampMixin, Base):
    __tablename__ = "variant_reward_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("tournament_variants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    place: Mapped[int] = mapped_column(Integer, nullable=False)
    chips_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    validity_days: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("place > 0", name="place_positive"),
        CheckConstraint("chips_amount > 0", name="chips_amount_positive"),
        CheckConstraint("validity_days > 0", name="validity_days_positive"),
        UniqueConstraint(
            "variant_id",
            "place",
            name="uq_variant_reward_rules_variant_place",
        ),
    )

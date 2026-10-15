from dataclasses import dataclass

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ConstructorTournamentType,
    EconomyOperation,
    TournamentType,
    TournamentVariant,
    VariantOperation,
    VariantPrizeRule,
    VariantRewardRule,
)
from app.domain.tournament_constructor import (
    EconomyOperationSpec,
    TournamentTypeSpec,
    TournamentVariantSpec,
    VariantOperationSpec,
    VariantPrizeRuleSpec,
    VariantRewardRuleSpec,
    tournament_variant_fingerprint,
    validate_tournament_variant,
)


@dataclass(frozen=True, slots=True)
class TournamentVariantRecord:
    variant: TournamentVariant
    tournament_type: ConstructorTournamentType
    legacy_tournament_type: TournamentType | None = None


class TournamentVariantRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_record(self, variant_id: int) -> TournamentVariantRecord | None:
        row = (
            await self.session.execute(
                select(TournamentVariant, ConstructorTournamentType, TournamentType)
                .join(
                    ConstructorTournamentType,
                    ConstructorTournamentType.id == TournamentVariant.tournament_type_id,
                )
                .where(TournamentVariant.id == variant_id)
                .outerjoin(
                    TournamentType,
                    TournamentType.id == TournamentVariant.legacy_tournament_type_id,
                )
            )
        ).one_or_none()
        return TournamentVariantRecord(*row) if row is not None else None

    async def list_types(self) -> list[ConstructorTournamentType]:
        rows = await self.session.scalars(
            select(ConstructorTournamentType).order_by(
                func.lower(ConstructorTournamentType.name),
                ConstructorTournamentType.id,
            )
        )
        return list(rows)

    async def count_types(self) -> int:
        return int(await self.session.scalar(select(func.count(ConstructorTournamentType.id))) or 0)

    async def list_types_page(self, *, offset: int, limit: int) -> list[ConstructorTournamentType]:
        rows = await self.session.scalars(
            select(ConstructorTournamentType)
            .order_by(
                func.lower(ConstructorTournamentType.name),
                ConstructorTournamentType.id,
            )
            .offset(offset)
            .limit(limit)
        )
        return list(rows)

    async def count_copy_source_types(self, *, exclude_type_id: int) -> int:
        selectable_variant = exists().where(
            TournamentVariant.tournament_type_id == ConstructorTournamentType.id,
            TournamentVariant.is_archived.is_(False),
            TournamentVariant.is_legacy_unknown.is_(False),
        )
        query = select(func.count(ConstructorTournamentType.id)).where(
            ConstructorTournamentType.id != exclude_type_id,
            ConstructorTournamentType.is_archived.is_(False),
            selectable_variant,
        )
        return int(await self.session.scalar(query) or 0)

    async def list_copy_source_types_page(
        self, *, exclude_type_id: int, offset: int, limit: int
    ) -> list[ConstructorTournamentType]:
        selectable_variant = exists().where(
            TournamentVariant.tournament_type_id == ConstructorTournamentType.id,
            TournamentVariant.is_archived.is_(False),
            TournamentVariant.is_legacy_unknown.is_(False),
        )
        rows = await self.session.scalars(
            select(ConstructorTournamentType)
            .where(
                ConstructorTournamentType.id != exclude_type_id,
                ConstructorTournamentType.is_archived.is_(False),
                selectable_variant,
            )
            .order_by(
                func.lower(ConstructorTournamentType.name),
                ConstructorTournamentType.id,
            )
            .offset(offset)
            .limit(limit)
        )
        return list(rows)

    async def list_copyable_records_for_type(
        self, tournament_type_id: int
    ) -> list[TournamentVariantRecord]:
        return [
            record
            for record in await self.list_records_for_type(tournament_type_id)
            if not record.variant.is_archived and not record.variant.is_legacy_unknown
        ]

    async def get_type(self, tournament_type_id: int) -> ConstructorTournamentType | None:
        return await self.session.get(ConstructorTournamentType, tournament_type_id)

    async def find_type_by_name_or_prefix(
        self,
        *,
        name: str,
        calendar_prefix: str,
        exclude_id: int | None = None,
    ) -> ConstructorTournamentType | None:
        query = select(ConstructorTournamentType).where(
            ConstructorTournamentType.is_archived.is_(False),
            (
                (func.lower(ConstructorTournamentType.name) == name.casefold())
                | (
                    func.lower(ConstructorTournamentType.calendar_prefix)
                    == calendar_prefix.casefold()
                )
            ),
        )
        if exclude_id is not None:
            query = query.where(ConstructorTournamentType.id != exclude_id)
        return (await self.session.scalars(query.limit(1))).one_or_none()

    async def list_records_for_type(self, tournament_type_id: int) -> list[TournamentVariantRecord]:
        rows = await self.session.execute(
            select(TournamentVariant, ConstructorTournamentType, TournamentType)
            .join(
                ConstructorTournamentType,
                ConstructorTournamentType.id == TournamentVariant.tournament_type_id,
            )
            .outerjoin(
                TournamentType,
                TournamentType.id == TournamentVariant.legacy_tournament_type_id,
            )
            .where(TournamentVariant.tournament_type_id == tournament_type_id)
            .order_by(TournamentVariant.variant_number, TournamentVariant.id)
        )
        return [TournamentVariantRecord(*row) for row in rows]

    async def create_type(self, spec: TournamentTypeSpec) -> ConstructorTournamentType:
        row = ConstructorTournamentType(
            name=spec.name.strip(),
            description=spec.description.strip() if spec.description else None,
            calendar_prefix=spec.calendar_prefix.strip().upper(),
            is_archived=spec.is_archived,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def update_type(
        self,
        row: ConstructorTournamentType,
        spec: TournamentTypeSpec,
    ) -> None:
        row.name = spec.name.strip()
        row.description = spec.description.strip() if spec.description else None
        row.calendar_prefix = spec.calendar_prefix.strip().upper()

    async def create_variant(
        self,
        *,
        tournament_type_id: int,
        variant_number: int,
        spec: TournamentVariantSpec,
        fingerprint: str,
    ) -> TournamentVariant:
        variant = TournamentVariant(
            tournament_type_id=tournament_type_id,
            legacy_tournament_type_id=None,
            variant_number=variant_number,
            fingerprint=fingerprint,
            knockout_enabled=spec.knockout_enabled,
            knockout_points=spec.knockout_points,
            big_knockout_enabled=spec.big_knockout_enabled,
            big_knockout_points=spec.big_knockout_points,
            supports_bonus_points=spec.supports_bonus_points,
            common_prize_multiplier=spec.common_prize_multiplier,
            is_archived=spec.is_archived,
            is_legacy_unknown=spec.is_legacy_unknown,
        )
        self.session.add(variant)
        await self.session.flush()
        for item in spec.operations:
            operation = (
                await self.session.scalars(
                    select(EconomyOperation).where(
                        EconomyOperation.kind == item.operation.kind,
                        EconomyOperation.fee_rub == item.operation.fee_rub,
                        EconomyOperation.chips == item.operation.chips,
                    )
                )
            ).one_or_none()
            if operation is None:
                operation = EconomyOperation(
                    kind=item.operation.kind,
                    fee_rub=item.operation.fee_rub,
                    chips=item.operation.chips,
                )
                self.session.add(operation)
                await self.session.flush()
            self.session.add(
                VariantOperation(
                    variant_id=variant.id,
                    economy_operation_id=operation.id,
                    operation_kind=item.operation.kind,
                    position=item.position,
                )
            )
        self.session.add_all(
            [
                VariantPrizeRule(
                    variant_id=variant.id,
                    place=rule.place,
                    coefficient=rule.coefficient,
                    multiplier=rule.multiplier,
                )
                for rule in spec.prize_rules
            ]
            + [
                VariantRewardRule(
                    variant_id=variant.id,
                    place=rule.place,
                    chips_amount=rule.chips_amount,
                    validity_days=rule.validity_days,
                )
                for rule in spec.reward_rules
            ]
        )
        await self.session.flush()
        return variant

    async def list_selectable(self) -> list[TournamentVariantRecord]:
        rows = await self.session.execute(
            select(TournamentVariant, ConstructorTournamentType, TournamentType)
            .join(
                ConstructorTournamentType,
                ConstructorTournamentType.id == TournamentVariant.tournament_type_id,
            )
            .where(
                TournamentVariant.is_archived.is_(False),
                TournamentVariant.is_legacy_unknown.is_(False),
                ConstructorTournamentType.is_archived.is_(False),
            )
            .outerjoin(
                TournamentType,
                TournamentType.id == TournamentVariant.legacy_tournament_type_id,
            )
            .order_by(
                ConstructorTournamentType.name,
                TournamentVariant.variant_number,
                TournamentVariant.id,
            )
        )
        return [TournamentVariantRecord(*row) for row in rows]

    async def list_real_records(self) -> list[TournamentVariantRecord]:
        rows = await self.session.execute(
            select(TournamentVariant, ConstructorTournamentType, TournamentType)
            .join(
                ConstructorTournamentType,
                ConstructorTournamentType.id == TournamentVariant.tournament_type_id,
            )
            .outerjoin(
                TournamentType,
                TournamentType.id == TournamentVariant.legacy_tournament_type_id,
            )
            .where(TournamentVariant.is_legacy_unknown.is_(False))
            .order_by(
                func.lower(ConstructorTournamentType.name),
                TournamentVariant.variant_number,
                TournamentVariant.id,
            )
        )
        return [TournamentVariantRecord(*row) for row in rows]

    async def set_archived(self, variant_id: int, *, is_archived: bool) -> bool:
        variant = await self.session.get(TournamentVariant, variant_id)
        if variant is None or variant.is_legacy_unknown:
            return False
        variant.is_archived = is_archived
        return True

    async def set_archived_by_legacy_type_id(
        self, legacy_tournament_type_id: int, *, is_archived: bool
    ) -> None:
        rows = await self.session.execute(
            select(TournamentVariant).where(
                TournamentVariant.legacy_tournament_type_id == legacy_tournament_type_id
            )
        )
        for variant in rows.scalars():
            if not variant.is_legacy_unknown:
                variant.is_archived = is_archived

    async def get_spec(self, variant_id: int) -> TournamentVariantSpec | None:
        variant = await self.session.get(TournamentVariant, variant_id)
        if variant is None:
            return None

        operation_result = await self.session.execute(
            select(VariantOperation, EconomyOperation)
            .join(EconomyOperation, EconomyOperation.id == VariantOperation.economy_operation_id)
            .where(VariantOperation.variant_id == variant_id)
            .order_by(VariantOperation.position, VariantOperation.id)
        )
        prize_rows = await self.session.execute(
            select(VariantPrizeRule)
            .where(VariantPrizeRule.variant_id == variant_id)
            .order_by(VariantPrizeRule.place)
        )
        reward_rows = await self.session.execute(
            select(VariantRewardRule)
            .where(VariantRewardRule.variant_id == variant_id)
            .order_by(VariantRewardRule.place)
        )
        operation_rows = list(operation_result)
        operation_rows.sort(
            key=lambda row: (
                {
                    "entry": 0,
                    "rebuy": 1,
                    "addon": 2,
                }[row[0].operation_kind.value],
                row[0].position,
            )
        )
        spec = TournamentVariantSpec(
            operations=tuple(
                VariantOperationSpec(
                    operation=EconomyOperationSpec(
                        kind=link.operation_kind,
                        fee_rub=operation.fee_rub,
                        chips=operation.chips,
                    ),
                    position=link.position,
                )
                for link, operation in operation_rows
            ),
            prize_rules=tuple(
                VariantPrizeRuleSpec(
                    place=row.place,
                    coefficient=row.coefficient,
                    multiplier=row.multiplier,
                )
                for row in prize_rows.scalars()
            ),
            reward_rules=tuple(
                VariantRewardRuleSpec(
                    place=row.place,
                    chips_amount=row.chips_amount,
                    validity_days=row.validity_days,
                )
                for row in reward_rows.scalars()
            ),
            knockout_enabled=variant.knockout_enabled,
            knockout_points=variant.knockout_points,
            big_knockout_enabled=variant.big_knockout_enabled,
            big_knockout_points=variant.big_knockout_points,
            supports_bonus_points=variant.supports_bonus_points,
            common_prize_multiplier=variant.common_prize_multiplier,
            is_archived=variant.is_archived,
            is_legacy_unknown=variant.is_legacy_unknown,
        )
        validate_tournament_variant(spec)
        if tournament_variant_fingerprint(spec) != variant.fingerprint:
            raise ValueError(f"Tournament variant {variant_id} fingerprint mismatch.")
        return spec

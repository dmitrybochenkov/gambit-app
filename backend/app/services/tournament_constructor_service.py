from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.repositories.tournament_variant_repository import TournamentVariantRepository
from app.db.session import SessionFactory
from app.domain.tournament_constructor import (
    TournamentTypeSpec,
    TournamentVariantSpec,
    tournament_variant_fingerprint,
    validate_tournament_type,
    validate_tournament_variant,
)
from app.services.access_policy import access_policy


class TournamentConstructorNotFoundError(ValueError):
    pass


class TournamentConstructorDuplicateTypeError(ValueError):
    pass


class TournamentConstructorDuplicateVariantError(ValueError):
    pass


class TournamentConstructorUnchangedVariantError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ConstructorTypeView:
    id: int
    name: str
    description: str | None
    calendar_prefix: str
    is_archived: bool


@dataclass(frozen=True, slots=True)
class ConstructorVariantView:
    id: int
    number: int
    code: str
    spec: TournamentVariantSpec


@dataclass(frozen=True, slots=True)
class ConstructorTypeDetailView:
    tournament_type: ConstructorTypeView
    variants: tuple[ConstructorVariantView, ...]


@dataclass(frozen=True, slots=True)
class ConstructorTypePageView:
    items: tuple[ConstructorTypeView, ...]
    page: int
    total_pages: int


CONSTRUCTOR_TYPES_PAGE_SIZE = 8


class TournamentConstructorService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def list_types(self, actor_user_id: int) -> tuple[ConstructorTypeView, ...]:
        async with self._session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            rows = await TournamentVariantRepository(session).list_types()
            return tuple(_type_view(row) for row in rows)

    async def list_type_page(
        self, actor_user_id: int, *, page: int, page_size: int = CONSTRUCTOR_TYPES_PAGE_SIZE
    ) -> ConstructorTypePageView:
        async with self._session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            repository = TournamentVariantRepository(session)
            return await _type_page(repository, page=page, page_size=page_size)

    async def list_copy_source_type_page(
        self,
        actor_user_id: int,
        *,
        target_type_id: int,
        page: int,
        page_size: int = CONSTRUCTOR_TYPES_PAGE_SIZE,
    ) -> ConstructorTypePageView:
        async with self._session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            repository = TournamentVariantRepository(session)
            target = await repository.get_type(target_type_id)
            if target is None or target.is_archived:
                raise TournamentConstructorNotFoundError
            if await repository.list_records_for_type(target_type_id):
                raise TournamentConstructorNotFoundError
            total = await repository.count_copy_source_types(exclude_type_id=target_type_id)
            total_pages = max(1, (total + page_size - 1) // page_size)
            current_page = min(max(page, 0), total_pages - 1)
            rows = await repository.list_copy_source_types_page(
                exclude_type_id=target_type_id,
                offset=current_page * page_size,
                limit=page_size,
            )
            return ConstructorTypePageView(
                tuple(_type_view(row) for row in rows), current_page, total_pages
            )

    async def list_copy_source_variants(
        self, actor_user_id: int, *, target_type_id: int, source_type_id: int
    ) -> tuple[ConstructorVariantView, ...]:
        async with self._session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            repository = TournamentVariantRepository(session)
            target = await repository.get_type(target_type_id)
            source_type = await repository.get_type(source_type_id)
            if (
                target is None
                or target.is_archived
                or source_type is None
                or source_type.is_archived
                or source_type_id == target_type_id
                or await repository.list_records_for_type(target_type_id)
            ):
                raise TournamentConstructorNotFoundError
            records = await repository.list_copyable_records_for_type(source_type_id)
            variants: list[ConstructorVariantView] = []
            for record in records:
                spec = await repository.get_spec(record.variant.id)
                if spec is None:
                    raise TournamentConstructorNotFoundError
                variants.append(
                    ConstructorVariantView(
                        record.variant.id,
                        record.variant.variant_number,
                        f"{source_type.calendar_prefix}{record.variant.variant_number}",
                        spec,
                    )
                )
            return tuple(variants)

    async def get_type_detail(
        self, actor_user_id: int, tournament_type_id: int
    ) -> ConstructorTypeDetailView:
        async with self._session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            repository = TournamentVariantRepository(session)
            tournament_type = await repository.get_type(tournament_type_id)
            if tournament_type is None:
                raise TournamentConstructorNotFoundError
            records = await repository.list_records_for_type(tournament_type_id)
            variants: list[ConstructorVariantView] = []
            for record in records:
                spec = await repository.get_spec(record.variant.id)
                if spec is None:
                    raise TournamentConstructorNotFoundError
                variants.append(
                    ConstructorVariantView(
                        id=record.variant.id,
                        number=record.variant.variant_number,
                        code=f"{tournament_type.calendar_prefix}{record.variant.variant_number}",
                        spec=spec,
                    )
                )
            return ConstructorTypeDetailView(_type_view(tournament_type), tuple(variants))

    async def create_type(
        self,
        actor_user_id: int,
        *,
        name: str,
        description: str | None,
        calendar_prefix: str,
    ) -> ConstructorTypeView:
        spec = _normalized_type_spec(name, description, calendar_prefix)
        validate_tournament_type(spec)
        async with self._session_factory() as session:
            try:
                await access_policy.require_superadmin(session, actor_user_id)
                repository = TournamentVariantRepository(session)
                if await repository.find_type_by_name_or_prefix(
                    name=spec.name, calendar_prefix=spec.calendar_prefix
                ):
                    raise TournamentConstructorDuplicateTypeError
                row = await repository.create_type(spec)
                await session.commit()
                return _type_view(row)
            except IntegrityError as exc:
                await session.rollback()
                raise TournamentConstructorDuplicateTypeError from exc
            except Exception:
                await session.rollback()
                raise

    async def update_type(
        self,
        actor_user_id: int,
        tournament_type_id: int,
        *,
        name: str,
        description: str | None,
        calendar_prefix: str,
    ) -> ConstructorTypeView:
        spec = _normalized_type_spec(name, description, calendar_prefix)
        validate_tournament_type(spec)
        async with self._session_factory() as session:
            try:
                await access_policy.require_superadmin(session, actor_user_id)
                repository = TournamentVariantRepository(session)
                row = await repository.get_type(tournament_type_id)
                if row is None:
                    raise TournamentConstructorNotFoundError
                if await repository.find_type_by_name_or_prefix(
                    name=spec.name,
                    calendar_prefix=spec.calendar_prefix,
                    exclude_id=tournament_type_id,
                ):
                    raise TournamentConstructorDuplicateTypeError
                await repository.update_type(row, spec)
                await session.commit()
                return _type_view(row)
            except IntegrityError as exc:
                await session.rollback()
                raise TournamentConstructorDuplicateTypeError from exc
            except Exception:
                await session.rollback()
                raise

    async def create_variant_from_copy(
        self,
        actor_user_id: int,
        *,
        tournament_type_id: int,
        source_variant_id: int,
        spec: TournamentVariantSpec,
    ) -> ConstructorVariantView:
        validate_tournament_variant(spec)
        fingerprint = tournament_variant_fingerprint(spec)
        async with self._session_factory() as session:
            try:
                await access_policy.require_superadmin(session, actor_user_id)
                repository = TournamentVariantRepository(session)
                tournament_type = await repository.get_type(tournament_type_id)
                source = await repository.get_record(source_variant_id)
                source_spec = await repository.get_spec(source_variant_id)
                if (
                    tournament_type is None
                    or source is None
                    or source_spec is None
                    or source.variant.tournament_type_id != tournament_type_id
                    or source_spec.is_legacy_unknown
                ):
                    raise TournamentConstructorNotFoundError
                if tournament_variant_fingerprint(source_spec) == fingerprint:
                    raise TournamentConstructorUnchangedVariantError
                records = await repository.list_records_for_type(tournament_type_id)
                if any(row.variant.fingerprint == fingerprint for row in records):
                    raise TournamentConstructorDuplicateVariantError
                number = max((row.variant.variant_number for row in records), default=0) + 1
                row = await repository.create_variant(
                    tournament_type_id=tournament_type_id,
                    variant_number=number,
                    spec=spec,
                    fingerprint=fingerprint,
                )
                await session.commit()
                return ConstructorVariantView(
                    id=row.id,
                    number=number,
                    code=f"{tournament_type.calendar_prefix}{number}",
                    spec=spec,
                )
            except IntegrityError as exc:
                await session.rollback()
                raise TournamentConstructorDuplicateVariantError from exc
            except Exception:
                await session.rollback()
                raise

    async def create_initial_variant_from_copy(
        self,
        actor_user_id: int,
        *,
        tournament_type_id: int,
        source_variant_id: int,
        spec: TournamentVariantSpec,
    ) -> ConstructorVariantView:
        validate_tournament_variant(spec)
        fingerprint = tournament_variant_fingerprint(spec)
        async with self._session_factory() as session:
            try:
                await access_policy.require_superadmin(session, actor_user_id)
                repository = TournamentVariantRepository(session)
                target = await repository.get_type(tournament_type_id)
                source = await repository.get_record(source_variant_id)
                source_spec = await repository.get_spec(source_variant_id)
                if (
                    target is None
                    or target.is_archived
                    or source is None
                    or source_spec is None
                    or source.variant.tournament_type_id == tournament_type_id
                    or source.variant.is_archived
                    or source_spec.is_legacy_unknown
                    or source.tournament_type.is_archived
                    or await repository.list_records_for_type(tournament_type_id)
                ):
                    raise TournamentConstructorNotFoundError
                row = await repository.create_variant(
                    tournament_type_id=tournament_type_id,
                    variant_number=1,
                    spec=spec,
                    fingerprint=fingerprint,
                )
                await session.commit()
                return ConstructorVariantView(
                    id=row.id,
                    number=1,
                    code=f"{target.calendar_prefix}1",
                    spec=spec,
                )
            except IntegrityError as exc:
                await session.rollback()
                raise TournamentConstructorDuplicateVariantError from exc
            except Exception:
                await session.rollback()
                raise


def _normalized_type_spec(
    name: str, description: str | None, calendar_prefix: str
) -> TournamentTypeSpec:
    clean_name = name.strip()
    clean_description = description.strip() if description and description.strip() else None
    clean_prefix = calendar_prefix.strip().upper()
    if len(clean_name) > 100 or len(clean_prefix) > 8:
        from app.domain.tournament_constructor import TournamentVariantValidationError

        raise TournamentVariantValidationError("Tournament type value is too long.")
    return TournamentTypeSpec(clean_name, clean_description, clean_prefix)


async def _type_page(
    repository: TournamentVariantRepository, *, page: int, page_size: int
) -> ConstructorTypePageView:
    total = await repository.count_types()
    total_pages = max(1, (total + page_size - 1) // page_size)
    current_page = min(max(page, 0), total_pages - 1)
    rows = await repository.list_types_page(
        offset=current_page * page_size,
        limit=page_size,
    )
    return ConstructorTypePageView(
        tuple(_type_view(row) for row in rows), current_page, total_pages
    )


def _type_view(row) -> ConstructorTypeView:
    return ConstructorTypeView(
        id=row.id,
        name=row.name,
        description=row.description,
        calendar_prefix=row.calendar_prefix,
        is_archived=row.is_archived,
    )


tournament_constructor_service = TournamentConstructorService(SessionFactory)

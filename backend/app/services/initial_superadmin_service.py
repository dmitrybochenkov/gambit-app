from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.factories import create_user
from app.db.models.enums import UserRole, UserStatus
from app.db.repositories.user_repository import UserRepository
from app.db.session import SessionFactory
from app.services.dto.users import InitialSuperadminBootstrapResult
from app.services.user_common import require_valid_display_name, required_user_view


class InitialSuperadminBootstrapError(ValueError):
    pass


class InitialSuperadminInvalidTelegramIdError(InitialSuperadminBootstrapError):
    pass


class InitialSuperadminStateConflictError(InitialSuperadminBootstrapError):
    pass


class InitialSuperadminService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def bootstrap(
        self,
        *,
        telegram_id: int,
        display_name: str,
    ) -> InitialSuperadminBootstrapResult:
        if isinstance(telegram_id, bool) or telegram_id <= 0 or telegram_id > 2**63 - 1:
            raise InitialSuperadminInvalidTelegramIdError("Telegram ID must be a positive integer")
        display_name_normalized = require_valid_display_name(display_name)

        async with self._session_factory() as session:
            try:
                repository = UserRepository(session)
                # Serialize the empty-database check and insert across concurrent CLI runs.
                await repository.acquire_initialization_lock()
                users = await repository.list_all_for_management()
                if users:
                    if len(users) != 1:
                        raise InitialSuperadminStateConflictError(
                            "Initial superadmin bootstrap requires an empty user database"
                        )
                    existing = users[0]
                    if not (
                        existing.telegram_id == telegram_id
                        and existing.display_name == display_name
                        and existing.display_name_normalized == display_name_normalized
                        and existing.role == UserRole.SUPERADMIN
                        and existing.status == UserStatus.ACTIVE
                    ):
                        raise InitialSuperadminStateConflictError(
                            "Existing user does not match the initial superadmin request"
                        )
                    await session.commit()
                    return InitialSuperadminBootstrapResult(
                        user=required_user_view(existing),
                        created=False,
                    )

                user = create_user(
                    telegram_id=telegram_id,
                    display_name=display_name,
                    role=UserRole.SUPERADMIN,
                    status=UserStatus.ACTIVE,
                )
                repository.add(user)
                await session.flush()
                result = InitialSuperadminBootstrapResult(
                    user=required_user_view(user),
                    created=True,
                )
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise


initial_superadmin_service = InitialSuperadminService(SessionFactory)

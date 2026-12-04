from app.config import settings


def main() -> int:
    try:
        database_path = settings.effective_sqlite_database_path
    except ValueError as exc:
        print(f"Unsupported deployment database configuration: {exc}")
        return 1
    print(database_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

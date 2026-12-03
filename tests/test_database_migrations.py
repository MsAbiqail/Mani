from sqlalchemy import create_engine, text

from mani_app.database import ensure_schema_compatibility


def test_existing_budget_table_gets_new_fields_without_losing_rows():
    database_engine = create_engine("sqlite:///:memory:")
    with database_engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE budgets (id INTEGER PRIMARY KEY, category VARCHAR NOT NULL)"
        ))
        connection.execute(text("INSERT INTO budgets (id, category) VALUES (1, 'Food')"))

    ensure_schema_compatibility(database_engine)

    with database_engine.connect() as connection:
        result = connection.execute(text(
            "SELECT id, category, period_type, reminder_days FROM budgets"
        )).one()

    assert result == (1, "Food", "monthly", "7,3,1")
    database_engine.dispose()


def test_existing_users_table_allows_phone_only_users_and_preserves_references():
    database_engine = create_engine("sqlite:///:memory:")
    with database_engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE users ("
            "id INTEGER NOT NULL PRIMARY KEY, "
            "email VARCHAR NOT NULL, "
            "password_hash VARCHAR NOT NULL, "
            "full_name VARCHAR, "
            "role VARCHAR, "
            "email_verified BOOLEAN, "
            "created_at DATETIME, "
            "updated_at DATETIME)"
        ))
        connection.execute(text(
            "CREATE UNIQUE INDEX ix_users_email ON users (email)"
        ))
        connection.execute(text("CREATE INDEX ix_users_id ON users (id)"))
        connection.execute(text(
            "CREATE TABLE accounts ("
            "id INTEGER PRIMARY KEY, "
            "user_id INTEGER NOT NULL REFERENCES users(id))"
        ))
        connection.execute(text(
            "INSERT INTO users (id, email, password_hash) VALUES (1, 'old@example.com', 'hash')"
        ))
        connection.execute(text("INSERT INTO accounts (id, user_id) VALUES (1, 1)"))

    ensure_schema_compatibility(database_engine)

    with database_engine.begin() as connection:
        user_columns = {
            row[1]: row for row in connection.execute(text("PRAGMA table_info(users)"))
        }
        assert user_columns["email"][3] == 0
        connection.execute(text(
            "INSERT INTO users (id, phone, password_hash) VALUES (2, '+254712345678', 'hash')"
        ))
        assert connection.execute(text(
            "SELECT email FROM users WHERE id = 1"
        )).scalar_one() == "old@example.com"
        assert connection.execute(text(
            "SELECT user_id FROM accounts WHERE id = 1"
        )).scalar_one() == 1
        assert connection.execute(text(
            "SELECT phone_verified, verification_attempts FROM users WHERE id = 2"
        )).one() == (0, 0)
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []

    database_engine.dispose()

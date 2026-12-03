import re

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from mani_app.config import get_settings

settings = get_settings()
engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def ensure_schema_compatibility(database_engine=engine):
    if database_engine.dialect.name != "sqlite":
        return

    inspector = inspect(database_engine)
    if inspector.has_table("users"):
        columns = {column["name"] for column in inspector.get_columns("users")}
        with database_engine.begin() as connection:
            for name, definition in (
                ("phone", "VARCHAR"),
                ("phone_verified", "BOOLEAN NOT NULL DEFAULT 0"),
                ("verification_code_hash", "VARCHAR"),
                ("verification_expires_at", "DATETIME"),
                ("verification_attempts", "INTEGER NOT NULL DEFAULT 0"),
                ("verification_sent_at", "DATETIME"),
                ("token_version", "INTEGER NOT NULL DEFAULT 0"),
                ("ai_data_sharing", "BOOLEAN NOT NULL DEFAULT 0"),
            ):
                if name not in columns:
                    connection.execute(text(
                        f"ALTER TABLE users ADD COLUMN {name} {definition}"
                    ))

        email_column = next(
            column for column in inspect(database_engine).get_columns("users")
            if column["name"] == "email"
        )
        if not email_column["nullable"]:
            _make_user_email_nullable(database_engine)
        with database_engine.begin() as connection:
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_phone ON users (phone)"
            ))

    if inspector.has_table("budgets"):
        columns = {column["name"] for column in inspector.get_columns("budgets")}
        with database_engine.begin() as connection:
            if "period_type" not in columns:
                connection.execute(text(
                    "ALTER TABLE budgets ADD COLUMN period_type VARCHAR(10) NOT NULL DEFAULT 'monthly'"
                ))
            if "reminder_days" not in columns:
                connection.execute(text(
                    "ALTER TABLE budgets ADD COLUMN reminder_days VARCHAR(32) NOT NULL DEFAULT '7,3,1'"
                ))
    if inspector.has_table("transactions"):
        columns = {column["name"] for column in inspector.get_columns("transactions")}
        with database_engine.begin() as connection:
            for name, definition in (
                ("account_id", "INTEGER"),
                ("recurring_rule", "VARCHAR"),
                ("recurring_frequency_details", "VARCHAR"),
                ("source", "VARCHAR DEFAULT 'manual'"),
                ("transfer_id", "VARCHAR"),
                ("payment_record_id", "INTEGER"),
                ("recurring_parent_id", "INTEGER"),
            ):
                if name not in columns:
                    connection.execute(text(
                        f"ALTER TABLE transactions ADD COLUMN {name} {definition}"
                    ))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_transactions_payment_record_id "
                "ON transactions(payment_record_id)"
            ))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_tx_user_date "
                "ON transactions(user_id, transaction_date)"
            ))
            if inspector.has_table("accounts"):
                connection.execute(text(
                    "INSERT INTO accounts (user_id, name, type, currency, opening_balance, is_active) "
                    "SELECT DISTINCT u.id, 'Cash', 'cash', 'KES', 0, 1 "
                    "FROM users u "
                    "WHERE NOT EXISTS (SELECT 1 FROM accounts a WHERE a.user_id = u.id)"
                ))
                connection.execute(text(
                    "UPDATE transactions SET account_id = "
                    "(SELECT a.id FROM accounts a WHERE a.user_id = transactions.user_id "
                    "AND a.name = 'Cash' ORDER BY a.id LIMIT 1) "
                    "WHERE account_id IS NULL"
                ))
    if inspector.has_table("payment_records"):
        columns = {column["name"] for column in inspector.get_columns("payment_records")}
        with database_engine.begin() as connection:
            for name, definition in (
                ("bill_id", "INTEGER"),
                ("account_id", "INTEGER"),
                ("idempotency_key", "VARCHAR"),
            ):
                if name not in columns:
                    connection.execute(text(
                        f"ALTER TABLE payment_records ADD COLUMN {name} {definition}"
                    ))

    if inspector.has_table("bills"):
        columns = {column["name"] for column in inspector.get_columns("bills")}
        with database_engine.begin() as connection:
            if "anchor_day" not in columns:
                connection.execute(text(
                    "ALTER TABLE bills ADD COLUMN anchor_day INTEGER NOT NULL DEFAULT 1"
                ))
                connection.execute(text(
                    "UPDATE bills SET anchor_day = CAST(strftime('%d', due_date) AS INTEGER)"
                ))

    if inspector.has_table("debt_repayments"):
        columns = {column["name"] for column in inspector.get_columns("debt_repayments")}
        with database_engine.begin() as connection:
            if "account_id" not in columns:
                connection.execute(text(
                    "ALTER TABLE debt_repayments ADD COLUMN account_id INTEGER"
                ))


def _make_user_email_nullable(database_engine):
    with database_engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        try:
            with connection.begin():
                create_sql = connection.execute(text(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
                )).scalar_one()
                nullable_sql = re.sub(
                    r"(\bemail\b\s+VARCHAR)\s+NOT\s+NULL",
                    r"\1",
                    create_sql,
                    count=1,
                    flags=re.IGNORECASE,
                )
                if nullable_sql == create_sql:
                    raise RuntimeError("Could not migrate users.email to nullable.")
                create_sql = re.sub(
                    r"CREATE TABLE\s+users\b",
                    "CREATE TABLE users_new",
                    nullable_sql,
                    count=1,
                    flags=re.IGNORECASE,
                )
                indexes = [
                    row[0] for row in connection.execute(text(
                        "SELECT sql FROM sqlite_master "
                        "WHERE type='index' AND tbl_name='users' AND sql IS NOT NULL"
                    ))
                ]
                columns = [
                    row[1] for row in connection.execute(text("PRAGMA table_info(users)"))
                ]
                quoted_columns = ", ".join(f'"{name}"' for name in columns)
                connection.exec_driver_sql(create_sql)
                connection.exec_driver_sql(
                    f"INSERT INTO users_new ({quoted_columns}) "
                    f"SELECT {quoted_columns} FROM users"
                )
                connection.exec_driver_sql("DROP TABLE users")
                connection.exec_driver_sql("ALTER TABLE users_new RENAME TO users")
                for index_sql in indexes:
                    connection.exec_driver_sql(index_sql)
                violations = connection.exec_driver_sql(
                    "PRAGMA foreign_key_check"
                ).fetchall()
                if violations:
                    raise RuntimeError(
                        f"User table migration found {len(violations)} foreign-key violations."
                    )
        except Exception:
            connection.rollback()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()
            raise
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.commit()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

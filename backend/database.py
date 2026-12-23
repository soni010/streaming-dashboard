import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

# Supabase PostgreSQL Connection URL with your password
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./streaming.db")
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgresql://",
        "postgresql+psycopg2://",
        1,
    )
elif DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgres://",
        "postgresql+psycopg2://",
        1,
    )

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def ensure_dashboard_schema() -> None:
    if not DATABASE_URL.startswith("postgresql"):
        return

    inspector = inspect(engine)
    if "dashboard_coin_grants" not in inspector.get_table_names():
        return

    expires_column = next(
        (
            column
            for column in inspector.get_columns("dashboard_coin_grants")
            if column["name"] == "expires_at"
        ),
        None,
    )
    if expires_column is not None and not expires_column["nullable"]:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE dashboard_coin_grants "
                    "ALTER COLUMN expires_at DROP NOT NULL"
                )
            )


ensure_dashboard_schema()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

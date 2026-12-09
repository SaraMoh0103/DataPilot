import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./datapilot.db")

# check_same_thread is a SQLite-only setting needed because FastAPI uses threads
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate_chat_conversations(bind=engine):
    """Migrate chat and dataset columns while preserving existing data."""
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    migrations = []
    if "chat_messages" in tables:
        columns = {column["name"] for column in inspector.get_columns("chat_messages")}
        if "conversation_id" not in columns:
            migrations.append("ALTER TABLE chat_messages ADD COLUMN conversation_id VARCHAR(32)")
    if "datasets" in tables:
        columns = {column["name"] for column in inspector.get_columns("datasets")}
        if "profile" not in columns:
            migrations.append("ALTER TABLE datasets ADD COLUMN profile JSON")
    if migrations:
        with bind.begin() as connection:
            for migration in migrations:
                connection.execute(text(migration))

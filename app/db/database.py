from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy.pool import StaticPool
from app.config import DB_FILE
from sqlalchemy.orm import Session, sessionmaker
from typing import Annotated
from .models import Base


SQLITE_DATABASE_URL = f"sqlite:///{DB_FILE}"

sqlite_engine = create_engine(
    SQLITE_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)


# Создаем сессии
SQLiteSession = scoped_session(sessionmaker(bind=sqlite_engine))


def init_sqlite_database():
    """Инициализация SQLite базы данных"""
    Base.metadata.create_all(bind=sqlite_engine)


def get_sqlite_session():
    """Создает сессию БД и гарантирует её закрытие после использования."""
    session = SQLiteSession()
    try:
        yield session
    finally:
        session.close()
					    

def close_db_connections():
    """Закрывает все соединения в пуле при остановке приложения."""
    sqlite_engine.dispose()


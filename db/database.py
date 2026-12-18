from sqlmodel import Session, SQLModel, create_engine

from shared.config import DATABASE_URL

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


def init_db() -> None:
    from db import models  # noqa: F401  registers the tables

    SQLModel.metadata.create_all(engine)


def session() -> Session:
    # read the module global at call time so tests can swap the engine
    return Session(engine, expire_on_commit=False)

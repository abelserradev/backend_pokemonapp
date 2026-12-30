from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session


@contextmanager
def transaction(db: Session) -> Iterator[None]:
    """Confirma los cambios del bloque o los revierte ante cualquier fallo."""
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise

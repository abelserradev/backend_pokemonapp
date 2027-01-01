import logging
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException, status

from app.service.ownership import NotFoundError

logger = logging.getLogger("pokemon-api.pokemon")

MSG_ERROR_INTERNO = "Error interno del servidor"


@contextmanager
def map_service_errors(log_message: str, *log_args: int) -> Iterator[None]:
    """Traduce errores de servicio a HTTP sin exponer detalles internos al cliente."""
    try:
        yield
    except NotFoundError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err)) from err
    except Exception:
        logger.exception(log_message, *log_args)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=MSG_ERROR_INTERNO
        ) from None

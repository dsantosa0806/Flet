from __future__ import annotations

from contextlib import contextmanager
from threading import RLock
from typing import Any, Iterator

from .service import ExecutionToken, UserDataService


_LOCK = RLock()
_CURRENT_SERVICE: UserDataService | None = None


def set_current_service(service: UserDataService | None) -> None:
    global _CURRENT_SERVICE
    with _LOCK:
        _CURRENT_SERVICE = service


def get_current_service() -> UserDataService | None:
    with _LOCK:
        return _CURRENT_SERVICE


def registrar_acao(
    tipo: str,
    *,
    destino: str | None = None,
    status: str | None = None,
    quantidade: int | None = None,
    duracao_ms: int | None = None,
    detalhes: dict[str, Any] | None = None,
) -> None:
    service = get_current_service()
    if not service:
        return
    service.record(
        tipo,
        destination=destino,
        status=status,
        quantity=quantidade,
        duration_ms=duracao_ms,
        details=detalhes,
    )


@contextmanager
def rastrear_execucao(
    destino: str,
    *,
    quantidade: int | None = None,
    detalhes: dict[str, Any] | None = None,
) -> Iterator[None]:
    service = get_current_service()
    token: ExecutionToken | None = None
    if service:
        token = service.begin_execution(destino)

    try:
        yield
    except Exception as ex:
        if service:
            service.end_execution(
                token,
                status="erro",
                quantity=quantidade,
                details={
                    **(detalhes or {}),
                    "erro_tipo": type(ex).__name__,
                    "erro_resumo": str(ex)[:500],
                },
            )
        raise
    else:
        if service:
            service.end_execution(
                token,
                status="sucesso",
                quantity=quantidade,
                details=detalhes,
            )

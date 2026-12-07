"""Relógio simulado: uma fila de prioridade de eventos ordenada por timestamp.

Nada de ``sleep``: o tempo só anda quando o próximo evento é retirado da fila.
O tempo é contado em segundos desde o início da simulação.
"""

from __future__ import annotations

import heapq
import itertools
from datetime import datetime, timedelta
from typing import Any, Callable, Generator


class Relogio:
    def __init__(self, inicio: datetime):
        self.inicio = inicio
        self.agora: float = 0.0
        self._fila: list[tuple[float, int, Callable, tuple]] = []
        self._seq = itertools.count()
        self.eventos_processados = 0

    def agendar(self, t: float, funcao: Callable, *args: Any) -> None:
        if t < self.agora:
            t = self.agora
        heapq.heappush(self._fila, (t, next(self._seq), funcao, args))

    def depois(self, dt: float, funcao: Callable, *args: Any) -> None:
        self.agendar(self.agora + max(0.0, dt), funcao, *args)

    def rodar(self, ate: float | None = None) -> None:
        while self._fila:
            if ate is not None and self._fila[0][0] > ate:
                break
            t, _, funcao, args = heapq.heappop(self._fila)
            self.agora = t
            self.eventos_processados += 1
            funcao(*args)

    def vazio(self) -> bool:
        return not self._fila

    def datahora(self, t: float | None = None) -> datetime:
        return self.inicio + timedelta(seconds=self.agora if t is None else t)

    # Processos que "esperam": um gerador que devolve quantos segundos quer dormir.
    def iniciar_processo(self, gerador: Generator[float, None, None], cancelado: Callable[[], bool]) -> None:
        def passo() -> None:
            if cancelado():
                gerador.close()
                return
            try:
                espera = next(gerador)
            except StopIteration:
                return
            self.depois(espera, passo)

        passo()

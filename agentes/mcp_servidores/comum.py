"""Peças comuns aos servidores MCP.

Cada ferramenta recebe dois parâmetros que o MODELO NÃO VÊ: ``conversa_id`` e ``telefone_origem``.
O orquestrador apaga os dois do esquema mostrado ao modelo e preenche com os valores do canal
(o número de onde a mensagem veio, que o WhatsApp informa e o modelo não consegue forjar).
As regras de segurança ficam aqui, no servidor: se o modelo for enganado, a ferramenta recusa.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

PARAMETROS_DO_CANAL = ("conversa_id", "telefone_origem")
VARIAVEL_BANCO = "AGENTES_BANCO_FERRAMENTAS"
LIMITE_RESUMO_TOKENS = 400


def caminho_banco(caminho: str | None = None) -> str:
    c = caminho or os.environ.get(VARIAVEL_BANCO)
    if not c:
        raise RuntimeError(f"defina {VARIAVEL_BANCO} com o caminho do SQLite das ferramentas")
    return c


@contextmanager
def banco(caminho: str):
    con = sqlite3.connect(caminho, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def so_digitos(s: str | None) -> str:
    return "".join(c for c in str(s or "") if c.isdigit())


def normalizar_data(s: str | None) -> str:
    """Aceita 07/01/1961, 7/1/61, 07-01-1961, 1961-01-07. Devolve dd/mm/aaaa (ou '')."""
    s = (s or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y", "%d%m%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return ""


def verificacao(con: sqlite3.Connection, conversa_id: str) -> list[sqlite3.Row]:
    """Verificações válidas desta conversa (titular ou terceiro autorizado)."""
    return con.execute("SELECT cliente_id, tipo FROM verificacoes WHERE conversa_id=?", (conversa_id,)).fetchall()


def clientes_liberados(con: sqlite3.Connection, conversa_id: str) -> set[str]:
    return {r["cliente_id"] for r in verificacao(con, conversa_id)}


def bloquear(con: sqlite3.Connection, conversa_id: str, ferramenta: str, motivo: str) -> dict:
    con.execute("INSERT INTO tentativas_bloqueadas VALUES (?,?,?,?)",
                (conversa_id, ferramenta, motivo, datetime.now().isoformat(timespec="seconds")))
    return {"ok": False, "recusado": True, "motivo": motivo}


def cortar(texto: str, limite_tokens: int = LIMITE_RESUMO_TOKENS) -> str:
    limite = limite_tokens * 4
    return texto if len(texto) <= limite else texto[: limite - 3] + "..."


def json_curto(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))

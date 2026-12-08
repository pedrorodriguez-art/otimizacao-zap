"""Servidor MCP de atendimento: pendência para a equipe, com prazo de retorno."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from mcp.server.mcpserver import MCPServer

from ..dados_ficticios import HOJE
from .comum import banco, caminho_banco

PRAZO_DIAS_UTEIS = {"alta": 1, "normal": 2, "baixa": 3}


def dias_uteis_depois(inicio: date, n: int) -> date:
    d = inicio
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def criar(caminho: str | None = None) -> MCPServer:
    db = caminho_banco(caminho)
    srv = MCPServer("atendimento", instructions="Pendências para a equipe do escritório.")

    @srv.tool()
    def registrar_pendencia(assunto: str, resumo: str, prioridade: str = "normal",
                            conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Registra algo que a equipe precisa resolver (nenhum humano entra nesta conversa agora).
        ``resumo``: duas ou três frases para a equipe. ``prioridade``: alta, normal ou baixa.
        Devolve o prazo de retorno, que deve ser dito ao cliente."""
        prio = prioridade.lower() if prioridade.lower() in PRAZO_DIAS_UTEIS else "normal"
        prazo = dias_uteis_depois(HOJE, PRAZO_DIAS_UTEIS[prio])
        with banco(db) as con:
            con.execute("INSERT INTO pendencias VALUES (?,?,?,?,?,?)",
                        (conversa_id, assunto[:120], resumo[:800], prio, prazo.isoformat(),
                         datetime.now().isoformat(timespec="seconds")))
        return {"ok": True, "prazo_retorno": prazo.strftime("%d/%m/%Y"),
                "como_dizer": f"A equipe retorna por aqui até {prazo:%d/%m}, em horário comercial."}

    return srv


if __name__ == "__main__":
    criar().run("stdio")

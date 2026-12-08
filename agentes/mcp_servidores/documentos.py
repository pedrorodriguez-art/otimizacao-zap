"""Servidor MCP de documentos: checklist por tese e o que falta de cada cliente."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ..dados_ficticios import COMO_ENVIAR, TESES
from .comum import bloquear, banco, caminho_banco, clientes_liberados


def criar(caminho: str | None = None) -> MCPServer:
    db = caminho_banco(caminho)
    srv = MCPServer("documentos", instructions="Documentos por tese (dados fictícios).")

    @srv.tool()
    def checklist_da_tese(tese: str) -> dict:
        """Lista de documentos de uma tese. ``tese``: aposentadoria_rural, aposentadoria_idade, bpc_loas ou
        auxilio_incapacidade. Não tem dado de ninguém (não precisa de verificação)."""
        chave = tese.strip().lower().replace(" ", "_").replace("/", "_")
        with banco(db) as con:
            docs = [r[0] for r in con.execute("SELECT documento FROM checklists WHERE tese=? ORDER BY ordem", (chave,))]
        if not docs:
            return {"ok": False, "motivo": f"tese desconhecida; use uma destas: {', '.join(TESES)}"}
        return {"ok": True, "tese": TESES[chave], "documentos": docs, "como_enviar": COMO_ENVIAR}

    @srv.tool()
    def status_documentos(conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Quais documentos já foram recebidos e quais faltam, por processo, para a pessoa verificada nesta
        conversa. Exige verificar_identidade antes."""
        with banco(db) as con:
            liberados = clientes_liberados(con, conversa_id)
            if not liberados:
                return bloquear(con, conversa_id, "status_documentos", "identidade não verificada nesta conversa")
            marcas = ",".join("?" * len(liberados))
            linhas = con.execute(
                f"SELECT p.apelido, d.documento, d.status FROM documentos d JOIN processos p ON p.id=d.processo_id "  # noqa: S608
                f"WHERE d.cliente_id IN ({marcas})", tuple(liberados)).fetchall()
        faltando: dict[str, list[str]] = {}
        for r in linhas:
            faltando.setdefault(r["apelido"], [])
            if r["status"] == "faltando":
                faltando[r["apelido"]].append(r["documento"])
        return {"ok": True, "faltando_por_processo": faltando, "como_enviar": COMO_ENVIAR}

    return srv


if __name__ == "__main__":
    criar().run("stdio")

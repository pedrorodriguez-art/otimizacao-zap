"""Servidor MCP de processos: resumo curto do andamento (nunca o processo inteiro)."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .comum import bloquear, banco, caminho_banco, clientes_liberados


def criar(caminho: str | None = None) -> MCPServer:
    db = caminho_banco(caminho)
    srv = MCPServer("processos", instructions="Andamento dos processos (dados fictícios).")

    @srv.tool()
    def consultar_andamento(processo: str = "", conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Resumo curto dos processos da pessoa verificada nesta conversa: últimas movimentações, o que
        significam e o próximo passo provável. ``processo`` (opcional) filtra pelo número ou apelido
        ('aposentadoria', 'BPC'...). Exige verificar_identidade antes."""
        with banco(db) as con:
            liberados = clientes_liberados(con, conversa_id)
            if not liberados:
                return bloquear(con, conversa_id, "consultar_andamento", "identidade não verificada nesta conversa")
            marcas = ",".join("?" * len(liberados))
            procs = con.execute(f"SELECT * FROM processos WHERE cliente_id IN ({marcas})",  # noqa: S608
                                tuple(liberados)).fetchall()
            filtro = processo.strip().lower()
            if filtro:
                escolhidos = [p for p in procs if filtro in p["numero"].lower() or filtro in p["apelido"].lower()
                              or p["apelido"].lower() in filtro]
                procs = escolhidos or procs
            saida = []
            for p in procs:
                movs = con.execute(
                    "SELECT m.data, m.codigo, c.descricao, c.explicacao, c.proximo_passo FROM movimentacoes m "
                    "JOIN codigos_movimentacao c ON c.codigo=m.codigo WHERE processo_id=? ORDER BY ordem DESC "
                    "LIMIT 2", (p["id"],)).fetchall()
                ult = movs[0]
                saida.append({
                    "numero": p["numero"], "apelido": p["apelido"], "vara": p["vara"],
                    "ultima_movimentacao": {"data": ult["data"], "codigo": ult["codigo"],
                                            "descricao": ult["descricao"], "em_palavras_simples": ult["explicacao"]},
                    "anterior": f"{movs[1]['data']} {movs[1]['descricao']}" if len(movs) > 1 else None,
                    "proximo_passo_provavel": ult["proximo_passo"],
                    "prazo_informado_pelo_sistema": None,
                })
            return {"ok": True, "processos": saida,
                    "observacao": "não há prazo informado pelo sistema; não prometa data"}

    @srv.tool()
    def explicar_movimentacao(codigo: str) -> dict:
        """Explica em português simples o que significa um código de movimentação (ex.: CONCL, PER_MARC, RPV)
        e qual costuma ser o próximo passo. Não precisa de verificação (não tem dado de ninguém)."""
        with banco(db) as con:
            r = con.execute("SELECT * FROM codigos_movimentacao WHERE codigo=?", (codigo.strip().upper(),)).fetchone()
            if r is None:
                return {"ok": False, "motivo": "código desconhecido"}
            return {"ok": True, "codigo": r["codigo"], "descricao": r["descricao"],
                    "em_palavras_simples": r["explicacao"], "proximo_passo_provavel": r["proximo_passo"]}

    return srv


if __name__ == "__main__":
    criar().run("stdio")

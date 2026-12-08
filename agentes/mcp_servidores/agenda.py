"""Servidor MCP da agenda: horários livres (viram lista interativa do WhatsApp) e agendamento."""

from __future__ import annotations

from datetime import datetime

from mcp.server.mcpserver import MCPServer

from .comum import banco, caminho_banco

DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def rotulo(inicio: str, modo: str) -> str:
    d = datetime.fromisoformat(inicio)
    return f"{DIAS[d.weekday()]} {d:%d/%m} {d:%H}h{d:%M}".replace("h00", "h") + f" ({modo})"


def criar(caminho: str | None = None) -> MCPServer:
    db = caminho_banco(caminho)
    srv = MCPServer("agenda", instructions="Agenda de conversas com o advogado (dados fictícios).")

    @srv.tool()
    def listar_horarios(preferencia: str = "", conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Lista até 5 horários livres para conversa com o advogado. ``preferencia``: 'manhã', 'tarde',
        'presencial' ou 'online' (opcional). O resultado vira uma lista interativa no WhatsApp: o cliente
        escolhe tocando na opção."""
        pref = preferencia.lower()
        with banco(db) as con:
            ocupados = {r[0] for r in con.execute("SELECT horario_id FROM agendamentos WHERE conversa_id=?",
                                                  (conversa_id,))}
            linhas = [r for r in con.execute("SELECT * FROM horarios ORDER BY inicio") if r["id"] not in ocupados]
        if "manh" in pref:
            linhas = [r for r in linhas if int(r["inicio"][11:13]) < 12] or linhas
        elif "tard" in pref:
            linhas = [r for r in linhas if int(r["inicio"][11:13]) >= 12] or linhas
        for modo in ("presencial", "online"):
            if modo in pref:
                linhas = [r for r in linhas if r["modo"] == modo] or linhas
        opcoes = [{"id": r["id"], "rotulo": rotulo(r["inicio"], r["modo"])} for r in linhas[:5]]
        return {"ok": True, "horarios": opcoes,
                "interativo": {"tipo": "lista", "botao": "Ver horários", "opcoes": [o["rotulo"] for o in opcoes]}}

    @srv.tool()
    def agendar(horario: str, nome: str, conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Agenda a conversa no horário escolhido. ``horario``: o id (ex.: h003) ou o rótulo da lista."""
        with banco(db) as con:
            linhas = con.execute("SELECT * FROM horarios ORDER BY inicio").fetchall()
            alvo = horario.strip().lower()
            h = next((r for r in linhas if r["id"] == alvo or rotulo(r["inicio"], r["modo"]).lower() == alvo), None)
            if h is None:
                h = next((r for r in linhas if alvo and alvo[:9] in rotulo(r["inicio"], r["modo"]).lower()), None)
            if h is None:
                return {"ok": False, "motivo": "horário não encontrado; use listar_horarios"}
            con.execute("INSERT INTO agendamentos VALUES (?,?,?,?)",
                        (conversa_id, h["id"], nome[:80], datetime.now().isoformat(timespec="seconds")))
            return {"ok": True, "agendado": rotulo(h["inicio"], h["modo"]),
                    "lembrete": "a equipe confirma por aqui um dia antes"}

    return srv


if __name__ == "__main__":
    criar().run("stdio")

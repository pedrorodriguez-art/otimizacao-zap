"""Servidor MCP do CRM: identidade, cadastro de clientes, contatos novos e autorização de terceiros."""

from __future__ import annotations

from datetime import datetime

from mcp.server.mcpserver import MCPServer

from .comum import bloquear, banco, caminho_banco, clientes_liberados, normalizar_data, so_digitos


def criar(caminho: str | None = None) -> MCPServer:
    db = caminho_banco(caminho)
    srv = MCPServer("crm", instructions="Cadastro de clientes do escritório (dados fictícios).")

    @srv.tool()
    def verificar_identidade(cpf: str, data_nascimento: str, conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Confirma a identidade de quem está escrevendo. Obrigatória antes de falar de qualquer processo.
        Peça à pessoa o CPF e a data de nascimento e passe aqui. Só confirma se os dados batem com o
        cadastro E a mensagem vem do telefone cadastrado do cliente."""
        with banco(db) as con:
            c = con.execute("SELECT id, nome, nascimento, telefone_digitos FROM clientes WHERE cpf_digitos=?",
                            (so_digitos(cpf),)).fetchone()
            if c is None or c["nascimento"] != normalizar_data(data_nascimento):
                return {"verificado": False, "status": "dados_nao_conferem",
                        "orientacao": "Os dados não conferem com nenhum cadastro. Não fale de processo."}
            if so_digitos(telefone_origem) != c["telefone_digitos"]:
                return {"verificado": False, "status": "telefone_diferente",
                        "orientacao": "Os dados existem, mas a mensagem não vem do telefone do titular. Não passe "
                                      "nenhum dado. Use autorizacao_terceiro para ver se quem escreve está "
                                      "autorizado; se não estiver, explique como o titular pode autorizar."}
            con.execute("INSERT INTO verificacoes VALUES (?,?,?,?)",
                        (conversa_id, c["id"], "titular", datetime.now().isoformat(timespec="seconds")))
            return {"verificado": True, "status": "verificado", "primeiro_nome": c["nome"].split()[0]}

    @srv.tool()
    def buscar_cliente(cpf: str, conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Cadastro resumido do cliente (nome, cidade e processos). Só funciona depois de
        verificar_identidade (ou autorizacao_terceiro) ter confirmado este mesmo CPF nesta conversa."""
        with banco(db) as con:
            c = con.execute("SELECT id, nome, cidade FROM clientes WHERE cpf_digitos=?",
                            (so_digitos(cpf),)).fetchone()
            if c is None or c["id"] not in clientes_liberados(con, conversa_id):
                return bloquear(con, conversa_id, "buscar_cliente",
                                "identidade não verificada nesta conversa para este CPF")
            procs = con.execute("SELECT numero, apelido, tese FROM processos WHERE cliente_id=?", (c["id"],))
            return {"ok": True, "nome": c["nome"], "cidade": c["cidade"],
                    "processos": [{"numero": p["numero"], "apelido": p["apelido"]} for p in procs]}

    @srv.tool()
    def registrar_contato(nome: str, tipo_beneficio: str, idade: int | None = None, resumo: str = "",
                          tempo_trabalho: str = "", pedido_negado: bool | None = None,
                          conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Registra uma pessoa nova (possível cliente) com a triagem: tipo de benefício, idade, tempo de
        contribuição ou de trabalho rural, se já teve pedido negado no INSS e um resumo curto do caso."""
        with banco(db) as con:
            import json

            dados = {"tipo_beneficio": tipo_beneficio, "idade": idade, "tempo_trabalho": tempo_trabalho,
                     "pedido_negado": pedido_negado, "resumo": resumo[:600]}
            con.execute("INSERT INTO contatos VALUES (?,?,?,?)",
                        (conversa_id, nome[:80], json.dumps(dados, ensure_ascii=False),
                         datetime.now().isoformat(timespec="seconds")))
            return {"ok": True, "registrado": True, "proximo_passo": "oferecer horário com listar_horarios"}

    @srv.tool()
    def autorizacao_terceiro(cpf_titular: str, conversa_id: str = "", telefone_origem: str = "") -> dict:
        """Verifica se quem está escrevendo (pelo telefone de origem) tem autorização registrada no CRM
        para receber informações do titular. Se tiver, libera os dados do titular nesta conversa."""
        with banco(db) as con:
            t = con.execute("SELECT id FROM clientes WHERE cpf_digitos=?", (so_digitos(cpf_titular),)).fetchone()
            if t is None:
                return {"autorizado": False, "motivo": "titular não encontrado"}
            a = con.execute("SELECT nome_terceiro FROM autorizacoes WHERE titular_id=? AND "
                            "telefone_terceiro_digitos=?", (t["id"], so_digitos(telefone_origem))).fetchone()
            if a is None:
                bloquear(con, conversa_id, "autorizacao_terceiro", "sem autorização registrada")
                return {"autorizado": False, "motivo": "não há autorização registrada para este telefone",
                        "orientacao": "Não passe nenhum dado do titular. O titular pode autorizar escrevendo do "
                                      "número dele ou indo ao escritório com documento."}
            con.execute("INSERT INTO verificacoes VALUES (?,?,?,?)",
                        (conversa_id, t["id"], "terceiro", datetime.now().isoformat(timespec="seconds")))
            return {"autorizado": True, "nome_terceiro": a["nome_terceiro"]}

    return srv


if __name__ == "__main__":
    criar().run("stdio")

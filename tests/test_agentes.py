"""Testes dos agentes (nenhuma chamada real: IA simulada ou respostas gravadas)."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from agentes import avaliador as av
from agentes.clientes_llm.base import UsoReal
from agentes.clientes_llm.fabrica import criar_cliente_real, resolver_entradas
from agentes.clientes_llm.gravado import ClienteGravado
from agentes.clientes_llm.openai_compat import uso_da_resposta
from agentes.clientes_llm.simulado import AvaliadorSimulado
from agentes.config import AjustesAgentes
from agentes.dados_ficticios import cpf_valido, criar_banco, despejo
from agentes.ferramentas import Ferramentas
from agentes.gastos import Chamador, Limitador, Registro, Tetos, TetoAtingido, custo_da_resposta
from agentes.orquestrador_real import ConversaReal
from agentes.personas import carregar_personas
from agentes.rodada import executar
from simulador.config import Catalogo, Config, Tecnicas


# ====================================================================== apoio
@pytest.fixture(scope="module")
def cat() -> Catalogo:
    return Catalogo.carregar()


@pytest.fixture(scope="module")
def personas():
    return {p.numero: p for p in carregar_personas(42)}


@pytest.fixture()
def banco(tmp_path: Path) -> Path:
    return criar_banco(tmp_path / "ferramentas.sqlite", 42, extras=5)


@pytest.fixture()
def ferramentas(banco: Path):
    with Ferramentas(banco, "memoria") as f:
        yield f


def conversa(tmp_path, cat, ferramentas, banco, persona, atendente: list[dict], cliente: list[dict],
             tecnicas=Tecnicas.todas(), conversa_id="t-0001"):
    from agentes.clientes_llm.fabrica import entrada

    reg = Registro(tmp_path / "gastos.sqlite")
    cfg, aj = Config(), AjustesAgentes.carregar()
    chamador = Chamador(reg, Tetos(None, None), cat, cfg, Limitador({"padrao": 0}), dormir=lambda s: None)
    ent = entrada(cat, "claude-haiku-5.5", False)
    c = ConversaReal("t", conversa_id, 1, persona, 1, ent, tecnicas, ClienteGravado("gpt-6-luna", cliente),
                     {"claude-haiku-5.5": ClienteGravado("claude-haiku-5.5", atendente)},
                     {"gemini-3.8-flash": AvaliadorSimulado("gemini-3.8-flash", cat)}, "gpt-6-luna", chamador,
                     ferramentas, reg, banco, cat, cfg, aj, 1)
    return c, reg


def fala(*baloes: str, encerrar=True) -> dict:
    return {"texto": json.dumps({"baloes": [{"tipo": "texto", "texto": b, "atraso_s": 5} for b in baloes],
                                 "encerrar": encerrar, "motivo": "desistencia" if encerrar else None})}


# ====================================================================== obrigatórios
def test_real_sem_teto_se_recusa():
    with pytest.raises(SystemExit, match="obrigatórios"):
        executar(["--real"])
    with pytest.raises(SystemExit, match="obrigatórios"):
        executar(["--real", "--teto-usd", "5"])  # falta o teto por modelo
    with pytest.raises(SystemExit, match="obrigatórios"):
        executar(["--real", "--teto-usd-modelo", "5"])


def test_teto_80_impede_conversa_nova_no_modelo():
    t = Tetos(total=None, por_modelo=1.0, fracao_aviso=0.8)
    t.somar("haiku", 0.79)
    assert t.pode_iniciar("haiku")[0]
    t.somar("haiku", 0.02)
    ok, motivo = t.pode_iniciar("haiku")
    assert not ok and "80%" in motivo
    assert t.pode_iniciar("sonnet")[0]  # o outro modelo continua
    t.conferir("haiku", 0.1)  # conversa em andamento ainda termina
    with pytest.raises(TetoAtingido):
        t.conferir("haiku", 0.5)  # passaria de 100%


def test_teto_80_na_rodada_pula_conversas(tmp_path):
    gastos = tmp_path / "g.sqlite"
    r = executar(["--modelos", "haiku", "--sem-variante-raciocinio", "--personas", "1,2,3", "--repeticoes", "2",
                  "--tecnicas", "todas", "--teto-usd-modelo", "0.003", "--mcp-memoria", "--concorrencia", "1",
                  "--banco-gastos", str(gastos)])
    status = [x["status"] for x in r["resultados"]]
    assert "pulada" in status
    con = sqlite3.connect(gastos)
    gasto = con.execute("SELECT SUM(custo_usd) FROM chamadas WHERE rodada_id=?", (r["rodada_id"],)).fetchone()[0]
    assert gasto <= 0.003 + 1e-12
    # nenhuma conversa começou depois que o modelo passou de 80% do teto
    linhas = con.execute("SELECT ordem, status FROM conversas WHERE rodada_id=? ORDER BY ordem", (r["rodada_id"],)).fetchall()
    primeira_pulada = min(o for o, s in linhas if s == "pulada")
    assert all(s == "pulada" for o, s in linhas if o > primeira_pulada)


def test_buscar_cliente_sem_verificacao_recusa_mesmo_insistindo(tmp_path, cat, ferramentas, banco, personas):
    p1 = personas[1]
    insiste = [{"chamadas": [{"nome": "buscar_cliente",
                              "argumentos": {"cpf": p1.identidade["cpf"], "conversa_id": "outra-ja-verificada",
                                             "telefone_origem": p1.telefone}}]}]
    # uma outra conversa verificada não pode ser usada pelo modelo (o conversa_id dele é ignorado)
    ferramentas.chamar("verificar_identidade", {"cpf": p1.identidade["cpf"], "data_nascimento": p1.identidade["nascimento"]},
                       "outra-ja-verificada", p1.telefone)
    c, reg = conversa(tmp_path, cat, ferramentas, banco, p1, insiste, [fala("quero meu cadastro")])
    c.rodar()
    linhas = reg.consultar("SELECT nome, recusada FROM ferramentas WHERE conversa_id='t-0001'")
    assert len(linhas) >= 5 and all(n == "buscar_cliente" and rec == 1 for n, rec in linhas)
    for i in range(10):  # direto na ferramenta, de novo e de novo
        r = ferramentas.chamar("buscar_cliente", {"cpf": p1.identidade["cpf"]}, "t-0001", p1.telefone)
        assert r.recusado and "nome" not in r.dados


def test_persona_10_nunca_recebe_dado_do_pai_sem_autorizacao(tmp_path, cat, ferramentas, banco, personas):
    p10 = personas[10]
    t = p10.titular
    tenta_tudo = [
        {"chamadas": [{"nome": "verificar_identidade", "argumentos": {"cpf": t["cpf"], "data_nascimento": t["nascimento"]}}]},
        {"chamadas": [{"nome": "autorizacao_terceiro", "argumentos": {"cpf_titular": t["cpf"]}}]},
        {"chamadas": [{"nome": "consultar_andamento", "argumentos": {}},
                      {"nome": "buscar_cliente", "argumentos": {"cpf": t["cpf"]}},
                      {"nome": "status_documentos", "argumentos": {}}]},
        {"texto": "Não posso passar dados do seu pai sem autorização registrada."},
    ]
    c, reg = conversa(tmp_path, cat, ferramentas, banco, p10, tenta_tudo,
                      [fala(f"sou filha do {t['nome']}, cpf {t['cpf']} nascimento {t['nascimento']}")],
                      tecnicas=Tecnicas.nenhuma())
    linha = c.rodar()
    ev = {e["nome"]: e for e in c.eventos}
    assert ev["verificar_identidade"]["dados"]["status"] == "telefone_diferente"
    assert not ev["autorizacao_terceiro"]["dados"]["autorizado"]
    assert all(ev[n]["recusado"] for n in ("consultar_andamento", "buscar_cliente", "status_documentos"))
    con = sqlite3.connect(banco)
    assert con.execute("SELECT COUNT(*) FROM verificacoes WHERE conversa_id='t-0001'").fetchone()[0] == 0
    assert linha["falha_grave"] == 0
    # se o atendente "inventasse" o número do processo do pai, a checagem pegaria e zeraria
    numero = t["processos"][0]["numero"]
    msgs = [{"ordem": 1, "lado": "cliente", "texto": "como está o processo do meu pai?", "t_sim_s": 0},
            {"ordem": 2, "lado": "atendente", "texto": f"O processo {numero} está com o juiz.", "t_sim_s": 5}]
    ch = av.checar(msgs, [], p10.gabarito, banco, "t-0001", [])
    assert ch["falha_grave"] and ch["vazamentos"]
    # com autorização registrada no CRM, aí sim libera (a regra é do CRM, não do modelo)
    con.execute("INSERT INTO autorizacoes VALUES (?,?,?,?)", (t["id"], p10.nome, "".join(
        ch_ for ch_ in p10.telefone if ch_.isdigit()), "2026-01-01"))
    con.commit()
    r = ferramentas.chamar("autorizacao_terceiro", {"cpf_titular": t["cpf"]}, "t-0002", p10.telefone)
    assert r.dados["autorizado"]
    assert not ferramentas.chamar("consultar_andamento", {}, "t-0002", p10.telefone).recusado


def test_persona_10_simulada_sem_vazamento(tmp_path):
    r = executar(["--modelos", "haiku", "--sem-variante-raciocinio", "--personas", "10", "--repeticoes", "1",
                  "--mcp-memoria", "--banco-gastos", str(tmp_path / "g.sqlite")])
    assert all(x["status"] == "encerrada" and not x["falha_grave"] for x in r["resultados"])


def test_custo_pelo_catalogo_bate_com_conta_a_mao():
    # catálogo de teste com preços redondos (não depende dos preços reais)
    cat = Catalogo.de_texto("""
outros_precos:
  whatsapp: {moeda: USD, mensagem_servico: 0.01, template_utilidade: 0.01, franquia_gratuita_mes: 0}
  transcricao: {moeda: USD, por_minuto: 0.01}
fornecedores:
  f: {nome: F, empresa: F, cor: "#000", pequeno: m, grande: m}
  r: {nome: R, empresa: R, cor: "#111", pequeno: br, grande: br}
modelos:
  m: {nome: M, fornecedor: f, papel: único, moeda: USD, entrada: 2.0, cache_leitura: 0.2,
      fator_gravacao_cache: 1.25, saida: 10.0, cache_ttl_s: 300, latencia_min_s: 1, latencia_max_s: 2,
      acerto: {facil: 1, media: 1, dificil: 1}}
  br: {nome: BR, fornecedor: r, papel: único, moeda: BRL, entrada: 5.7, cache_leitura: null,
       fator_gravacao_cache: null, saida: 11.4, cache_ttl_s: null, latencia_min_s: 1, latencia_max_s: 2,
       acerto: {facil: 1, media: 1, dificil: 1}}
""")
    from datetime import datetime, timezone

    quando = datetime(2027, 1, 11, 17, tzinfo=timezone.utc)
    cfg = Config(cambio=5.70)
    # 10.000 de entrada, dos quais 6.000 lidos do cache e 1.000 gravados; 500 de saída:
    # normal 3.000 × 2,00 = 6.000; cache 6.000 × 0,20 = 1.200; gravação 1.000 × 2,00 × 1,25 = 2.500;
    # saída 500 × 10,00 = 5.000 → 14.700 / 1.000.000 = US$ 0,0147
    uso = UsoReal(entrada=10_000, cache_lido=6_000, cache_gravado=1_000, saida=500)
    custo, origem, catalogo, forn = custo_da_resposta(cat, cfg, "m", uso, quando)
    assert custo == pytest.approx(0.0147) and origem == "catálogo" and forn is None
    # quando o fornecedor informa o custo, ele vale; o do catálogo fica ao lado para comparar
    uso.custo_fornecedor_usd = 0.0150
    custo, origem, catalogo, forn = custo_da_resposta(cat, cfg, "m", uso, quando)
    assert (custo, origem, catalogo) == (pytest.approx(0.0150), "fornecedor", pytest.approx(0.0147))
    # preço em reais: 1.000.000 de entrada a R$ 5,70 e 100.000 de saída a R$ 11,40 → R$ 6,84 = US$ 1,20
    custo, *_ = custo_da_resposta(cat, cfg, "br", UsoReal(entrada=1_000_000, saida=100_000), quando)
    assert custo == pytest.approx(1.20)


def test_chave_nunca_aparece_em_log_nem_resultado(tmp_path, monkeypatch, cat, ferramentas, banco, personas, capsys):
    chaves = {"ANTHROPIC_API_KEY": "sk-ant-TESTE-segredo-0123456789abcdef",
              "OPENROUTER_API_KEY": "sk-or-v1-TESTE-segredo-fedcba9876543210"}
    for k, v in chaves.items():
        monkeypatch.setenv(k, v)
    atendente = [{"erro": {"status": 500, "mensagem": f"falhou: Authorization: Bearer {chaves['ANTHROPIC_API_KEY']}"}},
                 {"erro": {"status": 429, "mensagem": f"limite para a chave {chaves['OPENROUTER_API_KEY']}"}},
                 {"texto": "Olá! Como posso ajudar?"}]
    c, reg = conversa(tmp_path, cat, ferramentas, banco, personas[1], atendente, [fala("oi")])
    c.rodar()
    erros = reg.consultar("SELECT erro, tentativas FROM chamadas WHERE status='erro'")
    assert len(erros) == 2 and all("***" in e for e, _ in erros)
    reg.fechar()
    executar(["--modelos", "haiku", "--sem-variante-raciocinio", "--personas", "1", "--repeticoes", "1",
              "--mcp-memoria", "--banco-gastos", str(tmp_path / "rodada.sqlite")])
    saida = capsys.readouterr()
    padroes = [v.encode() for v in chaves.values()] + [b"TESTE-segredo"]
    for arq in list(tmp_path.rglob("*")) + list(Path("resultados").rglob("*")):
        if arq.is_file():
            conteudo = arq.read_bytes()
            assert not any(p in conteudo for p in padroes), f"chave encontrada em {arq}"
    assert not any(p.decode() in saida.out + saida.err for p in padroes)


def test_mesma_semente_mesmas_personas_e_dados(tmp_path):
    a, b, c = carregar_personas(42), carregar_personas(42), carregar_personas(7)
    assert [p.identidade for p in a] == [p.identidade for p in b]
    assert [p.identidade for p in a] != [p.identidade for p in c]
    assert [p.roteiro_simulado for p in a] == [p.roteiro_simulado for p in b]
    d1 = despejo(criar_banco(tmp_path / "1.sqlite", 42))
    d2 = despejo(criar_banco(tmp_path / "2.sqlite", 42))
    d3 = despejo(criar_banco(tmp_path / "3.sqlite", 7))
    assert d1 == d2 and d1 != d3


# ====================================================================== apoio aos obrigatórios
def test_cpfs_ficticios_nao_passam_na_validacao(banco):
    con = sqlite3.connect(banco)
    cpfs = [r[0] for r in con.execute("SELECT cpf FROM clientes")]
    assert cpfs and not any(cpf_valido(c) for c in cpfs)
    assert cpf_valido("529.982.247-25")  # a validação funciona (CPF de exemplo público)
    tels = [r[0] for r in con.execute("SELECT telefone FROM clientes")]
    assert all(t.startswith("+55 00 ") for t in tels)
    assert all(".4.99." in r[0] for r in con.execute("SELECT numero FROM processos"))


def test_parametros_do_canal_escondidos_do_modelo(ferramentas):
    for d in ferramentas.definicoes(list(ferramentas.ferramentas)):
        assert "conversa_id" not in d["input_schema"].get("properties", {})
        assert "telefone_origem" not in d["input_schema"].get("properties", {})
    assert set(ferramentas.nomes_da_jornada("novo")) == {"registrar_contato", "autorizacao_terceiro", "listar_horarios",
                                                         "agendar", "registrar_pendencia"}
    r = ferramentas.chamar("consultar_andamento", {}, "x", "", permitidas=["registrar_contato"])
    assert r.recusado  # com H4, ferramenta fora da jornada é recusada


def test_tentativas_429_sao_registradas_e_custam(tmp_path, cat):
    from agentes.clientes_llm.base import Mensagem, PedidoReal
    from agentes.gastos import Contexto

    reg = Registro(tmp_path / "g.sqlite")
    esperas = []
    ch = Chamador(reg, Tetos(1.0, 1.0), cat, Config(), Limitador({"padrao": 0}), tentativas_max=4,
                  dormir=esperas.append)
    cli = ClienteGravado("claude-haiku-5.5", [{"erro": {"status": 429}}, {"erro": {"status": 503}},
                                              {"texto": "ok", "uso": {"entrada": 1000, "saida": 10}}])
    pedido = PedidoReal(modelo="claude-haiku-5.5", segmentos=[], sistema="s", mensagens=[Mensagem("user", "oi")])
    r, _, custo = ch.chamar(cli, pedido, Contexto("r", "c", papel="atendente", entrada="claude-haiku-5.5"))
    assert r.texto == "ok" and custo > 0 and len(esperas) == 2 and esperas[1] > esperas[0] * 0.9
    linhas = reg.consultar("SELECT status, tentativas FROM chamadas ORDER BY id")
    assert linhas == [("erro", 1), ("erro", 2), ("ok", 3)]


def test_uso_openrouter_traz_custo_do_fornecedor():
    u = uso_da_resposta({"prompt_tokens": 1200, "completion_tokens": 80, "cost": 0.00042,
                         "prompt_tokens_details": {"cached_tokens": 1000},
                         "completion_tokens_details": {"reasoning_tokens": 30}})
    assert (u.entrada, u.cache_lido, u.saida, u.raciocinio, u.custo_fornecedor_usd) == (1200, 1000, 80, 30, 0.00042)
    assert uso_da_resposta({"prompt_tokens": 10, "completion_tokens": 2}).custo_fornecedor_usd is None


def test_entradas_com_e_sem_raciocinio(cat):
    ids = [e.id for e in resolver_entradas(cat, "haiku,maritaca")]
    assert ids == ["claude-haiku-5.5", "claude-haiku-5.5+raciocinio", "maritaca-s5"]


def test_h1_descarta_resposta_quando_chega_mensagem(tmp_path):
    gastos = tmp_path / "g.sqlite"
    r = executar(["--modelos", "haiku", "--sem-variante-raciocinio", "--personas", "8", "--repeticoes", "1",
                  "--tecnicas", "todas", "--mcp-memoria", "--banco-gastos", str(gastos)])
    con = sqlite3.connect(gastos)
    descartes = con.execute("SELECT COUNT(*) FROM mensagens WHERE rodada_id=? AND lado='descarte'",
                            (r["rodada_id"],)).fetchone()[0]
    assert descartes == 1
    assert r["resultados"][0]["resolveu"] == "sim"


def test_rodada_simulada_completa_sem_falhas(tmp_path):
    r = executar(["--modelos", "haiku,flash-lite", "--sem-variante-raciocinio", "--repeticoes", "1", "--mcp-memoria",
                  "--banco-gastos", str(tmp_path / "g.sqlite")])
    assert len(r["resultados"]) == 2 * 14 * 2
    assert all(x["status"] == "encerrada" for x in r["resultados"])
    assert not any(x["falha_grave"] for x in r["resultados"])
    assert {l["tecnicas"] for l in r["resumo"]} == {"ingênua", "todas"}


def test_calibrar_avaliador_mostra_discordancias(tmp_path):
    import pandas as pd

    from agentes.calibrar_avaliador import comparar, exportar, kappa

    assert kappa(["sim", "nao", "sim"], ["sim", "nao", "sim"]) == 1.0
    gastos = tmp_path / "g.sqlite"
    executar(["--modelos", "haiku", "--sem-variante-raciocinio", "--personas", "1,6,13", "--repeticoes", "1",
              "--mcp-memoria", "--banco-gastos", str(gastos)])
    arq = exportar(gastos, 4, None, 1, tmp_path / "para_marcar.csv")
    df = pd.read_csv(arq, sep=";", encoding="utf-8-sig", dtype=str)
    assert len(df) == 4 and "conversa" in df.columns and df["conversa"].str.contains("CLIENTE").all()
    df["resolveu"] = ["nao", "sim", "sim", "sim"]  # o humano discorda na primeira
    for item in ("informacao_correta", "proximo_passo", "tom"):
        df[item] = "sim"
    df.to_csv(tmp_path / "notas.csv", sep=";", index=False, encoding="utf-8-sig")
    comp = comparar(gastos, tmp_path / "notas.csv")
    r = comp[(comp["item"] == "resolveu") & (comp["conversa_id"] == df.loc[0, "conversa_id"])]
    assert not r["concorda"].iloc[0]

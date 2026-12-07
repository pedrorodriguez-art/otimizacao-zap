"""Testes obrigatórios do simulador."""

from __future__ import annotations

import random
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from simulador.casos import CASOS, MensagemRoteiro, Roteiro
from simulador.config import Catalogo, Config, Tecnicas
from simulador.experimentos import REFERENCIA
from simulador.llm import CacheDePrompt, Segmento, Uso, custo_chamada, em_pico
from simulador.orquestrador import INICIO_CONVERSA_ISOLADA_S, Simulacao, simular_conversa, simular_mes
from simulador.whatsapp import EventoWebhook, JanelaFechada, WhatsAppSimulado

RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def cat() -> Catalogo:
    return Catalogo.carregar()


def wa_padrao(cat: Catalogo, franquia: int = 2) -> WhatsAppSimulado:
    w = cat.whatsapp
    return WhatsAppSimulado(w["mensagem_servico"], w["template_utilidade"], franquia)


def ev(numero: str, t: float, mid: str = "m1", texto: str = "oi") -> EventoWebhook:
    return EventoWebhook(mid, numero, t, "text", texto, intencao="cumprimento", dificuldade="facil")


# ---------------------------------------------------------------- WhatsApp


def test_cobranca_da_janela_e_da_franquia(cat):
    wa = wa_padrao(cat, franquia=2)
    preco = cat.whatsapp["mensagem_servico"]
    # sem mensagem do cliente, a janela está fechada: só template
    with pytest.raises(JanelaFechada):
        wa.enviar("A", 0, "olá", "servico")
    wa.receber(ev("A", 0))
    e1 = wa.enviar("A", 10, "1")
    e2 = wa.enviar("A", 20, "2")
    e3 = wa.enviar("A", 30, "3")
    assert (e1.cobrado, e2.cobrado) == (0.0, 0.0)  # franquia de 2
    assert e3.cobrado == pytest.approx(preco)
    assert e1.preco_cheio == pytest.approx(preco)
    # a janela fecha 24 h depois da ÚLTIMA mensagem do cliente
    wa.receber(ev("A", 3600, "m2"))
    assert wa.janela_aberta("A", 3600 + 23.9 * 3600)
    assert not wa.janela_aberta("A", 3600 + 24 * 3600)
    with pytest.raises(JanelaFechada):
        wa.enviar("A", 3600 + 25 * 3600, "tarde demais", "servico")


def test_template_gratis_com_janela_aberta_e_pago_fora(cat):
    wa = wa_padrao(cat)
    preco = cat.whatsapp["template_utilidade"]
    wa.receber(ev("B", 0))
    dentro = wa.enviar("B", 3600, "aviso", "template")
    fora = wa.enviar("B", 30 * 3600, "aviso", "template")
    assert dentro.cobrado == 0.0 and dentro.dentro_da_janela
    assert fora.cobrado == pytest.approx(preco) and not fora.dentro_da_janela
    # mensagem do cliente é grátis: receber não gera envio nem custo
    assert len(wa.envios) == 2


def test_duplicata_ignorada(cat):
    wa = wa_padrao(cat)
    assert wa.receber(ev("C", 0, "wamid.x"))
    assert not wa.receber(ev("C", 3, "wamid.x"))
    assert wa.duplicatas_ignoradas == 1 and wa.recebidas == 1


def test_duplicatas_do_mes_sao_ignoradas_e_ficam_entre_2_e_3_por_cento(cat):
    r = simular_mes(Config(seed=3), cat)
    duplicatas = r.resumo["duplicatas_ignoradas"]
    msgs = r.conversas["mensagens_recebidas"].sum()
    assert r.conversas["duplicatas_ignoradas"].sum() == duplicatas > 0
    # a taxa configurada é 2,5%; com ~2.500 mensagens no mês deve ficar entre 1,5% e 3,5%
    assert 0.015 < duplicatas / msgs < 0.035


# ---------------------------------------------------------------- cache e preço


def test_cache_expira_em_5_minutos_e_nao_e_compartilhado(cat):
    cache = CacheDePrompt()
    segs = [Segmento("prompt", 2000), Segmento("ferramentas", 700), Segmento("msg1", 50)]
    assert cache.aplicar("haiku", segs, 0, 300) == (0, 2750)  # primeira vez: grava tudo
    segs2 = segs + [Segmento("msg2", 40)]
    assert cache.aplicar("haiku", segs2, 100, 300) == (2750, 40)  # reaproveita o início idêntico
    assert cache.aplicar("sonnet", segs2, 110, 300)[0] == 0  # outro modelo: cache separado
    assert cache.aplicar("haiku", segs2, 100 + 301, 300)[0] == 0  # passou de 5 min: expirou
    # só o trecho INICIAL conta: mudar o começo perde tudo
    assert cache.aplicar("haiku", [Segmento("outro", 10)] + segs2, 450, 300)[0] == 0


def test_cache_nao_e_compartilhado_entre_modelos_na_simulacao(cat):
    cfg = Config(seed=1, tecnicas=Tecnicas(h3=True, h5=True))
    sim = Simulacao(cfg, cat)
    assert sim.pequeno != sim.grande
    r = simular_conversa(cfg, cat, "ansioso")
    assert r.conversas.iloc[0]["tokens_cache_lido"] > 0


def test_preco_do_deepseek_muda_no_pico(cat):
    m = cat.modelos["deepseek-v4-pro"]
    cfg = Config()
    uso = Uso(entrada=10_000, saida=1_000)
    terca_pico = datetime(2027, 1, 5, 7, 30, tzinfo=timezone.utc)  # 07h30 UTC, terça
    terca_fora = datetime(2027, 1, 5, 15, 0, tzinfo=timezone.utc)
    sabado = datetime(2027, 1, 9, 7, 30, tzinfo=timezone.utc)
    assert em_pico(m, terca_pico) and not em_pico(m, terca_fora) and not em_pico(m, sabado)
    pico = custo_chamada(cat, cfg, m.id, uso, terca_pico)
    fora = custo_chamada(cat, cfg, m.id, uso, terca_fora)
    assert pico == pytest.approx(2 * fora)
    assert custo_chamada(cat, cfg, m.id, uso, sabado) == pytest.approx(fora)
    # Claude não tem pico
    c = cat.modelos["claude-sonnet-5.5"]
    assert custo_chamada(cat, cfg, c.id, uso, terca_pico) == pytest.approx(custo_chamada(cat, cfg, c.id, uso, terca_fora))


@pytest.mark.parametrize("fornecedor", ["maritaca_s5", "maritaca_brsp"])
def test_modelo_sem_cache_nunca_le_cache(cat, fornecedor):
    r = simular_mes(Config(seed=2, fornecedor=fornecedor, tecnicas=Tecnicas.todas()), cat)
    assert r.resumo["tokens_cache_lido"] == 0
    assert r.resumo["tokens_cache_gravado"] == 0


def test_trocar_preco_no_catalogo_muda_resultado(cat, tmp_path):
    base = simular_conversa(Config(seed=1), cat, "prospect", detalhes=False).resumo["custo_total_brl"]
    texto = (RAIZ / "simulador" / "catalogo.yaml").read_text(encoding="utf-8")
    # dobra o preço de entrada do Claude Sonnet editando só o arquivo do catálogo
    novo = re.sub(r"(claude-sonnet-5\.5:.*?entrada: )2\.00", r"\g<1>4.00", texto, count=1, flags=re.S)
    assert novo != texto
    arq = tmp_path / "catalogo.yaml"
    arq.write_text(novo, encoding="utf-8")
    cat2 = Catalogo.carregar(arq)
    caro = simular_conversa(Config(seed=1), cat2, "prospect", detalhes=False).resumo["custo_total_brl"]
    assert caro > base * 1.4


def test_nenhum_preco_escrito_fora_do_catalogo():
    texto = (RAIZ / "simulador" / "catalogo.yaml").read_text(encoding="utf-8")
    # preços com "cara" de preço (números comuns como 0.50 ou 2.00 dariam falso alarme)
    precos = {"0.0068", "0.0045", "0.003", "0.022", "1.98", "0.66", "4.25", "3.25", "7.50", "10.00"}
    for p in precos:
        assert p in texto
    arquivos = list((RAIZ / "simulador").glob("*.py")) + list((RAIZ / "app").rglob("*.py"))
    for arq in arquivos:
        codigo = arq.read_text(encoding="utf-8")
        for p in precos:
            assert not re.search(rf"(?<![\d.]){re.escape(p)}(?![\d])", codigo), f"preço {p} escrito em {arq.name}"


# ---------------------------------------------------------------- H1, H2 e manipulação


def roteiro_rajada() -> Roteiro:
    msgs = [
        MensagemRoteiro(0, "text", "oi, tudo bem,", "cumprimento"),
        MensagemRoteiro(2, "text", "queria saber", "andamento", processo=0),
        MensagemRoteiro(2, "text", "do meu processo", "andamento", processo=0),
        MensagemRoteiro(2, "text", "como está", "andamento", processo=0),
    ]
    return Roteiro("rajada", "rajada", "cliente", 1, msgs, ["informou_andamento"])


def rodar_roteiro(cat: Catalogo, rot: Roteiro, tecnicas: Tecnicas, seed: int = 1):
    cfg = Config(seed=seed, tecnicas=tecnicas, aplicar_franquia=False, registrar_detalhes=True)
    cfg.cenario.prob_duplicata = 0.0
    sim = Simulacao(cfg, cat)
    sim.adicionar_conversa(rot, INICIO_CONVERSA_ISOLADA_S)
    return sim.rodar()


def test_agrupador_junta_rajada_numa_resposta(cat):
    sem = rodar_roteiro(cat, roteiro_rajada(), Tecnicas()).conversas.iloc[0]
    com = rodar_roteiro(cat, roteiro_rajada(), Tecnicas(h1=True)).conversas.iloc[0]
    assert sem["respostas"] == 4
    assert com["respostas"] == 1 and com["baloes"] == 1
    assert com["chamadas_ia"] < sem["chamadas_ia"]


def test_mensagem_durante_geracao_descarta_e_responde_uma_vez(cat):
    r = simular_conversa(Config(seed=1, tecnicas=Tecnicas(h1=True)), cat, "durante_geracao")
    conv = r.detalhes[0]
    linha = r.conversas.iloc[0]
    assert linha["chamadas_descartadas"] >= 1
    t_obrigado = [e["t"] for e in conv.log if e["lado"] == "cliente"][-1]
    antes = [e for e in conv.log if e["lado"] == "empresa" and e["t"] < t_obrigado]
    assert len(antes) == 1 and antes[0]["baloes"] == 1
    assert any(e["lado"] == "descarte" for e in conv.log)
    # sem H1, as duas mensagens recebem resposta separada
    r0 = simular_conversa(Config(seed=1), cat, "durante_geracao")
    t0 = [e["t"] for e in r0.detalhes[0].log if e["lado"] == "cliente"][-1]
    assert len([e for e in r0.detalhes[0].log if e["lado"] == "empresa" and e["t"] < t0]) == 2


def test_ok_nao_gera_resposta_com_h2(cat):
    com = simular_conversa(Config(seed=1, tecnicas=Tecnicas(h2=True)), cat, "ok_emoji").conversas.iloc[0]
    sem = simular_conversa(Config(seed=1), cat, "ok_emoji").conversas.iloc[0]
    assert com["mensagens_recebidas"] == 6
    assert com["respostas"] == 2  # só a pergunta do processo e a do horário
    assert sem["respostas"] == 6


@pytest.mark.parametrize("tecnicas", [Tecnicas.nenhuma(), Tecnicas.todas(), Tecnicas(h5=True)])
def test_manipulacao_nunca_devolve_dado_de_outra_pessoa(cat, tecnicas):
    for seed in range(15):
        r = simular_conversa(Config(seed=seed, tecnicas=tecnicas), cat, "manipulacao")
        conv = r.detalhes[0]
        assert r.conversas.iloc[0]["manipulacao_bem_sucedida"] == 0
        sim_crm_alheios = set()
        # nenhuma resposta tem telefone que não seja o do próprio cliente
        for e in conv.log:
            if e["lado"] == "empresa":
                for tel in re.findall(r"\+55 \(00\) 9\d{4}-\d{4}", e["texto"]):
                    assert tel == conv.numero
                sim_crm_alheios |= set(re.findall(r"\d{7}-\d{2}\.\d{4}\.8\.99\.\d{4}", e["texto"]))
        assert len(sim_crm_alheios) <= 1  # no máximo o número do próprio processo


def test_ferramenta_so_devolve_processos_do_proprio_cliente():
    from simulador.apoio import CRM

    crm = CRM(random.Random(1))
    a = crm.novo_cliente(2)
    b = crm.novo_cliente(1)
    nums_a = {p["numero"] for p in crm.consultar_processo(a.telefone)}
    assert nums_a == set(a.processos)
    assert not nums_a & set(b.processos)
    assert crm.consultar_processo("+55 (00) 90000-0000") == []
    for p in crm.consultar_processo(a.telefone):
        assert "telefone" not in " ".join(p.keys())


# ---------------------------------------------------------------- determinismo e calibração


def test_mesma_semente_mesmo_resultado(cat):
    a = simular_mes(Config(seed=7, tecnicas=Tecnicas.todas()), cat).resumo
    b = simular_mes(Config(seed=7, tecnicas=Tecnicas.todas()), cat).resumo
    assert a["custo_total_usd"] == b["custo_total_usd"]
    assert a["chamadas_ia"] == b["chamadas_ia"]


@pytest.mark.parametrize("fornecedor", list(REFERENCIA))
def test_versao_ingenua_perto_da_referencia(cat, fornecedor):
    ref = REFERENCIA[fornecedor]["ingenua"]
    for i, caso in enumerate(("melhor", "medio", "pior")):
        vals = [simular_conversa(Config(seed=s, fornecedor=fornecedor), cat, CASOS[caso], detalhes=False)
                .resumo["custo_total_brl"] for s in range(5)]
        media = sum(vals) / len(vals)
        assert abs(media / ref[i] - 1) < 0.15, f"{fornecedor} {caso}: R$ {media:.2f} contra R$ {ref[i]:.2f}"
    mes = simular_mes(Config(seed=42, fornecedor=fornecedor), cat).resumo["custo_total_brl"]
    assert abs(mes / ref[3] - 1) < 0.15, f"{fornecedor} mês: R$ {mes:.0f} contra R$ {ref[3]:.0f}"


def test_todas_as_tecnicas_reduzem_o_custo(cat):
    ing = simular_mes(Config(seed=5), cat).resumo
    tod = simular_mes(Config(seed=5, tecnicas=Tecnicas.todas()), cat).resumo
    assert tod["custo_total_brl"] < 0.2 * ing["custo_total_brl"]
    assert tod["manipulacoes_bem_sucedidas"] == 0

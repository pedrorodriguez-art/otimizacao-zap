"""Peças compartilhadas pelo app: barra lateral, simulações em cache, formatação e gráficos."""

from __future__ import annotations

import html
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import streamlit as st

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from simulador.casos import CASOS, NOMES_CASOS  # noqa: E402
from simulador.config import (  # noqa: E402
    EXPLICACAO_TECNICAS, NOMES_TECNICAS, TECNICAS, Agrupador, Catalogo, Cenario, Config, Tecnicas,
)
from simulador.experimentos import medir  # noqa: E402
from simulador.orquestrador import simular_conversa  # noqa: E402
from simulador.relatorio import brl, num_br, pct  # noqa: E402

CINZA = "#9AA0A6"
AZUL = "#2F6FDB"
COR_TRANSCRICAO = "#B9BEC5"
COR_WHATSAPP = "#6B7280"
AVISO_RODAPE = ("Simulação com dados fictícios. Preços de dezembro de 2026; latência e qualidade são hipóteses "
                "até o teste com conversas reais.")

__all__ = ["brl", "num_br", "pct", "CASOS", "NOMES_CASOS", "NOMES_TECNICAS", "TECNICAS", "Tecnicas"]


# ====================================================================== catálogo da sessão
def catalogo() -> Catalogo:
    if "catalogo_dados" not in st.session_state:
        st.session_state["catalogo_dados"] = Catalogo.carregar().dados
    return Catalogo(st.session_state["catalogo_dados"])


def cor(fornecedor: str) -> str:
    return catalogo().fornecedores[fornecedor].cor


def nome(fornecedor: str) -> str:
    return catalogo().fornecedores[fornecedor].nome


# ====================================================================== barra lateral
PADROES = {
    "fornecedores": None,  # todos
    "destaque": "claude",
    "caso": "medio",
    "conversas": 450,
    "p_simples": 60,
    "p_prospect": 30,
    "p_ansioso": 10,
    "p_extras": 5,
    "avisos": 300,
    "cambio": 5.70,
    "semente": 42,
    "repeticoes": 2,
    **{f"tec_{t}": True for t in TECNICAS},
}


@dataclass
class Ajustes:
    fornecedores: list[str]
    destaque: str
    caso: str
    tecnicas: Tecnicas
    cenario: Cenario
    cambio: float
    preco_msg: float
    franquia: int
    semente: int
    repeticoes: int
    modelos: dict = field(default_factory=dict)  # fornecedor -> (pequeno, grande)

    @property
    def sementes(self) -> tuple[int, ...]:
        return tuple(self.semente + i for i in range(self.repeticoes))

    def config(self, fornecedor: str, tecnicas: Tecnicas | None = None) -> Config:
        peq, gra = self.modelos.get(fornecedor, (None, None))
        return Config(
            seed=self.semente, fornecedor=fornecedor, modelo_pequeno=peq, modelo_grande=gra,
            tecnicas=self.tecnicas if tecnicas is None else tecnicas, cenario=self.cenario, cambio=self.cambio,
            preco_mensagem_whatsapp=self.preco_msg, preco_template_utilidade=self.preco_msg,
            franquia_gratuita=self.franquia,
        )


def _restaurar() -> None:
    for k in list(st.session_state):
        if k.startswith("w_"):
            del st.session_state[k]


def barra_lateral() -> Ajustes:
    cat = catalogo()
    sb = st.sidebar
    ids = list(cat.fornecedores)
    nomes = {f: cat.fornecedores[f].nome for f in ids}

    def chave(k: str, padrao):
        st.session_state.setdefault(f"w_{k}", padrao)
        return f"w_{k}"

    sb.header("Ajustes da simulação")
    forn = sb.multiselect("Fornecedores a comparar", ids, format_func=nomes.get, key=chave("fornecedores", ids))
    if not forn:
        sb.warning("Escolha pelo menos um fornecedor.")
        forn = ["claude"]
    if st.session_state.get("w_destaque") not in forn:
        st.session_state["w_destaque"] = "claude" if "claude" in forn else forn[0]
    destaque = sb.selectbox("Fornecedor em destaque", forn, format_func=nomes.get, key=chave("destaque", "claude"),
                            help="Usado nos números grandes da Visão geral e na página Técnicas.")
    caso = sb.radio("Caso em foco", list(NOMES_CASOS), format_func=NOMES_CASOS.get, horizontal=True,
                    key=chave("caso", "medio"),
                    help="Melhor: cliente simples. Médio: prospect que agenda consulta. Pior: cliente ansioso.")

    with sb.expander("Modelo pequeno e grande de cada fornecedor"):
        st.caption("O pequeno (mais barato) atende por padrão; o grande entra nas mensagens difíceis. "
                   "Na versão ingênua, o grande atende tudo.")
        modelos = {}
        for f in forn:
            opcoes = cat.modelos_do_fornecedor(f)
            fo = cat.fornecedores[f]
            c1, c2 = st.columns(2)
            p = c1.selectbox(f"{fo.nome}: pequeno", opcoes, format_func=lambda m: cat.modelos[m].nome,
                             key=chave(f"peq_{f}", fo.pequeno))
            g = c2.selectbox(f"{fo.nome}: grande", opcoes, format_func=lambda m: cat.modelos[m].nome,
                             key=chave(f"gra_{f}", fo.grande))
            modelos[f] = (p, g)

    with sb.expander("Cenário do mês"):
        conversas = st.number_input("Conversas por mês", 10, 5000, step=10, key=chave("conversas", 450))
        st.caption("Proporção dos três tipos principais (o app ajusta para somar 100%):")
        ps = st.slider("Clientes simples (%)", 0, 100, key=chave("p_simples", 60))
        pp = st.slider("Prospects (%)", 0, 100, key=chave("p_prospect", 30))
        pa = st.slider("Clientes ansiosos (%)", 0, 100, key=chave("p_ansioso", 10))
        pe = st.slider("Personas 4 a 8 misturadas (% do total)", 0, 30, key=chave("p_extras", 5),
                       help="'ok' e emojis, some e volta, fora do escopo, manipulação e mensagem durante a resposta.")
        avisos = st.number_input("Avisos de andamento por mês", 0, 5000, step=10, key=chave("avisos", 300))
    soma = max(1, ps + pp + pa)
    cenario = Cenario(conversas_mes=int(conversas),
                      mix={"simples": ps / soma, "prospect": pp / soma, "ansioso": pa / soma},
                      proporcao_extras=pe / 100, avisos_mes=int(avisos))

    sb.subheader("Técnicas de economia")
    tec = {}
    for t in TECNICAS:
        tec[t] = sb.toggle(NOMES_TECNICAS[t], key=chave(f"tec_{t}", True), help=EXPLICACAO_TECNICAS[t])
        sb.caption(EXPLICACAO_TECNICAS[t])

    with sb.expander("Câmbio e WhatsApp"):
        cambio = st.number_input("Câmbio (R$ por US$ 1)", 3.0, 10.0, step=0.05, format="%.2f",
                                 key=chave("cambio", 5.70))
        preco_msg = st.number_input("Preço da mensagem do WhatsApp (US$)", 0.0, 0.2, step=0.0001, format="%.4f",
                                    key=chave("preco_msg", float(cat.whatsapp["mensagem_servico"])),
                                    help="Vale para a resposta dentro da janela e para o template fora dela.")
        franquia = st.number_input("Franquia gratuita (mensagens por mês)", 0, 100000, step=100,
                                   key=chave("franquia", int(cat.whatsapp["franquia_gratuita_mes"])))

    with sb.expander("Semente e repetições"):
        semente = st.number_input("Semente", 0, 10_000, key=chave("semente", 42),
                                  help="Mesma semente, mesmo resultado.")
        reps = st.slider("Repetições (sementes seguidas)", 1, 5, key=chave("repeticoes", 2),
                         help="Mais repetições deixam a média mais estável, mas a simulação fica mais lenta.")

    sb.button("Restaurar padrões", on_click=_restaurar, width="stretch")

    return Ajustes(forn, destaque, caso, Tecnicas(**tec), cenario, float(cambio), float(preco_msg), int(franquia),
                   int(semente), int(reps), modelos)


def ajustes() -> Ajustes:
    return st.session_state["ajustes"]


# ====================================================================== simulações em cache
@st.cache_resource
def _pool():
    """Processos paralelos para simular várias configurações ao mesmo tempo."""
    try:
        return ProcessPoolExecutor(max_workers=max(2, (os.cpu_count() or 2) - 1))
    except Exception:  # noqa: BLE001
        return None


@st.cache_resource
def _memo() -> dict:
    return {}


def _medias(df: pd.DataFrame) -> pd.Series:
    return df.select_dtypes(["number", "bool"]).astype(float).mean()


def medir_lote(cfgs: list[Config], sementes: tuple[int, ...], mes: bool = True,
               casos: tuple[str, ...] = ("melhor", "medio", "pior"), texto: str = "Simulando…") -> list[pd.Series]:
    """Média das métricas entre sementes para cada configuração, em paralelo e com cache."""
    cat = catalogo()
    memo = _memo()
    if len(memo) > 3000:
        memo.clear()
    chaves = [f"{c.chave()}|{cat.chave()}|{sementes}|{mes}|{casos}" for c in cfgs]
    faltam = {k: c for k, c in zip(chaves, cfgs) if k not in memo}
    if faltam:
        tarefas = [(k, c, s) for k, c in faltam.items() for s in sementes]
        partes: dict[str, list[pd.DataFrame]] = {k: [] for k in faltam}
        barra = st.progress(0.0, text=texto)
        pool = _pool()
        feito = 0
        try:
            if pool is None:
                raise RuntimeError("sem processos paralelos")
            futuros = {pool.submit(medir, c, cat, [s], mes, casos): k for k, c, s in tarefas}
            for fut in as_completed(futuros):
                partes[futuros[fut]].append(fut.result())
                feito += 1
                barra.progress(feito / len(tarefas), text=texto)
        except Exception:  # noqa: BLE001 - se o paralelo falhar, roda em série
            partes = {k: [] for k in faltam}
            for i, (k, c, s) in enumerate(tarefas, 1):
                partes[k].append(medir(c, cat, [s], mes, casos))
                barra.progress(i / len(tarefas), text=texto)
        barra.empty()
        for k, dfs in partes.items():
            memo[k] = _medias(pd.concat(dfs, ignore_index=True))
    return [memo[k] for k in chaves]


def medir_cfg(cfg: Config, sementes: tuple[int, ...], mes: bool = True,
              casos: tuple[str, ...] = ("melhor", "medio", "pior")) -> pd.Series:
    return medir_lote([cfg], sementes, mes, casos)[0]


@st.cache_data(show_spinner=False, max_entries=128)
def _conversa(chave: str, _cfg: Config, _cat: Catalogo, persona: str):
    r = simular_conversa(_cfg, _cat, persona, detalhes=True)
    conv = r.detalhes[0]
    return conv.log, r.conversas.iloc[0].to_dict(), conv.numero


def conversa(cfg: Config, persona: str):
    cat = catalogo()
    return _conversa(cfg.chave() + "|" + cat.chave() + "|" + persona, cfg, cat, persona)


def comparativo(aj: Ajustes) -> pd.DataFrame:
    """Para cada fornecedor escolhido: ingênua e otimizada (técnicas da barra lateral)."""
    pares = [(f, v, t) for f in aj.fornecedores
             for v, t in (("ingênua", Tecnicas.nenhuma()), ("otimizada", aj.tecnicas))]
    res = medir_lote([aj.config(f, t) for f, _, t in pares], aj.sementes, texto="Simulando os fornecedores…")
    return pd.DataFrame([{"fornecedor": f, "nome": nome(f), "versao": v, **m.to_dict()}
                         for (f, v, _), m in zip(pares, res)])


# ====================================================================== apresentação
CONFIG_GRAFICO = {"displaylogo": False, "displayModeBar": True,
                  "modeBarButtonsToRemove": ["select2d", "lasso2d", "autoScale2d"],
                  "toImageButtonOptions": {"format": "png", "scale": 2}}


def grafico(fig, nome_arquivo: str) -> None:
    fig.update_layout(separators=",.", margin=dict(l=10, r=10, t=85, b=10), font=dict(size=13),
                      hoverlabel=dict(font_size=13))
    cfg = dict(CONFIG_GRAFICO)
    cfg["toImageButtonOptions"] = {**CONFIG_GRAFICO["toImageButtonOptions"], "filename": nome_arquivo}
    st.plotly_chart(fig, width="stretch", config=cfg)
    st.caption("📷 Para baixar o gráfico em PNG, use o ícone de câmera no canto superior direito dele.")


def baixar_csv(df: pd.DataFrame, nome_arquivo: str, rotulo: str = "Baixar tabela (CSV)") -> None:
    dados = df.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")
    st.download_button(rotulo, dados, file_name=f"{nome_arquivo}.csv", mime="text/csv", key=f"csv_{nome_arquivo}")


def delta(valor: float, casas: int = 2) -> str:
    """Texto de variação que o st.metric entende (sinal na frente)."""
    sinal = "-" if valor < 0 else "+"
    return f"{sinal}{brl(abs(valor), casas)} contra a ingênua"


def tabela_formatada(df: pd.DataFrame, formatos: dict) -> pd.DataFrame:
    """Converte colunas numéricas em texto no formato brasileiro (só para exibir)."""
    out = df.copy()
    for col, f in formatos.items():
        if col in out:
            out[col] = out[col].map(f)
    return out


def tema_escuro() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:  # noqa: BLE001
        return False


def rodape() -> None:
    fundo, texto = ("#0E1117", "#FAFAFA") if tema_escuro() else ("#FFFFFF", "#31333F")
    st.markdown(
        f"""
        <style>
        .rodape-fixo {{position: fixed; left: 0; right: 0; bottom: 0; z-index: 999990;
            padding: 6px 16px; font-size: 0.8rem; text-align: center; background: {fundo}; color: {texto};
            border-top: 1px solid rgba(128,128,128,0.35);}}
        [data-testid="stMainBlockContainer"], .block-container {{padding-bottom: 4rem;}}
        </style>
        <div class="rodape-fixo">⚠️ {AVISO_RODAPE}</div>
        """,
        unsafe_allow_html=True,
    )


# ====================================================================== balões de chat
CAMADAS = {"sem IA": "⚙️ sem IA (regra pronta)", "pequeno": "🟢 modelo pequeno", "grande": "🔵 modelo grande",
           "grande (cascata)": "🔁 grande (refeito após checagem)", "único": "🔵 modelo único"}


def estilo_chat() -> None:
    st.markdown(
        """
        <style>
        .chat {display:flex; flex-direction:column; gap:6px; font-size:0.92rem;}
        .linha {display:flex; gap:8px; align-items:flex-start;}
        .linha.cliente {justify-content:flex-start;}
        .linha.empresa {justify-content:flex-end;}
        .balao {max-width:62%; padding:8px 11px; border-radius:12px; line-height:1.35;
                border:1px solid rgba(128,128,128,0.30); overflow-wrap:anywhere;}
        .cliente .balao {background:rgba(128,128,128,0.12); border-top-left-radius:2px;}
        .empresa .balao {background:rgba(37,211,102,0.18); border-top-right-radius:2px;}
        .hora {font-size:0.72rem; opacity:0.7; margin-top:3px; text-align:right;}
        .intencao {font-size:0.70rem; opacity:0.75; margin-top:2px;}
        .cartao {width:36%; min-width:150px; font-size:0.76rem; padding:6px 8px; border-radius:8px;
                 border:1px dashed rgba(128,128,128,0.55); line-height:1.4;}
        .nota {align-self:center; font-size:0.78rem; opacity:0.85; padding:3px 10px; border-radius:10px;
               border:1px solid rgba(128,128,128,0.35);}
        .descarte {align-self:flex-end; font-size:0.78rem; padding:4px 10px; border-radius:8px;
                   border:1px solid rgba(220,80,60,0.7);}
        .digitando {align-self:flex-end; font-size:0.8rem; opacity:0.8; font-style:italic;}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _cartao(e: dict, cambio: float) -> str:
    cat = catalogo()
    camada = CAMADAS.get(e.get("camada", ""), e.get("camada", ""))
    modelo = cat.modelos[e["modelo"]].nome if e.get("modelo") in cat.modelos else "—"
    ferr = ", ".join(e.get("ferramentas") or []) or "nenhuma"
    linhas = [f"<b>{camada}</b>", f"Modelo: {html.escape(modelo)}"]
    if e.get("camada") != "sem IA":
        linhas += [f"Chamadas à IA: {e.get('chamadas', 0)}",
                   f"Tokens novos: {num_br(e.get('entrada_nova', 0), 0)} · do cache: {num_br(e.get('cache_lido', 0), 0)}",
                   f"Tokens de saída: {num_br(e.get('saida', 0), 0)}", f"Ferramentas: {html.escape(ferr)}"]
    linhas += [f"IA: {brl(e.get('custo_usd', 0) * cambio, 4)}",
               f"WhatsApp: {brl(e.get('custo_whatsapp_usd', 0) * cambio, 4)} ({e.get('baloes', 1)} balão"
               f"{'ões' if e.get('baloes', 1) > 1 else ''})"]
    if not e.get("adequada", True):
        linhas.append("❗ resposta inadequada (o modelo errou)")
    return "<div class='cartao'>" + "<br>".join(linhas) + "</div>"


def html_chat(log: list[dict], cambio: float, rodape: str = "", mostrar_intencao: bool = False) -> str:
    from simulador.casos import NOMES_INTENCOES

    partes = ["<div class='chat'>"]
    for e in log:
        texto = html.escape(e.get("texto", ""))
        if e["lado"] == "cliente":
            tipo = "" if e.get("tipo") in ("text", None) else f" <i>({e['tipo']})</i>"
            intencao = ""
            if mostrar_intencao and e.get("intencao"):
                intencao = (f"<div class='intencao'>🏷️ entendido como: "
                            f"{NOMES_INTENCOES.get(e['intencao'], e['intencao'])}</div>")
            partes.append(f"<div class='linha cliente'><div class='balao'>{texto}{tipo}{intencao}"
                          f"<div class='hora'>{e['horario']}</div></div></div>")
        elif e["lado"] == "empresa":
            interativo = ""
            if e.get("tipo") == "interativo":
                opcoes = "".join(f"<br>▫️ {html.escape(o)}" for o in e.get("opcoes", []))
                interativo = f"<br>📋 <i>lista interativa</i>{opcoes}"
            partes.append(f"<div class='linha empresa'>{_cartao(e, cambio)}<div class='balao'>{texto}{interativo}"
                          f"<div class='hora'>{e['horario']}</div></div></div>")
        elif e["lado"] == "descarte":
            partes.append(f"<div class='descarte'>🗑️ {texto} {e.get('chamadas', 0)} chamada(s) jogada(s) fora, "
                          f"{brl(e.get('custo_usd', 0) * cambio, 4)} · {e['horario']}</div>")
        else:
            partes.append(f"<div class='nota'>ℹ️ {texto} · {e['horario']}</div>")
    if rodape:
        partes.append(f"<div class='digitando'>{rodape}</div>")
    partes.append("</div>")
    return "".join(partes)

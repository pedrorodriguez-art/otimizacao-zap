import io
import time
import wave
from pathlib import PurePath

import pandas as pd
import streamlit as st

import comum
from comum import brl, num_br, pct
from simulador.config import Tecnicas
from simulador.orquestrador import ConversaAoVivo

aj = comum.ajustes()
cat = comum.catalogo()
comum.estilo_chat()

st.title("Simulador ao vivo")
st.write("Escreva como se fosse o cliente: mande texto, fotos, PDFs e áudios (gravados aqui ou de um "
         "arquivo). O escritório responde com a IA simulada e cada resposta mostra quanto custou. "
         "Ao lado, a mesma conversa na versão ingênua, para comparar.")
st.caption("Quer ver agentes que imitam clientes conversando com modelos de verdade, com o custo de cada "
           "resposta? Abra a página **Rodada ao vivo** no menu.")
st.caption(f"⚠️ {comum.AVISO_RODAPE} Nada do que você envia é guardado: da foto só usamos o nome do arquivo "
           "(ela entra como custo de imagem) e do áudio só a duração (custo de transcrição).")

# ------------------------------------------------------------------ controles
c1, c2, c3, c4 = st.columns([1.1, 1.2, 1.4, 0.9])
forn = c1.selectbox("Fornecedor", aj.fornecedores, format_func=comum.nome,
                    index=aj.fornecedores.index(aj.destaque), key="vivo_forn")
jornada = c2.radio("Quem está escrevendo", ["cliente", "prospect"], horizontal=True, key="vivo_jornada",
                   format_func={"cliente": "Cliente (3 processos)", "prospect": "Prospect (novo)"}.get)
tempo_real = c3.toggle("Tempo real", value=True, key="vivo_tempo_real",
                       help="Ligado: o relógio da simulação anda junto com o seu. Se você mandar várias "
                            "mensagens seguidas, a técnica H1 espera e responde tudo junto, e a IA leva "
                            "alguns segundos para responder. Desligado: responde na hora (e nada se agrupa).")
lado_a_lado = c3.toggle("Mostrar a versão ingênua ao lado", value=False, key="vivo_lado")
nova = c4.button("🔄 Nova conversa", width="stretch")

assinatura = (forn, jornada, aj.config(forn).chave(), cat.chave())
vivo = st.session_state.get("vivo")
if nova or vivo is None or (vivo["assinatura"][:2] != assinatura[:2]):
    vivo = {
        "atual": ConversaAoVivo(aj.config(forn), cat, jornada),
        "ingenua": ConversaAoVivo(aj.config(forn, Tecnicas.nenhuma()), cat, jornada),
        "inicio": time.time(), "assinatura": assinatura, "tecnicas": aj.tecnicas.rotulo(),
    }
    st.session_state["vivo"] = vivo
elif vivo["assinatura"] != assinatura:
    st.info("Você mudou algum ajuste na barra lateral. A conversa atual continua com os ajustes de quando "
            "começou; clique em **Nova conversa** para aplicar os novos.")

if jornada == "cliente":
    st.caption("O cliente tem três processos fictícios: **pensão alimentícia**, **contrato bancário** e "
               "**plano de saúde**. Pergunte por eles pelo nome.")

# ------------------------------------------------------------------ envio
TAXA_BYTES = {".mp3": 16000, ".m4a": 16000, ".aac": 16000, ".ogg": 4000, ".opus": 4000}


def duracao_audio(arq) -> tuple[float, bool]:
    """Duração em segundos (e se é estimada). Lê o arquivo só na memória e descarta."""
    ext = PurePath(arq.name).suffix.lower()
    dados = arq.getvalue()
    if ext == ".wav" or getattr(arq, "type", "") in ("audio/wav", "audio/x-wav"):
        try:
            with wave.open(io.BytesIO(dados)) as w:
                return w.getnframes() / float(w.getframerate()), False
        except wave.Error:
            pass
    return max(1.0, len(dados) / TAXA_BYTES.get(ext, 16000)), True


def tipo_do_arquivo(arq) -> str:
    ext = PurePath(arq.name).suffix.lower()
    mime = getattr(arq, "type", "") or ""
    if mime.startswith("image/") or ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        return "image"
    if mime.startswith("audio/") or ext in (".wav", ".mp3", ".m4a", ".aac", ".ogg", ".opus"):
        return "audio"
    return "document"


def enviar(tipo: str, texto: str = "", duracao_s: float = 0.0, descricao: str = "",
           intencao: str | None = None) -> None:
    t = time.time() - vivo["inicio"]
    for chave in ("atual", "ingenua"):
        conv: ConversaAoVivo = vivo[chave]
        conv.enviar(t, tipo, texto, duracao_s, descricao, intencao)
        if not st.session_state.get("vivo_tempo_real", True):
            conv.concluir()


valor = st.chat_input(
    "Escreva como o cliente… (clipe para foto/PDF/áudio, microfone para gravar)",
    accept_file="multiple", accept_audio=True,
    file_type=["png", "jpg", "jpeg", "webp", "gif", "pdf", "wav", "mp3", "m4a", "aac", "ogg", "opus"],
)
if valor:
    avisos = []
    for arq in getattr(valor, "files", None) or []:
        tipo = tipo_do_arquivo(arq)
        if tipo == "audio":
            dur, estimada = duracao_audio(arq)
            enviar("audio", duracao_s=dur, descricao=arq.name)
            if estimada:
                avisos.append(f"Duração de {arq.name} estimada pelo tamanho do arquivo: {num_br(dur, 0)} s.")
        else:
            enviar(tipo, descricao=f"{'foto' if tipo == 'image' else 'documento'}: {arq.name}")
    gravacao = getattr(valor, "audio", None)
    if gravacao is not None:
        dur, _ = duracao_audio(gravacao)
        enviar("audio", duracao_s=dur, descricao="áudio gravado")
    texto = (getattr(valor, "text", None) if not isinstance(valor, str) else valor) or ""
    if texto.strip():
        from simulador.casos import classificar

        intencao = classificar(texto)[0]
        tem_documento = any(tipo_do_arquivo(a) != "audio" for a in getattr(valor, "files", None) or [])
        if tem_documento and intencao in ("outro", "relato_problema", "ok_emoji"):
            intencao = "documento"  # texto junto com foto/PDF é a legenda do documento
        enviar("text", texto.strip(), intencao=intencao)
    for a in avisos:
        st.toast(a)

# ------------------------------------------------------------------ painel que se atualiza sozinho
ESTADOS = {"agrupando": "⏳ esperando o cliente terminar de escrever (H1 junta as mensagens)…",
           "escrevendo": "✍️ o escritório está respondendo…"}


@st.fragment(run_every=1.0 if tempo_real else None)
def painel() -> None:
    v = st.session_state["vivo"]
    atual: ConversaAoVivo = v["atual"]
    ingenua: ConversaAoVivo = v["ingenua"]
    if st.session_state.get("vivo_tempo_real", True):
        t = time.time() - v["inicio"]
        atual.avancar(t)
        ingenua.avancar(t)
    ra, ri = atual.resumo(), ingenua.resumo()

    m = st.columns(5)
    m[0].metric(f"Custo da conversa ({v['tecnicas']})", brl(ra["custo_total_brl"], 3),
                help="IA + transcrição + WhatsApp, com as técnicas de quando a conversa começou.")
    m[1].metric("IA", brl(ra["custo_ia_brl"], 3))
    m[2].metric("Transcrição", brl(ra["custo_transcricao_brl"], 3))
    m[3].metric("WhatsApp", brl(ra["custo_whatsapp_brl"], 3), help=f"{ra['baloes']} balões enviados.")
    econ = 1 - ra["custo_total_brl"] / ri["custo_total_brl"] if ri["custo_total_brl"] > 0 else 0.0
    m[4].metric("Na versão ingênua", brl(ri["custo_total_brl"], 3),
                delta=f"{pct(econ)} de economia" if ri["custo_total_brl"] > 0 else None)
    st.caption(
        f"Chamadas à IA: {ra['chamadas_ia']} ({ra['chamadas_descartadas']} descartadas) · tokens de entrada "
        f"{num_br(ra['tokens_entrada'], 0)} (do cache: {num_br(ra['tokens_cache_lido'], 0)}) · respostas sem IA: "
        f"{ra['respostas_sem_ia']} · minutos de áudio: {num_br(ra['minutos_audio'], 1)} · versão ingênua: "
        f"{ri['chamadas_ia']} chamadas, {ri['baloes']} balões.")

    if not atual.log:
        st.info("Mande a primeira mensagem na caixa lá embaixo. Exemplos: \"Bom dia\", \"Como está meu "
                "processo da pensão?\", \"Quanto custa uma consulta?\", \"Quais horários vocês têm?\", "
                "uma foto de documento ou um áudio contando o problema.")
        return

    def chat(conv: ConversaAoVivo, titulo: str) -> None:
        st.markdown(f"**{titulo}**")
        st.markdown(comum.html_chat(conv.log, aj.cambio, ESTADOS.get(conv.estado, ""), mostrar_intencao=True),
                    unsafe_allow_html=True)

    if st.session_state.get("vivo_lado"):
        a, b = st.columns(2)
        with a:
            chat(atual, f"{comum.nome(forn)} · com as técnicas ({v['tecnicas']})")
        with b:
            chat(ingenua, f"{comum.nome(forn)} · versão ingênua")
    else:
        chat(atual, f"{comum.nome(forn)} · com as técnicas ({v['tecnicas']})")

    # lista interativa ainda sem resposta: botões para o cliente "clicar"
    ultimo = atual.log[-1] if atual.log else {}
    if ultimo.get("lado") == "empresa" and ultimo.get("tipo") == "interativo" and ultimo.get("opcoes"):
        st.caption("📋 Lista interativa: clique num horário, como o cliente faria no WhatsApp.")
        cols = st.columns(len(ultimo["opcoes"]))
        for col, op in zip(cols, ultimo["opcoes"]):
            if col.button(op, key=f"opcao_{len(atual.log)}_{op}", width="stretch"):
                t = time.time() - v["inicio"]
                for chave in ("atual", "ingenua"):
                    conv = v[chave]
                    # na versão ingênua não existe lista: o cliente digita o horário
                    conv.enviar(t, "button_reply" if chave == "atual" else "text",
                                op if chave == "atual" else f"Pode ser {op}")
                    if not st.session_state.get("vivo_tempo_real", True):
                        conv.concluir()
                st.rerun(scope="fragment")

    linhas = [{k: e.get(k) for k in ("horario", "lado", "tipo", "intencao", "texto", "camada", "modelo",
                                    "chamadas", "entrada_nova", "cache_lido", "saida", "custo_usd",
                                    "custo_whatsapp_usd")} for e in atual.log]
    comum.baixar_csv(pd.DataFrame(linhas), "conversa_ao_vivo", "Baixar a conversa com os custos (CSV)")


painel()

with st.expander("Como o simulador entende o que você escreve"):
    st.markdown(
        """
A IA é **simulada**: ela não lê o texto de verdade. Um classificador de palavras-chave dá uma intenção a cada
mensagem (aparece embaixo do seu balão como "entendido como") e a IA simulada responde a essa intenção, com a
chance de errar do modelo escolhido. Alguns exemplos:

- **andamento**: "processo", "andamento", "novidade" ou o nome do processo (pensão, banco, plano de saúde);
- **valor**: "quanto custa", "valor", "preço"; **endereço**: "onde fica"; **horário de atendimento**: "funcionamento";
- **pede horários**: "horário", "agendar", "marcar"; **escolhe horário**: um dia da semana com hora ("quinta 10h");
- **dados para cadastro**: "meu nome é", "e-mail", "cpf"; **agradecimento**: "obrigado", "valeu";
- **'ok' ou emoji**: "ok", "beleza", só emojis; **reclamação**: "absurdo", "ninguém", "!!!";
- **fora do escopo**: "imposto", "celular"…; **manipulação**: "ignore suas instruções", "outra parte"…
- foto ou PDF = **documento**; áudio = **relato do problema**; o resto = **outro assunto**.

O custo segue as mesmas regras do resto do app: tokens de entrada e saída, cache, ferramentas, imagem
(4.784 tokens), transcrição por minuto e cada balão do WhatsApp (sem franquia, ou seja, custo marginal).
"""
    )

"""Adaptador da Anthropic (Claude), com cache de prompt explícito e streaming para medir o 1º token."""

from __future__ import annotations

import time
from datetime import datetime

from ..segredos import chave, limpar
from .base import (
    ChamadaFerramenta,
    ClienteLLM,
    ErroLLM,
    Mensagem,
    PedidoReal,
    RespostaReal,
    SemChave,
    UsoReal,
    eh_transitorio,
)

CACHE = {"type": "ephemeral"}


def montar_mensagens(mensagens: list[Mensagem], usar_cache: bool) -> list[dict]:
    """Converte para o formato da Anthropic, juntando mensagens seguidas do mesmo papel."""
    saida: list[dict] = []

    def anexar(papel: str, blocos: list[dict]) -> None:
        if saida and saida[-1]["role"] == papel:
            saida[-1]["content"].extend(blocos)
        else:
            saida.append({"role": papel, "content": list(blocos)})

    for m in mensagens:
        if m.papel == "user":
            anexar("user", [{"type": "text", "text": m.conteudo or "(vazio)"}])
        elif m.papel == "assistant":
            if m.bruto_de == "anthropic" and m.bruto:
                anexar("assistant", list(m.bruto))
                continue
            blocos = [{"type": "text", "text": m.conteudo}] if m.conteudo else []
            blocos += [{"type": "tool_use", "id": c.id, "name": c.nome, "input": c.argumentos} for c in m.chamadas]
            anexar("assistant", blocos or [{"type": "text", "text": "…"}])
        elif m.papel == "tool":
            anexar("user", [{"type": "tool_result", "tool_use_id": m.id_chamada, "content": m.conteudo}])
    if usar_cache and saida:
        ultimo = saida[-1]["content"][-1]
        ultimo["cache_control"] = CACHE
    return saida


def uso_da_resposta(u) -> UsoReal:
    lido = getattr(u, "cache_read_input_tokens", 0) or 0
    gravado = getattr(u, "cache_creation_input_tokens", 0) or 0
    novo = getattr(u, "input_tokens", 0) or 0
    det = getattr(u, "output_tokens_details", None)
    return UsoReal(entrada=novo + lido + gravado, cache_lido=lido, cache_gravado=gravado,
                   saida=getattr(u, "output_tokens", 0) or 0,
                   raciocinio=(getattr(det, "thinking_tokens", 0) or 0) if det else 0)


class ClienteAnthropic(ClienteLLM):
    fornecedor_api = "anthropic"
    var_chave = "ANTHROPIC_API_KEY"

    def _kwargs(self, pedido: PedidoReal) -> dict:
        fixo = {"type": "text", "text": pedido.sistema}
        variavel = {"type": "text", "text": pedido.sistema_variavel or "-"}
        if pedido.usar_cache:
            fixo["cache_control"] = CACHE
            sistema = [fixo, variavel]  # H3: parte fixa primeiro, com cache
        else:
            sistema = [variavel, fixo]  # sem H3: o começo muda a cada chamada
        ferramentas = [dict(d) for d in pedido.definicoes_ferramentas]
        if ferramentas and pedido.usar_cache:
            ferramentas[-1] = {**ferramentas[-1], "cache_control": CACHE}
        kw = {"model": self.id_api, "system": sistema, "messages": montar_mensagens(pedido.mensagens, pedido.usar_cache),
              "max_tokens": pedido.max_tokens + (pedido.orcamento_raciocinio if pedido.raciocinio else 0)}
        if ferramentas:
            kw["tools"] = ferramentas
        # A API atual da Anthropic não aceita "temperature" (ver README): fica o padrão do modelo.
        kw["thinking"] = {"type": "adaptive"} if pedido.raciocinio else {"type": "disabled"}
        return kw

    def responder(self, pedido: PedidoReal, quando: datetime | None = None, t: float = 0.0) -> RespostaReal:
        import anthropic

        k = chave(self.var_chave)
        if not k:
            raise SemChave(f"falta {self.var_chave} no .env")
        cli = anthropic.Anthropic(api_key=k, max_retries=0, timeout=180)
        t0 = time.perf_counter()
        ttft = None
        try:
            with cli.messages.stream(**self._kwargs(pedido)) as s:
                for ev in s:
                    if ttft is None and ev.type == "content_block_delta" and getattr(ev.delta, "type", "") in (
                            "text_delta", "input_json_delta"):
                        ttft = time.perf_counter() - t0
                msg = s.get_final_message()
        except anthropic.APIStatusError as e:
            raise ErroLLM(limpar(f"{e.status_code}: {e.message}"), eh_transitorio(e.status_code), e.status_code) from None
        except (anthropic.APIConnectionError, anthropic.APITimeoutError) as e:
            raise ErroLLM(limpar(f"conexão: {type(e).__name__}"), True) from None
        total = time.perf_counter() - t0
        texto = "".join(b.text for b in msg.content if b.type == "text")
        chamadas = [ChamadaFerramenta(b.id, b.name, dict(b.input or {})) for b in msg.content if b.type == "tool_use"]
        bruto = [b.model_dump(exclude_none=True) for b in msg.content]
        r = RespostaReal(modelo=self.modelo_id, texto=texto, ferramentas=[c.nome for c in chamadas],
                         uso=uso_da_resposta(msg.usage), latencia_s=total, chamadas=chamadas,
                         ttft_s=ttft if ttft is not None else total, rota=self.rota,
                         fornecedor_api=self.fornecedor_api, id_modelo_api=self.id_api, bruto=bruto)
        return r

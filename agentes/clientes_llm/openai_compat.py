"""Adaptadores no formato de chat da OpenAI: OpenAI, Gemini, xAI, DeepSeek, Maritaca e OpenRouter.

Os endereços abaixo são os públicos de cada fornecedor (conferir na documentação antes de rodar).
Nada de preço aqui: o custo vem do catálogo, ou do próprio fornecedor quando ele informa (OpenRouter).
"""

from __future__ import annotations

import json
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


def montar_mensagens(pedido: PedidoReal) -> list[dict]:
    if pedido.usar_cache:  # H3: parte fixa primeiro, para o prefixo se repetir
        sistema = pedido.sistema + ("\n\n" + pedido.sistema_variavel if pedido.sistema_variavel else "")
    else:
        sistema = (pedido.sistema_variavel + "\n\n" if pedido.sistema_variavel else "") + pedido.sistema
    saida: list[dict] = [{"role": "system", "content": sistema}]
    for m in pedido.mensagens:
        saida.append(_mensagem(m))
    return saida


def _mensagem(m: Mensagem) -> dict:
    if m.papel == "tool":
        return {"role": "tool", "tool_call_id": m.id_chamada, "content": m.conteudo}
    if m.papel == "assistant" and m.chamadas:
        return {"role": "assistant", "content": m.conteudo or None,
                "tool_calls": [{"id": c.id, "type": "function",
                                "function": {"name": c.nome, "arguments": json.dumps(c.argumentos, ensure_ascii=False)}}
                               for c in m.chamadas]}
    return {"role": m.papel, "content": m.conteudo}


def _campo(obj, nome: str, padrao=0):
    if obj is None:
        return padrao
    if isinstance(obj, dict):
        v = obj.get(nome, padrao)
    else:
        v = getattr(obj, nome, None)
        if v is None:
            extra = getattr(obj, "model_extra", None) or {}
            v = extra.get(nome, padrao)
    return padrao if v is None else v


def uso_da_resposta(u) -> UsoReal:
    """Lê o ``usage`` no formato OpenAI e nas variações (DeepSeek, OpenRouter)."""
    entrada = int(_campo(u, "prompt_tokens"))
    det_in = _campo(u, "prompt_tokens_details", None)
    lido = int(_campo(det_in, "cached_tokens")) or int(_campo(u, "prompt_cache_hit_tokens"))
    gravado = int(_campo(det_in, "cache_write_tokens"))
    det_out = _campo(u, "completion_tokens_details", None)
    custo = _campo(u, "cost", None)
    return UsoReal(entrada=entrada, cache_lido=lido, cache_gravado=gravado, saida=int(_campo(u, "completion_tokens")),
                   raciocinio=int(_campo(det_out, "reasoning_tokens")),
                   custo_fornecedor_usd=float(custo) if custo is not None else None)


class ClienteOpenAICompat(ClienteLLM):
    fornecedor_api = "openai"
    var_chave = "OPENAI_API_KEY"
    base_url: str | None = None
    campo_max = "max_tokens"
    aceita_json = True
    aceita_semente = False

    def __init__(self, modelo_id: str, id_api: str, extra_com_raciocinio: dict | None = None,
                 extra_sem_raciocinio: dict | None = None):
        super().__init__(modelo_id, id_api)
        self.extra_com = extra_com_raciocinio if extra_com_raciocinio is not None else self.padrao_com_raciocinio()
        self.extra_sem = extra_sem_raciocinio if extra_sem_raciocinio is not None else {}

    def padrao_com_raciocinio(self) -> dict:
        return {"reasoning_effort": "medium"}

    def extra_body(self, pedido: PedidoReal) -> dict:
        return {}

    def _kwargs(self, pedido: PedidoReal) -> dict:
        kw = {"model": self.id_api, "messages": montar_mensagens(pedido), "temperature": pedido.temperatura,
              self.campo_max: pedido.max_tokens + (pedido.orcamento_raciocinio if pedido.raciocinio else 0),
              "stream": True, "stream_options": {"include_usage": True}}
        if pedido.definicoes_ferramentas:
            kw["tools"] = [{"type": "function", "function": {"name": d["name"], "description": d["description"],
                                                             "parameters": d["input_schema"]}}
                           for d in pedido.definicoes_ferramentas]
        if pedido.resposta_json and self.aceita_json and not pedido.definicoes_ferramentas:
            kw["response_format"] = {"type": "json_object"}
        if pedido.semente is not None and self.aceita_semente:
            kw["seed"] = pedido.semente
        extra = dict(self.extra_body(pedido))
        extra.update(self.extra_com if pedido.raciocinio else self.extra_sem)
        if extra:
            kw["extra_body"] = extra
        return kw

    def responder(self, pedido: PedidoReal, quando: datetime | None = None, t: float = 0.0) -> RespostaReal:
        import openai

        k = chave(self.var_chave)
        if not k:
            raise SemChave(f"falta {self.var_chave} no .env")
        cli = openai.OpenAI(api_key=k, base_url=self.base_url, max_retries=0, timeout=180)
        t0 = time.perf_counter()
        ttft, texto, uso, chamadas = None, [], None, {}
        try:
            for ch in cli.chat.completions.create(**self._kwargs(pedido)):
                if getattr(ch, "usage", None):
                    uso = ch.usage
                for escolha in ch.choices or []:
                    d = escolha.delta
                    if d is None:
                        continue
                    if d.content:
                        texto.append(d.content)
                        ttft = ttft if ttft is not None else time.perf_counter() - t0
                    for tc in d.tool_calls or []:
                        ttft = ttft if ttft is not None else time.perf_counter() - t0
                        atual = chamadas.setdefault(tc.index, {"id": "", "nome": "", "args": ""})
                        atual["id"] = tc.id or atual["id"]
                        if tc.function:
                            atual["nome"] = tc.function.name or atual["nome"]
                            atual["args"] += tc.function.arguments or ""
        except openai.APIStatusError as e:
            raise ErroLLM(limpar(f"{e.status_code}: {e.message}"), eh_transitorio(e.status_code), e.status_code) from None
        except (openai.APIConnectionError, openai.APITimeoutError) as e:
            raise ErroLLM(limpar(f"conexão: {type(e).__name__}"), True) from None
        total = time.perf_counter() - t0
        lista = []
        for i, c in sorted(chamadas.items()):
            try:
                args = json.loads(c["args"] or "{}")
            except json.JSONDecodeError:
                args = {"_invalido": c["args"][:200]}
            lista.append(ChamadaFerramenta(c["id"] or f"call_{i}", c["nome"], args if isinstance(args, dict) else {}))
        return RespostaReal(modelo=self.modelo_id, texto="".join(texto), ferramentas=[c.nome for c in lista],
                            uso=uso_da_resposta(uso) if uso is not None else UsoReal(), latencia_s=total,
                            chamadas=lista, ttft_s=ttft if ttft is not None else total, rota=self.rota,
                            fornecedor_api=self.fornecedor_api, id_modelo_api=self.id_api,
                            bruto_ok=uso is not None)


class ClienteOpenAI(ClienteOpenAICompat):
    fornecedor_api = "openai"
    var_chave = "OPENAI_API_KEY"
    campo_max = "max_completion_tokens"
    aceita_semente = True

    def extra_body(self, pedido: PedidoReal) -> dict:
        return {"prompt_cache_key": f"zap-{pedido.papel}"} if pedido.usar_cache else {}


class ClienteGemini(ClienteOpenAICompat):
    fornecedor_api = "gemini"
    var_chave = "GEMINI_API_KEY"
    base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"


class ClienteXAI(ClienteOpenAICompat):
    fornecedor_api = "xai"
    var_chave = "XAI_API_KEY"
    base_url = "https://api.x.ai/v1"
    aceita_semente = True


class ClienteDeepSeek(ClienteOpenAICompat):
    fornecedor_api = "deepseek"
    var_chave = "DEEPSEEK_API_KEY"
    base_url = "https://api.deepseek.com"


class ClienteMaritaca(ClienteOpenAICompat):
    fornecedor_api = "maritaca"
    var_chave = "MARITACA_API_KEY"
    base_url = "https://chat.maritaca.ai/api"


# ---------------------------------------------------------------------- OpenRouter (plano B)
class ClienteOpenRouter(ClienteOpenAICompat):
    """Cobre vários fornecedores de uma vez. Pede o custo na resposta (usage.include) e só aceita
    provedores que não guardam/treinam com os dados (provider.data_collection = deny)."""

    fornecedor_api = "openrouter"
    var_chave = "OPENROUTER_API_KEY"
    base_url = "https://openrouter.ai/api/v1"
    rota = "openrouter"
    aceita_semente = True

    def padrao_com_raciocinio(self) -> dict:
        return {"reasoning": {"enabled": True}}

    def extra_body(self, pedido: PedidoReal) -> dict:
        return {"usage": {"include": True}, "provider": {"data_collection": "deny"},
                **({} if pedido.raciocinio else {"reasoning": {"enabled": False}})}

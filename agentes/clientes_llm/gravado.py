"""Respostas gravadas: para testar o fluxo inteiro sem chamar API nenhuma.

Cada resposta gravada é um dict: {"texto": "...", "chamadas": [{"nome": ..., "argumentos": {...}}],
"uso": {"entrada": .., "saida": .., "cache_lido": .., "custo_fornecedor_usd": ..}, "erro": {"status": 429}}.
Com "erro", a chamada levanta ``ErroLLM`` (para testar novas tentativas).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .base import ChamadaFerramenta, ClienteLLM, ErroLLM, PedidoReal, RespostaReal, UsoReal, eh_transitorio


class ClienteGravado(ClienteLLM):
    rota = "gravado"
    fornecedor_api = "gravado"

    def __init__(self, modelo_id: str, respostas: list[dict] | str | Path, repetir_ultima: bool = True):
        super().__init__(modelo_id, modelo_id)
        if isinstance(respostas, (str, Path)):
            respostas = json.loads(Path(respostas).read_text(encoding="utf-8"))
        self.respostas = list(respostas)
        self.repetir_ultima = repetir_ultima
        self.i = 0
        self.pedidos: list[PedidoReal] = []

    def responder(self, pedido: PedidoReal, quando: datetime | None = None, t: float = 0.0) -> RespostaReal:
        self.pedidos.append(pedido)
        if self.i >= len(self.respostas):
            if not self.repetir_ultima:
                raise ErroLLM("acabaram as respostas gravadas")
            r = self.respostas[-1]
        else:
            r = self.respostas[self.i]
        self.i += 1
        if "erro" in r:
            st = r["erro"].get("status")
            raise ErroLLM(r["erro"].get("mensagem", f"erro {st}"), eh_transitorio(st), st)
        chamadas = [ChamadaFerramenta(c.get("id", f"g{self.i}_{k}"), c["nome"], c.get("argumentos", {}))
                    for k, c in enumerate(r.get("chamadas", []))]
        u = r.get("uso", {})
        uso = UsoReal(entrada=u.get("entrada", 100), cache_lido=u.get("cache_lido", 0),
                      cache_gravado=u.get("cache_gravado", 0), saida=u.get("saida", 20),
                      raciocinio=u.get("raciocinio", 0), custo_fornecedor_usd=u.get("custo_fornecedor_usd"))
        return RespostaReal(modelo=self.modelo_id, texto=r.get("texto", ""), ferramentas=[c.nome for c in chamadas],
                            uso=uso, latencia_s=r.get("latencia_s", 1.0), chamadas=chamadas,
                            ttft_s=r.get("ttft_s", 0.5), rota=self.rota, fornecedor_api=self.fornecedor_api,
                            id_modelo_api=self.modelo_id)

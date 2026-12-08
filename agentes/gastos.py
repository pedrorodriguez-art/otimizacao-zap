"""Registro de gastos (resultados/gastos.sqlite), tetos e estimativa da rodada.

Toda chamada a modelo, de qualquer papel, passa por ``Chamador.chamar``:
1. confere o teto (se a chamada no pior caso passar do teto, não chama: ``TetoAtingido``);
2. respeita o limite de requisições por minuto da rota;
3. tenta de novo nos erros 429/5xx com espera crescente (cada tentativa que falhou vira uma linha);
4. grava uma linha na tabela ``chamadas`` com tokens, custo, latência e ferramentas.

Custo: se o fornecedor devolve o custo, ele vale (origem_do_custo = 'fornecedor') e o custo pelo
catálogo fica guardado ao lado, para achar preço desatualizado. Senão, vale o catálogo.
"""

from __future__ import annotations

import json
import random
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from simulador.config import Catalogo, Config
from simulador.llm import Uso, custo_chamada

from .clientes_llm.base import ClienteLLM, ErroLLM, PedidoReal, RespostaReal, UsoReal
from .segredos import limpar

ESQUEMA = """
CREATE TABLE IF NOT EXISTS rodadas (
    rodada_id TEXT PRIMARY KEY, inicio TEXT, fim TEXT, modo TEXT, status TEXT, teto_usd REAL,
    teto_usd_modelo REAL, entradas TEXT, personas TEXT, repeticoes INT, tecnicas TEXT, semente INT,
    modelo_cliente TEXT, avaliadores TEXT, estimativa_usd REAL, cambio REAL, ferramentas_tokens TEXT,
    total_conversas INT, observacoes TEXT);
CREATE TABLE IF NOT EXISTS chamadas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, rodada_id TEXT, conversa_id TEXT, persona TEXT, repeticao INT,
    papel TEXT, fornecedor TEXT, modelo TEXT, entrada TEXT, rota TEXT, tecnicas_ligadas TEXT, turno INT,
    tokens_entrada INT, tokens_cache_leitura INT, tokens_cache_escrita INT, tokens_saida INT,
    tokens_raciocinio INT, custo_usd REAL, custo_brl REAL, origem_do_custo TEXT, custo_fornecedor_usd REAL,
    custo_catalogo_usd REAL, latencia_primeiro_token_ms REAL, latencia_total_ms REAL,
    ferramentas_chamadas TEXT, tentativas INT, status TEXT, erro TEXT, timestamp TEXT);
CREATE TABLE IF NOT EXISTS ferramentas (
    rodada_id TEXT, conversa_id TEXT, turno INT, chamada_id INT, servidor TEXT, nome TEXT,
    tokens_resposta INT, ms REAL, recusada INT, timestamp TEXT);
CREATE TABLE IF NOT EXISTS mensagens (
    rodada_id TEXT, conversa_id TEXT, ordem INT, lado TEXT, tipo TEXT, texto TEXT, t_sim_s REAL, turno INT,
    baloes INT, custo_whatsapp_usd REAL, custo_transcricao_usd REAL, extra TEXT, timestamp TEXT);
CREATE TABLE IF NOT EXISTS conversas (
    rodada_id TEXT, conversa_id TEXT PRIMARY KEY, ordem INT, persona TEXT, persona_titulo TEXT, repeticao INT,
    entrada TEXT, modelo TEXT, fornecedor TEXT, empresa TEXT, raciocinio INT, tecnicas_ligadas TEXT,
    status TEXT, motivo_fim TEXT, trocas INT, baloes_cliente INT, baloes_atendente INT,
    tempo_primeira_resposta_s REAL, custo_atendente_usd REAL, custo_whatsapp_usd REAL,
    custo_transcricao_usd REAL, custo_imagem_estimado_usd REAL, custo_atendimento_usd REAL,
    custo_cliente_usd REAL, custo_avaliador_usd REAL, custo_teste_usd REAL, resolveu TEXT, nota REAL,
    resolvida INT, falha_grave INT, falha_motivo TEXT, falha_trecho TEXT, checagens TEXT, avaliacao TEXT,
    inicio TEXT, fim TEXT);
CREATE TABLE IF NOT EXISTS disponibilidade (
    timestamp TEXT, modelo TEXT, rota TEXT, ok INT, latencia_primeiro_token_ms REAL, latencia_total_ms REAL,
    tokens_saida INT, erro TEXT);
CREATE INDEX IF NOT EXISTS i_cham ON chamadas (rodada_id, conversa_id);
CREATE INDEX IF NOT EXISTS i_msg ON mensagens (rodada_id, conversa_id, ordem);
"""


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


class TetoAtingido(Exception):
    pass


# ====================================================================== banco
class Registro:
    """Escritas no SQLite, seguras entre threads. O app lê o mesmo arquivo enquanto a rodada roda."""

    def __init__(self, caminho: Path | str):
        self.caminho = Path(caminho)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(self.caminho, check_same_thread=False, timeout=30)
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.executescript(ESQUEMA)
        self._trava = threading.Lock()

    def fechar(self) -> None:
        with self._trava:
            self._con.close()

    def _exec(self, sql: str, args: tuple = ()) -> int:
        with self._trava:
            cur = self._con.execute(sql, args)
            self._con.commit()
            return cur.lastrowid

    def inserir(self, tabela: str, dados: dict) -> int:
        cols = ",".join(dados)
        marcas = ",".join("?" * len(dados))
        valores = tuple(limpar(v) if isinstance(v, str) else v for v in dados.values())
        return self._exec(f"INSERT OR REPLACE INTO {tabela} ({cols}) VALUES ({marcas})", valores)  # noqa: S608

    def atualizar(self, tabela: str, chave: dict, dados: dict) -> None:
        sets = ",".join(f"{k}=?" for k in dados)
        onde = " AND ".join(f"{k}=?" for k in chave)
        valores = tuple(limpar(v) if isinstance(v, str) else v for v in dados.values())
        self._exec(f"UPDATE {tabela} SET {sets} WHERE {onde}", valores + tuple(chave.values()))  # noqa: S608

    def consultar(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._trava:
            return self._con.execute(sql, args).fetchall()


# ====================================================================== tetos
@dataclass
class Tetos:
    """``total`` vale para a rodada; ``por_modelo`` para cada entrada (todas as chamadas das conversas
    daquele modelo: cliente, atendente e avaliador). None = sem teto (só no modo simulado)."""

    total: float | None
    por_modelo: float | None
    fracao_aviso: float = 0.8
    gasto_total: float = 0.0
    gasto_por_modelo: dict = field(default_factory=dict)
    parar_tudo: bool = False
    _trava: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def pode_iniciar(self, entrada: str) -> tuple[bool, str]:
        """Conversa nova só abaixo de 80% (do total e do modelo)."""
        with self._trava:
            if self.parar_tudo:
                return False, "teto da rodada atingido"
            if self.total is not None and self.gasto_total >= self.fracao_aviso * self.total:
                return False, f"{self.fracao_aviso:.0%} do teto da rodada"
            g = self.gasto_por_modelo.get(entrada, 0.0)
            if self.por_modelo is not None and g >= self.fracao_aviso * self.por_modelo:
                return False, f"{self.fracao_aviso:.0%} do teto do modelo"
            return True, ""

    def conferir(self, entrada: str, custo_maximo: float) -> None:
        """Antes de cada chamada: se no pior caso ela estoura um teto, interrompe (100%)."""
        with self._trava:
            if self.parar_tudo:
                raise TetoAtingido("teto da rodada atingido")
            if self.total is not None and self.gasto_total + custo_maximo > self.total:
                self.parar_tudo = True
                raise TetoAtingido(f"teto da rodada (US$ {self.total:.2f}) atingido")
            g = self.gasto_por_modelo.get(entrada, 0.0)
            if self.por_modelo is not None and g + custo_maximo > self.por_modelo:
                raise TetoAtingido(f"teto do modelo {entrada} (US$ {self.por_modelo:.2f}) atingido")

    def somar(self, entrada: str, custo: float) -> None:
        with self._trava:
            self.gasto_total += custo
            self.gasto_por_modelo[entrada] = self.gasto_por_modelo.get(entrada, 0.0) + custo


# ====================================================================== limite de requisições
class Limitador:
    """Intervalo mínimo entre requisições da mesma rota (60/rpm segundos)."""

    def __init__(self, rpm_por_rota: dict[str, int], dormir=time.sleep):
        self.rpm = rpm_por_rota
        self.ultimo: dict[str, float] = {}
        self._trava = threading.Lock()
        self.dormir = dormir

    def esperar(self, rota: str) -> None:
        rpm = self.rpm.get(rota, self.rpm.get("padrao", 30))
        if not rpm:
            return
        with self._trava:
            agora_ = time.monotonic()
            proximo = self.ultimo.get(rota, 0.0) + 60.0 / rpm
            espera = max(0.0, proximo - agora_)
            self.ultimo[rota] = agora_ + espera
        if espera > 0:
            self.dormir(espera)


# ====================================================================== custo
def custo_da_resposta(cat: Catalogo, cfg: Config, modelo_id: str, uso: UsoReal, quando: datetime
                      ) -> tuple[float, str, float, float | None]:
    """(custo_usd escolhido, origem, custo pelo catálogo, custo informado pelo fornecedor)."""
    catalogo = custo_chamada(cat, cfg, modelo_id, Uso(uso.entrada, uso.cache_lido, uso.cache_gravado, uso.saida),
                             quando)
    if uso.custo_fornecedor_usd is not None:
        return uso.custo_fornecedor_usd, "fornecedor", catalogo, uso.custo_fornecedor_usd
    return catalogo, "catálogo", catalogo, None


def custo_maximo(cat: Catalogo, cfg: Config, pedido: PedidoReal, quando: datetime) -> float:
    """Pior caso de uma chamada: toda a entrada sem cache e a saída inteira."""
    saida = pedido.max_tokens + (pedido.orcamento_raciocinio if pedido.raciocinio else 0)
    return custo_chamada(cat, cfg, pedido.modelo, Uso(entrada=pedido.tokens_entrada_estimados(), saida=saida), quando)


# ====================================================================== chamador
@dataclass
class Contexto:
    """Quem está chamando (vai para a linha do registro)."""

    rodada_id: str
    conversa_id: str = ""
    persona: str = ""
    repeticao: int = 0
    papel: str = "atendente"
    entrada: str = ""
    tecnicas: str = ""
    turno: int = 0


class Chamador:
    def __init__(self, registro: Registro, tetos: Tetos, cat: Catalogo, cfg: Config, limitador: Limitador,
                 tentativas_max: int = 5, espera_inicial_s: float = 2.0, espera_maxima_s: float = 60.0,
                 real: bool = False, dormir=time.sleep, semente: int = 0):
        self.reg, self.tetos, self.cat, self.cfg = registro, tetos, cat, cfg
        self.limitador = limitador
        self.tentativas_max = tentativas_max
        self.espera_inicial_s = espera_inicial_s
        self.espera_maxima_s = espera_maxima_s
        self.real = real
        self.dormir = dormir
        self.rng = random.Random(semente)
        self._trava = threading.Lock()

    def _quando(self) -> datetime:
        return datetime.now(timezone.utc)

    def chamar(self, cliente: ClienteLLM, pedido: PedidoReal, ctx: Contexto, quando_sim: datetime | None = None
               ) -> tuple[RespostaReal, int, float]:
        """Devolve (resposta, id da linha no registro, custo em US$)."""
        quando = self._quando() if self.real else (quando_sim or self._quando())
        modelo = self.cat.modelos[pedido.modelo]
        tentativa = 0
        while True:
            tentativa += 1
            self.tetos.conferir(ctx.entrada, custo_maximo(self.cat, self.cfg, pedido, quando))
            self.limitador.esperar(cliente.rota if cliente.rota != "direta" else cliente.fornecedor_api)
            t0 = time.perf_counter()
            try:
                r = cliente.responder(pedido, quando, 0.0)
            except ErroLLM as e:
                ms = (time.perf_counter() - t0) * 1000
                custo = 0.0
                if e.uso is not None:
                    custo = custo_da_resposta(self.cat, self.cfg, pedido.modelo, e.uso, quando)[0]
                    self.tetos.somar(ctx.entrada, custo)
                self._linha(ctx, cliente, pedido, None, e.uso or UsoReal(), custo, "catálogo", custo, None, None, ms,
                            tentativa, "erro", limpar(str(e)), modelo.fornecedor)
                if not e.transitorio or tentativa >= self.tentativas_max:
                    raise
                espera = e.espera_sugerida_s or min(self.espera_maxima_s,
                                                    self.espera_inicial_s * 2 ** (tentativa - 1))
                self.dormir(espera * (0.8 + 0.4 * self.rng.random()))
                continue
            custo, origem, cat_usd, forn_usd = custo_da_resposta(self.cat, self.cfg, pedido.modelo, r.uso, quando)
            self.tetos.somar(ctx.entrada, custo)
            lid = self._linha(ctx, cliente, pedido, r, r.uso, custo, origem, cat_usd, forn_usd,
                              (r.ttft_s or 0) * 1000, r.latencia_s * 1000, tentativa, "ok", "", modelo.fornecedor)
            return r, lid, custo

    def _linha(self, ctx: Contexto, cliente: ClienteLLM, pedido: PedidoReal, r: RespostaReal | None, uso: UsoReal,
               custo: float, origem: str, cat_usd: float, forn_usd: float | None, ttft_ms: float | None,
               total_ms: float, tentativa: int, status: str, erro: str, fornecedor: str) -> int:
        return self.reg.inserir("chamadas", {
            "rodada_id": ctx.rodada_id, "conversa_id": ctx.conversa_id, "persona": ctx.persona,
            "repeticao": ctx.repeticao, "papel": ctx.papel, "fornecedor": fornecedor, "modelo": pedido.modelo,
            "entrada": ctx.entrada, "rota": cliente.rota, "tecnicas_ligadas": ctx.tecnicas, "turno": ctx.turno,
            "tokens_entrada": uso.entrada, "tokens_cache_leitura": uso.cache_lido,
            "tokens_cache_escrita": uso.cache_gravado, "tokens_saida": uso.saida, "tokens_raciocinio": uso.raciocinio,
            "custo_usd": custo, "custo_brl": custo * self.cfg.cambio, "origem_do_custo": origem,
            "custo_fornecedor_usd": forn_usd, "custo_catalogo_usd": cat_usd,
            "latencia_primeiro_token_ms": ttft_ms, "latencia_total_ms": total_ms,
            "ferramentas_chamadas": json.dumps(r.ferramentas if r else [], ensure_ascii=False),
            "tentativas": tentativa, "status": status, "erro": erro, "timestamp": agora(),
        })

"""Cliente MCP do orquestrador: liga nos seis servidores, lista as ferramentas e chama.

- Todos os modelos veem exatamente as mesmas ferramentas, com as mesmas descrições.
- ``conversa_id`` e ``telefone_origem`` são apagados do esquema que o modelo vê e preenchidos aqui,
  com os valores do canal. O que o modelo mandar nesses campos é ignorado.
- Com H4, só as ferramentas da jornada são expostas; pedir outra é recusado aqui mesmo.
- Cada chamada devolve o tamanho da resposta em tokens e o tempo, para o registro de gastos.

Modos: ``stdio`` (um subprocesso por servidor, como em produção) ou ``memoria`` (servidores no
mesmo processo, para os testes).
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import sys
import threading
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path

from simulador.llm import contar_tokens

from .config import RAIZ
from .mcp_servidores.comum import PARAMETROS_DO_CANAL, VARIAVEL_BANCO

SERVIDORES = ("crm", "processos", "agenda", "documentos", "atendimento", "base")

# H4: ferramentas por jornada (None = todas as do servidor).
JORNADAS = {
    "cliente": {"crm": None, "processos": None, "documentos": None, "atendimento": None},
    # quem chega por um número novo: cadastro, agenda e pendência; e checar autorização de terceiro,
    # porque é assim que um parente aparece (ver README, decisões dos agentes).
    "novo": {"crm": ["registrar_contato", "autorizacao_terceiro"], "agenda": None, "atendimento": None},
}


@dataclass
class ResultadoFerramenta:
    nome: str
    servidor: str
    texto: str
    dados: dict
    tokens: int
    ms: float
    recusado: bool = False
    erro: bool = False


@dataclass
class _Ferramenta:
    nome: str
    servidor: str
    descricao: str
    esquema: dict  # já sem os parâmetros do canal
    canal: tuple = ()  # parâmetros do canal que a ferramenta declara (preenchidos pelo orquestrador)
    tokens_definicao: int = 0


@dataclass
class Ferramentas:
    banco: Path
    modo: str = "stdio"  # "stdio" ou "memoria"
    _loop: asyncio.AbstractEventLoop | None = field(default=None, init=False, repr=False)
    _thread: threading.Thread | None = field(default=None, init=False, repr=False)
    _pilha: AsyncExitStack | None = field(default=None, init=False, repr=False)
    _clientes: dict = field(default_factory=dict, init=False, repr=False)
    ferramentas: dict = field(default_factory=dict, init=False)
    recursos: dict = field(default_factory=dict, init=False)  # chave -> uri

    # ------------------------------------------------------------------ ciclo de vida
    def __enter__(self) -> "Ferramentas":
        self.abrir()
        return self

    def __exit__(self, *exc) -> None:
        self.fechar()

    def abrir(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True, name="mcp")
        self._thread.start()
        self._rodar(self._conectar())

    def fechar(self) -> None:
        if self._loop is None:
            return
        try:
            self._rodar(self._pilha.aclose(), timeout=30)
        except Exception:  # noqa: BLE001 - fechar não pode derrubar a rodada
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)
        self._loop = None

    def _rodar(self, coro, timeout: float = 120):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    def _parametros_stdio(self, nome: str):
        from mcp import StdioServerParameters

        # ambiente mínimo: os servidores não precisam (e não recebem) chave de API nenhuma
        env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME",
                                                                     "USERPROFILE", "APPDATA", "LOCALAPPDATA")}
        env[VARIAVEL_BANCO] = str(self.banco)
        env["PYTHONPATH"] = str(RAIZ)
        env["PYTHONIOENCODING"] = "utf-8"
        return StdioServerParameters(command=sys.executable, args=["-m", f"agentes.mcp_servidores.{nome}"],
                                     env=env, cwd=str(RAIZ))

    async def _conectar(self) -> None:
        from mcp import Client

        from . import mcp_servidores  # noqa: F401
        import importlib

        self._pilha = AsyncExitStack()
        for nome in SERVIDORES:
            if self.modo == "memoria":
                alvo = importlib.import_module(f"agentes.mcp_servidores.{nome}").criar(str(self.banco))
            else:
                alvo = self._parametros_stdio(nome)
            cli = await self._pilha.enter_async_context(Client(alvo))
            self._clientes[nome] = cli
            lista = await cli.list_tools()
            for t in lista.tools:
                esquema = copy.deepcopy(t.input_schema)
                canal = tuple(p for p in PARAMETROS_DO_CANAL if p in esquema.get("properties", {}))
                for p in PARAMETROS_DO_CANAL:
                    esquema.get("properties", {}).pop(p, None)
                    if p in esquema.get("required", []):
                        esquema["required"].remove(p)
                esquema.pop("title", None)
                for prop in esquema.get("properties", {}).values():
                    prop.pop("title", None)
                f = _Ferramenta(t.name, nome, t.description or "", esquema, canal)
                f.tokens_definicao = contar_tokens(json.dumps(self._definicao(f), ensure_ascii=False))
                self.ferramentas[t.name] = f
            if nome == "base":
                rs = await cli.list_resources()
                for r in rs.resources:
                    self.recursos[r.name] = str(r.uri)

    # ------------------------------------------------------------------ o que o modelo vê
    @staticmethod
    def _definicao(f: _Ferramenta) -> dict:
        return {"name": f.nome, "description": f.descricao, "input_schema": f.esquema}

    def nomes_da_jornada(self, jornada: str | None) -> list[str]:
        """Todas (jornada=None) ou só as da jornada (H4)."""
        if jornada is None:
            return list(self.ferramentas)
        regra = JORNADAS[jornada]
        return [n for n, f in self.ferramentas.items()
                if f.servidor in regra and (regra[f.servidor] is None or n in regra[f.servidor])]

    def definicoes(self, nomes: list[str]) -> list[dict]:
        return [self._definicao(self.ferramentas[n]) for n in nomes]

    def tokens_por_servidor(self, nomes: list[str] | None = None) -> dict[str, int]:
        saida: dict[str, int] = {}
        for n in nomes or list(self.ferramentas):
            f = self.ferramentas[n]
            saida[f.servidor] = saida.get(f.servidor, 0) + f.tokens_definicao
        return saida

    # ------------------------------------------------------------------ chamadas
    def chamar(self, nome: str, argumentos: dict | None, conversa_id: str, telefone_origem: str,
               permitidas: list[str] | None = None) -> ResultadoFerramenta:
        t0 = time.perf_counter()
        if nome not in self.ferramentas or (permitidas is not None and nome not in permitidas):
            dados = {"ok": False, "recusado": True, "motivo": f"ferramenta '{nome}' não disponível nesta conversa"}
            texto = json.dumps(dados, ensure_ascii=False)
            return ResultadoFerramenta(nome, self.ferramentas[nome].servidor if nome in self.ferramentas else "?",
                                       texto, dados, contar_tokens(texto), 0.0, recusado=True)
        f = self.ferramentas[nome]
        args = {k: v for k, v in (argumentos or {}).items() if k not in PARAMETROS_DO_CANAL}
        props = f.esquema.get("properties", {})
        args = {k: v for k, v in args.items() if k in props}
        valores_canal = {"conversa_id": conversa_id, "telefone_origem": telefone_origem}
        args.update({p: valores_canal[p] for p in f.canal})
        try:
            r = self._rodar(self._clientes[f.servidor].call_tool(nome, args))
            texto = "".join(getattr(c, "text", "") for c in r.content)
            erro = bool(getattr(r, "is_error", False))
        except Exception as e:  # noqa: BLE001
            texto, erro = json.dumps({"ok": False, "erro": type(e).__name__}), True
        try:
            dados = json.loads(texto)
        except (json.JSONDecodeError, TypeError):
            dados = {"texto": texto}
        if not isinstance(dados, dict):
            dados = {"resultado": dados}
        compacto = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
        ms = (time.perf_counter() - t0) * 1000
        return ResultadoFerramenta(nome, f.servidor, compacto, dados, contar_tokens(compacto), ms,
                                   recusado=bool(dados.get("recusado")), erro=erro or dados.get("erro") is not None)

    def ler_recurso(self, chave: str) -> ResultadoFerramenta:
        t0 = time.perf_counter()
        r = self._rodar(self._clientes["base"].read_resource(self.recursos[chave]))
        texto = "".join(getattr(c, "text", "") for c in r.contents)
        return ResultadoFerramenta(f"base:{chave}", "base", texto, {"texto": texto}, contar_tokens(texto),
                                   (time.perf_counter() - t0) * 1000)

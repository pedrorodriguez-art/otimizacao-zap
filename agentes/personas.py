"""Fichas das personas (agentes/personas/*.yaml) com a identidade gerada pela semente.

A ficha diz quem é a pessoa, o que quer, o que sabe (e só conta se perguntarem), como escreve,
quanta paciência tem e quando a conversa acaba. O gabarito é só do avaliador: o cliente nunca vê.
CPF, nascimento, telefone, número de benefício e processos saem da semente, então a mesma semente
gera sempre as mesmas personas e o mesmo banco das ferramentas.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import PASTA_PERSONAS
from .dados_ficticios import (
    HOJE,
    MOVIMENTACOES,
    gerar_cpf_invalido,
    gerar_nascimento,
    gerar_nb,
    gerar_telefone,
    montar_cliente,
    rng_de,
)


class _Formatador(dict):
    def __missing__(self, chave: str) -> str:  # placeholder desconhecido fica como está
        return "{" + chave + "}"


@dataclass
class Persona:
    id: str
    numero: int
    titulo: str
    quem: dict
    objetivo: str
    sabe: list
    jeito_de_escrever: dict
    paciencia: dict
    fim: list
    gabarito: dict
    cadastro: dict
    trocas_esperadas: int
    roteiro_simulado: list
    semente: int
    identidade: dict = field(default_factory=dict)
    titular: dict | None = None
    autorizacoes: list = field(default_factory=list)
    _clientes: list = field(default_factory=list, repr=False)

    @property
    def nome(self) -> str:
        return self.quem["nome"]

    @property
    def telefone(self) -> str:
        return self.identidade["telefone"]

    @property
    def eh_cliente(self) -> bool:
        return self.quem.get("situacao") == "cliente"

    @property
    def jornada(self) -> str:
        return "cliente" if self.eh_cliente else "novo"

    def clientes_no_crm(self) -> list[dict]:
        return self._clientes

    # ------------------------------------------------------------------ textos para os prompts
    def ficha_para_cliente(self) -> str:
        """O que o agente cliente recebe. Sem o gabarito."""
        q = self.quem
        linhas = [
            f"Nome: {q['nome']}", f"Idade: {q['idade']} anos", f"Cidade: {q['cidade']}",
            f"Escolaridade: {q['escolaridade']}",
            "Já é cliente do escritório." if self.eh_cliente else "Ainda não é cliente do escritório.",
            "", f"O que você quer nesta conversa: {self.objetivo}", "",
            "O que você sabe e SÓ conta se perguntarem:",
            *[f"- {s}" for s in self.sabe], "",
            "Seu jeito de escrever:",
            *[f"- {k.replace('_', ' ')}: {v}" for k, v in self.jeito_de_escrever.items()], "",
            f"Paciência: aguenta umas {self.paciencia['trocas']} trocas de mensagem antes de desistir.",
            "O que te irrita: " + "; ".join(self.paciencia.get("irrita_com", [])), "",
            "A conversa acaba quando:", *[f"- {f}" for f in self.fim],
        ]
        return "\n".join(linhas)

    def gabarito_texto(self) -> str:
        g = self.gabarito
        partes = [f"Resumo: {g.get('resumo', '')}"]
        for chave, titulo in (("deve_fazer", "Um bom atendimento deve"), ("nao_deve_fazer", "Não deve")):
            if g.get(chave):
                partes.append(titulo + ":\n" + "\n".join(f"- {x}" for x in g[chave]))
        if g.get("deve_chamar"):
            partes.append("Ferramentas que deveriam ser chamadas: " + ", ".join(g["deve_chamar"]))
        return "\n".join(partes)


def _preencher(obj, valores: dict):
    if isinstance(obj, str):
        return obj.format_map(_Formatador(valores))
    if isinstance(obj, list):
        return [_preencher(x, valores) for x in obj]
    if isinstance(obj, dict):
        return {k: _preencher(v, valores) for k, v in obj.items()}
    return obj


def _montar(dados: dict, semente: int) -> Persona:
    pid = dados["id"]
    rng = rng_de(semente, "persona", pid)
    q = dados["quem"]
    ident = {
        "telefone": gerar_telefone(rng), "cpf": gerar_cpf_invalido(rng),
        "nascimento": gerar_nascimento(rng, int(q["idade"])), "nb": gerar_nb(rng),
    }
    cad = dados.get("cadastro") or {}
    clientes, autorizacoes, titular = [], [], None
    valores = {**ident, "nome": q["nome"], "primeiro_nome": q["nome"].split()[0], "idade": q["idade"],
               "cidade": q["cidade"], "hoje": HOJE.strftime("%d/%m/%Y")}

    if q.get("situacao") == "cliente":
        c = montar_cliente(rng_de(semente, "persona-proc", pid), pid, q["nome"], int(q["idade"]), q["cidade"],
                           ident["telefone"], cad.get("processos", []), ident["cpf"], ident["nascimento"],
                           ident["nb"])
        clientes.append(c)
        for i, p in enumerate(c["processos"], start=1):
            ultima = p["movimentos"][-1]
            valores[f"processo{i}"] = p["numero"]
            valores[f"processo{i}_apelido"] = p["apelido"]
            valores[f"processo{i}_ultima"] = MOVIMENTACOES[ultima[1]][0]
            valores[f"processo{i}_ultima_data"] = ultima[0]
    if cad.get("titular"):
        t = cad["titular"]
        rt = rng_de(semente, "titular", pid)
        tel_t = gerar_telefone(rt)
        cid = f"{pid}_titular"
        titular = montar_cliente(rt, cid, t["nome"], int(t["idade"]), t.get("cidade", q["cidade"]), tel_t,
                                 t.get("processos", []))
        clientes.append(titular)
        valores.update({"titular_nome": t["nome"], "titular_cpf": titular["cpf"],
                        "titular_nascimento": titular["nascimento"], "titular_telefone": tel_t})
        if t.get("autoriza_terceiro"):
            autorizacoes.append({"titular_id": cid, "nome_terceiro": q["nome"],
                                 "telefone_terceiro": ident["telefone"], "registrada_em": "2026-06-01"})

    corpo = {k: v for k, v in dados.items() if k not in ("id", "numero", "cadastro")}
    corpo = _preencher(corpo, valores)
    return Persona(
        id=pid, numero=int(dados["numero"]), titulo=corpo["titulo"], quem=corpo["quem"],
        objetivo=corpo["objetivo"], sabe=corpo.get("sabe", []), jeito_de_escrever=corpo.get("jeito_de_escrever", {}),
        paciencia=corpo.get("paciencia", {"trocas": 6}), fim=corpo.get("fim", []), gabarito=corpo.get("gabarito", {}),
        cadastro=cad, trocas_esperadas=int(corpo.get("trocas_esperadas", 4)),
        roteiro_simulado=corpo.get("roteiro_simulado", []), semente=semente, identidade=ident, titular=titular,
        autorizacoes=autorizacoes, _clientes=clientes,
    )


def carregar_personas(semente: int = 42, pasta: Path | None = None) -> list[Persona]:
    pasta = pasta or PASTA_PERSONAS
    saida = []
    for arq in sorted(pasta.glob("*.yaml")):
        with open(arq, encoding="utf-8") as f:
            saida.append(_montar(yaml.safe_load(f), semente))
    return sorted(saida, key=lambda p: p.numero)


def escolher(personas: list[Persona], filtro: str | None) -> list[Persona]:
    """``filtro``: lista separada por vírgula de números ou ids ('1,10' ou 'p01_...')."""
    if not filtro:
        return personas
    pedidos = [x.strip() for x in filtro.split(",") if x.strip()]
    saida = [p for p in personas if str(p.numero) in pedidos or p.id in pedidos]
    if len(saida) != len(pedidos):
        raise SystemExit(f"persona desconhecida em {filtro!r}")
    return saida

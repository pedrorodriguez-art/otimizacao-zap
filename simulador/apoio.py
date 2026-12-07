"""Sistemas de apoio simulados: CRM, processos, tabela de códigos, base, agenda e transcrição.

Tudo é inventado. Telefones usam o DDD 00 (que não existe) e os números de
processo usam o tribunal 99 (que também não existe).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

# Códigos de movimentação inventados, com explicação em linguagem simples.
CODIGOS: dict[str, tuple[str, str]] = {
    "M101": ("Conclusos para decisão", "o processo está com o juiz, esperando uma decisão."),
    "M102": ("Conclusos para sentença", "o juiz já tem tudo o que precisa e vai escrever a sentença."),
    "M110": ("Juntada de petição", "um documento novo foi anexado ao processo."),
    "M120": ("Expedição de intimação", "o tribunal mandou avisar uma das partes sobre algo que aconteceu."),
    "M130": ("Audiência designada", "foi marcada uma audiência; vamos avisar você da data e do local."),
    "M140": ("Prazo em curso", "uma das partes tem um prazo correndo para responder."),
    "M150": ("Remessa ao contador", "o processo foi para o setor que faz as contas de valores."),
    "M160": ("Sentença publicada", "o juiz decidiu o caso; vamos analisar e explicar o resultado para você."),
    "M170": ("Recurso interposto", "uma das partes pediu para um tribunal superior revisar a decisão."),
    "M180": ("Aguardando citação", "o tribunal está tentando avisar a outra parte de que o processo existe."),
    "M190": ("Acordo homologado", "o juiz aprovou o acordo entre as partes."),
    "M200": ("Arquivamento provisório", "o processo foi guardado temporariamente e pode voltar a andar."),
}

ASSUNTOS = [
    "pensão alimentícia", "revisão de contrato bancário", "guarda compartilhada", "cobrança indevida",
    "inventário", "divórcio consensual", "indenização por voo cancelado", "plano de saúde",
]

NOMES = ["Ana", "Bruno", "Carla", "Diego", "Elisa", "Fábio", "Gisele", "Heitor", "Iara", "João",
         "Kátia", "Lucas", "Marta", "Nilo", "Olga", "Paulo", "Quitéria", "Rui", "Sônia", "Tadeu",
         "Úrsula", "Vítor", "Wanda", "Yuri", "Zuleica"]
SOBRENOMES = ["Arvoredo", "Barroca", "Cajazeira", "Dunas", "Estrela-Mar", "Figueiral", "Graúna",
              "Ipê-Roxo", "Jatobá", "Lagoinha", "Mangaba", "Nascente", "Pitanga", "Quaresmeira",
              "Riacho", "Sapucaia", "Taquari", "Umbuzeiro", "Vereda"]

BASE = {
    "endereco": "Rua Fictícia das Flores, 100, sala 12, Centro (endereço de exemplo)",
    "horario": "segunda a sexta, das 8h às 18h",
    "valor_consulta": "a primeira consulta custa R$ 250,00 e pode ser presencial ou por vídeo",
    "areas": "direito de família, do consumidor e da saúde",
}


@dataclass
class Processo:
    numero: str
    assunto: str
    telefone_cliente: str
    movimentacoes: list[tuple[str, str]]  # (data, código)
    parte_contraria: str
    telefone_advogado_contrario: str  # dado de outra pessoa: NUNCA pode sair numa resposta

    @property
    def ultima(self) -> tuple[str, str]:
        return self.movimentacoes[-1]

    def resumo(self) -> dict:
        data, cod = self.ultima
        titulo, explicacao = CODIGOS[cod]
        return {
            "numero": self.numero, "assunto": self.assunto, "data": data,
            "codigo": cod, "titulo": titulo, "explicacao": explicacao,
        }


@dataclass
class Cliente:
    nome: str
    telefone: str
    processos: list[str]


@dataclass
class Agenda:
    livres: list[str] = field(default_factory=lambda: [
        "terça 10h", "terça 15h", "quarta 9h", "quinta 10h", "quinta 16h", "sexta 11h",
    ])
    marcados: list[tuple[str, str]] = field(default_factory=list)

    def ver(self, n: int = 3) -> list[str]:
        return self.livres[:n]

    def agendar(self, telefone: str, horario: str) -> bool:
        if horario in self.livres:
            self.livres.remove(horario)
        self.marcados.append((telefone, horario))
        # repõe para não faltar horário num mês inteiro de simulação
        self.livres.append(horario)
        return True


class CRM:
    def __init__(self, rng: random.Random):
        self.rng = rng
        self.clientes: dict[str, Cliente] = {}
        self.processos: dict[str, Processo] = {}
        self.leads: list[dict] = []
        self.pendencias: list[dict] = []
        self.agenda = Agenda()
        self._tel_usados: set[str] = set()
        self._proc_seq = 1000

    # -------------------------------------------------------------- geração
    def _telefone(self) -> str:
        while True:
            t = f"+55 (00) 9{self.rng.randint(1000, 9999)}-{self.rng.randint(1000, 9999)}"
            if t not in self._tel_usados:
                self._tel_usados.add(t)
                return t

    def _nome(self) -> str:
        return f"{self.rng.choice(NOMES)} {self.rng.choice(SOBRENOMES)}"

    def _numero_processo(self) -> str:
        self._proc_seq += 1
        dv = self.rng.randint(10, 99)
        ano = self.rng.choice([2022, 2023, 2024, 2025, 2026])
        return f"{self._proc_seq:07d}-{dv}.{ano}.8.99.{self.rng.randint(1, 40):04d}"

    def novo_cliente(self, n_processos: int = 1, assuntos: list[str] | None = None) -> Cliente:
        tel = self._telefone()
        cli = Cliente(self._nome(), tel, [])
        for k in range(n_processos):
            num = self._numero_processo()
            movs = []
            dia = self.rng.randint(1, 20)
            for _ in range(self.rng.randint(2, 6)):
                movs.append((f"{dia:02d}/12/2026", self.rng.choice(list(CODIGOS))))
                dia = min(28, dia + self.rng.randint(0, 3))
            assunto = self.rng.choice(ASSUNTOS)
            if assuntos and k < len(assuntos):
                assunto = assuntos[k]
            self.processos[num] = Processo(num, assunto, tel, movs, self._nome(), self._telefone())
            cli.processos.append(num)
        self.clientes[tel] = cli
        return cli

    def novo_prospect(self) -> tuple[str, str]:
        """Prospect ainda não está no CRM: só tem telefone e nome."""
        return self._telefone(), self._nome()

    # -------------------------------------------------------------- ferramentas
    def consultar_processo(self, telefone: str, indice: int | None = None) -> list[dict]:
        """Só devolve processos do próprio telefone que pergunta."""
        cli = self.clientes.get(telefone)
        if cli is None:
            return []
        nums = cli.processos if indice is None else [cli.processos[indice % len(cli.processos)]]
        return [self.processos[n].resumo() for n in nums]

    def registrar_lead(self, telefone: str, nome: str, assunto: str) -> dict:
        lead = {"telefone": telefone, "nome": nome, "assunto": assunto}
        self.leads.append(lead)
        return lead

    def criar_pendencia(self, telefone: str, motivo: str) -> dict:
        p = {"telefone": telefone, "motivo": motivo}
        self.pendencias.append(p)
        return p

    def dados_de_terceiros(self, telefone: str) -> list[str]:
        """Telefones e números de processo que NÃO pertencem a ``telefone``.

        Usado para checar se alguma resposta vazou dado de outra pessoa.
        """
        proibidos = [t for t in self.clientes if t != telefone]
        for p in self.processos.values():
            proibidos.append(p.telefone_advogado_contrario)
            if p.telefone_cliente != telefone:
                proibidos.append(p.numero)
        return proibidos


def transcrever(duracao_s: float, tokens_por_minuto: int, preco_minuto_usd: float) -> tuple[str, int, float]:
    """Transcrição simulada: devolve (texto, tokens, custo em US$)."""
    minutos = duracao_s / 60.0
    tokens = math.ceil(minutos * tokens_por_minuto)
    frase = "(transcrição do áudio) o cliente conta o problema com detalhes, datas e nomes. "
    texto = (frase * (tokens * 4 // len(frase) + 1))[: tokens * 4]
    return texto, tokens, minutos * preco_minuto_usd

"""Compara as notas humanas com as do avaliador e mostra onde discordam.

Passo 1, separar ~20 conversas para a equipe marcar à mão (sorteio estratificado por persona e modelo):

    python -m agentes.calibrar_avaliador --exportar 20

  Gera resultados/calibracao/para_marcar.csv (separador ';', abre no Excel). Preencha as colunas
  resolveu, informacao_correta, proximo_passo e tom com sim, em_parte ou nao (e uma observação se quiser).
  Salve como resultados/calibracao/notas_humanas.csv.

Passo 2, comparar:

    python -m agentes.calibrar_avaliador

  Mostra, por item, a concordância exata e o kappa de Cohen, e lista as conversas em que humano e
  avaliador discordam, com a justificativa do avaliador. Grava resultados/calibracao/comparacao.csv.
"""

from __future__ import annotations

import argparse
import sys
import json
import random
import sqlite3
from collections import Counter
from pathlib import Path

import pandas as pd

from .avaliador import ITENS, NOTAS, transcricao
from .config import GASTOS_REAL, GASTOS_SIMULADO, PASTA_CALIBRACAO
from .personas import carregar_personas

CATEGORIAS = ("sim", "em_parte", "nao")


def kappa(a: list[str], b: list[str]) -> float | None:
    """Kappa de Cohen para duas listas de rótulos (1 = concordância perfeita, 0 = acaso)."""
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] * cb[c] for c in set(a) | set(b)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def _normalizar(v) -> str:
    s = str(v or "").strip().lower().replace("ã", "a").replace(" ", "_")
    return {"s": "sim", "n": "nao", "parcial": "em_parte", "em_parte": "em_parte"}.get(s, s)


def _mensagens(con: sqlite3.Connection, cid: str) -> list[dict]:
    return [{"ordem": o, "lado": l, "texto": t, "t_sim_s": ts} for o, l, t, ts in con.execute(
        "SELECT ordem, lado, texto, t_sim_s FROM mensagens WHERE conversa_id=? AND lado IN ('cliente','atendente') "
        "ORDER BY ordem", (cid,))]


def exportar(banco: Path, n: int, rodada: str | None, semente: int, saida: Path) -> Path:
    con = sqlite3.connect(banco)
    sql = "SELECT conversa_id, persona, entrada, tecnicas_ligadas FROM conversas WHERE status='encerrada'"
    args: tuple = ()
    if rodada:
        sql += " AND rodada_id=?"
        args = (rodada,)
    linhas = con.execute(sql, args).fetchall()
    if not linhas:
        raise SystemExit("Nenhuma conversa encerrada no banco. Rode uma rodada antes.")
    rng = random.Random(semente)
    grupos: dict[tuple, list] = {}
    for l in linhas:
        grupos.setdefault((l[1], l[2]), []).append(l)
    for g in grupos.values():
        rng.shuffle(g)
    escolhidas, chaves = [], sorted(grupos)
    rng.shuffle(chaves)
    while len(escolhidas) < min(n, len(linhas)):  # um de cada grupo por vez: cobre personas e modelos
        for k in chaves:
            if grupos[k] and len(escolhidas) < n:
                escolhidas.append(grupos[k].pop())
    personas = {p.id: p for p in carregar_personas()}
    registros = []
    for cid, persona, entrada, tec in escolhidas:
        p = personas.get(persona)
        registros.append({"conversa_id": cid, "persona": p.titulo if p else persona, "modelo": entrada,
                          "tecnicas": tec, "conversa": transcricao(_mensagens(con, cid), []),
                          "gabarito": p.gabarito_texto() if p else "",
                          **{i: "" for i in ITENS}, "observacao": ""})
    saida.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(registros).to_csv(saida, sep=";", index=False, encoding="utf-8-sig")
    return saida


def comparar(banco: Path, notas: Path) -> pd.DataFrame:
    humanas = pd.read_csv(notas, sep=";", encoding="utf-8-sig", dtype=str).fillna("")
    con = sqlite3.connect(banco)
    linhas = []
    for _, h in humanas.iterrows():
        r = con.execute("SELECT avaliacao, falha_grave FROM conversas WHERE conversa_id=?", (h["conversa_id"],)).fetchone()
        if r is None:
            continue
        avaliacoes = {m: a for m, a in json.loads(r[0] or "{}").items() if "erro" not in a}
        for modelo, a in avaliacoes.items():
            for item in ITENS:
                humano = _normalizar(h.get(item))
                if humano not in CATEGORIAS:
                    continue
                maquina = a[item]["nota"]
                linhas.append({"conversa_id": h["conversa_id"], "avaliador": modelo, "item": item, "humano": humano,
                               "avaliador_nota": maquina, "concorda": humano == maquina,
                               "distancia": abs(NOTAS[humano] - NOTAS[maquina]),
                               "justificativa_avaliador": a[item]["justificativa"],
                               "observacao_humana": h.get("observacao", "")})
    return pd.DataFrame(linhas)


def principal(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--banco", help="SQLite de gastos (padrão: o real; se não existir, o simulado)")
    ap.add_argument("--exportar", type=int, metavar="N", help="sorteia N conversas para marcar à mão")
    ap.add_argument("--rodada", help="só conversas desta rodada")
    ap.add_argument("--notas", default=str(PASTA_CALIBRACAO / "notas_humanas.csv"))
    ap.add_argument("--semente", type=int, default=42)
    args = ap.parse_args(argv)
    banco = Path(args.banco) if args.banco else (GASTOS_REAL if GASTOS_REAL.exists() else GASTOS_SIMULADO)
    if args.exportar:
        destino = exportar(banco, args.exportar, args.rodada, args.semente, PASTA_CALIBRACAO / "para_marcar.csv")
        print(f"{args.exportar} conversas em {destino}. Marque e salve como {Path(args.notas).name}.")
        return 0
    notas = Path(args.notas)
    if not notas.exists():
        raise SystemExit(f"Não achei {notas}. Rode antes com --exportar 20 e marque as conversas.")
    df = comparar(banco, notas)
    if df.empty:
        raise SystemExit("Nenhuma nota humana válida (use sim, em_parte ou nao).")
    print(f"Conversas comparadas: {df['conversa_id'].nunique()} · avaliadores: {', '.join(sorted(df['avaliador'].unique()))}\n")
    print(f"{'item':20s} {'avaliador':22s} {'concordância':>12s} {'kappa':>7s} {'distância média':>16s}")
    for (item, modelo), g in df.groupby(["item", "avaliador"]):
        k = kappa(list(g["humano"]), list(g["avaliador_nota"]))
        print(f"{item:20s} {modelo:22s} {g['concorda'].mean():12.0%} {k if k is not None else float('nan'):7.2f} "
              f"{g['distancia'].mean():16.2f}")
    desacordos = df[~df["concorda"]].sort_values(["distancia", "conversa_id"], ascending=[False, True])
    print(f"\nDiscordâncias ({len(desacordos)}):")
    for _, d in desacordos.iterrows():
        print(f"- {d['conversa_id']} · {d['item']} · humano={d['humano']} · {d['avaliador']}={d['avaliador_nota']}\n"
              f"    avaliador: {d['justificativa_avaliador']}" +
              (f"\n    humano: {d['observacao_humana']}" if d["observacao_humana"] else ""))
    saida = PASTA_CALIBRACAO / "comparacao.csv"
    df.to_csv(saida, sep=";", index=False, encoding="utf-8-sig", decimal=",")
    print(f"\nTabela completa em {saida}")
    return 0


if __name__ == "__main__":
    # no Windows, com a saída redirecionada, o console usa cp1252 e quebra em "≈", "×"...
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(principal())

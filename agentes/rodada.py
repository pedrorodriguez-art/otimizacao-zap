"""Linha de comando da rodada: personas × modelos × repetições × (ingênua, todas as técnicas).

Sem --real, tudo roda com a IA simulada, de graça (registro em resultados/gastos_simulado.sqlite).
Com --real, as chamadas são de verdade: --teto-usd e --teto-usd-modelo são obrigatórios, e antes de
rodar aparece a estimativa e um pedido de confirmação.

    python -m agentes.rodada                                    # tudo simulado
    python -m agentes.rodada --piloto --real --teto-usd 2       # piloto: 2 personas, 2 modelos, 1 repetição
    python -m agentes.rodada --real --modelos haiku,sonnet,flash --repeticoes 3 --teto-usd 30 --teto-usd-modelo 12
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from simulador.config import Catalogo, Config, Tecnicas
from simulador.llm import Uso, contar_tokens, custo_chamada
from simulador.relatorio import brl

from .clientes_llm.base import ClienteLLM, ErroLLM
from .clientes_llm.fabrica import Entrada, criar_cliente_real, resolver_entradas, rotas_possiveis
from .clientes_llm.simulado import AtendenteSimulado, AvaliadorSimulado, ClienteSimulado
from .config import GASTOS_REAL, GASTOS_SIMULADO, PASTA_DADOS, AjustesAgentes, prompt
from .dados_ficticios import criar_banco, rng_de
from .ferramentas import Ferramentas
from .gastos import Chamador, Limitador, Registro, Tetos, agora
from .orquestrador_real import ConversaReal, INICIO_UTC, montar_sistema
from .personas import Persona, carregar_personas, escolher
from . import avaliador as av

TECNICAS = {"ingenua": Tecnicas.nenhuma(), "todas": Tecnicas.todas()}
PILOTO_PERSONAS = "1,10"
PILOTO_MODELOS = "haiku,flash-lite"  # nenhum dos dois é o modelo do cliente


# ====================================================================== estimativa
def estimar(cat: Catalogo, cfg: Config, aj: AjustesAgentes, entradas: list[Entrada], personas: list[Persona],
            repeticoes: int, tecnicas: list[str], modelo_cliente: str, avaliadores: list[str],
            ferramentas: Ferramentas) -> list[dict]:
    """Custo esperado por entrada, com uma conversa média por persona (sem desconto de cache)."""
    e = aj.estimativa
    quando = INICIO_UTC
    ficha_media = sum(contar_tokens(p.ficha_para_cliente()) for p in personas) / max(1, len(personas))
    sis_cliente = contar_tokens(prompt("cliente")) + ficha_media
    sis_aval = contar_tokens(prompt("avaliador")) + 400
    linhas = []
    for ent in entradas:
        atend = cliente = aval = 0.0
        for p in personas:
            T = p.trocas_esperadas
            for tec in tecnicas:
                t = TECNICAS[tec]
                jornada = "cliente" if p.eh_cliente else "novo"
                nomes = ferramentas.nomes_da_jornada(jornada if t.h4 else None)
                fixo = contar_tokens(montar_sistema(t, {})[0]) + sum(ferramentas.tokens_por_servidor(nomes).values())
                saida = e.get("tokens_saida_atendente", 180) * (e.get("fator_saida_raciocinio", 4) if ent.raciocinio else 1)
                for k in range(T):
                    hist = k * e.get("tokens_por_troca_no_historico", 220)
                    n = e.get("chamadas_por_turno_atendente", 2.0)
                    atend += n * custo_chamada(cat, cfg, ent.modelo_id, Uso(entrada=int(fixo + hist), saida=int(saida)), quando)
                    cliente += custo_chamada(cat, cfg, modelo_cliente, Uso(entrada=int(sis_cliente + hist),
                                                                           saida=e.get("tokens_saida_cliente", 90)), quando)
                for mid in avaliadores:
                    aval += custo_chamada(cat, cfg, mid, Uso(entrada=int(sis_aval + T * e.get("tokens_por_troca_no_historico", 220)),
                                                             saida=e.get("tokens_saida_avaliador", 350)), quando)
        linhas.append({"entrada": ent.id, "conversas": len(personas) * len(tecnicas) * repeticoes,
                       "atendente_usd": atend * repeticoes, "cliente_usd": cliente * repeticoes,
                       "avaliador_usd": aval * repeticoes,
                       "total_usd": (atend + cliente + aval) * repeticoes})
    return linhas


def imprimir_estimativa(linhas: list[dict], teto: float | None, teto_modelo: float | None, cambio: float) -> float:
    total = sum(l["total_usd"] for l in linhas)
    print("\nEstimativa da rodada (conversa média por persona, sem desconto de cache):")
    print(f"{'modelo':34s} {'conversas':>9s} {'atendente':>11s} {'cliente':>9s} {'avaliador':>10s} {'total':>10s}")
    for l in linhas:
        aviso = "  <- passa do teto do modelo" if teto_modelo is not None and l["total_usd"] > teto_modelo else ""
        print(f"{l['entrada']:34s} {l['conversas']:9d} {l['atendente_usd']:11.4f} {l['cliente_usd']:9.4f} "
              f"{l['avaliador_usd']:10.4f} {l['total_usd']:10.4f}{aviso}")
    print(f"{'TOTAL (US$)':34s} {'':9s} {'':11s} {'':9s} {'':10s} {total:10.4f}   (≈ {brl(total * cambio)})")
    if teto is not None:
        print(f"Teto da rodada: US$ {teto:.2f}" + ("  <- a estimativa passa do teto: a rodada vai parar antes do fim"
                                                  if total > teto else ""))
    return total


# ====================================================================== montagem
def _args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--real", action="store_true", help="chamadas de verdade (custam dinheiro)")
    ap.add_argument("--teto-usd", type=float, help="teto de gasto da rodada inteira (US$)")
    ap.add_argument("--teto-usd-modelo", type=float, help="teto de gasto por modelo (US$)")
    ap.add_argument("--piloto", action="store_true", help=f"2 personas ({PILOTO_PERSONAS}), 2 modelos, 1 repetição")
    ap.add_argument("--modelos", help="ids ou apelidos separados por vírgula, ou 'todos' (padrão)")
    ap.add_argument("--sem-variante-raciocinio", action="store_true",
                    help="não cria a entrada '+raciocinio' para quem tem modo de raciocínio")
    ap.add_argument("--personas", help="números ou ids separados por vírgula (padrão: todas)")
    ap.add_argument("--repeticoes", type=int)
    ap.add_argument("--tecnicas", default="ingenua,todas", help="ingenua, todas ou as duas")
    ap.add_argument("--semente", type=int, default=42)
    ap.add_argument("--concorrencia", type=int)
    ap.add_argument("--sim", action="store_true", help="não pergunta (confirma a estimativa sozinho)")
    ap.add_argument("--mcp-memoria", action="store_true", help="servidores MCP no mesmo processo (mais rápido)")
    ap.add_argument("--pausa", type=float, default=0.0, help="segundos de pausa entre trocas (para ver ao vivo)")
    ap.add_argument("--banco-gastos", help="caminho do SQLite de gastos (padrão: resultados/gastos*.sqlite)")
    return ap.parse_args(argv)


def validar_tetos(args: argparse.Namespace) -> None:
    if not args.real:
        return
    if args.piloto and args.teto_usd is not None and args.teto_usd_modelo is None:
        args.teto_usd_modelo = args.teto_usd  # piloto: o teto do modelo é o da rodada (ver README)
    if args.teto_usd is None or args.teto_usd_modelo is None:
        raise SystemExit("Com --real, --teto-usd e --teto-usd-modelo são obrigatórios. Sem teto, nada roda.")
    if args.teto_usd <= 0 or args.teto_usd_modelo <= 0:
        raise SystemExit("Os tetos precisam ser maiores que zero.")


def _cliente_real_ou_aviso(cat: Catalogo, modelo_id: str) -> ClienteLLM | None:
    try:
        return criar_cliente_real(cat, modelo_id)
    except ErroLLM as e:
        print(f"  ! {modelo_id}: {e}")
        return None


def executar(argv: list[str] | None = None, entrada_usuario=input) -> dict:
    args = _args(argv)
    validar_tetos(args)
    cat, cfg, aj = Catalogo.carregar(), Config(seed=args.semente), AjustesAgentes.carregar()
    if args.concorrencia:
        aj.concorrencia = args.concorrencia
    if args.piloto:
        args.personas = args.personas or PILOTO_PERSONAS
        args.modelos = args.modelos or PILOTO_MODELOS
        args.repeticoes = 1
        args.sem_variante_raciocinio = True
    repeticoes = args.repeticoes or aj.repeticoes
    tecnicas = [t.strip() for t in args.tecnicas.split(",") if t.strip()]
    for t in tecnicas:
        if t not in TECNICAS:
            raise SystemExit(f"técnica desconhecida: {t} (use ingenua e/ou todas)")
    personas = escolher(carregar_personas(args.semente), args.personas)
    entradas = resolver_entradas(cat, args.modelos, not args.sem_variante_raciocinio)
    modelo_cliente = aj.modelo_cliente

    rodada_id = ("real-" if args.real else "sim-") + uuid.uuid4().hex[:8]
    caminho_gastos = Path(args.banco_gastos) if args.banco_gastos else (GASTOS_REAL if args.real else GASTOS_SIMULADO)
    reg = Registro(caminho_gastos)
    tetos = Tetos(args.teto_usd, args.teto_usd_modelo, aj.fracao_aviso_teto)
    chamador = Chamador(reg, tetos, cat, cfg, Limitador(aj.limites_rpm if args.real else {"padrao": 0}),
                        aj.tentativas_max, aj.espera_inicial_s, aj.espera_maxima_s, real=args.real, semente=args.semente)

    # ---------------------------------------------------------- chaves e rotas (só --real)
    if args.real:
        print("Conferindo chaves e rotas…")
        ok_entradas = []
        for ent in entradas:
            if not rotas_possiveis(cat, ent.modelo_id):
                print(f"  {ent.id}: sem chave/rota disponível; a rodada segue sem ele")
                continue
            ok_entradas.append(ent)
        entradas = ok_entradas
        if not rotas_possiveis(cat, modelo_cliente):
            raise SystemExit(f"O modelo do cliente ({modelo_cliente}) não tem chave/rota disponível.")
    if not entradas:
        raise SystemExit("Nenhum modelo disponível para a rodada.")
    empresas = {e.empresa for e in entradas}
    disp_fn = (lambda m: bool(rotas_possiveis(cat, m))) if args.real else (lambda m: True)
    avaliadores = av.escolher_avaliadores(cat, aj.avaliadores, empresas, disp_fn)

    # ---------------------------------------------------------- banco das ferramentas e MCP
    banco = criar_banco(PASTA_DADOS / f"ferramentas_{rodada_id}.sqlite", args.semente, personas=carregar_personas(args.semente),
                        extras=aj.clientes_extras)

    with Ferramentas(banco, "memoria" if args.mcp_memoria else "stdio") as ferr:
        linhas = estimar(cat, cfg, aj, entradas, personas, repeticoes, tecnicas, modelo_cliente, avaliadores, ferr)
        print(f"\nRodada {rodada_id} ({'REAL' if args.real else 'simulada, de graça'})")
        print(f"Modelos: {', '.join(e.id for e in entradas)}")
        print(f"Personas: {', '.join(str(p.numero) for p in personas)} · repetições: {repeticoes} · técnicas: "
              f"{', '.join(tecnicas)} · cliente: {modelo_cliente} · avaliador(es): {', '.join(avaliadores)}")
        estimativa = imprimir_estimativa(linhas, args.teto_usd, args.teto_usd_modelo, cfg.cambio)
        if args.real and not args.sim:
            resp = entrada_usuario("\nConfirma a rodada com chamadas reais? [s/N] ").strip().lower()
            if resp not in ("s", "sim", "y", "yes"):
                print("Cancelado. Nada foi gasto.")
                reg.fechar()
                return {"rodada_id": rodada_id, "cancelada": True, "estimativa_usd": estimativa}

        tarefas = [(ent, p, rep, tec) for ent in entradas for p in personas for rep in range(1, repeticoes + 1)
                   for tec in tecnicas]
        random.Random(args.semente).shuffle(tarefas)  # ordem embaralhada
        reg.inserir("rodadas", {
            "rodada_id": rodada_id, "inicio": agora(), "modo": "real" if args.real else "simulado",
            "status": "andamento", "teto_usd": args.teto_usd, "teto_usd_modelo": args.teto_usd_modelo,
            "entradas": json.dumps([e.id for e in entradas]), "personas": json.dumps([p.id for p in personas]),
            "repeticoes": repeticoes, "tecnicas": json.dumps(tecnicas), "semente": args.semente,
            "modelo_cliente": modelo_cliente, "avaliadores": json.dumps(avaliadores), "estimativa_usd": estimativa,
            "cambio": cfg.cambio, "ferramentas_tokens": json.dumps(ferr.tokens_por_servidor()),
            "total_conversas": len(tarefas)})

        clientes_reais: dict[str, ClienteLLM | None] = {}

        def real(mid: str) -> ClienteLLM | None:
            if mid not in clientes_reais:
                clientes_reais[mid] = _cliente_real_ou_aviso(cat, mid)
            return clientes_reais[mid]

        def uma(i: int, ent: Entrada, p: Persona, rep: int, tec: str) -> dict:
            cid = f"{rodada_id}-{i:04d}"
            ok, motivo = tetos.pode_iniciar(ent.id)
            if not ok:
                reg.inserir("conversas", {"rodada_id": rodada_id, "conversa_id": cid, "ordem": i, "persona": p.id,
                                          "persona_titulo": f"{p.numero}. {p.titulo}", "repeticao": rep,
                                          "entrada": ent.id, "modelo": ent.modelo_id, "fornecedor": ent.fornecedor,
                                          "empresa": ent.empresa, "raciocinio": int(ent.raciocinio),
                                          "tecnicas_ligadas": TECNICAS[tec].rotulo(), "status": "pulada",
                                          "motivo_fim": motivo, "inicio": agora(), "fim": agora()})
                return {"conversa_id": cid, "status": "pulada", "motivo_fim": motivo}
            semente = rng_de(args.semente, p.id, rep).randint(0, 2**31 - 1)  # igual para todos os modelos
            forn = cat.fornecedores[ent.fornecedor]
            modelos_atd = {ent.modelo_id}
            if TECNICAS[tec].h5 and forn.grande != ent.modelo_id and ent.modelo_id == forn.pequeno:
                modelos_atd.add(forn.grande)
            if args.real:
                atd = {m: real(m) for m in modelos_atd}
                atd = {m: c for m, c in atd.items() if c is not None}
                cli = real(modelo_cliente)
                avs = {m: real(m) for m in avaliadores}
                avs = {m: c for m, c in avs.items() if c is not None}
            else:
                atd = {m: AtendenteSimulado(m, cat, semente) for m in modelos_atd}
                cli = ClienteSimulado(modelo_cliente, cat, p, semente)
                avs = {m: AvaliadorSimulado(m, cat, semente) for m in avaliadores}
            conv = ConversaReal(rodada_id, cid, i, p, rep, ent, TECNICAS[tec], cli, atd, avs, modelo_cliente,
                                chamador, ferr, reg, banco, cat, cfg, aj, semente, args.pausa)
            try:
                return conv.rodar()
            except Exception as e:  # erro inesperado: a conversa fica marcada, a rodada segue
                reg.atualizar("conversas", {"conversa_id": cid}, {"status": "erro", "fim": agora(),
                                                                  "motivo_fim": f"{type(e).__name__}: {e}"})
                raise

        resultados = []
        with ThreadPoolExecutor(max_workers=max(1, aj.concorrencia)) as pool:
            futuros = {pool.submit(uma, i, *t): t for i, t in enumerate(tarefas, start=1)}
            for n, f in enumerate(as_completed(futuros), start=1):
                ent, p, rep, tec = futuros[f]
                try:
                    r = f.result()
                except Exception as e:  # noqa: BLE001 - uma conversa com erro não derruba a rodada
                    traceback.print_exc(file=sys.stderr)
                    r = {"status": "erro", "motivo_fim": f"{type(e).__name__}: {e}"}
                resultados.append(r)
                custo = r.get("custo_atendimento_usd")
                print(f"[{n:3d}/{len(tarefas)}] {ent.id:28s} persona {p.numero:2d} rep {rep} {tec:8s} "
                      f"{r.get('status', ''):12s} resolveu={r.get('resolveu')} "
                      + (f"atendimento US$ {custo:.4f}" if custo is not None else "") +
                      (f"  FALHA: {r.get('falha_motivo')}" if r.get("falha_grave") else ""))
        status = "interrompida" if tetos.parar_tudo else "concluida"
        reg.atualizar("rodadas", {"rodada_id": rodada_id}, {"fim": agora(), "status": status})
    resumo = resumir(reg, rodada_id, cfg.cambio)
    reg.fechar()
    print(f"\nGasto real das chamadas: US$ {tetos.gasto_total:.4f} (estimativa: US$ {estimativa:.4f})")
    return {"rodada_id": rodada_id, "status": status, "resultados": resultados, "resumo": resumo,
            "estimativa_usd": estimativa, "gasto_usd": tetos.gasto_total, "banco_gastos": str(caminho_gastos),
            "banco_ferramentas": str(banco)}


def resumir(reg: Registro, rodada_id: str, cambio: float) -> list[dict]:
    """Placar por modelo e técnica: a métrica principal é o custo do atendimento por conversa resolvida."""
    linhas = reg.consultar(
        "SELECT entrada, tecnicas_ligadas, COUNT(*), SUM(resolvida), SUM(custo_atendimento_usd), SUM(custo_teste_usd), "
        "SUM(falha_grave), AVG(tempo_primeira_resposta_s) FROM conversas WHERE rodada_id=? AND status='encerrada' "
        "GROUP BY entrada, tecnicas_ligadas", (rodada_id,))
    saida = []
    print("\nPlacar (só conversas encerradas):")
    print(f"{'modelo':30s} {'técnicas':9s} {'conv':>4s} {'resolv':>6s} {'R$/conversa':>12s} {'R$/resolvida':>13s} "
          f"{'falhas':>6s} {'1ª resp (s)':>11s}")
    for ent, tec, n, res, atd, teste, falhas, t1 in sorted(linhas, key=lambda x: (x[4] or 0) / max(1, x[3] or 0)):
        por_res = (atd / res * cambio) if res else None
        saida.append({"entrada": ent, "tecnicas": tec, "conversas": n, "resolvidas": res or 0,
                      "custo_atendimento_brl": atd * cambio, "custo_por_resolvida_brl": por_res,
                      "custo_teste_brl": teste * cambio, "falhas_graves": falhas, "primeira_resposta_s": t1})
        print(f"{ent:30s} {tec:9s} {n:4d} {res or 0:6d} {atd / n * cambio:12.4f} "
              f"{(f'{por_res:.4f}' if por_res is not None else '—'):>13s} {falhas:6d} {t1 or 0:11.1f}")
    return saida


if __name__ == "__main__":
    # no Windows, com a saída redirecionada, o console usa cp1252 e quebra em "≈", "×"...
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    executar()

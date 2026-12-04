"""Orquestração: extrair -> transformar/validar -> carregar -> IA -> relatório.

Uso:
    python -m radar run --dias 30            # janela fechada dos últimos 30 dias
    python -m radar run --incremental        # da última execução com sucesso até hoje
    python -m radar transformar data/raw/<pasta>   # reprocessa JSON bruto sem chamar a API
    python -m radar ia --amostra 10          # mede custo da IA em 10 proposições e projeta o total
    python -m radar relatorio                # gera o relatório semanal
"""

from __future__ import annotations

import argparse
import logging
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

from radar import ai, config, extract, load, transform
from radar.api import ler_json

log = logging.getLogger("radar")


def transformar_e_carregar(pasta: Path, execucao_id: int | None = None) -> dict:
    janela = ler_json(pasta / "_janela.json")
    inicio, fim = date.fromisoformat(janela["inicio"]), date.fromisoformat(janela["fim"])

    def raw(nome: str) -> list:
        arq = pasta / f"{nome}.json"
        return ler_json(arq) if arq.exists() else []

    q = transform.Qualidade()
    votacoes_raw = raw("votacoes")
    detalhes = raw("proposicoes_detalhes")

    df_partidos = transform.partidos(raw("partidos"), q)
    df_deputados = transform.deputados(raw("deputados"), q, votacoes_raw)
    df_deputados.loc[~df_deputados["id_partido"].isin(df_partidos["id"]), "id_partido"] = None
    df_props = transform.proposicoes(raw("proposicoes"), detalhes, q, inicio, fim)
    ids_dep = set(df_deputados["id"])
    df_autores = transform.autores(detalhes, ids_dep, q)
    df_temas_of = transform.temas_oficiais(detalhes, q)

    load.criar_schema()
    cont = {
        "partidos": load.upsert(df_partidos, "partidos", ["id"]),
        "deputados": load.upsert(df_deputados, "deputados", ["id"]),
        "proposicoes": load.upsert(df_props, "proposicoes", ["id"]),
    }
    ids_props = load.ids_existentes("proposicoes")
    ids_detalhados = [d["id"] for d in detalhes if d["id"] in ids_props]
    df_autores = df_autores[df_autores["id_proposicao"].isin(ids_props)]
    df_temas_of = df_temas_of[df_temas_of["id_proposicao"].isin(ids_props)]
    cont["proposicao_autores"] = load.substituir_filhos(
        df_autores, "proposicao_autores", "id_proposicao", ids_detalhados, ["id_proposicao", "ordem", "nome_autor"])
    cont["proposicao_temas_oficiais"] = load.substituir_filhos(
        df_temas_of, "proposicao_temas_oficiais", "id_proposicao", ids_detalhados, ["id_proposicao", "cod_tema"])

    df_vot, df_votos = transform.votacoes(votacoes_raw, ids_props, q, inicio, fim)
    df_votos = df_votos[df_votos["id_deputado"].isin(ids_dep)]
    cont["votacoes"] = load.upsert(df_vot, "votacoes", ["id"])
    cont["votos"] = load.upsert(df_votos, "votos", ["id_votacao", "id_deputado"])

    despesas_raw = raw("despesas")
    if despesas_raw:
        cont["despesas"] = load.upsert(transform.despesas(despesas_raw, ids_dep, q), "despesas", ["chave"])

    if execucao_id:
        load.registrar_rejeicoes(execucao_id, q.rejeicoes)
    cont["rejeicoes"] = sum(r["quantidade"] for r in q.rejeicoes)
    for r in q.rejeicoes:
        log.info("qualidade %-26s %-35s %5s", r["tabela"], r["regra"], r["quantidade"])
    return cont


def executar(inicio: date, fim: date, com_despesas: bool = True, com_ia: bool = True,
             limite_ia: int | None = None) -> dict:
    pasta = config.DIR_RAW / f"{datetime.now():%Y%m%d-%H%M%S}_{inicio}_{fim}"
    load.criar_schema()
    execucao_id = load.registrar_execucao_inicio(inicio, fim, str(pasta.relative_to(config.RAIZ)))
    log.info("Execução %s | janela %s a %s | raw em %s", execucao_id, inicio, fim, pasta)
    contagens: dict = {}
    try:
        contagens["extracao"] = extract.extrair_tudo(inicio, fim, pasta, com_despesas)
        contagens["carga"] = transformar_e_carregar(pasta, execucao_id)
        if com_ia:
            if config.OPENAI_API_KEY:
                contagens["ia"] = ai.rodar(limite_ia)
            else:
                log.warning("OPENAI_API_KEY ausente: etapa de IA pulada.")
                contagens["ia"] = "pulada: sem OPENAI_API_KEY"
        from radar import report
        contagens["relatorio"] = str(report.gerar_relatorio_semanal())
        load.registrar_execucao_fim(execucao_id, "sucesso", contagens)
    except Exception as erro:
        load.registrar_execucao_fim(execucao_id, "erro", contagens, traceback.format_exc()[-4000:])
        log.exception("Execução %s falhou", execucao_id)
        raise
    contagens["execucao_id"] = execucao_id
    return contagens


def janela_incremental(hoje: date | None = None, sobreposicao: int = 2) -> tuple[date, date]:
    """Da última janela com sucesso (menos uma sobreposição, a Câmara corrige dados recentes) até hoje."""
    hoje = hoje or date.today()
    ultima = load.ultima_janela_sucesso()
    inicio = (ultima - timedelta(days=sobreposicao)) if ultima else hoje - timedelta(days=7)
    return min(inicio, hoje), hoje


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser(prog="radar", description="Radar Legislativo - pipeline ETL com IA")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="pipeline completo")
    r.add_argument("--dias", type=int, default=7)
    r.add_argument("--inicio", type=date.fromisoformat)
    r.add_argument("--fim", type=date.fromisoformat)
    r.add_argument("--incremental", action="store_true")
    r.add_argument("--sem-despesas", action="store_true")
    r.add_argument("--sem-ia", action="store_true")
    r.add_argument("--limite-ia", type=int)

    t = sub.add_parser("transformar", help="reprocessa uma pasta raw sem chamar a API")
    t.add_argument("pasta", type=Path)

    i = sub.add_parser("ia", help="roda a camada de IA sobre o que já está no banco")
    i.add_argument("--amostra", type=int, help="processa N proposições e projeta o custo total")

    sub.add_parser("relatorio", help="gera o relatório semanal em reports/")
    sub.add_parser("schema", help="cria/atualiza tabelas e views")

    a = p.parse_args(argv)
    if a.cmd == "run":
        if a.incremental:
            inicio, fim = janela_incremental()
        else:
            fim = a.fim or date.today()
            inicio = a.inicio or fim - timedelta(days=a.dias - 1)
        print(executar(inicio, fim, not a.sem_despesas, not a.sem_ia, a.limite_ia))
    elif a.cmd == "transformar":
        print(transformar_e_carregar(a.pasta))
    elif a.cmd == "ia":
        antes = ai.pendencias()
        resultado = ai.rodar(a.amostra)
        print(resultado)
        if a.amostra:
            emb, res = resultado["embeddings"], resultado["resumos"]
            proj = (ai.projetar_custo(emb, antes["sem_embedding"])
                    + ai.projetar_custo(res, antes["sem_resumo"]))
            print(f"Pendentes antes: {antes}. Custo projetado para processar tudo: US$ {proj:.4f}")
    elif a.cmd == "relatorio":
        from radar import report
        print(report.gerar_relatorio_semanal())
    elif a.cmd == "schema":
        load.criar_schema()
        print("schema ok")


if __name__ == "__main__":
    main()

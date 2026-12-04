"""Etapa 2 - Extração. Cada execução grava o JSON bruto em data/raw/<execucao>/ antes de transformar.

Se a transformação quebrar, reprocessa-se a pasta raw sem chamar a API de novo.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

from radar import config
from radar.api import CamaraClient, salvar_json

log = logging.getLogger(__name__)


def meses_da_janela(inicio: date, fim: date) -> list[tuple[int, int]]:
    """Lista (ano, mês) cobertos pela janela. A cota parlamentar é consultada por mês."""
    meses, ano, mes = [], inicio.year, inicio.month
    while (ano, mes) <= (fim.year, fim.month):
        meses.append((ano, mes))
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return meses


def extrair_partidos(cli: CamaraClient) -> list[dict]:
    return cli.paginar("partidos")


def extrair_deputados(cli: CamaraClient) -> list[dict]:
    return cli.paginar("deputados")


def extrair_proposicoes(cli: CamaraClient, inicio: date, fim: date) -> list[dict]:
    """Todas as proposições apresentadas na janela (inclusive as processuais)."""
    return cli.paginar(
        "proposicoes",
        {"dataApresentacaoInicio": inicio.isoformat(), "dataApresentacaoFim": fim.isoformat(),
         "ordem": "ASC", "ordenarPor": "id"},
    )


def extrair_detalhes_proposicoes(cli: CamaraClient, ids: list[int]) -> list[dict]:
    """Para as matérias principais: detalhe (situação, regime, keywords), autores e temas oficiais."""

    def detalhar(id_prop: int) -> dict:
        return {
            "id": id_prop,
            "detalhe": cli.get(f"proposicoes/{id_prop}").get("dados", {}),
            "autores": cli.get(f"proposicoes/{id_prop}/autores").get("dados", []),
            "temas": cli.get(f"proposicoes/{id_prop}/temas").get("dados", []),
        }

    return cli.em_paralelo(detalhar, ids)


def extrair_votacoes(cli: CamaraClient, inicio: date, fim: date) -> list[dict]:
    """Votações da janela com detalhe (proposição afetada) e votos nominais."""
    lista = cli.paginar("votacoes", {"dataInicio": inicio.isoformat(), "dataFim": fim.isoformat(),
                                     "ordem": "ASC", "ordenarPor": "dataHoraRegistro"})

    def completar(votacao: dict) -> dict:
        id_votacao = votacao["id"]
        return {
            "id": id_votacao,
            "resumo": votacao,
            "detalhe": cli.get(f"votacoes/{id_votacao}").get("dados", {}),
            "votos": cli.get(f"votacoes/{id_votacao}/votos").get("dados", []),
        }

    return cli.em_paralelo(completar, lista)


def extrair_despesas(cli: CamaraClient, ids_deputados: list[int], meses: list[tuple[int, int]]) -> list[dict]:
    """Cota parlamentar (CEAP) de cada deputado em exercício, mês a mês."""
    tarefas = [(d, a, m) for d in ids_deputados for a, m in meses]

    def buscar(tarefa: tuple[int, int, int]) -> list[dict]:
        id_dep, ano, mes = tarefa
        registros = cli.paginar(f"deputados/{id_dep}/despesas", {"ano": ano, "mes": mes})
        for r in registros:
            r["idDeputado"] = id_dep
        return registros

    return [r for lote in cli.em_paralelo(buscar, tarefas) for r in lote]


def extrair_tudo(inicio: date, fim: date, pasta: Path, com_despesas: bool = True) -> dict[str, int]:
    """Roda a extração completa da janela e grava cada entidade em <pasta>/<entidade>.json."""
    cli = CamaraClient()
    contagem: dict[str, int] = {}

    def gravar(nome: str, dados: list) -> list:
        salvar_json(pasta / f"{nome}.json", dados)
        contagem[nome] = len(dados)
        log.info("raw %-22s %6s registros", nome, len(dados))
        return dados

    salvar_json(pasta / "_janela.json", {"inicio": inicio.isoformat(), "fim": fim.isoformat()})
    gravar("partidos", extrair_partidos(cli))
    deputados = gravar("deputados", extrair_deputados(cli))
    proposicoes = gravar("proposicoes", extrair_proposicoes(cli, inicio, fim))

    ids_principais = sorted({p["id"] for p in proposicoes if p.get("siglaTipo") in config.TIPOS_PRINCIPAIS})
    votacoes = gravar("votacoes", extrair_votacoes(cli, inicio, fim))
    # Proposições votadas na janela também interessam, mesmo que apresentadas antes.
    for v in votacoes:
        for afetada in (v.get("detalhe") or {}).get("proposicoesAfetadas") or []:
            if afetada.get("siglaTipo") in config.TIPOS_PRINCIPAIS:
                ids_principais.append(afetada["id"])
    ids_principais = sorted(set(ids_principais))
    gravar("proposicoes_detalhes", extrair_detalhes_proposicoes(cli, ids_principais))

    if com_despesas:
        ids_dep = [d["id"] for d in deputados]
        gravar("despesas", extrair_despesas(cli, ids_dep, meses_da_janela(inicio, fim)))

    contagem["chamadas_api"] = cli.chamadas
    salvar_json(pasta / "_contagem.json", contagem)
    return contagem

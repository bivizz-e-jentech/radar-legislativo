"""Extrai do banco os números usados no README e na apresentação (docs/apresentacao/numeros.json)."""

import json
from decimal import Decimal

from sqlalchemy import text

from radar import config
from radar.load import engine

CONSULTAS = {
    "volume": """SELECT
        (SELECT count(*) FROM proposicoes) AS proposicoes,
        (SELECT count(*) FROM proposicoes WHERE materia_principal) AS materias,
        (SELECT count(*) FROM proposicoes WHERE resumo_ia IS NOT NULL) AS com_ia,
        (SELECT count(*) FROM votacoes) AS votacoes,
        (SELECT count(*) FROM votacoes WHERE nominal) AS votacoes_nominais,
        (SELECT count(*) FROM votos) AS votos,
        (SELECT count(*) FROM despesas) AS despesas,
        (SELECT round(sum(valor_glosa)) FROM despesas) AS despesas_glosa,
        (SELECT round(sum(valor_liquido)) FROM despesas) AS despesas_total,
        (SELECT count(*) FROM deputados) AS deputados,
        (SELECT count(*) FROM proposicao_autores) AS autorias,
        (SELECT min(janela_inicio) FROM pipeline_execucoes WHERE status = 'sucesso') AS desde,
        (SELECT max(janela_fim) FROM pipeline_execucoes WHERE status = 'sucesso') AS ate""",
    "acuracia": """SELECT count(*) AS avaliadas,
        round(100.0 * avg(acertou_embedding::int), 1) AS embedding,
        round(100.0 * avg(acertou_embedding_top2::int), 1) AS embedding_top2,
        round(100.0 * avg(acertou_llm::int), 1) AS hibrido,
        count(*) FILTER (WHERE tema_ia <> 'Comunicações e Radiodifusão') AS avaliadas_sem_radio,
        round(100.0 * avg(acertou_embedding::int) FILTER (WHERE tema_ia <> 'Comunicações e Radiodifusão'), 1) AS embedding_sem_radio,
        round(100.0 * avg(acertou_llm::int) FILTER (WHERE tema_ia <> 'Comunicações e Radiodifusão'), 1) AS hibrido_sem_radio
        FROM vw_acuracia_ia""",
    "acuracia_por_tema": """SELECT tema_ia AS tema, count(*) AS n,
        round(100.0 * avg(acertou_embedding::int), 1) AS embedding,
        round(100.0 * avg(acertou_llm::int), 1) AS hibrido
        FROM vw_acuracia_ia GROUP BY 1 ORDER BY 2 DESC""",
    "impacto": """SELECT impacto_ia AS nota, count(*) AS n FROM proposicoes
        WHERE impacto_ia IS NOT NULL GROUP BY 1 ORDER BY 1""",
    "temas": """SELECT t.nome AS tema, count(*) AS n, t.critico FROM proposicoes p JOIN temas t ON t.id = p.tema_ia_id
        WHERE p.materia_principal GROUP BY 1, 3 ORDER BY 2 DESC""",
    "custo": """SELECT etapa, modelo, sum(itens) AS itens, sum(tokens_entrada) AS tokens_entrada,
        sum(tokens_saida) AS tokens_saida, round(sum(custo_usd), 4) AS custo_usd FROM ia_custos GROUP BY 1, 2 ORDER BY 1""",
    "custo_total": "SELECT round(sum(custo_usd), 4) AS usd FROM ia_custos",
    "top": """SELECT identificacao, tema, impacto_ia, relevancia, urgente, resumo_ia FROM vw_proposicoes_enriquecidas
        WHERE materia_principal AND resumo_ia IS NOT NULL ORDER BY relevancia DESC, data_apresentacao DESC LIMIT 5""",
    "alertas": "SELECT count(*) AS pendentes FROM vw_alertas_pendentes",
    "partidos": """SELECT sigla_partido, deputados, participacao_pct FROM vw_participacao_partidos
        WHERE deputados >= 10 ORDER BY participacao_pct DESC NULLS LAST""",
    "autores": "SELECT nome, sigla_partido, sigla_uf, materias_autoria FROM vw_autoria_deputados ORDER BY 4 DESC LIMIT 5",
    "qualidade": "SELECT tabela, regra, sum(quantidade) AS qtd FROM qualidade_rejeicoes GROUP BY 1, 2 ORDER BY 3 DESC",
    "api": "SELECT contagens->'extracao'->>'chamadas_api' AS chamadas FROM pipeline_execucoes WHERE id = 1",
}


def _json(v):
    return float(v) if isinstance(v, Decimal) else str(v)


def main() -> None:
    saida = {}
    with engine().connect() as con:
        for nome, sql in CONSULTAS.items():
            linhas = [dict(r) for r in con.execute(text(sql)).mappings().all()]
            saida[nome] = linhas[0] if nome in {"volume", "acuracia", "custo_total", "alertas", "api"} else linhas
    destino = config.RAIZ / "docs" / "apresentacao" / "numeros.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=2, default=_json), encoding="utf-8")
    print(json.dumps(saida, ensure_ascii=False, indent=1, default=_json))


if __name__ == "__main__":
    main()

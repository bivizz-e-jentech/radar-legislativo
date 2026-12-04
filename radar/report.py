"""Relatório semanal da Bússola Pública: é onde a IA aparece para o cliente.

Gera HTML (e-mail e painel) e Markdown (GitHub/README) a partir das views do banco.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import text

from radar import config
from radar.load import engine

_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                   autoescape=select_autoescape(["html"]))
_env.filters["brl"] = lambda v: ("R$ {:,.2f}".format(float(v or 0))).replace(",", "X").replace(".", ",").replace("X", ".")
_env.filters["inteiro"] = lambda v: "{:,}".format(int(v or 0)).replace(",", ".")


def _q(con, sql: str, **params) -> list[dict]:
    return [dict(r) for r in con.execute(text(sql), params).mappings().all()]


def dados_relatorio(fim: date | None = None, dias: int = 7, url_engine=None) -> dict:
    fim = fim or date.today()
    inicio = fim - timedelta(days=dias - 1)
    p = {"i": inicio, "f": fim + timedelta(days=1)}
    eng = url_engine or engine()
    with eng.connect() as con:
        kpis = _q(con, """
            SELECT
              (SELECT count(*) FROM proposicoes WHERE data_apresentacao >= :i AND data_apresentacao < :f) AS proposicoes_total,
              (SELECT count(*) FROM proposicoes WHERE materia_principal AND data_apresentacao >= :i AND data_apresentacao < :f) AS materias,
              (SELECT count(*) FROM proposicoes WHERE materia_principal AND resumo_ia IS NOT NULL AND data_apresentacao >= :i AND data_apresentacao < :f) AS materias_com_ia,
              (SELECT count(*) FROM votacoes WHERE data >= :i AND data < :f) AS votacoes,
              (SELECT count(*) FROM votacoes WHERE nominal AND data >= :i AND data < :f) AS votacoes_nominais,
              (SELECT count(*) FROM vw_proposicoes_enriquecidas WHERE materia_principal AND tema_critico AND data_apresentacao >= :i AND data_apresentacao < :f) AS em_temas_criticos,
              (SELECT coalesce(sum(valor_liquido), 0) FROM despesas WHERE data_documento >= :i AND data_documento < :f) AS gasto_cota
        """, **p)[0]
        top = _q(con, """
            SELECT * FROM vw_proposicoes_enriquecidas
            WHERE materia_principal AND data_apresentacao >= :i AND data_apresentacao < :f
            ORDER BY relevancia DESC, impacto_ia DESC NULLS LAST, data_apresentacao DESC LIMIT 5""", **p)
        criticas = _q(con, """
            SELECT * FROM vw_proposicoes_enriquecidas
            WHERE materia_principal AND tema_critico AND data_apresentacao >= :i AND data_apresentacao < :f
            ORDER BY relevancia DESC LIMIT 10""", **p)
        temas = _q(con, """
            SELECT coalesce(t.nome, 'Sem classificação') AS tema, count(*) AS qtd,
                   round(avg(p.impacto_ia), 1) AS impacto_medio, bool_or(t.critico) AS critico
            FROM proposicoes p LEFT JOIN temas t ON t.id = p.tema_ia_id
            WHERE p.materia_principal AND p.data_apresentacao >= :i AND p.data_apresentacao < :f
            GROUP BY 1 ORDER BY 2 DESC""", **p)
        votacoes = _q(con, """
            SELECT v.data, v.descricao, v.aprovacao, v.votos_sim, v.votos_nao, e.identificacao, e.tema
            FROM votacoes v LEFT JOIN vw_proposicoes_enriquecidas e ON e.id = v.id_proposicao
            WHERE v.nominal AND v.sigla_orgao = 'PLEN' AND v.data >= :i AND v.data < :f
            ORDER BY v.data DESC, v.data_hora_registro DESC LIMIT 8""", **p)
        autores = _q(con, """
            SELECT d.nome, d.sigla_partido, d.sigla_uf, count(DISTINCT a.id_proposicao) AS materias
            FROM proposicao_autores a JOIN deputados d ON d.id = a.id_deputado
            JOIN proposicoes p ON p.id = a.id_proposicao
            WHERE p.materia_principal AND p.data_apresentacao >= :i AND p.data_apresentacao < :f
            GROUP BY 1, 2, 3 ORDER BY 4 DESC, 1 LIMIT 5""", **p)
        custo = _q(con, "SELECT coalesce(sum(custo_usd), 0) AS total, coalesce(sum(itens), 0) AS itens FROM ia_custos")[0]
    maximo = max([t["qtd"] for t in temas] or [1])
    return {"inicio": inicio, "fim": fim, "kpis": kpis, "top": top, "criticas": criticas,
            "temas": temas, "temas_max": maximo, "votacoes": votacoes, "autores": autores,
            "custo_ia": custo, "temas_criticos": config.TEMAS_CRITICOS}


def renderizar(dados: dict, formato: str = "html") -> str:
    return _env.get_template(f"relatorio.{formato}.j2").render(**dados)


def gerar_relatorio_semanal(fim: date | None = None, dias: int = 7) -> Path:
    dados = dados_relatorio(fim, dias)
    config.DIR_RELATORIOS.mkdir(exist_ok=True)
    base = config.DIR_RELATORIOS / f"relatorio-semanal-{dados['fim']:%Y-%m-%d}"
    base.with_suffix(".html").write_text(renderizar(dados, "html"), encoding="utf-8")
    base.with_suffix(".md").write_text(renderizar(dados, "md"), encoding="utf-8")
    return base.with_suffix(".html")

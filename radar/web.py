"""API + painel somente leitura do Radar Legislativo.

- Painel público (/): relatório semanal, tabelas navegáveis, qualidade, custos de IA e acurácia.
  Usa o usuário de banco SOMENTE LEITURA (DATABASE_URL_LEITURA).
- API para o n8n (/api/...): protegida por token (header X-Radar-Token).

Rodar local: uvicorn radar.web:app --port 8300
"""

from __future__ import annotations

import html
import logging
import threading
from datetime import date, timedelta

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlalchemy import create_engine, text

from radar import config, load, pipeline, report

log = logging.getLogger("radar.web")
app = FastAPI(title="Radar Legislativo", version="1.0.0",
              description="API do pipeline de inteligência legislativa da Bússola Pública")

leitura = create_engine(config.DATABASE_URL_LEITURA, pool_pre_ping=True) if config.DATABASE_URL_LEITURA else None
_trava_pipeline = threading.Lock()

# Tabelas e views expostas no painel (nada de embeddings: são 1.536 números por linha).
TABELAS = {
    "proposicoes": "SELECT id, sigla_tipo, numero, ano, data_apresentacao, ementa, regime, situacao FROM proposicoes ORDER BY data_apresentacao DESC",
    "vw_proposicoes_enriquecidas": "SELECT id, identificacao, data_apresentacao, tema, impacto_ia, relevancia, urgente, resumo_ia, ementa FROM vw_proposicoes_enriquecidas WHERE materia_principal ORDER BY data_apresentacao DESC",
    "votacoes": "SELECT * FROM votacoes ORDER BY data DESC, data_hora_registro DESC",
    "votos": "SELECT * FROM votos ORDER BY data_registro DESC",
    "despesas": "SELECT id_deputado, ano, mes, tipo_despesa, data_documento, valor_documento, valor_glosa, valor_liquido, nome_fornecedor FROM despesas ORDER BY data_documento DESC NULLS LAST",
    "deputados": "SELECT id, nome, sigla_partido, sigla_uf, email FROM deputados ORDER BY nome",
    "partidos": "SELECT * FROM partidos ORDER BY sigla",
    "temas": "SELECT id, nome, critico, descricao, modelo FROM temas ORDER BY id",
    "proposicao_autores": "SELECT * FROM proposicao_autores ORDER BY id_proposicao DESC, ordem",
    "proposicao_temas_oficiais": "SELECT * FROM proposicao_temas_oficiais ORDER BY id_proposicao DESC",
    "vw_temas_semana": "SELECT * FROM vw_temas_semana ORDER BY semana DESC, proposicoes DESC",
    "vw_autoria_deputados": "SELECT * FROM vw_autoria_deputados ORDER BY materias_autoria DESC",
    "vw_participacao_partidos": "SELECT * FROM vw_participacao_partidos ORDER BY participacao_pct DESC NULLS LAST",
    "vw_despesas_deputados": "SELECT * FROM vw_despesas_deputados ORDER BY total_liquido DESC",
    "vw_acuracia_ia": "SELECT * FROM vw_acuracia_ia ORDER BY id DESC",
    "pipeline_execucoes": "SELECT id, iniciado_em, finalizado_em, janela_inicio, janela_fim, status, contagens FROM pipeline_execucoes ORDER BY id DESC",
    "qualidade_rejeicoes": "SELECT * FROM qualidade_rejeicoes ORDER BY id DESC",
    "ia_custos": "SELECT * FROM ia_custos ORDER BY id DESC",
}


def _db():
    if leitura is None:
        raise HTTPException(503, "Banco não configurado")
    return leitura


def exigir_token(x_radar_token: str = Header(default="")) -> None:
    if not config.RADAR_API_TOKEN or x_radar_token != config.RADAR_API_TOKEN:
        raise HTTPException(401, "Token inválido")


# ------------------------------------------------------------------ painel

ESTILO = """<style>body{margin:0;font:14px/1.5 -apple-system,'Segoe UI',Roboto,Arial,sans-serif;background:#fcfcfb;color:#0b0b0b}
.w{max-width:1200px;margin:0 auto;padding:24px}a{color:#1c5cab}nav a{margin-right:14px}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid #e4e2dc;padding:6px;text-align:left;vertical-align:top}
th{color:#52514e;font-size:12px;text-transform:uppercase}.k{display:inline-block;border:1px solid #e4e2dc;border-radius:10px;padding:12px 16px;margin:0 10px 10px 0}
.k b{display:block;font-size:22px}code{background:#f0efec;padding:1px 5px;border-radius:4px}
@media (prefers-color-scheme:dark){body{background:#1a1a19;color:#f0efec}a{color:#86b6ef}th{color:#c3c2b7}th,td,.k{border-color:#383835}code{background:#383835}}</style>"""


def _pagina(titulo: str, corpo: str) -> HTMLResponse:
    nav = ('<nav><a href="/">Painel</a><a href="/relatorio">Relatório semanal</a>'
           '<a href="/tabelas">Tabelas</a><a href="/docs">API</a>'
           '<a href="https://github.com/bivizz-e-jentech/radar-legislativo">GitHub</a></nav>')
    return HTMLResponse(f"<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'>"
                        f"<meta name='viewport' content='width=device-width,initial-scale=1'><title>{titulo}</title>"
                        f"{ESTILO}</head><body><div class='w'>{nav}<h1>{titulo}</h1>{corpo}</div></body></html>")


def _tabela_html(linhas: list[dict]) -> str:
    if not linhas:
        return "<p>Sem dados.</p>"
    cab = "".join(f"<th>{html.escape(c)}</th>" for c in linhas[0])
    corpo = "".join("<tr>" + "".join(f"<td>{html.escape('' if v is None else str(v))[:400]}</td>"
                                     for v in l.values()) + "</tr>" for l in linhas)
    return f"<table><thead><tr>{cab}</tr></thead><tbody>{corpo}</tbody></table>"


@app.get("/", response_class=HTMLResponse)
def painel():
    with _db().connect() as con:
        q = lambda s: [dict(r) for r in con.execute(text(s)).mappings().all()]
        tot = q("""SELECT (SELECT count(*) FROM proposicoes) proposicoes,
                          (SELECT count(*) FROM proposicoes WHERE materia_principal) materias,
                          (SELECT count(*) FROM proposicoes WHERE resumo_ia IS NOT NULL) com_resumo,
                          (SELECT count(*) FROM votacoes) votacoes, (SELECT count(*) FROM votos) votos,
                          (SELECT count(*) FROM despesas) despesas,
                          (SELECT min(data_apresentacao)::date FROM proposicoes WHERE materia_principal AND data_apresentacao > now() - interval '120 days') desde,
                          (SELECT coalesce(sum(custo_usd),0) FROM ia_custos) custo_ia""")[0]
        acur = q("""SELECT count(*) avaliadas, round(100.0*avg(acertou_embedding::int),1) emb,
                           round(100.0*avg(acertou_llm::int),1) hibrido FROM vw_acuracia_ia""")[0]
        execs = q("""SELECT id, iniciado_em, finalizado_em, janela_inicio, janela_fim, status
                     FROM pipeline_execucoes ORDER BY id DESC LIMIT 8""")
        qual = q("""SELECT tabela, regra, sum(quantidade) qtd FROM qualidade_rejeicoes
                    GROUP BY 1,2 ORDER BY 3 DESC LIMIT 15""")
    kpi = lambda v, r: f"<div class='k'><b>{v}</b>{r}</div>"
    corpo = (
        "<p>Pipeline automatizado de inteligência legislativa sobre a API de Dados Abertos da Câmara. "
        "Painel <b>somente leitura</b>.</p>"
        + kpi(f"{tot['proposicoes']:,}".replace(",", "."), "proposições")
        + kpi(f"{tot['materias']:,}".replace(",", "."), "matérias principais")
        + kpi(f"{tot['com_resumo']:,}".replace(",", "."), "com resumo por IA")
        + kpi(f"{tot['votacoes']:,}".replace(",", "."), "votações")
        + kpi(f"{tot['votos']:,}".replace(",", "."), "votos nominais")
        + kpi(f"{tot['despesas']:,}".replace(",", "."), "despesas da cota")
        + kpi(f"US$ {float(tot['custo_ia']):.4f}", "custo total de IA")
        + (kpi(f"{acur['emb']}% → {acur['hibrido']}%",
               f"acerto do tema: só embedding → híbrido com LLM ({acur['avaliadas']} avaliadas)")
           if acur["avaliadas"] else "")
        + "<h2>Execuções do pipeline</h2>" + _tabela_html(execs)
        + "<h2>Regras de qualidade aplicadas (linhas descartadas)</h2>" + _tabela_html(qual)
    )
    return _pagina("Radar Legislativo", corpo)


@app.get("/relatorio")
def relatorio(dias: int = Query(7, ge=1, le=90), fim: date | None = None,
              formato: str = Query("html", pattern="^(html|md|json)$")):
    dados = report.dados_relatorio(fim, dias, url_engine=_db())
    if formato == "json":
        return dados
    conteudo = report.renderizar(dados, formato)
    return HTMLResponse(conteudo) if formato == "html" else PlainTextResponse(conteudo)


@app.get("/tabelas", response_class=HTMLResponse)
def tabelas():
    itens = "".join(f"<li><a href='/tabelas/{n}'>{n}</a></li>" for n in TABELAS)
    return _pagina("Tabelas e views", f"<ul>{itens}</ul>")


@app.get("/tabelas/{nome}", response_class=HTMLResponse)
def tabela(nome: str, pagina: int = Query(1, ge=1), por_pagina: int = Query(100, ge=1, le=500)):
    if nome not in TABELAS:
        raise HTTPException(404, "Tabela não exposta")
    with _db().connect() as con:
        total = con.execute(text(f"SELECT count(*) FROM ({TABELAS[nome]}) x")).scalar()
        linhas = [dict(r) for r in con.execute(
            text(f"{TABELAS[nome]} LIMIT :l OFFSET :o"),
            {"l": por_pagina, "o": (pagina - 1) * por_pagina}).mappings().all()]
    paginas = max(1, -(-total // por_pagina))
    nav = (f"<p>{total:,} linhas · página {pagina} de {paginas} ".replace(",", ".")
           + (f"<a href='?pagina={pagina-1}'>« anterior</a> " if pagina > 1 else "")
           + (f"<a href='?pagina={pagina+1}'>próxima »</a>" if pagina < paginas else "") + "</p>")
    return _pagina(nome, nav + _tabela_html(linhas))


# ------------------------------------------------------------------ API para o n8n

@app.get("/api/saude")
def saude():
    with _db().connect() as con:
        con.execute(text("SELECT 1"))
    return {"ok": True, "executando": _trava_pipeline.locked()}


def _rodar_pipeline(incremental: bool, dias: int, com_despesas: bool) -> None:
    with _trava_pipeline:
        if incremental:
            inicio, fim = pipeline.janela_incremental()
        else:
            fim = date.today()
            inicio = fim - timedelta(days=dias - 1)
        pipeline.executar(inicio, fim, com_despesas=com_despesas)


@app.post("/api/pipeline/run", dependencies=[Depends(exigir_token)])
def disparar_pipeline(tarefas: BackgroundTasks, incremental: bool = True, dias: int = 7,
                      com_despesas: bool = True):
    if _trava_pipeline.locked():
        raise HTTPException(409, "Pipeline já está em execução")
    tarefas.add_task(_rodar_pipeline, incremental, dias, com_despesas)
    return {"disparado": True, "incremental": incremental}


@app.get("/api/pipeline/ultima", dependencies=[Depends(exigir_token)])
def ultima_execucao():
    with _db().connect() as con:
        r = con.execute(text("SELECT * FROM pipeline_execucoes ORDER BY id DESC LIMIT 1")).mappings().first()
    return dict(r) if r else {}


@app.get("/api/alertas/pendentes", dependencies=[Depends(exigir_token)])
def alertas_pendentes(limite: int = 10):
    with _db().connect() as con:
        linhas = [dict(r) for r in con.execute(text(
            "SELECT * FROM vw_alertas_pendentes LIMIT :l"), {"l": limite}).mappings().all()]
    for l in linhas:
        l["mensagem_telegram"] = mensagem_alerta(l)
    return linhas


def mensagem_alerta(p: dict) -> str:
    """Texto pronto para o Telegram (parse_mode HTML)."""
    e = lambda s: html.escape(str(s or ""))
    selos = [f"🏷 {e(p.get('tema'))}", f"⚖ impacto {p.get('impacto_ia')}/5"]
    if p.get("urgente"):
        selos.append("⏱ urgência")
    return (f"🚨 <b>Radar Legislativo</b>\n<b>{e(p['identificacao'])}</b>\n{' · '.join(selos)}\n\n"
            f"{e(p.get('resumo_ia'))}\n\n<i>{e(p.get('impacto_justificativa'))}</i>\n"
            f"<a href=\"{e(p['url_camara'])}\">Ver na Câmara</a>")


@app.post("/api/alertas/{id_proposicao}/enviado", dependencies=[Depends(exigir_token)])
def marcar_alerta(id_proposicao: int, canal: str = "telegram"):
    with load.engine().begin() as con:
        con.execute(text("""INSERT INTO alertas_enviados (id_proposicao, canal) VALUES (:i, :c)
                            ON CONFLICT DO NOTHING"""), {"i": id_proposicao, "c": canal})
    return {"ok": True}

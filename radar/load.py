"""Etapa 3 - Carga no PostgreSQL com SQLAlchemy. Upsert idempotente: rodar duas vezes não duplica nada."""

from __future__ import annotations

import logging
import uuid

import pandas as pd
from sqlalchemy import Engine, create_engine, text

from radar import config
from radar.temas import MAPA_OFICIAL, TEMAS

log = logging.getLogger(__name__)

_engine: Engine | None = None


def engine(url: str | None = None) -> Engine:
    global _engine
    if url:
        return create_engine(url, pool_pre_ping=True)
    if _engine is None:
        if not config.DATABASE_URL:
            raise RuntimeError("DATABASE_URL não definido no .env")
        _engine = create_engine(config.DATABASE_URL, pool_pre_ping=True)
    return _engine


def executar_sql_arquivo(nome: str) -> None:
    sql = (config.RAIZ / "sql" / nome).read_text(encoding="utf-8")
    # Cursor cru: sem parâmetros, o psycopg2 não tenta interpretar os '%' dos ILIKE.
    raw = engine().raw_connection()
    try:
        with raw.cursor() as cur:
            cur.execute(sql)
        raw.commit()
    finally:
        raw.close()


def criar_schema() -> None:
    executar_sql_arquivo("schema.sql")
    with engine().begin() as con:
        for t in TEMAS:
            con.execute(text("""
                INSERT INTO temas (id, nome, descricao, critico) VALUES (:id, :nome, :descricao, :critico)
                ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome, critico = EXCLUDED.critico,
                    descricao = EXCLUDED.descricao,
                    embedding = CASE WHEN temas.descricao = EXCLUDED.descricao THEN temas.embedding END
            """), {**t, "critico": t["nome"] in config.TEMAS_CRITICOS})
        for oficial, tema_id in MAPA_OFICIAL.items():
            con.execute(text("""
                INSERT INTO temas_mapa_oficial (tema_oficial, tema_id) VALUES (:o, :t)
                ON CONFLICT (tema_oficial) DO UPDATE SET tema_id = EXCLUDED.tema_id
            """), {"o": oficial, "t": tema_id})
    executar_sql_arquivo("views.sql")


def upsert(df: pd.DataFrame, tabela: str, chave: list[str], atualizar: list[str] | None = None) -> int:
    """Carrega df numa tabela temporária e faz INSERT ... ON CONFLICT DO UPDATE na tabela final."""
    if df.empty:
        return 0
    df = df.astype(object).where(pd.notna(df), None)
    temp = f"tmp_{tabela}_{uuid.uuid4().hex[:8]}"
    cols = list(df.columns)
    atualizar = [c for c in (atualizar if atualizar is not None else cols) if c not in chave]
    lista = ", ".join(cols)
    set_sql = ", ".join(f"{c} = EXCLUDED.{c}" for c in atualizar)
    acao = f"DO UPDATE SET {set_sql}" if set_sql else "DO NOTHING"
    with engine().begin() as con:
        con.exec_driver_sql(f"CREATE TEMP TABLE {temp} (LIKE {tabela} INCLUDING DEFAULTS) ON COMMIT DROP")
        df.to_sql(temp, con, if_exists="append", index=False, method="multi", chunksize=1000)
        resultado = con.exec_driver_sql(
            f"INSERT INTO {tabela} ({lista}) SELECT {lista} FROM {temp} "
            f"ON CONFLICT ({', '.join(chave)}) {acao}"
        )
    log.info("load %-26s %6s linhas", tabela, resultado.rowcount)
    return resultado.rowcount


def substituir_filhos(df: pd.DataFrame, tabela: str, coluna_pai: str, ids_pai: list, chave: list[str]) -> int:
    """Para tabelas-ponte: apaga os filhos dos pais reprocessados e insere de novo."""
    if not ids_pai:
        return 0
    with engine().begin() as con:
        con.execute(text(f"DELETE FROM {tabela} WHERE {coluna_pai} = ANY(:ids)"), {"ids": list(ids_pai)})
    return upsert(df, tabela, chave)


def ids_existentes(tabela: str, coluna: str = "id") -> set:
    with engine().connect() as con:
        return {r[0] for r in con.execute(text(f"SELECT {coluna} FROM {tabela}"))}


def registrar_execucao_inicio(inicio, fim, pasta_raw: str) -> int:
    with engine().begin() as con:
        return con.execute(text("""
            INSERT INTO pipeline_execucoes (janela_inicio, janela_fim, pasta_raw)
            VALUES (:i, :f, :p) RETURNING id"""), {"i": inicio, "f": fim, "p": pasta_raw}).scalar_one()


def registrar_execucao_fim(execucao_id: int, status: str, contagens: dict | None = None,
                           erro: str | None = None) -> None:
    import json
    with engine().begin() as con:
        con.execute(text("""
            UPDATE pipeline_execucoes SET finalizado_em = now(), status = :s,
                   contagens = CAST(:c AS jsonb), erro = :e WHERE id = :id"""),
            {"s": status, "c": json.dumps(contagens or {}, default=str), "e": erro, "id": execucao_id})


def registrar_rejeicoes(execucao_id: int, rejeicoes: list[dict]) -> None:
    if not rejeicoes:
        return
    with engine().begin() as con:
        con.execute(text("""
            INSERT INTO qualidade_rejeicoes (execucao_id, tabela, regra, quantidade, exemplo)
            VALUES (:execucao_id, :tabela, :regra, :quantidade, :exemplo)"""),
            [{"execucao_id": execucao_id, **r} for r in rejeicoes])


def ultima_janela_sucesso():
    with engine().connect() as con:
        return con.execute(text(
            "SELECT max(janela_fim) FROM pipeline_execucoes WHERE status = 'sucesso'")).scalar()

"""Etapa 4 - Camada de IA.

Caminho A: classificação temática por embeddings (OpenAI text-embedding-3-small + pgvector).
Caminho B: análise por LLM (OpenAI, saída JSON): escolhe o tema final entre os candidatos do
embedding, escreve o resumo executivo e dá a nota de impacto.

Os dois caminhos juntos formam uma classificação híbrida: o embedding é barato e propõe; o LLM
lê a ementa e decide. A acurácia de cada um é medida contra os temas oficiais (vw_acuracia_ia).

Toda chamada registra tokens e custo em ia_custos. Antes de rodar em lote, use --amostra 10
para medir o custo unitário e projetar o total (regra de ouro do desafio).
"""

from __future__ import annotations

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor

from openai import OpenAI
from psycopg2.extras import execute_values
from sqlalchemy import text

from radar import config, prompts
from radar.load import engine
from radar.temas import texto_tema

log = logging.getLogger(__name__)
LOTE_EMBEDDING = 100


def _cliente() -> OpenAI:
    if not config.OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY não definido no .env: a etapa de IA foi pulada.")
    return OpenAI(api_key=config.OPENAI_API_KEY, max_retries=5, timeout=60)


def custo_usd(modelo: str, tokens_entrada: int, tokens_saida: int = 0) -> float:
    preco = config.PRECOS_USD_POR_MTOK.get(modelo, {"entrada": 0.0, "saida": 0.0})
    return (tokens_entrada * preco["entrada"] + tokens_saida * preco["saida"]) / 1_000_000


def registrar_custo(etapa: str, modelo: str, itens: int, entrada: int, saida: int = 0) -> float:
    valor = custo_usd(modelo, entrada, saida)
    with engine().begin() as con:
        con.execute(text("""
            INSERT INTO ia_custos (etapa, modelo, itens, tokens_entrada, tokens_saida, custo_usd)
            VALUES (:e, :m, :i, :te, :ts, :c)"""),
            {"e": etapa, "m": modelo, "i": itens, "te": entrada, "ts": saida, "c": valor})
    return valor


def _vetor_sql(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"


def _embed(cli: OpenAI, textos: list[str]) -> tuple[list[list[float]], int]:
    resp = cli.embeddings.create(model=config.OPENAI_EMBEDDING_MODEL, input=textos)
    return [d.embedding for d in resp.data], resp.usage.total_tokens


def texto_proposicao(sigla_tipo: str, ementa: str, keywords: str | None) -> str:
    texto = f"{config.TIPOS_PRINCIPAIS.get(sigla_tipo, sigla_tipo)}: {ementa}"
    return f"{texto} Palavras-chave: {keywords}" if keywords else texto


# ------------------------------------------------------------------ caminho A

def garantir_embeddings_temas() -> int:
    cli = _cliente()
    with engine().connect() as con:
        pendentes = con.execute(text(
            "SELECT id, nome, descricao FROM temas WHERE embedding IS NULL OR modelo IS DISTINCT FROM :m"),
            {"m": config.OPENAI_EMBEDDING_MODEL}).mappings().all()
    if not pendentes:
        return 0
    vetores, tokens = _embed(cli, [texto_tema(dict(t)) for t in pendentes])
    with engine().begin() as con:
        for t, v in zip(pendentes, vetores):
            con.execute(text("UPDATE temas SET embedding = CAST(:v AS vector), modelo = :m WHERE id = :id"),
                        {"v": _vetor_sql(v), "m": config.OPENAI_EMBEDDING_MODEL, "id": t["id"]})
    registrar_custo("embedding_temas", config.OPENAI_EMBEDDING_MODEL, len(pendentes), tokens)
    return len(pendentes)


def embeddings_proposicoes(limite: int | None = None) -> dict:
    """Gera embedding das matérias principais novas ou cuja ementa mudou (hash do texto)."""
    cli = _cliente()
    with engine().connect() as con:
        linhas = con.execute(text("""
            SELECT p.id, p.sigla_tipo, p.ementa, p.keywords, e.texto_hash
            FROM proposicoes p LEFT JOIN proposicao_embeddings e ON e.id_proposicao = p.id
            WHERE p.materia_principal AND p.ementa IS NOT NULL
            ORDER BY p.data_apresentacao DESC"""), {}).mappings().all()
    pendentes = []
    for r in linhas:
        txt = texto_proposicao(r["sigla_tipo"], r["ementa"], r["keywords"])
        h = hashlib.sha1(f"{config.OPENAI_EMBEDDING_MODEL}|{txt}".encode()).hexdigest()
        if r["texto_hash"] != h:
            pendentes.append((r["id"], txt, h))
    if limite:
        pendentes = pendentes[:limite]
    total_tokens = 0
    for i in range(0, len(pendentes), LOTE_EMBEDDING):
        lote = pendentes[i:i + LOTE_EMBEDDING]
        vetores, tokens = _embed(cli, [t for _, t, _ in lote])
        total_tokens += tokens
        # execute_values: um INSERT multi-linha por lote (executemany faria 100 viagens ao banco).
        raw = engine().raw_connection()
        try:
            with raw.cursor() as cur:
                execute_values(cur, """
                    INSERT INTO proposicao_embeddings (id_proposicao, texto_hash, modelo, embedding)
                    VALUES %s
                    ON CONFLICT (id_proposicao) DO UPDATE SET texto_hash = EXCLUDED.texto_hash,
                        modelo = EXCLUDED.modelo, embedding = EXCLUDED.embedding, criado_em = now()""",
                    [(pid, h, config.OPENAI_EMBEDDING_MODEL, _vetor_sql(v)) for (pid, _, h), v in zip(lote, vetores)],
                    template="(%s, %s, %s, %s::vector)")
            raw.commit()
        finally:
            raw.close()
    custo = registrar_custo("embedding_proposicoes", config.OPENAI_EMBEDDING_MODEL,
                            len(pendentes), total_tokens) if pendentes else 0.0
    return {"itens": len(pendentes), "tokens": total_tokens, "custo_usd": custo}


def classificar() -> int:
    """Caminho A: similaridade de cosseno no próprio Postgres (pgvector, operador <=>).

    Grava o top-1 do embedding, o score e o top-2. O tema final (tema_ia_id) é o do LLM quando
    existir; senão, o do embedding.
    """
    sql = """
    WITH ranking AS (
        SELECT e.id_proposicao, t.id AS tema_id,
               1 - (e.embedding <=> t.embedding) AS similaridade,
               row_number() OVER (PARTITION BY e.id_proposicao ORDER BY e.embedding <=> t.embedding) AS pos
        FROM proposicao_embeddings e CROSS JOIN temas t
        WHERE t.embedding IS NOT NULL
    ),
    top AS (
        SELECT id_proposicao,
               max(tema_id) FILTER (WHERE pos = 1)      AS tema1,
               max(similaridade) FILTER (WHERE pos = 1) AS score1,
               max(tema_id) FILTER (WHERE pos = 2)      AS tema2
        FROM ranking WHERE pos <= 2 GROUP BY id_proposicao
    )
    UPDATE proposicoes p
       SET tema_embedding_id = top.tema1, tema_ia_score = top.score1, tema_ia_segundo_id = top.tema2,
           tema_ia_id = coalesce(p.tema_llm_id, top.tema1)
      FROM top
     WHERE p.id = top.id_proposicao
    """
    with engine().begin() as con:
        return con.execute(text(sql)).rowcount


def candidatos_embedding(ids: list[int], k: int = 3) -> dict[int, list[str]]:
    """Top-k temas por similaridade para cada proposição (vão para o prompt do LLM)."""
    if not ids:
        return {}
    with engine().connect() as con:
        linhas = con.execute(text("""
            SELECT id_proposicao, nome, round((1 - dist)::numeric, 3) AS sim FROM (
                SELECT e.id_proposicao, t.nome, e.embedding <=> t.embedding AS dist,
                       row_number() OVER (PARTITION BY e.id_proposicao ORDER BY e.embedding <=> t.embedding) AS pos
                FROM proposicao_embeddings e CROSS JOIN temas t
                WHERE e.id_proposicao = ANY(:ids) AND t.embedding IS NOT NULL) x
            WHERE pos <= :k ORDER BY id_proposicao, pos"""), {"ids": ids, "k": k}).all()
    saida: dict[int, list[str]] = {}
    for pid, nome, sim in linhas:
        saida.setdefault(pid, []).append(f"{nome} ({sim})")
    return saida


# ------------------------------------------------------------------ caminho B

def _temas() -> dict[str, int]:
    with engine().connect() as con:
        return {nome: tid for tid, nome in con.execute(text("SELECT id, nome FROM temas ORDER BY id"))}


def _lista_temas() -> str:
    from radar.temas import TEMAS
    return "\n".join(f"- {t['nome']}: {t['descricao'][:140]}..." for t in TEMAS)


def _analisar_um(cli: OpenAI, p: dict, temas: dict[str, int], lista: str) -> dict:
    msg = prompts.USUARIO_ANALISE.format(
        identificacao=f"{p['sigla_tipo']} {p['numero']}/{p['ano']}",
        descricao_tipo=p["descricao_tipo"] or config.TIPOS_PRINCIPAIS.get(p["sigla_tipo"], ""),
        regime=p["regime"] or "ordinário", situacao=p["situacao"] or "em tramitação",
        ementa=p["ementa"], keywords=p["keywords"] or "(ainda não indexadas)",
        lista_temas=lista, candidatos=", ".join(p["candidatos"]) or "nenhuma", escala=prompts.ESCALA_IMPACTO)
    resp = cli.chat.completions.create(
        model=config.OPENAI_CHAT_MODEL, temperature=0.1, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": prompts.SISTEMA_ANALISE}, {"role": "user", "content": msg}])
    dados = json.loads(resp.choices[0].message.content)
    impacto = int(dados.get("impacto", 0))
    if not 1 <= impacto <= 5:
        raise ValueError(f"impacto fora da escala: {impacto}")
    tema_id = temas.get(str(dados.get("tema", "")).strip())
    if tema_id is None:
        raise ValueError(f"tema fora da taxonomia: {dados.get('tema')!r}")
    setores = dados.get("setores") or []
    resumo = dados.get("resumo")
    resumo = " ".join(map(str, resumo)) if isinstance(resumo, list) else str(resumo or "")
    if len(resumo.strip()) < 20:
        raise ValueError("resumo vazio")
    return {"id": p["id"], "tema_llm_id": tema_id, "resumo": resumo.strip(), "impacto": impacto,
            "justificativa": str(dados.get("justificativa", "")).strip(),
            "setores": ", ".join(setores) if isinstance(setores, list) else str(setores),
            "entrada": resp.usage.prompt_tokens, "saida": resp.usage.completion_tokens}


def resumir(limite: int | None = None, workers: int = 6, reprocessar: bool = False) -> dict:
    """Caminho B: tema final + resumo executivo + nota de impacto, numa única chamada por proposição."""
    cli = _cliente()
    filtro = "" if reprocessar else "AND p.resumo_ia IS NULL"
    with engine().connect() as con:
        pendentes = [dict(r) for r in con.execute(text(f"""
            SELECT p.id, p.sigla_tipo, p.numero, p.ano, p.ementa, p.keywords, p.regime, p.situacao,
                   p.descricao_tipo
            FROM proposicoes p
            WHERE p.materia_principal AND p.ementa IS NOT NULL {filtro}
            ORDER BY p.data_apresentacao DESC {'LIMIT :lim' if limite else ''}"""),
            {"lim": limite}).mappings().all()]
    if not pendentes:
        return {"itens": 0, "custo_usd": 0.0, "falhas": 0}
    cand = candidatos_embedding([p["id"] for p in pendentes])
    for p in pendentes:
        p["candidatos"] = cand.get(p["id"], [])
    temas, lista = _temas(), _lista_temas()

    def tentar(p: dict) -> dict | None:
        for _ in range(2):  # uma segunda chance se o JSON vier fora do contrato
            try:
                return _analisar_um(cli, p, temas, lista)
            except Exception as erro:
                ultimo = erro
        log.warning("Análise falhou para %s: %s", p["id"], ultimo)
        return None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        resultados = list(ex.map(tentar, pendentes))
    ok = [r for r in resultados if r]
    if ok:
        with engine().begin() as con:
            con.execute(text("""
                UPDATE proposicoes SET resumo_ia = :resumo, impacto_ia = :impacto, tema_llm_id = :tema_llm_id,
                       tema_ia_id = :tema_llm_id, impacto_justificativa = :justificativa,
                       setores_afetados = :setores, ia_processado_em = now() WHERE id = :id"""), ok)
    entrada, saida = sum(r["entrada"] for r in ok), sum(r["saida"] for r in ok)
    custo = registrar_custo("analise_llm", config.OPENAI_CHAT_MODEL, len(ok), entrada, saida) if ok else 0.0
    return {"itens": len(ok), "falhas": len(pendentes) - len(ok), "tokens_entrada": entrada,
            "tokens_saida": saida, "custo_usd": custo}


def pendencias() -> dict:
    with engine().connect() as con:
        return dict(con.execute(text("""
            SELECT count(*) FILTER (WHERE p.materia_principal AND e.id_proposicao IS NULL) AS sem_embedding,
                   count(*) FILTER (WHERE p.materia_principal AND p.resumo_ia IS NULL)     AS sem_resumo
            FROM proposicoes p LEFT JOIN proposicao_embeddings e ON e.id_proposicao = p.id""")).mappings().one())


def projetar_custo(amostra: dict, pendentes: int) -> float:
    """Custo unitário da amostra x itens pendentes."""
    if not amostra.get("itens"):
        return 0.0
    return amostra["custo_usd"] / amostra["itens"] * pendentes


def rodar(limite: int | None = None) -> dict:
    """Caminho A + caminho B em sequência."""
    garantir_embeddings_temas()
    emb = embeddings_proposicoes(limite)
    classificadas = classificar()
    res = resumir(limite)
    return {"embeddings": emb, "classificadas": classificadas, "resumos": res}

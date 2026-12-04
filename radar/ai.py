"""Etapa 4 - Camada de IA.

Caminho A: classificação temática por embeddings (OpenAI text-embedding-3-small + pgvector).
Caminho B: resumo executivo + nota de impacto por LLM (OpenAI, saída JSON).

Toda chamada registra tokens e custo em ia_custos. Antes de rodar em lote, use --amostra 10
para medir o custo unitário e projetar o total (regra de ouro do desafio).
"""

from __future__ import annotations

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor

from openai import OpenAI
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
        with engine().begin() as con:
            con.execute(text("""
                INSERT INTO proposicao_embeddings (id_proposicao, texto_hash, modelo, embedding)
                VALUES (:id, :h, :m, CAST(:v AS vector))
                ON CONFLICT (id_proposicao) DO UPDATE SET texto_hash = EXCLUDED.texto_hash,
                    modelo = EXCLUDED.modelo, embedding = EXCLUDED.embedding, criado_em = now()"""),
                [{"id": pid, "h": h, "m": config.OPENAI_EMBEDDING_MODEL, "v": _vetor_sql(v)}
                 for (pid, _, h), v in zip(lote, vetores)])
    custo = registrar_custo("embedding_proposicoes", config.OPENAI_EMBEDDING_MODEL,
                            len(pendentes), total_tokens) if pendentes else 0.0
    return {"itens": len(pendentes), "tokens": total_tokens, "custo_usd": custo}


def classificar() -> int:
    """Similaridade de cosseno no próprio Postgres (pgvector, operador <=>). Grava top-1 e top-2."""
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
       SET tema_ia_id = top.tema1, tema_ia_score = top.score1, tema_ia_segundo_id = top.tema2,
           -- tema mudou: o resumo antigo foi feito com outro contexto, refaz
           resumo_ia = CASE WHEN p.tema_ia_id IS DISTINCT FROM top.tema1 THEN NULL ELSE p.resumo_ia END
      FROM top
     WHERE p.id = top.id_proposicao
    """
    with engine().begin() as con:
        return con.execute(text(sql)).rowcount


# ------------------------------------------------------------------ caminho B

def _resumir_um(cli: OpenAI, p: dict) -> dict:
    msg = prompts.USUARIO_RESUMO.format(
        identificacao=f"{p['sigla_tipo']} {p['numero']}/{p['ano']}",
        descricao_tipo=p["descricao_tipo"] or config.TIPOS_PRINCIPAIS.get(p["sigla_tipo"], ""),
        regime=p["regime"] or "não informado", situacao=p["situacao"] or "não informada",
        tema=p["tema"] or "não classificado", ementa=p["ementa"], keywords=p["keywords"] or "nenhuma")
    resp = cli.chat.completions.create(
        model=config.OPENAI_CHAT_MODEL, temperature=0.2, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": prompts.SISTEMA_RESUMO}, {"role": "user", "content": msg}])
    dados = json.loads(resp.choices[0].message.content)
    impacto = int(dados.get("impacto", 0))
    if not 1 <= impacto <= 5:
        raise ValueError(f"impacto fora da escala: {impacto}")
    setores = dados.get("setores") or []
    return {"id": p["id"], "resumo": str(dados["resumo"]).strip(), "impacto": impacto,
            "justificativa": str(dados.get("justificativa", "")).strip(),
            "setores": ", ".join(setores) if isinstance(setores, list) else str(setores),
            "entrada": resp.usage.prompt_tokens, "saida": resp.usage.completion_tokens}


def resumir(limite: int | None = None, workers: int = 4) -> dict:
    cli = _cliente()
    with engine().connect() as con:
        pendentes = [dict(r) for r in con.execute(text(f"""
            SELECT p.id, p.sigla_tipo, p.numero, p.ano, p.ementa, p.keywords, p.regime, p.situacao,
                   p.descricao_tipo, t.nome AS tema
            FROM proposicoes p LEFT JOIN temas t ON t.id = p.tema_ia_id
            WHERE p.materia_principal AND p.ementa IS NOT NULL AND p.resumo_ia IS NULL
            ORDER BY p.data_apresentacao DESC {'LIMIT :lim' if limite else ''}"""),
            {"lim": limite}).mappings().all()]
    if not pendentes:
        return {"itens": 0, "custo_usd": 0.0, "falhas": 0}

    def tentar(p: dict) -> dict | None:
        try:
            return _resumir_um(cli, p)
        except Exception as erro:  # uma resposta ruim não derruba o lote
            log.warning("Resumo falhou para %s: %s", p["id"], erro)
            return None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        resultados = list(ex.map(tentar, pendentes))
    ok = [r for r in resultados if r]
    with engine().begin() as con:
        con.execute(text("""
            UPDATE proposicoes SET resumo_ia = :resumo, impacto_ia = :impacto,
                   impacto_justificativa = :justificativa, setores_afetados = :setores,
                   ia_processado_em = now() WHERE id = :id"""), ok) if ok else None
    entrada, saida = sum(r["entrada"] for r in ok), sum(r["saida"] for r in ok)
    custo = registrar_custo("resumo", config.OPENAI_CHAT_MODEL, len(ok), entrada, saida) if ok else 0.0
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

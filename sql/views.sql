-- Visões de negócio: é aqui que a IA vira produto (relatório, alerta, ranking).
-- Recriadas a cada execução do pipeline.

DROP VIEW IF EXISTS vw_alertas_pendentes, vw_acuracia_ia, vw_temas_semana,
    vw_autoria_deputados, vw_participacao_partidos, vw_despesas_deputados,
    vw_proposicoes_enriquecidas CASCADE;

-- Proposição + tema + score de relevância usado no ranking "top 5 da semana".
-- relevância = impacto da IA (1-5) x peso do tipo + bônus de urgência + bônus de tema crítico
CREATE VIEW vw_proposicoes_enriquecidas AS
SELECT
    p.id,
    p.sigla_tipo || ' ' || p.numero || '/' || p.ano          AS identificacao,
    p.sigla_tipo, p.numero, p.ano, p.ementa, p.data_apresentacao,
    p.materia_principal, p.regime, p.situacao, p.keywords,
    t.nome                                                    AS tema,
    t.critico                                                 AS tema_critico,
    p.tema_ia_score,
    t2.nome                                                   AS tema_secundario,
    p.resumo_ia, p.impacto_ia, p.impacto_justificativa, p.setores_afetados,
    (p.regime ILIKE '%urg%')                                  AS urgente,
    round((
        coalesce(p.impacto_ia, 2) *
        CASE p.sigla_tipo WHEN 'PEC' THEN 1.5 WHEN 'MPV' THEN 1.4 WHEN 'PLV' THEN 1.3
                          WHEN 'PLP' THEN 1.3 WHEN 'PL' THEN 1.0 WHEN 'PDL' THEN 0.7 ELSE 0.5 END
        + CASE WHEN p.regime ILIKE '%urg%' THEN 1 ELSE 0 END
        + CASE WHEN t.critico THEN 1 ELSE 0 END
    )::numeric, 2)                                            AS relevancia,
    'https://www.camara.leg.br/proposicoesWeb/fichadetramitacao?idProposicao=' || p.id AS url_camara,
    (SELECT string_agg(a.nome_autor, ', ' ORDER BY a.ordem)
       FROM proposicao_autores a WHERE a.id_proposicao = p.id AND a.ordem <= 3) AS autores
FROM proposicoes p
LEFT JOIN temas t  ON t.id  = p.tema_ia_id
LEFT JOIN temas t2 ON t2.id = p.tema_ia_segundo_id;

-- Regra de alerta: matéria principal recente, já analisada pela IA, ainda não alertada, e
-- (tema crítico com impacto >= 3) OU impacto máximo OU regime de urgência.
CREATE VIEW vw_alertas_pendentes AS
SELECT e.*
FROM vw_proposicoes_enriquecidas e
WHERE e.materia_principal
  AND e.resumo_ia IS NOT NULL
  AND e.data_apresentacao >= now() - interval '7 days'
  AND ((e.tema_critico AND e.impacto_ia >= 3) OR e.impacto_ia >= 5 OR e.urgente)
  AND NOT EXISTS (SELECT 1 FROM alertas_enviados a WHERE a.id_proposicao = e.id AND a.canal = 'telegram')
ORDER BY e.relevancia DESC;

-- Indicador que ninguém media: quantas matérias por tema entram por semana.
CREATE VIEW vw_temas_semana AS
SELECT date_trunc('week', p.data_apresentacao)::date AS semana,
       coalesce(t.nome, 'Sem classificação')        AS tema,
       count(*)                                     AS proposicoes,
       round(avg(p.impacto_ia), 2)                  AS impacto_medio
FROM proposicoes p
LEFT JOIN temas t ON t.id = p.tema_ia_id
WHERE p.materia_principal
GROUP BY 1, 2;

-- Qual deputado é mais ativo (autoria de matérias principais).
CREATE VIEW vw_autoria_deputados AS
SELECT d.id, d.nome, d.sigla_partido, d.sigla_uf,
       count(DISTINCT a.id_proposicao)                                   AS materias_autoria,
       count(DISTINCT a.id_proposicao) FILTER (WHERE a.ordem = 1)        AS como_primeiro_autor
FROM proposicao_autores a
JOIN deputados d   ON d.id = a.id_deputado
JOIN proposicoes p ON p.id = a.id_proposicao AND p.materia_principal
GROUP BY d.id, d.nome, d.sigla_partido, d.sigla_uf;

-- Qual partido vota mais: participação em votações nominais, normalizada pelo tamanho da bancada.
CREATE VIEW vw_participacao_partidos AS
WITH nominais AS (SELECT count(*) AS total FROM votacoes WHERE nominal),
bancada AS (SELECT sigla_partido, count(*) AS deputados FROM deputados GROUP BY sigla_partido)
SELECT b.sigla_partido,
       b.deputados,
       count(v.*)                                                     AS votos_registrados,
       round(100.0 * count(v.*) / nullif(b.deputados * n.total, 0), 1) AS participacao_pct,
       count(v.*) FILTER (WHERE v.tipo_voto = 'Sim')                  AS votos_sim,
       count(v.*) FILTER (WHERE v.tipo_voto = 'Não')                  AS votos_nao
FROM bancada b
CROSS JOIN nominais n
LEFT JOIN deputados d ON d.sigla_partido = b.sigla_partido
LEFT JOIN votos v     ON v.id_deputado = d.id
GROUP BY b.sigla_partido, b.deputados, n.total;

CREATE VIEW vw_despesas_deputados AS
SELECT d.id, d.nome, d.sigla_partido, d.sigla_uf, x.ano, x.mes,
       count(*)                                    AS documentos,
       sum(x.valor_liquido)                        AS total_liquido,
       sum(x.valor_glosa)                          AS total_glosado
FROM despesas x
JOIN deputados d ON d.id = x.id_deputado
GROUP BY d.id, d.nome, d.sigla_partido, d.sigla_uf, x.ano, x.mes;

-- Acurácia da IA: o tema escolhido está entre os temas oficiais (mapeados) que a Câmara indexou?
-- Compara as duas abordagens: só embedding (caminho A puro) e híbrido embedding + LLM.
CREATE VIEW vw_acuracia_ia AS
SELECT p.id, p.sigla_tipo, p.ementa,
       ti.nome                                                         AS tema_ia,
       te.nome                                                         AS tema_embedding,
       tl.nome                                                         AS tema_llm,
       string_agg(DISTINCT tm.nome, '; ')                              AS temas_oficiais_mapeados,
       bool_or(m.tema_id = p.tema_ia_id)                               AS acertou_top1,
       bool_or(m.tema_id = p.tema_embedding_id)                        AS acertou_embedding,
       bool_or(m.tema_id IN (p.tema_embedding_id, p.tema_ia_segundo_id)) AS acertou_embedding_top2,
       CASE WHEN p.tema_llm_id IS NOT NULL THEN bool_or(m.tema_id = p.tema_llm_id) END AS acertou_llm
FROM proposicoes p
JOIN proposicao_temas_oficiais o ON o.id_proposicao = p.id
JOIN temas_mapa_oficial m        ON m.tema_oficial = o.tema
JOIN temas tm                    ON tm.id = m.tema_id
JOIN temas ti                    ON ti.id = p.tema_ia_id
LEFT JOIN temas te               ON te.id = p.tema_embedding_id
LEFT JOIN temas tl               ON tl.id = p.tema_llm_id
WHERE p.tema_ia_id IS NOT NULL
GROUP BY p.id, p.sigla_tipo, p.ementa, ti.nome, te.nome, tl.nome;

# 02 · Modelo de dados (Etapa 3)

Modelo dimensional simples no PostgreSQL 18 com a extensão **pgvector**. Definição completa em
[`sql/schema.sql`](../sql/schema.sql) e visões de negócio em [`sql/views.sql`](../sql/views.sql).

- **Fatos** (eventos no tempo, só IDs e números): `proposicoes`, `votacoes`, `votos`, `despesas`
- **Dimensões** (cadastros): `deputados`, `partidos`, `temas`
- **Pontes** (N:N): `proposicao_autores`, `proposicao_temas_oficiais`
- **IA**: `proposicao_embeddings` (vetor 1536), colunas `tema_ia_*`, `resumo_ia`, `impacto_ia` em `proposicoes`
- **Operação**: `pipeline_execucoes`, `qualidade_rejeicoes`, `ia_custos`, `alertas_enviados`

```mermaid
erDiagram
    partidos ||--o{ deputados : "id_partido"
    deputados ||--o{ votos : "id_deputado"
    deputados ||--o{ despesas : "id_deputado"
    deputados ||--o{ proposicao_autores : "id_deputado"
    votacoes ||--o{ votos : "id_votacao"
    proposicoes ||--o{ votacoes : "id_proposicao"
    proposicoes ||--o{ proposicao_autores : "id_proposicao"
    proposicoes ||--o{ proposicao_temas_oficiais : "id_proposicao"
    proposicoes ||--|| proposicao_embeddings : "id_proposicao"
    temas ||--o{ proposicoes : "tema_ia_id"
    temas ||--o{ temas_mapa_oficial : "tema_id"
    proposicoes ||--o{ alertas_enviados : "id_proposicao"

    partidos {
        int id PK
        text sigla
        text nome
    }
    deputados {
        int id PK
        text nome
        text sigla_partido
        int id_partido FK
        char sigla_uf
    }
    temas {
        smallint id PK
        text nome
        text descricao
        bool critico
        vector embedding
    }
    proposicoes {
        int id PK
        text sigla_tipo
        int numero
        int ano
        text ementa
        timestamp data_apresentacao
        bool materia_principal
        text regime
        text situacao
        smallint tema_ia_id FK
        real tema_ia_score
        text resumo_ia
        smallint impacto_ia
    }
    votacoes {
        text id PK
        date data
        text sigla_orgao
        text descricao
        int id_proposicao FK
        bool nominal
        int votos_sim
        int votos_nao
    }
    votos {
        text id_votacao PK
        int id_deputado PK
        text tipo_voto
        text sigla_partido
    }
    despesas {
        text chave PK
        int id_deputado FK
        smallint ano
        smallint mes
        text tipo_despesa
        numeric valor_liquido
        numeric valor_glosa
    }
```

## Tabelas

| Tabela | Grão | Chave | Observação |
|---|---|---|---|
| `partidos` | 1 partido | `id` | |
| `deputados` | 1 deputado | `id` | Inclui ex-deputados que votaram na janela. |
| `temas` | 1 tema da taxonomia | `id` | 13 temas de negócio, com descrição e embedding. `critico` vem de `TEMAS_CRITICOS`. |
| `temas_mapa_oficial` | 1 tema oficial da Câmara | `tema_oficial` | De-para para medir a acurácia. |
| `proposicoes` | 1 proposição | `id` | Todas as ~8.500 do período; `materia_principal` marca PL/PLP/PEC/MPV/PLV/PDL. |
| `proposicao_embeddings` | 1 matéria principal | `id_proposicao` | `texto_hash` evita reembedar o que não mudou. |
| `proposicao_autores` | 1 autor de 1 proposição | `id_proposicao, ordem, nome_autor` | `id_deputado` nulo quando o autor é comissão ou Executivo. |
| `proposicao_temas_oficiais` | 1 tema oficial de 1 proposição | `id_proposicao, cod_tema` | |
| `votacoes` | 1 votação | `id` (texto, ex.: `2405324-63`) | `nominal` = tem votos individuais. Totais de sim/não pré-calculados. |
| `votos` | 1 voto de 1 deputado | `id_votacao, id_deputado` | `sigla_partido` = partido **no momento do voto**. |
| `despesas` | 1 documento da cota | `chave` (md5 dos campos do documento) | A API não dá ID único confiável; o hash torna a carga idempotente. |
| `pipeline_execucoes` | 1 execução | `id` | Janela, status, contagens e traceback em caso de erro. |
| `qualidade_rejeicoes` | 1 regra × execução | `id` | Quantas linhas cada validação descartou, com exemplo. |
| `ia_custos` | 1 lote de IA | `id` | Tokens e custo em US$. |
| `alertas_enviados` | 1 alerta | `id_proposicao, canal` | Evita alertar duas vezes a mesma matéria. |

## Regras de validação (Pandas)

| Tabela | Regra | Ação |
|---|---|---|
| todas | chave duplicada | mantém a última ocorrência |
| `proposicoes` | id/tipo nulo, data inválida ou no futuro | descarta |
| `proposicoes` | matéria principal sem ementa | descarta (sem ementa não há IA) |
| `votacoes` | data fora da janela pedida | descarta |
| `votos` | deputado ou tipo de voto nulo | descarta |
| `despesas` | `valorDocumento` negativo ou nulo, mês fora de 1–12, deputado desconhecido | descarta |
| `despesas` | sinal do `valorLiquido` da API | ignorado: líquido = documento − glosa |
| `despesas` | glosa maior que o documento | descarta |
| `deputados` | UF diferente de 2 letras maiúsculas | descarta |

Cada descarte vai para `qualidade_rejeicoes`. Nada some em silêncio.

## Visões de negócio

| View | Pergunta |
|---|---|
| `vw_proposicoes_enriquecidas` | Proposição com tema, impacto, urgência, autores e **score de relevância** |
| `vw_alertas_pendentes` | O que precisa ir para o Telegram agora? |
| `vw_temas_semana` | Quantas matérias por tema entram por semana? |
| `vw_autoria_deputados` | Qual deputado é mais ativo? |
| `vw_participacao_partidos` | Qual partido vota mais (normalizado pela bancada)? |
| `vw_despesas_deputados` | Gasto mensal da cota por deputado |
| `vw_acuracia_ia` | A IA acertou o tema oficial da Câmara? |

Score de relevância = `impacto_ia × peso do tipo` (PEC 1,5 · MPV 1,4 · PLV/PLP 1,3 · PL 1,0 · PDL 0,7)
`+ 1` se regime de urgência `+ 1` se tema crítico.

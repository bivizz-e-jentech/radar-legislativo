# Radar Legislativo

**Pipeline de inteligência legislativa com IA sobre a API de Dados Abertos da Câmara dos Deputados.**
Projeto Integrador da Fase 1 da Pós-Graduação Xperiun (Python, Pandas, SQL, Git, n8n e IA Generativa).

[![testes](https://github.com/bivizz-e-jentech/radar-legislativo/actions/workflows/testes.yml/badge.svg)](https://github.com/bivizz-e-jentech/radar-legislativo/actions/workflows/testes.yml)

| | |
|---|---|
| 🔎 **Painel ao vivo (somente leitura)** | https://radar-legislativo.15-204-118-190.sslip.io |
| 📰 **Relatório semanal gerado pelo pipeline** | https://radar-legislativo.15-204-118-190.sslip.io/relatorio |
| 🗄️ **Tabelas do banco, navegáveis** | https://radar-legislativo.15-204-118-190.sslip.io/tabelas |
| ⚙️ **API (OpenAPI)** | https://radar-legislativo.15-204-118-190.sslip.io/docs |

---

## O problema

A **Bússola Pública** (consultoria fictícia) vende um relatório semanal de inteligência legislativa por
R$ 15 mil/mês por cliente. Hoje, dois analistas leem o site da Câmara o dia inteiro:

- não existe base de dados (planilhas pessoais) nem histórico;
- cada analista classifica os temas do seu jeito;
- os alertas dependem da memória de quem leu;
- nenhum indicador é medido.

**O problema não é falta de dado. É falta de engenharia de dados.**

## A solução

Um pipeline que roda sozinho, do início ao fim:

```mermaid
flowchart LR
  API[(API Dados Abertos<br/>Câmara)] -->|requests + paginação<br/>retry exponencial| RAW[/JSON bruto<br/>data/raw/]
  RAW -->|Pandas: validação,<br/>limpeza, dedup| PG[(PostgreSQL 18<br/>+ pgvector)]
  PG -->|ementas| EMB[Embeddings<br/>text-embedding-3-small]
  EMB -->|cosseno no pgvector<br/>top-3 candidatos| LLM[LLM gpt-4o-mini<br/>tema final + resumo + impacto]
  LLM --> PG
  PG --> VIEWS[Views de negócio<br/>relevância, alertas, KPIs]
  VIEWS --> WEB[Painel + API<br/>FastAPI]
  WEB -->|POST /api/pipeline/run 06h| N8N{{n8n}}
  N8N -->|alerta tema crítico| TG[Telegram]
  N8N -->|segunda 07h| MAIL[E-mail: relatório semanal]
```

| Etapa do desafio | Implementação |
|---|---|
| 1. Exploração da API | [docs/01-exploracao-api.md](docs/01-exploracao-api.md): endpoints, formato, achados que viraram decisões |
| 2. Extração com Python | [`radar/api.py`](radar/api.py), [`radar/extract.py`](radar/extract.py): `requests`, paginação por `links.next`, retry em 429/5xx, JSON bruto salvo **antes** de transformar |
| 3. Transformação e carga | [`radar/transform.py`](radar/transform.py), [`radar/load.py`](radar/load.py), [`sql/schema.sql`](sql/schema.sql): validações com Pandas, modelo fato/dimensão, upsert idempotente com SQLAlchemy |
| 4. Camada de IA | [`radar/ai.py`](radar/ai.py), [`radar/prompts.py`](radar/prompts.py): **caminhos A e B juntos**, numa classificação híbrida medida contra gabarito |
| 5. Automação e versionamento | [`n8n/`](n8n/), [`radar/web.py`](radar/web.py), [docs/03-n8n.md](docs/03-n8n.md), CI no GitHub Actions |

## Resultados

<!-- RESULTADOS -->

## Modelo de dados

Detalhes em [docs/02-modelo-de-dados.md](docs/02-modelo-de-dados.md).

- **Fatos:** `proposicoes`, `votacoes`, `votos`, `despesas`
- **Dimensões:** `deputados`, `partidos`, `temas`
- **Pontes:** `proposicao_autores`, `proposicao_temas_oficiais`
- **IA:** `proposicao_embeddings` (`vector(1536)`) e as colunas `tema_*`, `resumo_ia`, `impacto_ia`
- **Operação:** `pipeline_execucoes`, `qualidade_rejeicoes`, `ia_custos`, `alertas_enviados`
- **Views de negócio:** `vw_proposicoes_enriquecidas` (score de relevância), `vw_alertas_pendentes`,
  `vw_temas_semana`, `vw_autoria_deputados`, `vw_participacao_partidos`, `vw_despesas_deputados`, `vw_acuracia_ia`

## A camada de IA (e por que não é decoração)

**Classificação híbrida.** O embedding é barato e rápido: a similaridade de cosseno roda dentro do
Postgres (`embedding <=> tema`) e devolve os 3 temas mais próximos. O LLM recebe a ementa e esses
candidatos, escolhe o tema final, escreve o resumo de 3 linhas e dá uma nota de impacto de 1 a 5,
**justificando antes de dar a nota**.

**Medida, não opinião.** A Câmara indexa temas oficiais (32, genéricos e multi-rótulo). Um de-para
para a taxonomia de negócio da Bússola ([`radar/temas.py`](radar/temas.py)) transforma esses temas em
gabarito, e a view `vw_acuracia_ia` mede quanto cada abordagem acerta.

**Onde a IA muda a saída:**

| Sem IA | Com IA |
|---|---|
| 32 temas genéricos da Câmara, vários por proposição | 1 tema de negócio por matéria (ex.: "Tributário e Fiscal", "Tecnologia, Dados e IA") |
| Ementa jurídica | Resumo de 3 linhas para executivo |
| Todas as matérias pesam igual | Nota de impacto → score de relevância → **top 5 da semana** |
| Alguém precisa lembrar de avisar | `vw_alertas_pendentes` → **Telegram** quando entra matéria crítica |

**Prompts.** Estão em [`radar/prompts.py`](radar/prompts.py), com o histórico: a v1 foi descartada
depois da amostra de 10 (todas as notas vieram 3 e os resumos repetiam "situação não informada").

**Custo controlado.** `python -m radar ia --amostra 10` processa 10 matérias, mede o custo real e
projeta o total antes de rodar o lote. Toda chamada grava tokens e US$ em `ia_custos`.

## Decisões e por quê

| Decisão | Por quê |
|---|---|
| Carregar todas as ~8 mil proposições, mas detalhar e aplicar IA só em PL, PLP, PEC, MPV, PLV e PDL | 90% do volume é ruído processual (requerimento de pauta, parecer, emenda). Corta custo sem perder sinal. |
| Detalhar também proposições antigas votadas na janela | O que é votado nesta semana importa, mesmo que tenha sido apresentado em 2023. |
| Salvar o JSON bruto por execução em `data/raw/<execução>/` | Se a transformação quebrar, `python -m radar transformar <pasta>` reprocessa sem chamar a API. |
| Retry exponencial e no máximo 6 chamadas paralelas | A API devolve HTTP 429 sob carga; a carga de 30 dias teve mais de 100 retries e nenhuma perda. |
| `valorLiquido` negativo vira `estorno = true` (não é descartado) | É compensação legítima (ex.: bilhete aéreo). Descartar distorceria o total gasto. |
| Chave da despesa = hash dos campos do documento | A API não tem ID único confiável; o hash torna a carga idempotente. |
| Embeddings **e** LLM (caminhos A + B) | O embedding sozinho erra em ementas curtas ("Altera a Lei nº X"). O LLM corrige o tema e ainda gera resumo e impacto na mesma chamada. |
| Embedar a **descrição** do tema, não só o nome | "Saúde" vira um vetor pobre; a descrição com o vocabulário das ementas aproxima o tema da linguagem jurídica. |
| Similaridade calculada no Postgres (pgvector) | Sem trazer vetores para o Python; escala com índice se o volume crescer. |
| n8n chama a API HTTP do Radar, em vez de *Execute Command* | O n8n fica leve; o pipeline roda num único lugar (container do app). |
| Painel com usuário de banco **somente leitura** | Link público para avaliadores sem risco: o usuário tem `default_transaction_read_only` e timeout. |
| Postgres na vps-dev-01 (Docker), não no Supabase | Infraestrutura própria da Bivizz e Jen Tech, com pgvector, sem limites de plano gratuito. |

## Como rodar

Pré-requisitos: Python 3.11+, um PostgreSQL com pgvector, uma chave da OpenAI.

```bash
git clone https://github.com/bivizz-e-jentech/radar-legislativo.git
cd radar-legislativo
python -m venv .venv && .venv/Scripts/activate      # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                 # preencha DATABASE_URL e OPENAI_API_KEY

python -m radar run --dias 7 --sem-despesas --sem-ia   # 1º teste: 7 dias, sem custo
python -m radar ia --amostra 10                        # mede o custo da IA e projeta o total
python -m radar run --dias 30                          # carga completa com IA e relatório
python -m radar run --incremental                      # o que o n8n dispara todo dia
python -m radar relatorio                              # relatório em reports/
uvicorn radar.web:app --port 8300                      # painel e API locais
pytest -q                                              # testes
```

Postgres local com pgvector em um comando:

```bash
docker run -d --name radar-pg -e POSTGRES_PASSWORD=radar -e POSTGRES_DB=radar_legislativo \
  -p 5432:5432 pgvector/pgvector:pg18
```

## Estrutura

```
radar/            pacote Python (api, extract, transform, load, ai, prompts, temas, report, web, pipeline)
radar/templates/  relatório semanal (HTML para e-mail/painel e Markdown)
sql/              schema.sql (tabelas) e views.sql (visões de negócio)
n8n/              workflows exportados (.json)
deploy/           docker-compose do banco, do app e do n8n
docs/             exploração da API, modelo de dados, guia do n8n, apresentação, prints
tests/            pytest (sem rede nem banco)
```

## Próximos passos

1. Instalar o n8n na VPS e ativar os dois workflows ([guia](docs/03-n8n.md)).
2. Extrair texto do inteiro teor (PDF) para resumos mais ricos nas matérias de impacto ≥ 4.
3. Perfis de cliente: cada cliente escolhe seus temas críticos e recebe só os alertas dele.
4. Acompanhar a tramitação (mudança de situação) e alertar quando uma matéria crítica entra em pauta.
5. Índice HNSW no pgvector e busca semântica ("me mostre tudo parecido com este PL").

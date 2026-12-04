-- Radar Legislativo - modelo dimensional (Etapa 3)
-- Dimensões: partidos, deputados, temas
-- Fatos:     proposicoes, votacoes, votos, despesas
-- Pontes:    proposicao_autores, proposicao_temas_oficiais
-- Operação:  pipeline_execucoes, qualidade_rejeicoes, ia_custos, alertas_enviados
-- Idempotente: pode rodar a cada execução.

CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------- dimensões
CREATE TABLE IF NOT EXISTS partidos (
    id              integer PRIMARY KEY,
    sigla           text NOT NULL,
    nome            text NOT NULL,
    atualizado_em   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS deputados (
    id              integer PRIMARY KEY,
    nome            text NOT NULL,
    sigla_partido   text,
    id_partido      integer REFERENCES partidos(id),
    sigla_uf        char(2),
    id_legislatura  integer,
    url_foto        text,
    email           text,
    atualizado_em   timestamptz NOT NULL DEFAULT now()
);

-- Taxonomia de negócio da Bússola Pública. A descrição é o que vira embedding.
CREATE TABLE IF NOT EXISTS temas (
    id              smallint PRIMARY KEY,
    nome            text NOT NULL UNIQUE,
    descricao       text NOT NULL,
    critico         boolean NOT NULL DEFAULT false,
    embedding       vector(1536),
    modelo          text
);

-- De-para entre os 32 temas oficiais da Câmara e a taxonomia da Bússola.
-- Serve para MEDIR a acurácia da classificação por IA.
-- Tabela-semente recriada a cada execução. Um tema oficial pode valer para mais de um tema de
-- negócio (ex.: "Comunicações" cobre rádio/TV e também internet/telecom).
DROP TABLE IF EXISTS temas_mapa_oficial CASCADE;
CREATE TABLE temas_mapa_oficial (
    tema_oficial    text NOT NULL,
    tema_id         smallint NOT NULL REFERENCES temas(id),
    PRIMARY KEY (tema_oficial, tema_id)
);

-- ---------------------------------------------------------------- fatos
CREATE TABLE IF NOT EXISTS proposicoes (
    id                      integer PRIMARY KEY,
    sigla_tipo              text NOT NULL,
    numero                  integer,
    ano                     integer,
    ementa                  text,
    data_apresentacao       timestamp,
    materia_principal       boolean NOT NULL DEFAULT false,
    descricao_tipo          text,
    keywords                text,
    regime                  text,
    situacao                text,
    orgao_situacao          text,
    data_ultima_tramitacao  timestamp,
    url_inteiro_teor        text,
    -- camada de IA (Etapa 4)
    tema_ia_id              smallint REFERENCES temas(id),
    tema_ia_score           real,
    tema_ia_segundo_id      smallint REFERENCES temas(id),
    resumo_ia               text,
    impacto_ia              smallint CHECK (impacto_ia BETWEEN 1 AND 5),
    impacto_justificativa   text,
    setores_afetados        text,
    ia_processado_em        timestamptz,
    carregado_em            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_proposicoes_data ON proposicoes (data_apresentacao);
CREATE INDEX IF NOT EXISTS ix_proposicoes_tema ON proposicoes (tema_ia_id);

CREATE TABLE IF NOT EXISTS proposicao_embeddings (
    id_proposicao   integer PRIMARY KEY REFERENCES proposicoes(id) ON DELETE CASCADE,
    texto_hash      text NOT NULL,
    modelo          text NOT NULL,
    embedding       vector(1536) NOT NULL,
    criado_em       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS proposicao_autores (
    id_proposicao   integer NOT NULL REFERENCES proposicoes(id) ON DELETE CASCADE,
    ordem           smallint NOT NULL,
    nome_autor      text NOT NULL,
    tipo_autor      text,
    id_deputado     integer REFERENCES deputados(id),
    proponente      boolean,
    PRIMARY KEY (id_proposicao, ordem, nome_autor)
);

CREATE TABLE IF NOT EXISTS proposicao_temas_oficiais (
    id_proposicao   integer NOT NULL REFERENCES proposicoes(id) ON DELETE CASCADE,
    cod_tema        integer NOT NULL,
    tema            text NOT NULL,
    PRIMARY KEY (id_proposicao, cod_tema)
);

CREATE TABLE IF NOT EXISTS votacoes (
    id                      text PRIMARY KEY,
    data                    date NOT NULL,
    data_hora_registro      timestamp,
    sigla_orgao             text,
    descricao               text,
    aprovacao               smallint,
    id_proposicao           integer REFERENCES proposicoes(id),
    nominal                 boolean NOT NULL DEFAULT false,
    votos_sim               integer NOT NULL DEFAULT 0,
    votos_nao               integer NOT NULL DEFAULT 0,
    votos_outros            integer NOT NULL DEFAULT 0,
    carregado_em            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_votacoes_data ON votacoes (data);

CREATE TABLE IF NOT EXISTS votos (
    id_votacao      text NOT NULL REFERENCES votacoes(id) ON DELETE CASCADE,
    id_deputado     integer NOT NULL REFERENCES deputados(id),
    tipo_voto       text NOT NULL,
    sigla_partido   text,          -- partido do deputado no momento do voto
    data_registro   timestamp,
    PRIMARY KEY (id_votacao, id_deputado)
);

CREATE TABLE IF NOT EXISTS despesas (
    chave               text PRIMARY KEY,   -- hash estável do documento
    id_deputado         integer NOT NULL REFERENCES deputados(id),
    ano                 smallint NOT NULL,
    mes                 smallint NOT NULL,
    tipo_despesa        text NOT NULL,
    data_documento      date,
    valor_documento     numeric(12,2) NOT NULL,
    valor_liquido       numeric(12,2) NOT NULL,
    valor_glosa         numeric(12,2),
    nome_fornecedor     text,
    cnpj_cpf_fornecedor text,
    url_documento       text,
    carregado_em        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_despesas_dep_mes ON despesas (id_deputado, ano, mes);

-- ---------------------------------------------------------------- operação
CREATE TABLE IF NOT EXISTS pipeline_execucoes (
    id              serial PRIMARY KEY,
    iniciado_em     timestamptz NOT NULL DEFAULT now(),
    finalizado_em   timestamptz,
    janela_inicio   date NOT NULL,
    janela_fim      date NOT NULL,
    status          text NOT NULL DEFAULT 'rodando',  -- rodando | sucesso | erro
    pasta_raw       text,
    contagens       jsonb,
    erro            text
);

CREATE TABLE IF NOT EXISTS qualidade_rejeicoes (
    id              serial PRIMARY KEY,
    execucao_id     integer REFERENCES pipeline_execucoes(id) ON DELETE CASCADE,
    tabela          text NOT NULL,
    regra           text NOT NULL,
    quantidade      integer NOT NULL,
    exemplo         text
);

CREATE TABLE IF NOT EXISTS ia_custos (
    id              serial PRIMARY KEY,
    executado_em    timestamptz NOT NULL DEFAULT now(),
    etapa           text NOT NULL,      -- embedding_temas | embedding_proposicoes | resumo
    modelo          text NOT NULL,
    itens           integer NOT NULL,
    tokens_entrada  integer NOT NULL DEFAULT 0,
    tokens_saida    integer NOT NULL DEFAULT 0,
    custo_usd       numeric(10,6) NOT NULL
);

-- Migração v1.1: classificação híbrida. Embedding propõe candidatos; o LLM decide.
-- tema_ia_id continua sendo o tema FINAL (LLM quando houver, senão embedding).
ALTER TABLE proposicoes ADD COLUMN IF NOT EXISTS tema_embedding_id smallint REFERENCES temas(id);
ALTER TABLE proposicoes ADD COLUMN IF NOT EXISTS tema_llm_id smallint REFERENCES temas(id);
-- Migração v1.2: "estorno" partia de uma premissa errada (o sinal do valorLiquido da API é invertido).
DROP VIEW IF EXISTS vw_despesas_deputados;
ALTER TABLE despesas DROP COLUMN IF EXISTS estorno;

CREATE TABLE IF NOT EXISTS alertas_enviados (
    id_proposicao   integer NOT NULL REFERENCES proposicoes(id),
    canal           text NOT NULL,      -- telegram | email
    enviado_em      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id_proposicao, canal)
);

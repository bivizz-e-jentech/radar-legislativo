"""Configuração central. Tudo que é segredo vem do .env; o resto é decisão de projeto."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

API_BASE = "https://dadosabertos.camara.leg.br/api/v2"
ITENS_POR_PAGINA = 100  # máximo aceito pela API da Câmara
TIMEOUT_HTTP = 60
MAX_TENTATIVAS = 5
WORKERS_HTTP = 6  # chamadas paralelas: educado com o servidor da Câmara e ainda rápido

DIR_DADOS = RAIZ / "data"
DIR_RAW = DIR_DADOS / "raw"
DIR_RELATORIOS = RAIZ / "reports"

DATABASE_URL = os.getenv("DATABASE_URL", "")
DATABASE_URL_LEITURA = os.getenv("DATABASE_URL_LEITURA") or DATABASE_URL

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
OPENAI_CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
EMBEDDING_DIM = 1536

# Preço em US$ por 1 milhão de tokens (tabela pública da OpenAI). Usado para medir custo.
PRECOS_USD_POR_MTOK = {
    "text-embedding-3-small": {"entrada": 0.02, "saida": 0.0},
    "text-embedding-3-large": {"entrada": 0.13, "saida": 0.0},
    "gpt-4o-mini": {"entrada": 0.15, "saida": 0.60},
    "gpt-4.1-mini": {"entrada": 0.40, "saida": 1.60},
    "gpt-4.1-nano": {"entrada": 0.10, "saida": 0.40},
}

# Decisão: das ~8.500 proposições que entram em 30 dias, a maioria é ruído processual
# (requerimentos de pauta, pareceres, emendas). O cliente da Bússola Pública quer as
# MATÉRIAS que podem virar norma. Tudo é carregado no banco; só estas recebem
# detalhamento e IA.
TIPOS_PRINCIPAIS = {
    "PEC": "Proposta de Emenda à Constituição",
    "PLP": "Projeto de Lei Complementar",
    "PL": "Projeto de Lei",
    "MPV": "Medida Provisória",
    "PLV": "Projeto de Lei de Conversão",
    "PDL": "Projeto de Decreto Legislativo",
}
# Peso do tipo no ranking de relevância (PEC mexe na Constituição; MPV já vale como lei).
PESO_TIPO = {"PEC": 1.5, "MPV": 1.4, "PLV": 1.3, "PLP": 1.3, "PL": 1.0, "PDL": 0.7}

TEMAS_CRITICOS = [
    t.strip()
    for t in os.getenv("TEMAS_CRITICOS", "Tributário e Fiscal;Tecnologia, Dados e IA").split(";")
    if t.strip()
]

RADAR_API_TOKEN = os.getenv("RADAR_API_TOKEN", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

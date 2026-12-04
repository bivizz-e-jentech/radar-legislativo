"""Cliente da API de Dados Abertos da Câmara: paginação, retry e salvamento do JSON bruto."""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable

import requests

from radar import config

log = logging.getLogger(__name__)

STATUS_REPETIVEIS = {429, 500, 502, 503, 504}


class ErroApiCamara(RuntimeError):
    pass


class CamaraClient:
    """Faz GET na API da Câmara com retry exponencial e segue o link `next` até o fim."""

    def __init__(self, base: str = config.API_BASE, sessao: requests.Session | None = None):
        self.base = base.rstrip("/")
        self.sessao = sessao or requests.Session()
        self.sessao.headers.update(
            {"Accept": "application/json", "User-Agent": "radar-legislativo/1.0 (projeto educacional)"}
        )
        self.chamadas = 0

    def _url(self, caminho: str) -> str:
        return caminho if caminho.startswith("http") else f"{self.base}/{caminho.lstrip('/')}"

    def get(self, caminho: str, params: dict | None = None) -> dict:
        url = self._url(caminho)
        ultimo_erro: Exception | None = None
        for tentativa in range(1, config.MAX_TENTATIVAS + 1):
            try:
                self.chamadas += 1
                resp = self.sessao.get(url, params=params, timeout=config.TIMEOUT_HTTP)
                if resp.status_code in STATUS_REPETIVEIS:
                    raise ErroApiCamara(f"HTTP {resp.status_code} em {resp.url}")
                if resp.status_code == 404:
                    return {"dados": [], "links": []}
                resp.raise_for_status()
                return resp.json()
            except (requests.ConnectionError, requests.Timeout, ErroApiCamara, ValueError) as erro:
                ultimo_erro = erro
                espera = min(2**tentativa, 30)
                log.warning("Tentativa %s/%s falhou (%s). Nova tentativa em %ss",
                            tentativa, config.MAX_TENTATIVAS, erro, espera)
                time.sleep(espera)
        raise ErroApiCamara(f"Falhou após {config.MAX_TENTATIVAS} tentativas: {url}") from ultimo_erro

    def paginar(self, caminho: str, params: dict | None = None) -> list[dict]:
        """Percorre todas as páginas. A API devolve `links` com rel=next enquanto houver página."""
        params = {**(params or {}), "itens": config.ITENS_POR_PAGINA}
        url: str | None = self._url(caminho)
        registros: list[dict] = []
        pagina = 0
        while url:
            corpo = self.get(url, params=params if pagina == 0 else None)
            dados = corpo.get("dados", [])
            registros.extend(dados if isinstance(dados, list) else [dados])
            url = next((l["href"] for l in corpo.get("links", []) if l.get("rel") == "next"), None)
            pagina += 1
        log.debug("%s: %s registros em %s páginas", caminho, len(registros), pagina)
        return registros

    def em_paralelo(self, funcao: Callable[[Any], Any], itens: Iterable[Any],
                    workers: int = config.WORKERS_HTTP) -> list[Any]:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            return list(executor.map(funcao, itens))


def salvar_json(caminho: Path, conteudo: Any) -> Path:
    """Grava o JSON bruto antes de qualquer transformação (camada raw)."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(conteudo, ensure_ascii=False, indent=1), encoding="utf-8")
    return caminho


def ler_json(caminho: Path) -> Any:
    return json.loads(caminho.read_text(encoding="utf-8"))

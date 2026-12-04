"""Testes que não dependem de rede nem de banco: rodam em qualquer máquina com `pytest`."""

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from radar import ai, transform
from radar.api import CamaraClient
from radar.extract import meses_da_janela

RAIZ = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- extração

class RespostaFalsa:
    def __init__(self, corpo, status=200):
        self._corpo, self.status_code, self.url = corpo, status, "fake"

    def json(self):
        return self._corpo

    def raise_for_status(self):
        pass


class SessaoFalsa:
    """Simula 3 páginas da API, com um 429 no meio para exercitar o retry."""

    def __init__(self):
        self.headers, self.chamadas = {}, []
        self.respostas = [
            RespostaFalsa({"dados": [{"id": 1}, {"id": 2}], "links": [{"rel": "next", "href": "http://x/p2"}]}),
            RespostaFalsa({}, status=429),
            RespostaFalsa({"dados": [{"id": 3}], "links": [{"rel": "next", "href": "http://x/p3"}]}),
            RespostaFalsa({"dados": [{"id": 4}], "links": [{"rel": "self", "href": "http://x/p3"}]}),
        ]

    def get(self, url, params=None, timeout=None):
        self.chamadas.append(url)
        return self.respostas.pop(0)


def test_paginacao_segue_links_e_repete_apos_429(monkeypatch):
    monkeypatch.setattr("radar.api.time.sleep", lambda s: None)
    cli = CamaraClient(sessao=SessaoFalsa())
    registros = cli.paginar("proposicoes")
    assert [r["id"] for r in registros] == [1, 2, 3, 4]
    assert cli.chamadas == 4  # 3 páginas + 1 retry


def test_meses_da_janela_cruza_ano():
    assert meses_da_janela(date(2026, 11, 20), date(2027, 1, 5)) == [(2026, 11), (2026, 12), (2027, 1)]


# ---------------------------------------------------------------- transformação

def test_despesas_recalcula_liquido_e_rejeita_documento_negativo():
    base = {"idDeputado": 10, "ano": 2026, "mes": 11, "tipoDespesa": "PASSAGEM AÉREA", "codDocumento": "1",
            "numDocumento": "A", "parcela": 0, "cnpjCpfFornecedor": "1", "dataDocumento": "2026-11-03T00:00:00",
            "valorGlosa": 0, "nomeFornecedor": "CIA", "urlDocumento": None}
    raw = [
        {**base, "valorDocumento": 100.0, "valorLiquido": 100.0},
        {**base, "codDocumento": "2", "valorDocumento": 50.0, "valorLiquido": -50.0, "valorGlosa": 10.0},  # sinal da API invertido
        {**base, "codDocumento": "3", "valorDocumento": -5.0, "valorLiquido": -5.0},    # inválido: sai
        {**base, "valorDocumento": 100.0, "valorLiquido": 100.0},                       # duplicado: sai
        {**base, "codDocumento": "4", "idDeputado": 99, "valorDocumento": 1.0, "valorLiquido": 1.0},  # deputado desconhecido
    ]
    q = transform.Qualidade()
    df = transform.despesas(raw, {10}, q)
    assert len(df) == 2
    assert sorted(df["valor_liquido"]) == [40.0, 100.0]  # documento - glosa, nunca o sinal da API
    regras = {r["regra"]: r["quantidade"] for r in q.rejeicoes}
    assert regras == {"valor do documento negativo": 1, "deputado desconhecido": 1, "duplicado em chave": 1}


def test_proposicoes_valida_data_ementa_e_marca_materia_principal():
    raw = [
        {"id": 1, "siglaTipo": "PL", "numero": 1, "ano": 2026, "ementa": "Altera  a lei ", "dataApresentacao": "2026-11-10T10:00"},
        {"id": 2, "siglaTipo": "REQ", "numero": 2, "ano": 2026, "ementa": "", "dataApresentacao": "2026-11-10T10:00"},
        {"id": 3, "siglaTipo": "PL", "numero": 3, "ano": 2026, "ementa": None, "dataApresentacao": "2026-11-10T10:00"},
        {"id": 4, "siglaTipo": "PEC", "numero": 4, "ano": 2026, "ementa": "X", "dataApresentacao": "2031-01-01T10:00"},
        {"id": 5, "siglaTipo": "PEC", "numero": 5, "ano": 2026, "ementa": "Y", "dataApresentacao": None},
    ]
    q = transform.Qualidade()
    df = transform.proposicoes(raw, [], q, date(2026, 11, 1), date(2026, 11, 30))
    assert df["id"].tolist() == [1, 2]
    assert df["materia_principal"].tolist() == [True, False]
    assert df.loc[df["id"] == 1, "ementa"].item() == "Altera a lei"
    assert {r["regra"] for r in q.rejeicoes} == {
        "data de apresentação inválida", "data de apresentação no futuro", "matéria principal sem ementa"}


def test_proposicao_votada_fora_da_janela_entra_pelos_detalhes():
    detalhes = [{"id": 77, "autores": [], "temas": [], "detalhe": {
        "id": 77, "siglaTipo": "PL", "numero": 9, "ano": 2023, "ementa": "Antiga mas votada agora",
        "dataApresentacao": "2023-05-01T10:00", "statusProposicao": {"regime": "Urgência (Art. 155, RICD)"}}}]
    df = transform.proposicoes([], detalhes, transform.Qualidade(), date(2026, 11, 1), date(2026, 11, 30))
    assert df["id"].tolist() == [77]
    assert df["regime"].item().startswith("Urgência")


def test_votacoes_conta_votos_e_descarta_fora_da_janela():
    voto = lambda i, t: {"tipoVoto": t, "dataRegistroVoto": "2026-11-10T20:00:00",
                         "deputado_": {"id": i, "siglaPartido": "ABC"}}
    raw = [
        {"id": "v1", "resumo": {"id": "v1", "data": "2026-11-10", "siglaOrgao": "PLEN", "aprovacao": 1,
                                "uriProposicaoObjeto": "https://x/proposicoes/5"},
         "detalhe": {}, "votos": [voto(1, "Sim"), voto(2, "Não"), voto(3, "Abstenção"), voto(3, "Abstenção")]},
        {"id": "v2", "resumo": {"id": "v2", "data": "2025-01-01"}, "detalhe": {}, "votos": []},
    ]
    q = transform.Qualidade()
    vot, votos = transform.votacoes(raw, {5}, q, date(2026, 11, 1), date(2026, 11, 30))
    linha = vot.iloc[0]
    assert len(vot) == 1 and linha["nominal"] and linha["id_proposicao"] == 5
    assert (linha["votos_sim"], linha["votos_nao"], linha["votos_outros"]) == (1, 1, 2)
    assert len(votos) == 3  # voto duplicado removido


# ---------------------------------------------------------------- IA

def test_custo_da_ia_segue_tabela_de_precos():
    assert ai.custo_usd("text-embedding-3-small", 1_000_000) == pytest.approx(0.02)
    assert ai.custo_usd("gpt-4o-mini", 1_000_000, 1_000_000) == pytest.approx(0.75)
    assert ai.projetar_custo({"itens": 10, "custo_usd": 0.001}, 700) == pytest.approx(0.07)


def test_texto_da_proposicao_inclui_tipo_e_keywords():
    t = ai.texto_proposicao("PLP", "Altera o Simples Nacional", "tributo, microempresa")
    assert t.startswith("Projeto de Lei Complementar: Altera o Simples Nacional")
    assert "Palavras-chave: tributo, microempresa" in t


# ---------------------------------------------------------------- n8n

@pytest.mark.parametrize("arquivo", sorted((RAIZ / "n8n").glob("*.json")))
def test_workflow_n8n_tem_conexoes_validas(arquivo):
    wf = json.loads(arquivo.read_text(encoding="utf-8"))
    nomes = {n["name"] for n in wf["nodes"]}
    assert len(nomes) == len(wf["nodes"]), "nomes de nós duplicados"
    assert any(n["type"] == "n8n-nodes-base.scheduleTrigger" for n in wf["nodes"])
    for origem, saidas in wf["connections"].items():
        assert origem in nomes
        for saida in saidas["main"]:
            for destino in saida:
                assert destino["node"] in nomes
    texto = arquivo.read_text(encoding="utf-8")
    assert "sk-" not in texto and "bot" not in texto.lower().replace("telegram bot radar", "")

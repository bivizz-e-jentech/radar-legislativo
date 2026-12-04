"""Etapa 3 - Transformação com Pandas: JSON bruto -> DataFrames validados, prontos para o banco.

Cada regra de qualidade que descarta linhas é registrada em `Qualidade`, que vai para a tabela
qualidade_rejeicoes. Assim dá para auditar o que ficou de fora e por quê.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from radar import config


@dataclass
class Qualidade:
    rejeicoes: list[dict] = field(default_factory=list)

    def aplicar(self, df: pd.DataFrame, tabela: str, regra: str, invalido: pd.Series) -> pd.DataFrame:
        """Remove as linhas marcadas como inválidas e registra quantas e um exemplo."""
        invalido = invalido.fillna(True).astype(bool)
        qtd = int(invalido.sum())
        if qtd:
            exemplo = df.loc[invalido].head(1).to_dict("records")[0]
            self.rejeicoes.append({"tabela": tabela, "regra": regra, "quantidade": qtd,
                                   "exemplo": str(exemplo)[:500]})
        return df.loc[~invalido].copy()

    def deduplicar(self, df: pd.DataFrame, tabela: str, chave: list[str]) -> pd.DataFrame:
        dup = df.duplicated(subset=chave, keep="last")
        return self.aplicar(df, tabela, f"duplicado em {'+'.join(chave)}", dup)


def _id_da_uri(uri: str | None) -> int | None:
    if not uri or not isinstance(uri, str):
        return None
    final = uri.rstrip("/").rsplit("/", 1)[-1]
    return int(final) if final.isdigit() else None


def _datahora(serie: pd.Series) -> pd.Series:
    return pd.to_datetime(serie, errors="coerce")


def _texto(serie: pd.Series) -> pd.Series:
    """Normaliza espaços e troca string vazia por nulo."""
    s = serie.astype("string").str.replace(r"\s+", " ", regex=True).str.strip()
    return s.mask(s == "")


# ------------------------------------------------------------------ dimensões

def partidos(raw: list[dict], q: Qualidade) -> pd.DataFrame:
    df = pd.json_normalize(raw)[["id", "sigla", "nome"]]
    df["sigla"] = _texto(df["sigla"])
    df["nome"] = _texto(df["nome"])
    df = q.aplicar(df, "partidos", "sigla ou nome nulo", df["sigla"].isna() | df["nome"].isna())
    return q.deduplicar(df, "partidos", ["id"])


def deputados(raw: list[dict], q: Qualidade, votacoes_raw: list[dict] | None = None) -> pd.DataFrame:
    df = pd.json_normalize(raw)
    df = df.rename(columns={"siglaPartido": "sigla_partido", "siglaUf": "sigla_uf",
                            "idLegislatura": "id_legislatura", "urlFoto": "url_foto"})
    df["id_partido"] = df["uriPartido"].map(_id_da_uri)
    # Ex-deputados que votaram na janela (licenciados, suplentes que saíram) também entram na
    # dimensão, senão os votos deles ficariam órfãos.
    extras = []
    ids = set(df["id"])
    for v in votacoes_raw or []:
        for voto in v.get("votos") or []:
            dep = voto.get("deputado_") or {}
            if dep.get("id") and dep["id"] not in ids:
                ids.add(dep["id"])
                extras.append({"id": dep["id"], "nome": dep.get("nome"), "sigla_partido": dep.get("siglaPartido"),
                               "sigla_uf": dep.get("siglaUf"), "id_legislatura": dep.get("idLegislatura"),
                               "url_foto": dep.get("urlFoto"), "email": dep.get("email"),
                               "id_partido": _id_da_uri(dep.get("uriPartido"))})
    if extras:
        df = pd.concat([df, pd.DataFrame(extras)], ignore_index=True)
    cols = ["id", "nome", "sigla_partido", "id_partido", "sigla_uf", "id_legislatura", "url_foto", "email"]
    df = df[cols]
    df["nome"] = _texto(df["nome"])
    df = q.aplicar(df, "deputados", "nome nulo", df["nome"].isna())
    df = q.aplicar(df, "deputados", "UF inválida", ~df["sigla_uf"].astype("string").str.fullmatch(r"[A-Z]{2}"))
    return q.deduplicar(df, "deputados", ["id"])


# ------------------------------------------------------------------ fatos

def proposicoes(raw: list[dict], detalhes: list[dict], q: Qualidade,
                inicio: date, fim: date) -> pd.DataFrame:
    base = pd.json_normalize(raw) if raw else pd.DataFrame(columns=["id"])
    # Detalhes trazem também proposições votadas na janela mas apresentadas antes.
    linhas_det = []
    for d in detalhes:
        det = d.get("detalhe") or {}
        if not det:
            continue
        st = det.get("statusProposicao") or {}
        # Recém-apresentada: a Câmara ainda não preencheu situação ("null") nem regime ("."). Nesse caso
        # a última tramitação ("Apresentação de Proposição") é a melhor descrição do estágio.
        regime = st.get("regime")
        regime = regime if regime and regime.strip(" .") else None
        situacao = st.get("descricaoSituacao") or st.get("descricaoTramitacao")
        linhas_det.append({
            "id": det.get("id"), "siglaTipo": det.get("siglaTipo"), "numero": det.get("numero"),
            "ano": det.get("ano"), "ementa": det.get("ementa"), "dataApresentacao": det.get("dataApresentacao"),
            "descricao_tipo": det.get("descricaoTipo"), "keywords": det.get("keywords"),
            "regime": regime, "situacao": situacao,
            "orgao_situacao": st.get("siglaOrgao"), "data_ultima_tramitacao": st.get("dataHora"),
            "url_inteiro_teor": det.get("urlInteiroTeor"),
        })
    det_df = pd.DataFrame(linhas_det)
    if not det_df.empty:
        so_det = det_df[~det_df["id"].isin(base.get("id", pd.Series(dtype=int)))]
        base = pd.concat([base, so_det[["id", "siglaTipo", "numero", "ano", "ementa", "dataApresentacao"]]],
                         ignore_index=True)
        base = base.merge(det_df.drop(columns=["siglaTipo", "numero", "ano", "ementa", "dataApresentacao"]),
                          on="id", how="left")
    for col in ["descricao_tipo", "keywords", "regime", "situacao", "orgao_situacao",
                "data_ultima_tramitacao", "url_inteiro_teor"]:
        if col not in base:
            base[col] = None

    df = base.rename(columns={"siglaTipo": "sigla_tipo", "dataApresentacao": "data_apresentacao"})
    df["data_apresentacao"] = _datahora(df["data_apresentacao"])
    df["data_ultima_tramitacao"] = _datahora(df["data_ultima_tramitacao"])
    df["ementa"] = _texto(df["ementa"])
    df["keywords"] = _texto(df["keywords"])
    df["materia_principal"] = df["sigla_tipo"].isin(config.TIPOS_PRINCIPAIS)

    df = q.aplicar(df, "proposicoes", "id ou tipo nulo", df["id"].isna() | df["sigla_tipo"].isna())
    df = q.aplicar(df, "proposicoes", "data de apresentação inválida", df["data_apresentacao"].isna())
    futuro = df["data_apresentacao"] > pd.Timestamp(fim) + pd.Timedelta(days=1)
    df = q.aplicar(df, "proposicoes", "data de apresentação no futuro", futuro)
    df = q.aplicar(df, "proposicoes", "matéria principal sem ementa",
                   df["materia_principal"] & df["ementa"].isna())
    df = q.deduplicar(df, "proposicoes", ["id"])
    df["id"] = df["id"].astype(int)
    cols = ["id", "sigla_tipo", "numero", "ano", "ementa", "data_apresentacao", "materia_principal",
            "descricao_tipo", "keywords", "regime", "situacao", "orgao_situacao",
            "data_ultima_tramitacao", "url_inteiro_teor"]
    return df[cols]


def autores(detalhes: list[dict], ids_deputados: set[int], q: Qualidade) -> pd.DataFrame:
    linhas = []
    for d in detalhes:
        for a in d.get("autores") or []:
            id_dep = _id_da_uri(a.get("uri")) if a.get("tipo") == "Deputado(a)" else None
            linhas.append({"id_proposicao": d["id"], "ordem": a.get("ordemAssinatura") or 0,
                           "nome_autor": a.get("nome"), "tipo_autor": a.get("tipo"),
                           "id_deputado": id_dep if id_dep in ids_deputados else None,
                           "proponente": bool(a.get("proponente"))})
    df = pd.DataFrame(linhas, columns=["id_proposicao", "ordem", "nome_autor", "tipo_autor",
                                       "id_deputado", "proponente"])
    df["nome_autor"] = _texto(df["nome_autor"])
    df = q.aplicar(df, "proposicao_autores", "autor sem nome", df["nome_autor"].isna())
    df["id_deputado"] = df["id_deputado"].astype("Int64")
    return q.deduplicar(df, "proposicao_autores", ["id_proposicao", "ordem", "nome_autor"])


def temas_oficiais(detalhes: list[dict], q: Qualidade) -> pd.DataFrame:
    linhas = [{"id_proposicao": d["id"], "cod_tema": t.get("codTema"), "tema": t.get("tema")}
              for d in detalhes for t in (d.get("temas") or [])]
    df = pd.DataFrame(linhas, columns=["id_proposicao", "cod_tema", "tema"])
    df = q.aplicar(df, "proposicao_temas_oficiais", "tema nulo", df["cod_tema"].isna() | df["tema"].isna())
    return q.deduplicar(df, "proposicao_temas_oficiais", ["id_proposicao", "cod_tema"])


def votacoes(raw: list[dict], ids_proposicoes: set[int], q: Qualidade,
             inicio: date, fim: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    linhas, linhas_votos = [], []
    for v in raw:
        r, det, votos = v.get("resumo") or {}, v.get("detalhe") or {}, v.get("votos") or []
        afetadas = det.get("proposicoesAfetadas") or []
        id_prop = _id_da_uri(r.get("uriProposicaoObjeto")) or (afetadas[0]["id"] if afetadas else None)
        tipos = pd.Series([x.get("tipoVoto") for x in votos], dtype="string")
        linhas.append({
            "id": r.get("id"), "data": r.get("data"), "data_hora_registro": r.get("dataHoraRegistro"),
            "sigla_orgao": r.get("siglaOrgao"), "descricao": r.get("descricao"),
            "aprovacao": r.get("aprovacao"),
            "id_proposicao": id_prop if id_prop in ids_proposicoes else None,
            "nominal": bool(votos),
            "votos_sim": int((tipos == "Sim").sum()), "votos_nao": int((tipos == "Não").sum()),
            "votos_outros": int((~tipos.isin(["Sim", "Não"])).sum()),
        })
        for x in votos:
            dep = x.get("deputado_") or {}
            linhas_votos.append({"id_votacao": r.get("id"), "id_deputado": dep.get("id"),
                                 "tipo_voto": x.get("tipoVoto"), "sigla_partido": dep.get("siglaPartido"),
                                 "data_registro": x.get("dataRegistroVoto")})

    df = pd.DataFrame(linhas, columns=["id", "data", "data_hora_registro", "sigla_orgao", "descricao",
                                       "aprovacao", "id_proposicao", "nominal", "votos_sim",
                                       "votos_nao", "votos_outros"])
    df["data"] = pd.to_datetime(df["data"], errors="coerce").dt.date
    df["data_hora_registro"] = _datahora(df["data_hora_registro"])
    df["descricao"] = _texto(df["descricao"])
    df["aprovacao"] = pd.to_numeric(df["aprovacao"], errors="coerce").astype("Int64")
    df["id_proposicao"] = df["id_proposicao"].astype("Int64")
    df = q.aplicar(df, "votacoes", "id ou data nulos", df["id"].isna() | df["data"].isna())
    fora = (df["data"] < inicio) | (df["data"] > fim)
    df = q.aplicar(df, "votacoes", "data fora da janela", fora)
    df = q.deduplicar(df, "votacoes", ["id"])

    vt = pd.DataFrame(linhas_votos, columns=["id_votacao", "id_deputado", "tipo_voto",
                                             "sigla_partido", "data_registro"])
    vt["data_registro"] = _datahora(vt["data_registro"])
    vt = vt[vt["id_votacao"].isin(df["id"])]
    vt = q.aplicar(vt, "votos", "deputado ou tipo de voto nulo", vt["id_deputado"].isna() | vt["tipo_voto"].isna())
    vt["id_deputado"] = vt["id_deputado"].astype(int)
    vt = q.deduplicar(vt, "votos", ["id_votacao", "id_deputado"])
    return df, vt


def _chave_despesa(linha: pd.Series) -> str:
    partes = [linha["idDeputado"], linha["ano"], linha["mes"], linha.get("codDocumento"),
              linha.get("numDocumento"), linha.get("parcela"), linha.get("cnpjCpfFornecedor"),
              linha.get("valorDocumento"), linha.get("valorLiquido"), linha.get("tipoDespesa"),
              linha.get("dataDocumento")]
    return hashlib.md5("|".join(map(str, partes)).encode()).hexdigest()


def despesas(raw: list[dict], ids_deputados: set[int], q: Qualidade) -> pd.DataFrame:
    cols = ["chave", "id_deputado", "ano", "mes", "tipo_despesa", "data_documento", "valor_documento",
            "valor_liquido", "valor_glosa", "nome_fornecedor", "cnpj_cpf_fornecedor", "url_documento"]
    if not raw:
        return pd.DataFrame(columns=cols)
    df = pd.json_normalize(raw)
    df["chave"] = df.apply(_chave_despesa, axis=1)
    df = df.rename(columns={"idDeputado": "id_deputado", "tipoDespesa": "tipo_despesa",
                            "dataDocumento": "data_documento", "valorDocumento": "valor_documento",
                            "valorLiquido": "valor_liquido", "valorGlosa": "valor_glosa",
                            "nomeFornecedor": "nome_fornecedor", "cnpjCpfFornecedor": "cnpj_cpf_fornecedor",
                            "urlDocumento": "url_documento"})
    df["data_documento"] = pd.to_datetime(df["data_documento"], errors="coerce").dt.date
    for c in ["valor_documento", "valor_liquido", "valor_glosa"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["tipo_despesa"] = _texto(df["tipo_despesa"])
    df["nome_fornecedor"] = _texto(df["nome_fornecedor"])
    # A API publica valorLiquido com o sinal invertido (-valorDocumento) em 99,96% dos documentos.
    # Em vez de confiar no sinal, recalcula-se pela definição do campo: documento menos glosa.
    df["valor_glosa"] = df["valor_glosa"].fillna(0)
    df["valor_liquido"] = (df["valor_documento"] - df["valor_glosa"]).round(2)

    df = q.aplicar(df, "despesas", "valor nulo", df["valor_documento"].isna())
    df = q.aplicar(df, "despesas", "valor do documento negativo", df["valor_documento"] < 0)
    df = q.aplicar(df, "despesas", "glosa maior que o documento", df["valor_liquido"] < 0)
    df = q.aplicar(df, "despesas", "tipo de despesa nulo", df["tipo_despesa"].isna())
    df = q.aplicar(df, "despesas", "mês inválido", ~df["mes"].between(1, 12))
    df = q.aplicar(df, "despesas", "deputado desconhecido", ~df["id_deputado"].isin(ids_deputados))
    return q.deduplicar(df, "despesas", ["chave"])[cols]

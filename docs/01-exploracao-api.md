# 01 · Exploração da API da Câmara (Etapa 1)

> "Curiosidade primeiro, código depois." Antes de escrever o pipeline, os endpoints foram testados
> no navegador e com Python. Este documento registra o que foi aprendido e o que isso mudou no projeto.

Base: `https://dadosabertos.camara.leg.br/api/v2` · [Swagger](https://dadosabertos.camara.leg.br/swagger/api.html)

## Endpoints usados

| Endpoint | Para quê | Observações |
|---|---|---|
| `GET /partidos` | dimensão `partidos` | 21 partidos com representação atual. |
| `GET /deputados` | dimensão `deputados` | 513 em exercício. Ex-deputados que votaram na janela entram pelos votos. |
| `GET /proposicoes?dataApresentacaoInicio&dataApresentacaoFim` | fato `proposicoes` | **~8.500 proposições em 30 dias**, ver abaixo. |
| `GET /proposicoes/{id}` | regime, situação, keywords, link do inteiro teor | Só para as matérias principais. |
| `GET /proposicoes/{id}/autores` | ponte `proposicao_autores` | Autor pode ser deputado, comissão, Senado ou Poder Executivo. |
| `GET /proposicoes/{id}/temas` | ponte `proposicao_temas_oficiais` | Temas oficiais da Câmara. **Usados para medir a IA.** |
| `GET /votacoes?dataInicio&dataFim` | fato `votacoes` | Inclui votações de comissões. |
| `GET /votacoes/{id}` | proposição afetada pela votação | `proposicaoObjeto` costuma vir nulo; `proposicoesAfetadas` resolve. |
| `GET /votacoes/{id}/votos` | fato `votos` | **Vazio em votação simbólica**: só votações nominais têm votos individuais. |
| `GET /deputados/{id}/despesas?ano&mes` | fato `despesas` | Cota parlamentar (CEAP), consultada mês a mês. |
| `GET /referencias/proposicoes/codTema` | lista dos 32 temas oficiais | Base do de-para da taxonomia. |

## Formato da resposta

Toda resposta tem `dados` (lista ou objeto) e `links`. A paginação usa `itens` (máx. 100) e `pagina`,
e **enquanto existir um link `rel=next` há mais páginas**. O cliente segue esse link num `while`
em vez de calcular o número de páginas.

## Achados que viraram decisões

1. **A maioria das proposições é ruído processual.** Em 30 dias (05/11 a 04/12/2026): RPD (requerimento
   de pauta) 1.834, PRL (parecer) 1.312, PAR 1.050, REQ 553... As matérias que podem virar norma
   (PL 335, PDL 337, PLP 42, PEC, MPV) somam cerca de 730.
   → **Tudo é carregado no banco**, mas detalhamento, autores e IA rodam só nos tipos
   `PEC, PLP, PL, MPV, PLV, PDL` (coluna `materia_principal`). Corta 90% do custo de IA sem perder sinal.
2. **Votações relevantes envolvem proposições antigas.** O PL 5621/2023 foi votado em 02/12/2026.
   → As proposições afetadas pelas votações da janela também são detalhadas e carregadas.
3. **`valorLiquido` negativo na cota não é erro**: é compensação/estorno (ex.: bilhete aéreo).
   → Não é descartado; vira `estorno = true`. O que é descartado é `valorDocumento` negativo.
4. **A Câmara indexa temas oficiais e palavras-chave em cerca de 1 dia**: das 19 matérias apresentadas
   em 03/12, 13 ainda estavam sem tema e sem keywords na extração do dia seguinte. Os temas oficiais são
   32, genéricos e multi-rótulo (uma proposição tem 3 ou 4), sem noção de impacto.
   → A IA entrega o que o tema oficial não dá: **um** tema da taxonomia de negócio, nota de impacto e
   resumo, no mesmo dia. E os temas oficiais viram **gabarito para medir a acurácia** da IA
   (view `vw_acuracia_ia`).
5. **A API limita a taxa (HTTP 429)** quando muitas chamadas chegam em paralelo.
   → Retry com espera exponencial (2, 4, 8, 16 s) e no máximo 6 chamadas simultâneas.
6. **O texto integral é um PDF/DOC** (`urlInteiroTeor`), não texto estruturado.
   → A IA trabalha com ementa + palavras-chave + regime + situação. Baixar e extrair PDFs fica
   como próximo passo (custo e tempo maiores, ganho incerto para um resumo de 3 linhas).

## Hipóteses que o dado permite responder

- Quantas matérias por tema entram por semana? → `vw_temas_semana`
- Qual deputado é mais ativo? → `vw_autoria_deputados`
- Qual partido vota mais? → `vw_participacao_partidos` (normalizado pelo tamanho da bancada)
- Quanto cada deputado gasta da cota, e com quê? → `vw_despesas_deputados`
- O que merece alerta hoje? → `vw_alertas_pendentes`

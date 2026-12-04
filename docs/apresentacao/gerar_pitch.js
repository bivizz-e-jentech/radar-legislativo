// Apresentação executiva (6 slides) do Radar Legislativo.
// Uso: node gerar_pitch.js   (lê numeros.json gerado por scripts/numeros_entrega.py)
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const N = JSON.parse(fs.readFileSync(path.join(__dirname, "numeros.json"), "utf8"));
const fmt = (v) => Number(v).toLocaleString("pt-BR");
const pct = (v) => `${Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
const usd = (v) => `US$ ${Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

// Paleta "bússola": tinta petróleo dominante, papel claro, âmbar como agulha (destaque único).
const COR = {
  tinta: "0E3B43", tinta2: "1F5A63", papel: "FFFFFF", nevoa: "EEF3F4",
  ambar: "E09F1F", texto: "14262A", cinza: "5B6B6E", linha: "D5DEE0", critico: "C2453D",
};
const FONTE_T = "Cambria", FONTE_C = "Calibri";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.title = "Radar Legislativo";
pres.author = "Bivizz e Jen Tech";
pres.theme = { headFontFace: FONTE_T, bodyFontFace: FONTE_C };

const W = 13.333, M = 0.6;

function rodape(slide, n, escuro = false) {
  slide.addText(`Radar Legislativo · Bússola Pública   ${n}/6`, {
    x: M, y: 7.0, w: W - 2 * M, h: 0.3, fontFace: FONTE_C, fontSize: 10,
    color: escuro ? "9FB7BB" : COR.cinza, align: "right", margin: 0, isTextBox: true,
  });
}
function titulo(slide, texto, sub) {
  slide.addText(texto, { x: M, y: 0.45, w: W - 2 * M, h: 0.8, fontFace: FONTE_T, fontSize: 34, bold: true,
    color: COR.tinta, margin: 0, isTextBox: true });
  if (sub) slide.addText(sub, { x: M, y: 1.2, w: W - 2 * M, h: 0.45, fontFace: FONTE_C, fontSize: 16,
    color: COR.cinza, margin: 0, isTextBox: true });
}
// Motivo visual: a "agulha" da bússola, um círculo âmbar com número/ícone.
function agulha(slide, x, y, rotulo, d = 0.55) {
  slide.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color: COR.ambar }, line: { color: COR.ambar } });
  slide.addText(rotulo, { x, y, w: d, h: d, fontFace: FONTE_T, fontSize: 16, bold: true, color: COR.tinta,
    align: "center", valign: "middle", margin: 0, isTextBox: true });
}
function cartao(slide, x, y, w, h, fundo = COR.nevoa) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: fundo },
    line: { color: fundo } });
}

const V = N.volume, A = N.acuracia;
// Corta o resumo no fim de uma frase, nunca no meio da palavra.
function curto(t, max) {
  if (t.length <= max) return t;
  const frases = t.match(/[^.!?]+[.!?]+/g) || [t];
  let out = "";
  for (const f of frases) { if ((out + f).trim().length > max) break; out += f; }
  return out.trim() || t.slice(0, t.lastIndexOf(" ", max)) + "…";
}

// ------------------------------------------------------------------ 1. capa
{
  const s = pres.addSlide();
  s.background = { color: COR.tinta };
  agulha(s, M, 1.2, "N", 0.9);
  s.addText("Radar Legislativo", { x: M, y: 2.35, w: 10, h: 1.2, fontFace: FONTE_T, fontSize: 60, bold: true,
    color: COR.papel, margin: 0, isTextBox: true });
  s.addText("Da leitura manual do site da Câmara ao alerta automático, com IA que dá para medir",
    { x: M, y: 3.6, w: 10.5, h: 0.9, fontFace: FONTE_C, fontSize: 22, color: "CFE0E3", margin: 0, isTextBox: true });
  s.addText([
    { text: "Projeto Integrador · Fase 1 · Pós Xperiun", options: { breakLine: true } },
    { text: "Painel ao vivo: radar-legislativo.15-204-118-190.sslip.io", options: { breakLine: true } },
    { text: "Código: github.com/bivizz-e-jentech/radar-legislativo" },
  ], { x: M, y: 5.0, w: 10, h: 1.2, fontFace: FONTE_C, fontSize: 15, color: COR.ambar, margin: 0,
       paraSpaceAfter: 4, isTextBox: true });
  s.addNotes("Abrir com a dor: a Bússola Pública vende um relatório de R$ 15 mil/mês por cliente que hoje depende de dois analistas lendo o site da Câmara. O Radar troca isso por um pipeline que roda sozinho.");
}

// ------------------------------------------------------------------ 2. problema
{
  const s = pres.addSlide();
  s.background = { color: COR.papel };
  titulo(s, "R$ 15 mil por mês na memória de dois analistas",
         "Bússola Pública: inteligência legislativa para empresas, escritórios e associações");
  const dores = [
    ["Sem base de dados", "Cada analista tem a própria planilha; nada é cruzado."],
    ["Sem histórico", "O que foi consultado na semana passada se perdeu."],
    ["Tema inconsistente", "Cada um classifica do seu jeito; as métricas não batem."],
    ["Alerta na memória", "Se o analista esquece, o cliente descobre pelo jornal."],
    ["Nada é medido", "Ninguém sabe quantas matérias por tema entram por semana."],
  ];
  dores.forEach(([t, d], i) => {
    const y = 1.95 + i * 0.95;
    agulha(s, M, y + 0.05, String(i + 1), 0.5);
    s.addText(t, { x: M + 0.75, y, w: 6.2, h: 0.4, fontFace: FONTE_C, fontSize: 17, bold: true,
      color: COR.texto, margin: 0, isTextBox: true });
    s.addText(d, { x: M + 0.75, y: y + 0.38, w: 6.2, h: 0.4, fontFace: FONTE_C, fontSize: 14,
      color: COR.cinza, margin: 0, isTextBox: true });
  });
  cartao(s, 8.0, 1.95, 4.73, 4.55, COR.tinta);
  s.addText(fmt(V.proposicoes), { x: 8.3, y: 2.25, w: 4.1, h: 1.1, fontFace: FONTE_T, fontSize: 60, bold: true,
    color: COR.ambar, margin: 0, isTextBox: true });
  s.addText(`documentos protocolados na Câmara em 30 dias`, { x: 8.3, y: 3.35, w: 4.1, h: 0.7,
    fontFace: FONTE_C, fontSize: 16, color: COR.papel, margin: 0, isTextBox: true });
  s.addText(`Só ${fmt(V.materias)} são matérias que podem virar norma (PL, PLP, PEC, MPV, PDL). O resto é ruído processual: requerimentos, pareceres, emendas.`,
    { x: 8.3, y: 4.25, w: 4.1, h: 1.9, fontFace: FONTE_C, fontSize: 15, color: "CFE0E3", margin: 0, isTextBox: true });
  rodape(s, 2);
  s.addNotes("O problema não é falta de dado: a API da Câmara é aberta e gratuita. É falta de engenharia de dados. E o volume é grande demais para leitura humana: mais de 90% do que entra é ruído processual.");
}

// ------------------------------------------------------------------ 3. solução
{
  const s = pres.addSlide();
  s.background = { color: COR.papel };
  titulo(s, "Um pipeline que roda sozinho, do dado bruto ao alerta",
         "Cinco etapas, cada uma com uma decisão de engenharia por trás");
  const etapas = [
    ["Extrair", "Python + requests", "Paginação, retry em erro 429 e JSON bruto salvo antes de transformar"],
    ["Validar", "Pandas", "Nulos, datas, valores, duplicados; cada descarte fica registrado"],
    ["Modelar", "PostgreSQL + SQL", "Fatos e dimensões, upsert idempotente, views de negócio"],
    ["Entender", "OpenAI + pgvector", "Embedding propõe o tema, o LLM decide, resume e dá nota de impacto"],
    ["Avisar", "FastAPI + n8n", "06h: ingestão; tema crítico vira Telegram; segunda: relatório por e-mail"],
  ];
  const w = (W - 2 * M - 4 * 0.3) / 5;
  etapas.forEach(([t, tec, d], i) => {
    const x = M + i * (w + 0.3);
    cartao(s, x, 2.0, w, 3.6);
    agulha(s, x + 0.25, 2.25, String(i + 1), 0.6);
    s.addText(t, { x: x + 0.25, y: 3.0, w: w - 0.5, h: 0.5, fontFace: FONTE_T, fontSize: 22, bold: true,
      color: COR.tinta, margin: 0, isTextBox: true });
    s.addText(tec, { x: x + 0.25, y: 3.5, w: w - 0.5, h: 0.4, fontFace: FONTE_C, fontSize: 14, bold: true,
      color: COR.tinta2, margin: 0, isTextBox: true });
    s.addText(d, { x: x + 0.25, y: 4.0, w: w - 0.5, h: 1.45, fontFace: FONTE_C, fontSize: 14,
      color: COR.texto, margin: 0, valign: "top", isTextBox: true });
    if (i < 4) s.addText("›", { x: x + w, y: 3.6, w: 0.3, h: 0.6, fontFace: FONTE_T, fontSize: 28,
      color: COR.ambar, align: "center", margin: 0, isTextBox: true });
  });
  s.addText([
    { text: "Na carga real de 30 dias:  ", options: { bold: true, color: COR.tinta } },
    { text: `${fmt(N.api.chamadas)} chamadas à API  ·  mais de 100 bloqueios 429 recuperados pelo retry  ·  0 registros perdidos  ·  testes automáticos no GitHub Actions`, options: { color: COR.texto } },
  ], { x: M, y: 5.95, w: W - 2 * M, h: 0.5, fontFace: FONTE_C, fontSize: 15, margin: 0, isTextBox: true });
  rodape(s, 3);
  s.addNotes(`Na carga de 30 dias o pipeline fez ${fmt(N.api.chamadas)} chamadas à API. A Câmara limitou a taxa (HTTP 429) mais de cem vezes; o retry recuperou todas, sem perda. O n8n não roda Python: ele chama a API do Radar, o que mantém o pipeline num lugar só.`);
}

// ------------------------------------------------------------------ 4. IA
{
  const s = pres.addSlide();
  s.background = { color: COR.papel };
  titulo(s, "A IA não é decoração: medimos, erramos, corrigimos",
         `Acerto do tema contra os temas oficiais da Câmara (${fmt(A.avaliadas)} matérias com gabarito)`);
  s.addChart(pres.charts.BAR, [{
    name: "Acerto do tema",
    // barras horizontais são desenhadas de baixo para cima: invertido para ler v1 → híbrido de cima para baixo
    labels: ["Híbrido: embedding + LLM", "Embedding v2 (taxonomia corrigida)", "Embedding v1"],
    values: [Number(A.hibrido), Number(A.embedding), 58.6],
  }], {
    x: M, y: 1.85, w: 7.2, h: 4.9, barDir: "bar", chartColors: [COR.tinta2],
    showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: '0.0"%"', dataLabelFontSize: 14,
    dataLabelColor: COR.texto, dataLabelFontFace: "+mn-lt",
    catAxisLabelFontSize: 13, catAxisLabelColor: COR.texto, catAxisLabelFontFace: "+mn-lt",
    valAxisHidden: true, valAxisMinVal: 0, valAxisMaxVal: 115, valGridLine: { style: "none" },
    catGridLine: { style: "none" }, showLegend: false, barGapWidthPct: 60,
  });
  const dist = Object.fromEntries(N.impacto.map((r) => [r.nota, r.n]));
  const total = N.impacto.reduce((a, r) => a + Number(r.n), 0);
  const altos = (Number(dist[4] || 0) + Number(dist[5] || 0));
  const blocos = [
    [usd(N.custo_total.usd), `custo total de IA para ${fmt(V.com_ia)} matérias, medido chamada a chamada`],
    [`${fmt(altos)} de ${fmt(total)}`, "com impacto 4 ou 5. A nota é exigente: o topo do relatório não vira uma lista de tudo"],
    ["340 PDLs", "de renovação de rádio e TV caíam em \"Infraestrutura\". A medição mostrou; um tema novo corrigiu"],
  ];
  blocos.forEach(([n, d], i) => {
    const y = 1.95 + i * 1.6;
    cartao(s, 8.25, y, 4.48, 1.4);
    s.addText(n, { x: 8.5, y: y + 0.12, w: 4.0, h: 0.6, fontFace: FONTE_T, fontSize: 26, bold: true,
      color: COR.tinta, margin: 0, isTextBox: true });
    s.addText(d, { x: 8.5, y: y + 0.7, w: 4.0, h: 0.62, fontFace: FONTE_C, fontSize: 13,
      color: COR.cinza, margin: 0, valign: "top", isTextBox: true });
  });
  rodape(s, 4);
  s.addNotes(`Caminhos A e B juntos. O embedding é barato e propõe os 3 temas mais próximos, com a similaridade calculada dentro do Postgres (pgvector). O LLM lê a ementa, escolhe o tema final, escreve o resumo e dá a nota de impacto justificando antes. Sem as renovações de rádio, que são fáceis, o embedding acerta ${pct(A.embedding_sem_radio)} e o híbrido ${pct(A.hibrido_sem_radio)}. O prompt foi para a v3 porque a v1 deu nota 3 para tudo.`);
}

// ------------------------------------------------------------------ 5. demo
{
  const s = pres.addSlide();
  s.background = { color: COR.papel };
  titulo(s, "No ar: 30 dias de Câmara, resumidos e ranqueados",
         `Janela de ${V.desde.split("-").reverse().join("/")} a ${V.ate.split("-").reverse().join("/")} · banco PostgreSQL na VPS, painel público somente leitura`);
  const stats = [[fmt(V.proposicoes), "proposições"], [fmt(V.votacoes), "votações"], [fmt(V.votos), "votos nominais"],
                 [fmt(V.despesas), "despesas da cota"]];
  stats.forEach(([n, r], i) => {
    const x = M + i * 3.07;
    s.addText(n, { x, y: 1.85, w: 2.9, h: 0.75, fontFace: FONTE_T, fontSize: 36, bold: true, color: COR.tinta,
      margin: 0, isTextBox: true });
    s.addText(r, { x, y: 2.6, w: 2.9, h: 0.35, fontFace: FONTE_C, fontSize: 14, color: COR.cinza, margin: 0, isTextBox: true });
  });
  s.addText("Top 3 do relatório gerado pelo pipeline", { x: M, y: 3.25, w: 8, h: 0.4, fontFace: FONTE_C,
    fontSize: 15, bold: true, color: COR.texto, margin: 0, isTextBox: true });
  N.top.slice(0, 3).forEach((p, i) => {
    const y = 3.7 + i * 1.08;
    cartao(s, M, y, W - 2 * M, 0.95);
    agulha(s, M + 0.2, y + 0.2, String(p.impacto_ia), 0.55);
    s.addText([
      { text: `${p.identificacao}  ·  ${p.tema}${p.urgente ? "  ·  urgência" : ""}`, options: { bold: true, color: COR.tinta, breakLine: true } },
      { text: curto(p.resumo_ia, 200), options: { color: COR.texto } },
    ], { x: M + 1.0, y: y + 0.06, w: W - 2 * M - 1.2, h: 0.85, fontFace: FONTE_C, fontSize: 13, margin: 0,
         valign: "middle", isTextBox: true });
  });
  rodape(s, 5);
  s.addNotes("Mostrar ao vivo: o painel (radar-legislativo.15-204-118-190.sslip.io), o relatório semanal (/relatorio) e as tabelas (/tabelas). O número no círculo é a nota de impacto dada pela IA. Os workflows do n8n estão exportados no repositório, prontos para importar.");
}

// ------------------------------------------------------------------ 6. próximos passos
{
  const s = pres.addSlide();
  s.background = { color: COR.tinta };
  s.addText("Próximos passos", { x: M, y: 0.55, w: 10, h: 0.9, fontFace: FONTE_T, fontSize: 40, bold: true,
    color: COR.papel, margin: 0, isTextBox: true });
  const passos = [
    ["Ligar o n8n", "Workflows prontos: ingestão às 6h, alerta no Telegram, e-mail às segundas."],
    ["Perfis de cliente", "Cada cliente escolhe os temas críticos e recebe só o que é dele."],
    ["Seguir a tramitação", "Alertar quando uma matéria crítica entra em pauta ou muda de situação."],
    ["Ler o inteiro teor", "Extrair o PDF das matérias de impacto 4 e 5 para resumos mais ricos."],
  ];
  passos.forEach(([t, d], i) => {
    const y = 1.85 + i * 1.12;
    agulha(s, M, y, String(i + 1), 0.6);
    s.addText(t, { x: M + 0.9, y: y - 0.05, w: 7.2, h: 0.4, fontFace: FONTE_C, fontSize: 19, bold: true,
      color: COR.papel, margin: 0, isTextBox: true });
    s.addText(d, { x: M + 0.9, y: y + 0.36, w: 7.2, h: 0.45, fontFace: FONTE_C, fontSize: 15,
      color: "CFE0E3", margin: 0, isTextBox: true });
  });
  cartao(s, 9.0, 1.85, 3.73, 4.1, COR.tinta2);
  s.addText("Hoje", { x: 9.3, y: 2.05, w: 3.2, h: 0.4, fontFace: FONTE_C, fontSize: 15, color: "CFE0E3",
    margin: 0, isTextBox: true });
  s.addText("2 analistas", { x: 9.3, y: 2.45, w: 3.2, h: 0.6, fontFace: FONTE_T, fontSize: 28, bold: true,
    color: COR.papel, margin: 0, isTextBox: true });
  s.addText("lendo o site o dia inteiro", { x: 9.3, y: 3.05, w: 3.2, h: 0.4, fontFace: FONTE_C, fontSize: 14,
    color: "CFE0E3", margin: 0, isTextBox: true });
  s.addText("Com o Radar", { x: 9.3, y: 3.75, w: 3.2, h: 0.4, fontFace: FONTE_C, fontSize: 15, color: "CFE0E3",
    margin: 0, isTextBox: true });
  s.addText("centavos", { x: 9.3, y: 4.15, w: 3.2, h: 0.6, fontFace: FONTE_T, fontSize: 28, bold: true,
    color: COR.ambar, margin: 0, isTextBox: true });
  s.addText("de IA por mês; analistas livres para a análise que o cliente paga", { x: 9.3, y: 4.75, w: 3.2,
    h: 0.9, fontFace: FONTE_C, fontSize: 14, color: "CFE0E3", margin: 0, valign: "top", isTextBox: true });
  rodape(s, 6, true);
  s.addNotes(`Fechar com a troca: o custo de IA de 30 dias inteiros foi ${usd(N.custo_total.usd)}. O analista deixa de ser leitor e passa a ser quem interpreta o que o Radar já filtrou.`);
}

pres.writeFile({ fileName: path.join(__dirname, "radar-legislativo-pitch.pptx") })
  .then((f) => console.log("gerado:", f));

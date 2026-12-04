"""Taxonomia de negócio da Bússola Pública.

Decisão: em vez de embedar só o nome do tema ("Saúde"), embeda-se uma descrição com o
vocabulário que aparece nas ementas. Um nome curto gera um vetor pobre; a descrição
aproxima o tema da linguagem jurídica das proposições e melhora a classificação.
"""

from __future__ import annotations

TEMAS: list[dict] = [
    {"id": 1, "nome": "Tributário e Fiscal", "descricao":
        "Tributos, impostos e contribuições: IR, IPI, ICMS, ISS, PIS, Cofins, CBS, IBS, imposto seletivo, "
        "reforma tributária, isenção, alíquota, base de cálculo, benefício fiscal, Simples Nacional, "
        "orçamento público, finanças públicas, LDO, LOA, dívida pública, responsabilidade fiscal, crédito orçamentário."},
    {"id": 2, "nome": "Economia, Indústria e Consumidor", "descricao":
        "Atividade econômica, indústria, comércio, serviços, sistema financeiro, bancos, crédito, juros, "
        "mercado de capitais, seguros, defesa do consumidor, Código de Defesa do Consumidor, concorrência, "
        "comércio exterior, importação, exportação, empresas, microempresas, empreendedorismo, turismo."},
    {"id": 3, "nome": "Trabalho, Previdência e Assistência", "descricao":
        "Relações de trabalho, CLT, emprego, salário mínimo, jornada, FGTS, sindicatos, terceirização, "
        "servidores e trabalhadores, previdência social, INSS, aposentadoria, pensão, benefício previdenciário, "
        "assistência social, BPC, Bolsa Família, programas de transferência de renda."},
    {"id": 4, "nome": "Saúde", "descricao":
        "Saúde pública, SUS, hospitais, médicos, enfermagem, medicamentos, Anvisa, planos de saúde, vacinas, "
        "doenças, câncer, saúde mental, atendimento, tratamento, vigilância sanitária, farmácias."},
    {"id": 5, "nome": "Educação, Cultura e Esporte", "descricao":
        "Educação básica e superior, escolas, universidades, professores, ensino, Fundeb, Enem, bolsas de estudo, "
        "cultura, arte, patrimônio histórico, religião, esporte, lazer, atletas."},
    {"id": 6, "nome": "Tecnologia, Dados e IA", "descricao":
        "Inteligência artificial, proteção de dados pessoais, LGPD, internet, plataformas digitais, redes sociais, "
        "telecomunicações, banda larga, 5G, cibersegurança, crimes cibernéticos, inovação, ciência e tecnologia, "
        "pesquisa científica, startups, criptoativos, software, governo digital."},
    {"id": 7, "nome": "Meio Ambiente e Energia", "descricao":
        "Meio ambiente, licenciamento ambiental, desmatamento, clima, emissões de carbono, saneamento, "
        "recursos hídricos, resíduos, energia elétrica, energia renovável, petróleo, gás, mineração, "
        "combustíveis, biocombustíveis, Amazônia, áreas de preservação."},
    {"id": 8, "nome": "Agronegócio", "descricao":
        "Agricultura, pecuária, pesca, agronegócio, produtor rural, crédito rural, agrotóxicos, defensivos, "
        "reforma agrária, estrutura fundiária, terras, irrigação, segurança alimentar, cooperativas agrícolas."},
    {"id": 9, "nome": "Infraestrutura, Transporte e Cidades", "descricao":
        "Infraestrutura, rodovias, ferrovias, portos, aeroportos, trânsito, Código de Trânsito, mobilidade urbana, "
        "transporte público, habitação, Minha Casa Minha Vida, desenvolvimento urbano, obras públicas, "
        "concessão de rodovias, portos e aeroportos."},
    {"id": 10, "nome": "Segurança Pública e Justiça Penal", "descricao":
        "Segurança pública, polícia, crime, Código Penal, processo penal, penas, prisão, sistema prisional, "
        "armas, violência, tráfico de drogas, crime organizado, forças armadas, defesa nacional."},
    {"id": 11, "nome": "Direitos Humanos e Cidadania", "descricao":
        "Direitos humanos, mulheres, violência doméstica, crianças e adolescentes, ECA, idosos, pessoas com "
        "deficiência, igualdade racial, povos indígenas, minorias, família, direito civil, acessibilidade."},
    {"id": 12, "nome": "Política e Administração Pública", "descricao":
        "Administração pública, órgãos do governo, servidores públicos, licitações, contratos públicos, "
        "eleições, partidos políticos, processo legislativo, Congresso, transparência, controle, "
        "sustação de atos do Executivo, decretos, organização do Estado."},
    {"id": 13, "nome": "Homenagens e Datas", "descricao":
        "Homenagem, denominação de rodovia ou obra, título de cidadão, inscrição no Livro dos Heróis e "
        "Heroínas da Pátria, institui dia nacional, data comemorativa, semana nacional, patrono, capital nacional."},
    # v1.1: as renovações de outorga de rádio e TV (~340 PDLs/mês) caíam em Infraestrutura por causa da
    # palavra "concessão". São rotina e não podem poluir o tema crítico de Tecnologia: ganharam tema próprio.
    {"id": 14, "nome": "Comunicações e Radiodifusão", "descricao":
        "Radiodifusão: aprova o ato que outorga ou renova concessão, permissão ou autorização de emissora de "
        "rádio e televisão, serviço de radiodifusão sonora em onda média, frequência modulada, sons e imagens, "
        "rádio comunitária, imprensa, comunicação social, propaganda e publicidade."},
]

# De-para dos temas oficiais da Câmara (/referencias/proposicoes/codTema) para a taxonomia.
# Só temas com correspondência clara: os ambíguos ficam de fora da medição de acurácia.
# Uma tupla = o tema oficial cobre mais de um tema de negócio (qualquer um deles conta como acerto).
MAPA_OFICIAL: dict[str, int | tuple[int, ...]] = {
    "Finanças Públicas e Orçamento": 1,
    "Economia": 2,
    "Indústria, Comércio e Serviços": 2,
    "Direito e Defesa do Consumidor": 2,
    "Relações Internacionais e Comércio Exterior": 2,
    "Turismo": 2,
    "Trabalho e Emprego": 3,
    "Previdência e Assistência Social": 3,
    "Saúde": 4,
    "Educação": 5,
    "Arte, Cultura e Religião": 5,
    "Esporte e Lazer": 5,
    "Ciência, Tecnologia e Inovação": 6,
    "Comunicações": (14, 6),  # rádio/TV e também internet, plataformas e telecom
    "Meio Ambiente e Desenvolvimento Sustentável": 7,
    "Energia, Recursos Hídricos e Minerais": 7,
    "Agricultura, Pecuária, Pesca e Extrativismo": 8,
    "Estrutura Fundiária": 8,
    "Viação, Transporte e Mobilidade": 9,
    "Cidades e Desenvolvimento Urbano": 9,
    "Direito Penal e Processual Penal": 10,
    "Defesa e Segurança": 10,
    "Direitos Humanos e Minorias": 11,
    "Administração Pública": 12,
    "Política, Partidos e Eleições": 12,
    "Processo Legislativo e Atuação Parlamentar": 12,
    "Homenagens e Datas Comemorativas": 13,
}


def texto_tema(tema: dict) -> str:
    return f"{tema['nome']}: {tema['descricao']}"

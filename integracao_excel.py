"""==============================================================================
INTEGRAÇÃO CIRÚRGICA DO EXCEL — ATUALIZAÇÃO PF · NUVEM
==============================================================================
Substitui o motor COM (Windows) e o motor UNO (reprovado no spike — R24):
edita apenas as partes XML de BD1/BD2 dentro do .xlsx (que é um zip),
preservando pivôs/slicers/timelines byte a byte, e regenera os caches
embutidos das pivôs (pivot_cache.py) com os dados finais — timeline e
slicers do arquivo do usuário ficam INTACTOS (sem filtros forçados) e
SEM refreshOnLoad (as pivôs renderizam dos caches, de forma
determinística, como no pendrive).

O arquivo Hias NUNCA é salvo pelo openpyxl (isso destruiria pivôs/slicers —
ver notas-spike-libreoffice.md). O openpyxl aqui só LÊ (gate de validação).

Referência da anatomia do arquivo: .superpowers/sdd/2026-09-01-atualizacao-pf-nuvem/task-4-investigacao.md

Contrato público (consumido por integracao_runner.py):
    processar_fases_2_3_4_hias(xlsx_nao_identificado_limpo, xlsx_hias_base,
                               xlsx_hias_final, pasta_raiz, pasta_saida,
                               xlsx_wpd_limpo) -> None
=============================================================================="""
from collections import Counter
import numbers
import os
import re
import shutil
import zipfile
from datetime import date, datetime, timedelta, timezone
from xml.etree import ElementTree as ET

import pandas as pd

import pivot_cache as pc

# ------------------------------------------------------------------------------
# Constantes da anatomia do arquivo Hias (task-4-investigacao.md)
# ------------------------------------------------------------------------------
SERIAL_EPOCA = date(1899, 12, 30)  # serial do Excel = dias desde 1899-12-30
_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

# Reconciliação BD1 × WPD (11/11/2026): a base do site é encadeada e o upsert
# só toca as remessas que estão no WPD — a remessa que sai do relatório fica
# na base para sempre (62 guias de out–dez/2026, R$ 265.040,35). Remove-se a
# remessa ausente do WPD, SEM baixa e com vencimento a partir desta data; o
# corte preserva as remessas de jan–mar/2026 que vieram da base de origem e
# que o Manual mantém.
RECONCILIACAO_DESDE = date(2026, 9, 1)

# Sem isto, o ElementTree serializa o namespace padrão como prefixo "ns0:".
ET.register_namespace("", _NS)

COLUNAS_WPD = ["Remessa", "Protocolo", "Emissão", "Vencimento", "Entrega", "Baixa",
               "Nota Fiscal", "Convênio", "Faturado", "Valor Pago", "Valor ISS",
               "Vlr Guia", "% Pré-glosa", "Valor Glosa", "% Glosa", "Atraso", "Faturas"]
COLUNAS_DATA = {"Emissão", "Vencimento", "Entrega", "Baixa"}

# Partes que o motor pode reescrever (as demais são copiadas byte a byte).
NOMES_PARTES = [
    "xl/worksheets/sheet5.xml",           # BD1
    "xl/worksheets/sheet6.xml",           # BD2
    "xl/sharedStrings.xml",
    "xl/tables/table1.xml",               # tabela BD_1 (BD1)
    "xl/tables/table2.xml",               # tabela Tabela1 (BD2)
    "xl/workbook.xml",
    "xl/pivotTables/pivotTable1.xml",
    "xl/pivotTables/pivotTable2.xml",
    "xl/pivotTables/pivotTable3.xml",
    "xl/pivotTables/pivotTable4.xml",
    "xl/pivotCache/pivotCacheDefinition1.xml",
    "docProps/core.xml",
]

_RE_LINHA = re.compile(r'<row r="(\d+)"[^>]*>.*?</row>', re.DOTALL)


# ==============================================================================
# BACKUP AUTOMÁTICO DO ARQUIVO HIAS BASE
# ==============================================================================
def criar_backup_hias(xlsx_hias_base: str, pasta_saida: str) -> str:
    """
    Cria uma cópia de segurança do arquivo Hias base antes de modificá-lo.
    Retorna o caminho do backup.
    """
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    nome_backup = f"BACKUP_Hias_{timestamp}.xlsx"
    caminho_backup = os.path.join(pasta_saida, nome_backup)
    shutil.copy2(xlsx_hias_base, caminho_backup)
    return caminho_backup


# ==============================================================================
# Utilitários de XML
# ==============================================================================
def _escapar_xml(texto: str) -> str:
    """Escapa os caracteres reservados do XML em conteúdo de elemento
    (fórmulas e valores inline). Aspas ficam literais — como o Excel grava."""
    return (texto.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _celula(ref: str, estilo: int, valor=None, tipo: str | None = None) -> str:
    """Uma <c> de string compartilhada (tipo="s"), inline (tipo="str") ou numérica."""
    if valor is None:
        return f'<c r="{ref}" s="{estilo}"/>'
    if tipo == "s":
        return f'<c r="{ref}" s="{estilo}" t="s"><v>{valor}</v></c>'
    if tipo == "str":
        return f'<c r="{ref}" s="{estilo}" t="str"><v>{_escapar_xml(str(valor))}</v></c>'
    return f'<c r="{ref}" s="{estilo}"><v>{_escapar_xml(str(valor))}</v></c>'


def _celula_formula(ref: str, estilo: int, formula: str,
                    valor_cache: str | None = None, tipo: str | None = None) -> str:
    """Uma <c> com <f>. Coluna V leva cache inline (obrigatório para t="str")."""
    abertura = f'<c r="{ref}" s="{estilo}"' + (' t="str"' if tipo == "str" else "") + ">"
    fim = f"<v>{_escapar_xml(valor_cache)}</v>" if valor_cache is not None else ""
    return abertura + f"<f>{_escapar_xml(formula)}</f>" + fim + "</c>"


def _numero(valor) -> str | None:
    """Converte número para a forma canônica do XML (sem .0 espúrio)."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    if isinstance(valor, numbers.Real):
        return str(int(valor)) if float(valor).is_integer() else repr(float(valor))
    return str(valor)


def _substituir_ou_falhar(padrao, novo, texto, contexto):
    """Aplica re.sub e falha alto se o padrão não casar — evita gravar saída silenciosamente errada."""
    resultado, n = re.subn(padrao, novo, texto, count=1)
    if n == 0:
        raise RuntimeError(
            f"Padrão não encontrado em {contexto} — abortando para não gravar uma saída incorreta."
        )
    return resultado


# ==============================================================================
# sharedStrings: leitura preservando a ordem dos <si>; acréscimos no fim
# ==============================================================================
class _StringsCompartilhadas:
    """Lê/reescreve xl/sharedStrings.xml sem reordenar os <si> existentes."""

    def __init__(self, texto: str):
        texto = texto.lstrip("\ufeff")
        if texto.startswith("<?xml"):
            texto = texto[texto.index("?>") + 2:]
        self._raiz = ET.fromstring(texto.encode("utf-8"))
        self._textos = []
        for si in self._raiz.findall(f"{{{_NS}}}si"):
            self._textos.append(self._texto_de_si(si))

    @staticmethod
    def _texto_de_si(si) -> str:
        return "".join(t.text or "" for t in si.iter(f"{{{_NS}}}t"))

    def obter_indice(self, texto: str) -> int:
        """Índice (base 0) de `texto`, acrescentando um <si> novo ao fim se preciso."""
        if texto not in self._textos:
            si = ET.SubElement(self._raiz, f"{{{_NS}}}si")
            t = ET.SubElement(si, f"{{{_NS}}}t")
            t.text = texto
            self._textos.append(texto)
        return self._textos.index(texto)

    def texto_de_indice(self, indice: int) -> str:
        return self._textos[indice]

    def para_xml(self, novas_celulas: int = 0) -> str:
        """count cresce com as células t="s" novas; uniqueCount = si únicos."""
        self._raiz.set("count", str(int(self._raiz.get("count", "0")) + novas_celulas))
        self._raiz.set("uniqueCount", str(len(set(self._textos))))
        return _DECL + ET.tostring(self._raiz, encoding="unicode")


# ==============================================================================
# Lógica herdada do core.py (verbatim — ver "G:\Atualização PF\core.py")
# ==============================================================================
def _normalizar_remessa(valor) -> str:
    """
    Normaliza a remessa para comparação: o Excel COM devolve números como
    117129.0, o WPD os traz como '117129' — ambos viram '117129'.
    """
    if isinstance(valor, float):
        return str(int(valor)) if valor.is_integer() else str(valor)
    if isinstance(valor, int):
        return str(valor)
    return str(valor).strip()


def identificar_linhas_novas_bd1(df_wpd: pd.DataFrame, remessas_existentes: set) -> pd.DataFrame:
    """
    Retorna as linhas do WPD cuja Remessa ainda não existe na BD1,
    agrupadas por Convênio (como o WPD e a base — o sort por Emissão
    misturava os convênios), preservando a ordem do WPD dentro do grupo.
    """
    df = df_wpd.copy()
    df["Remessa"] = df["Remessa"].map(_normalizar_remessa)
    novas = df[~df["Remessa"].isin(remessas_existentes)].copy()
    return novas.sort_values("Convênio", kind="stable").reset_index(drop=True)


def _linhas_novas_originais(df_wpd: pd.DataFrame, remessas_existentes: set) -> pd.DataFrame:
    """Mesma filtragem de identificar_linhas_novas_bd1, mas preservando o valor
    original da Remessa (o COM gravava números como células numéricas)."""
    df = df_wpd.copy()
    df["__rem_norm"] = df["Remessa"].map(_normalizar_remessa)
    novas = df[~df["__rem_norm"].isin(remessas_existentes)].copy()
    novas = novas.sort_values("Convênio", kind="stable").reset_index(drop=True)
    return novas.drop(columns=["__rem_norm"])


# ==============================================================================
# Leitura das partes
# ==============================================================================
def _partes_de(caminho: str) -> dict[str, str]:
    with zipfile.ZipFile(caminho, "r") as z:
        nomes = set(z.namelist())
        partes = {n: z.read(n).decode("utf-8") for n in NOMES_PARTES if n in nomes}
        # o Excel pode renumerar as partes de pivot cache ao salvar (caso real
        # de 02/09/2026: definition1↔definition2) — inclui todas as famílias de
        # pivô para a seleção por conteúdo (FASE 3c / pivot_cache.py)
        familias = [r"xl/pivotCache/pivotCacheDefinition\d+\.xml",
                    r"xl/pivotCache/pivotCacheRecords\d+\.xml",
                    r"xl/pivotCache/_rels/pivotCacheDefinition\d+\.xml\.rels",
                    r"xl/timelineCaches/timelineCache\d+\.xml",
                    r"xl/slicerCaches/slicerCache\d+\.xml"]
        partes.update({n: z.read(n).decode("utf-8") for n in nomes
                       if any(re.fullmatch(f, n) for f in familias)})
        return partes


def _ultima_linha(xml: str) -> int:
    numeros = [int(m.group(1)) for m in _RE_LINHA.finditer(xml)]
    return max(numeros) if numeros else 1


# ==============================================================================
# Arquivo gerado abre no topo (posição de rolagem gravada na base)
# ==============================================================================
_RE_TOPCEL = re.compile(
    r'(<pane\b[^>]*?)\s+topLeftCell="[A-Z]+\d+"([^>]*?/>)', re.DOTALL)


def _col_letra(n: int) -> str:
    """Letra da coluna do Excel (1 → "A", 2 → "B", 27 → "AA"...)."""
    letras = ""
    while n:
        n, resto = divmod(n - 1, 26)
        letras = chr(65 + resto) + letras
    return letras


def _abrir_no_topo(xml: str) -> str:
    """Troca o topLeftCell de cada painel congelado pelo próprio ponto de
    congelamento — o arquivo gerado abre sempre no topo, independente de onde
    o cursor estava quando a base foi salva no Excel (15/09/2026: "BD1 começa
    na linha 36235"). Idempotente: painel já no topo fica igual."""
    def _trocar(m):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        x = int(attrs.get("xSplit", "0"))
        y = int(attrs.get("ySplit", "0"))
        return f'{m.group(1)} topLeftCell="{_col_letra(x + 1)}{y + 1}"{m.group(2)}'
    return _RE_TOPCEL.sub(_trocar, xml)


# ==============================================================================
# BD1 — remessas existentes e anexo das novas (espelha _anexar_emissoes_bd1)
# ==============================================================================
def _remessas_bd1(xml_bd1: str, strings) -> set:
    """Set das remessas já presentes na coluna A da BD1 (normalizadas)."""
    remessas = set()
    for m in re.finditer(r'<c r="A\d+"([^>]*)>(?:<v>(.*?)</v>)?</c>', xml_bd1):
        attrs, v = m.group(1), m.group(2)
        if 't="s"' in attrs and v is not None:
            remessas.add(_normalizar_remessa(strings.texto_de_indice(int(v))))
        elif 't="str"' in attrs and v is not None:
            remessas.add(_normalizar_remessa(v))
        elif v is not None:
            try:
                remessas.add(_normalizar_remessa(float(v)))
            except ValueError:
                remessas.add(_normalizar_remessa(int(v)))
    return remessas


_RE_PROTOCOLO_BR = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?")


def _protocolo_wpd(v) -> int | str:
    """Protocolo na forma da BD1: int quando é número, texto quando não é.
    O leitor do WPD entrega número formatado em pt-BR ('3.400,00') como TEXTO;
    sem desmontar o separador ele iria para a planilha como texto e a remessa
    sairia do pivô (que trata o Protocolo em branco à parte)."""
    s = str(v).strip()
    if _RE_PROTOCOLO_BR.fullmatch(s):
        return int(s.split(",")[0].replace(".", ""))
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return s


def _converter_linha_wpd(linha) -> dict:
    """Converte uma linha do WPD para o formato das células da BD1
    (espelha _anexar_emissoes_bd1: NaN->None, Protocolo->int/str, datas)."""
    dados = {}
    for col in COLUNAS_WPD:
        v = linha[col]
        if pd.isna(v) or (isinstance(v, str) and v.strip() == ""):
            dados[col] = None
        elif col in COLUNAS_DATA:
            dados[col] = pd.Timestamp(v).to_pydatetime().date()
        elif col == "Protocolo":
            dados[col] = _protocolo_wpd(v)
        else:
            # a BD1 guarda os percentuais na convenção ×100 (0–100); o WPD-26
            # traz a fração (0–1) — converte aqui, no funil único de linhas
            # novas, upsert e records do cache.
            if col in ("% Glosa", "% Pré-glosa") and isinstance(v, (int, float)):
                v = v * 100
            dados[col] = v
    return dados


_RE_CEL_STYLE = re.compile(r'<c r="([A-Z]{1,2})\d+"([^>]*?)(/>|>(.*?)</c>)',
                           flags=re.DOTALL)


def _estilos_dominantes(xml: str, colunas: str, padrao: int = 0) -> dict:
    """{col: {"valor": s, "vazio": s}} — o estilo DOMINANTE de cada coluna nas
    linhas >= 2 da planilha, separando células COM conteúdo (<v> não vazio ou
    <f>) das vazias (<c .../> ou <v></v>). As rows novas e as células criadas
    nos upserts herdam o MESMO visual das linhas existentes da PRÓPRIA base:
    os índices fixos quebraram na reestilização de 15/09 (as posições dos
    cellXfs mudaram — as rows saíram com fonte branca e máscara trocada).
    Células sem s= contam como estilo 0; coluna sem amostra cai no padrão."""
    por_col = {c: {"conteudo": Counter(), "vazio": Counter()} for c in colunas}
    for m in re.finditer(r'<row r="(\d+)"[^>]*>(.*?)</row>', xml, flags=re.DOTALL):
        if int(m.group(1)) < 2:
            continue
        for cm in _RE_CEL_STYLE.finditer(m.group(2)):
            # grupo 2 = atributos; grupo 3 = `/>` ou `>...</c>`; grupo 4 = corpo
            col, attrs, corpo = cm.group(1), cm.group(2) or "", cm.group(4)
            if col not in por_col:
                continue
            s = re.search(r'\bs="(\d+)"', attrs)
            idx = int(s.group(1)) if s else 0
            if corpo is not None and (re.search(r"<v>[^<\s]", corpo) or "<f" in corpo):
                por_col[col]["conteudo"][idx] += 1
            else:
                por_col[col]["vazio"][idx] += 1

    def _dominante(preferido, reserva):
        if preferido:
            return max(preferido.items(), key=lambda kv: kv[1])[0]
        if reserva:
            return max(reserva.items(), key=lambda kv: kv[1])[0]
        return padrao

    return {c: {"valor": _dominante(por_col[c]["conteudo"], por_col[c]["vazio"]),
                "vazio": _dominante(por_col[c]["vazio"], por_col[c]["conteudo"])}
            for c in colunas}


def _linha_bd1_nova(num_linha: int, dados: dict, strings, estilos: dict) -> tuple[str, int]:
    """Uma <row> nova da BD1 com os estilos DOMINANTES das linhas existentes
    da base (mapa de _estilos_dominantes: células escritas usam o estilo
    "valor" da coluna; células deixadas vazias usam o "vazio") e fórmulas
    R–V sem grupo compartilhado. Retorna (xml_da_linha, nº de células t="s"
    novas)."""
    refs = 0
    remessa = dados["Remessa"]
    recurso = str(remessa).strip().endswith("(R)")
    if pd.api.types.is_number(remessa):
        numero = int(remessa) if float(remessa).is_integer() else float(remessa)
        cel_a = _celula(f"A{num_linha}", estilos["A"]["valor"], _numero(numero))
    else:
        refs += 1
        cel_a = _celula(f"A{num_linha}", estilos["A"]["valor"],
                        str(strings.obter_indice(str(remessa))), tipo="s")
    protocolo = dados["Protocolo"]
    cel_b = (_celula(f"B{num_linha}", estilos["B"]["valor"], protocolo, tipo="str")
             if isinstance(protocolo, str)
             else _celula(f"B{num_linha}", estilos["B"]["valor"], _numero(protocolo)))
    convenio = dados["Convênio"]
    refs += 1
    cel_h = _celula(f"H{num_linha}", estilos["H"]["valor"],
                    str(strings.obter_indice("" if convenio is None else str(convenio))), tipo="s")

    def data_serial(v):
        return None if v is None else (v - SERIAL_EPOCA).days

    cels = [cel_a, cel_b,
            _celula(f"C{num_linha}", estilos["C"]["valor"], _numero(data_serial(dados["Emissão"]))),
            _celula(f"D{num_linha}", estilos["D"]["valor"], _numero(data_serial(dados["Vencimento"]))),
            _celula(f"E{num_linha}", estilos["E"]["vazio" if dados["Entrega"] is None else "valor"],
                    _numero(data_serial(dados["Entrega"]))),
            _celula(f"F{num_linha}", estilos["F"]["vazio" if dados["Baixa"] is None else "valor"],
                    _numero(data_serial(dados["Baixa"]))),
            _celula(f"G{num_linha}", estilos["G"]["vazio"], None),
            cel_h,
            _celula(f"I{num_linha}", estilos["I"]["valor"], _numero(dados["Faturado"])),
            _celula(f"J{num_linha}", estilos["J"]["valor"], _numero(dados["Valor Pago"])),
            _celula(f"K{num_linha}", estilos["K"]["valor"], _numero(dados["Valor ISS"])),
            _celula(f"L{num_linha}", estilos["L"]["valor"], _numero(dados["Vlr Guia"])),
            _celula(f"M{num_linha}", estilos["M"]["valor"], _numero(dados["% Pré-glosa"])),
            _celula(f"N{num_linha}", estilos["N"]["valor"], _numero(dados["Valor Glosa"])),
            _celula(f"O{num_linha}", estilos["O"]["valor"], _numero(dados["% Glosa"])),
            _celula(f"P{num_linha}", estilos["P"]["valor"], _numero(dados["Atraso"])),
            _celula(f"Q{num_linha}", estilos["Q"]["valor"], _numero(dados["Faturas"])),
            _celula_formula(f"R{num_linha}", estilos["R"]["valor"],
                            f'=SUMIFS(L{num_linha},D{num_linha},"<"&TODAY(),F{num_linha},"")'),
            _celula_formula(f"S{num_linha}", estilos["S"]["valor"],
                            f'=SUMIFS(L{num_linha},D{num_linha},">"&TODAY(),F{num_linha},"")'),
            _celula_formula(f"T{num_linha}", estilos["T"]["valor"],
                            f'=IF(RIGHT(A{num_linha},3)="(R)",L{num_linha},0)'),
            _celula_formula(f"U{num_linha}", estilos["U"]["valor"],
                            f'=IF(T{num_linha}=0,0,J{num_linha})'),
            _celula_formula(f"V{num_linha}", estilos["V"]["valor"],
                            f'=IF(RIGHT(A{num_linha},3)="(R)","Recurso","Comum")',
                            valor_cache="Recurso" if recurso else "Comum", tipo="str"),
            ]
    return f'<row r="{num_linha}">{"".join(cels)}</row>', refs


# ATENÇÃO: a alternativa self-closing (`<f .../>`) precisa vir ANTES — senão
# o padrão `<f ...>(.*?)</f>` trata o `/>` como atributo e o `(.*?)` engole
# as células seguintes até o próximo `</f>`.
_RE_F_SHARED = re.compile(r'<f( [^>]*)?/>|<f( [^>]*)?>(.*?)</f>')


def _materializar_shared(texto: str) -> str:
    """Transforma as fórmulas COMPARTILHADAS (t="shared" si=...) em fórmulas
    normais com texto completo. As linhas históricas da BD1 têm os grupos
    R–V compartilhados; inserir rows no meio PARTIRIA os grupos (o mestre tem
    ref="R...:R..." e os membros só o si) e o Excel REJEITA o arquivo."""
    masters: dict[int, tuple[int, str]] = {}

    def _row(m):
        num = int(m.group(1))
        corpo = m.group(3)

        def _f2(fm):
            attrs = fm.group(1) or fm.group(2) or ""
            if 't="shared"' not in attrs:
                return fm.group(0)
            si = re.search(r'si="(\d+)"', attrs)
            if si is None:
                return fm.group(0)
            s = int(si.group(1))
            if fm.group(3) is not None:  # mestre → fórmula normal com texto
                masters[s] = (num, fm.group(3))
                return f"<f>{fm.group(3)}</f>"
            # membro: deriva a fórmula do mestre com o offset da linha
            if s not in masters:
                return fm.group(0)
            master_num, master_txt = masters[s]
            offset = num - master_num
            if offset:
                interno = re.sub(
                    r"([A-Z]{1,2})(\d+)",
                    lambda r2: (f"{r2.group(1)}{int(r2.group(2)) + offset}"
                                if r2.group(1) in _COLS_REF else r2.group(0)),
                    master_txt)
            else:
                interno = master_txt
            return f"<f>{interno}</f>"

        corpo = _RE_F_SHARED.sub(_f2, corpo)
        return f'<row r="{num}"{m.group(2)}>{corpo}</row>'

    return re.sub(r'<row r="(\d+)"([^>]*)>(.*?)</row>', _row, texto,
                  flags=re.DOTALL)


_COLS_REF = set("ABCDEFGHIJKLMNOPQRSTUV")


def _editar_bd1(xml_bd1: str, novas: pd.DataFrame, strings) -> tuple | None:
    """Insere as remessas novas na POSIÇÃO ordenada por convênio — a base é
    agrupada por convênio em ordem alfabética do início ao fim e as novas
    entram JUNTO das remessas do mesmo convênio (como as de 03/09). Renumera
    as rows/refs/fórmulas deslocadas. Retorna (xml_novo, fim_novo, células
    t="s" novas, posições dos records [(record_pos, dados)]) ou None."""
    if novas is None or len(novas) == 0:
        return None
    fim_atual = _ultima_linha(xml_bd1)

    # estilos dominantes derivados da PRÓPRIA base (valor x vazio por coluna):
    # as rows novas herdam o visual das linhas existentes — índices fixos
    # quebram quando a base é reestilizada (fonte branca/máscara errada)
    estilos = _estilos_dominantes(xml_bd1, "ABCDEFGHIJKLMNOPQRSTUV")

    # as fórmulas COMPARTILHADAS da base não sobrevivem à inserção de rows no
    # meio (os grupos R–V partem e o Excel rejeita) — materializa primeiro
    xml_bd1 = _materializar_shared(xml_bd1)

    # (num, ano_da_emissao, convenio) das linhas existentes em ordem física
    existentes: list[tuple[int, int | None, str | None]] = []
    for m in re.finditer(r'<row r="(\d+)"([^>]*)>(.*?)</row>', xml_bd1, flags=re.DOTALL):
        num = int(m.group(1))
        if num < 2:
            continue
        ch = re.search(r'<c r="H\d+"[^>]*><v>(\d+)</v></c>', m.group(3))
        convenio = None
        if ch:
            try:
                convenio = strings.texto_de_indice(int(ch.group(1))).strip()
            except (IndexError, ValueError):
                convenio = None
        ce = re.search(r'<c r="C\d+"[^>]*><v>(\d+)</v></c>', m.group(3))
        ano = _ano_do_serial(ce.group(1)) if ce else None
        existentes.append((num, ano, convenio))

    # posição de cada nova: a base tem BLOCOS por ano (histórico até o bloco
    # do ano corrente), cada bloco ordenado por convênio — a nova entra no
    # bloco do ANO da sua emissão, junto das remessas do mesmo convênio
    # (a primeira linha do bloco com convênio MAIOR marca o ponto)
    insercoes: list[tuple[int | None, dict]] = []
    for _, linha in novas.iterrows():
        dados = _converter_linha_wpd(linha)
        conv = str(dados["Convênio"] or "").strip()
        ano_nova = dados["Emissão"].year if dados["Emissão"] is not None else None
        do_ano = [(num, c_ex) for num, a_ex, c_ex in existentes
                  if a_ex == ano_nova]
        pos: int | None
        if do_ano:
            pos = do_ano[-1][0]  # padrão: fim do bloco do ano
            for i, (num, c_ex) in enumerate(do_ano):
                if c_ex is not None and c_ex > conv:
                    pos = do_ano[i - 1][0] if i > 0 else do_ano[0][0] - 1
                    break
        else:
            maiores = [num for num, a_ex, _ in existentes
                       if a_ex is not None and ano_nova is not None
                       and a_ex > ano_nova]
            pos = min(maiores) - 1 if maiores else fim_atual
        insercoes.append((pos, dados))

    deslocs = sorted(p for p, _ in insercoes if p is not None)

    def d(n):
        return sum(1 for p in deslocs if p < n)

    # 1) renumerar as rows existentes deslocadas: refs de células E fórmulas
    #    R–V (SUMIFS(L807,D807,...) etc. — os refs internos acompanham a linha)
    _RE_REF_F = re.compile(r"([A-Z]{1,2})(\d+)")
    _COLS_FORMULA = set("ABCDEFGHIJKLMNOPQRSTUV")

    def _renum_row(m):
        num = int(m.group(1))
        k = d(num)
        if k == 0:
            return m.group(0)
        corpo = re.sub(r' r="([A-Z]+)(\d+)"',
                       lambda mm: f' r="{mm.group(1)}{int(mm.group(2)) + k}"',
                       m.group(3))

        def _renum_f(fm):
            interno = _RE_REF_F.sub(
                lambda r2: (f"{r2.group(1)}{int(r2.group(2)) + k}"
                            if r2.group(1) in _COLS_FORMULA else r2.group(0)),
                fm.group(2))
            return f"<f{fm.group(1) or ''}>{interno}</f>"

        # Fórmulas com atributos (ex.: <f ca="1"> que o Excel grava em
        # TODAY()) também precisam ser renumeradas. O padrão exclui tags
        # self-closing (<f .../>) para não engolir as células seguintes.
        corpo = re.sub(r'<f([^>]*[^/])?>(.*?)</f>', _renum_f, corpo,
                       flags=re.DOTALL)
        return f'<row r="{num + k}"{m.group(2)}>{corpo}</row>'

    texto = re.sub(r'<row r="(\d+)"([^>]*)>(.*?)</row>', _renum_row, xml_bd1,
                   flags=re.DOTALL)

    # 2) inserir as rows novas nas posições finais (empates em sequência)
    refs = 0
    posicoes: list[tuple[int | None, dict]] = []
    for i, (pos, dados) in enumerate(insercoes):
        if pos is None:
            final = fim_atual + 1 + len(deslocs)
        else:
            alvo = pos + d(pos) + sum(1 for pj, _ in insercoes[:i] if pj == pos)
            final = alvo + 1
        xml_linha, n = _linha_bd1_nova(final, dados, strings, estilos)
        refs += n
        if pos is None:
            idx = texto.rfind("</sheetData>")
            texto = texto[:idx] + xml_linha + texto[idx:]
        else:
            mm = re.search(rf'<row r="{alvo}"[^>]*>.*?</row>', texto,
                           flags=re.DOTALL)
            if not mm:
                raise RuntimeError(
                    f"inserção BD1: âncora da row {alvo} não localizada")
            texto = texto[:mm.end()] + xml_linha + texto[mm.end():]
        posicoes.append((pos - 1 if pos is not None else None, dados))

    fim_novo = fim_atual + len(novas)
    texto = _substituir_ou_falhar(
        r'<dimension ref="A1:V(\d+)"/>',
        f'<dimension ref="A1:V{fim_novo}"/>', texto, "dimension da BD1")
    return texto, fim_novo, refs, posicoes


# ==============================================================================
# BD1 — UPSERT de baixa/valores das remessas JÁ existentes (bug 09/09/2026)
# ==============================================================================
# A Fase 3a só ANEXA remessas novas — a baixa de uma remessa que já está na
# base nunca era aplicada. O upsert corrige isso: Baixa (F) e valores (I–Q)
# das linhas existentes são atualizados quando o WPD traz dado novo.
# Protocolo (B), Vencimento (D) e Entrega (E) entraram em 10/11/2026: remessa
# que nasceu sem protocolo no WPD ficava com a célula vazia para sempre — e o
# pivô exclui o Protocolo em branco, então ela sumia das abas Data Entrega e
# Data Vencimento (1.280 remessas; 43 vencimentos e 535 entregas defasados).
# Emissão (C) fica FORA de propósito: nunca divergiu do WPD.
_COL_UPSERT = {"Protocolo": "B", "Vencimento": "D", "Entrega": "E",
               "Baixa": "F", "Faturado": "I", "Valor Pago": "J", "Valor ISS": "K",
               "Vlr Guia": "L", "% Pré-glosa": "M", "Valor Glosa": "N", "% Glosa": "O",
               "Atraso": "P", "Faturas": "Q"}
_COLS_UPSERT_APOS_BAIXA = ["Faturado", "Valor Pago", "Valor ISS", "Vlr Guia",
                           "% Pré-glosa", "Valor Glosa", "% Glosa", "Atraso", "Faturas"]


def _linhas_bd1(xml_bd1: str, strings) -> dict:
    """{remessa normalizada: (nº da linha, abertura da <row>, corpo)} — coluna A
    numérica ou string compartilhada (mesma leitura de _remessas_bd1)."""
    linhas = {}
    for m in re.finditer(r'<row r="(\d+)"([^>]*)>(.*?)</row>', xml_bd1, flags=re.DOTALL):
        num = int(m.group(1))
        corpo = m.group(3)
        ca = re.search(r'<c r="A\d+"([^>]*)>(?:<v>(.*?)</v>)?</c>', corpo)
        if ca is None or ca.group(2) is None:
            continue
        attrs, v = ca.group(1), ca.group(2)
        if 't="s"' in attrs:
            try:
                rem = strings.texto_de_indice(int(v))
            except (IndexError, ValueError):
                continue
        elif 't="str"' in attrs:
            rem = v
        else:
            try:
                rem = float(v)
            except ValueError:
                continue
        abertura = m.group(0)[:m.group(0).index(">") + 1]
        linhas[_normalizar_remessa(rem)] = (num, abertura, corpo)
    return linhas


def _valor_celula(corpo: str, letra: str, num_linha: int) -> str | None:
    """Valor bruto do <v> da célula (None se ausente/vazia/self-closing).
    O padrão não atravessa células vizinhas: `[^<]*` para no início da célula
    seguinte e a abertura exige um `>` que não seja `/>`."""
    m = re.search(rf'<c r="{letra}{num_linha}"((?:[^<]*[^/>])?)>'
                  r'(?:<v>([^<]*)</v>)?</c>', corpo)
    return m.group(2) if m else None


def _trocar_celula_valor(corpo: str, letra: str, num_linha: int,
                         valor: str, estilo_quando_vazio: int,
                         tipo: str | None = None) -> str:
    """Troca o <v> da célula preservando o estilo; célula vazia/ausente é
    criada com `estilo_quando_vazio` (o estilo dominante da coluna — o estilo
    de uma célula vazia não indica o visual de uma célula preenchida).
    `tipo` é o t= da célula NOVA: None = número (remove t= herdado, ex.: uma
    célula t="s" que passa a guardar número), "str" = texto inline."""
    def _attrs(base: str) -> str:
        base = re.sub(r'\s+t="[^"]*"', "", base)
        return base + (f' t="{tipo}"' if tipo is not None else "")

    ref = f"{letra}{num_linha}"
    m = re.search(rf'<c r="{ref}"((?:[^<]*[^/>])?)>(.*?)</c>', corpo, flags=re.DOTALL)
    if m:
        attrs, conteudo = _attrs(m.group(1)), m.group(2)
        if re.search(r"<v>.*?</v>", conteudo, flags=re.DOTALL):
            novo_conteudo = re.sub(r"<v>.*?</v>", f"<v>{valor}</v>", conteudo,
                                   count=1, flags=re.DOTALL)
        else:
            novo_conteudo = conteudo + f"<v>{valor}</v>"
        return (corpo[:m.start()] + f'<c r="{ref}"{attrs}>{novo_conteudo}</c>'
                + corpo[m.end():])
    m = re.search(rf'<c r="{ref}"([^<]*)/>', corpo)
    if m:
        attrs = _attrs(re.sub(r'\s+s="\d+"', "", m.group(1))
                       + f' s="{estilo_quando_vazio}"')
        return (corpo[:m.start()] + f'<c r="{ref}"{attrs}><v>{valor}</v></c>'
                + corpo[m.end():])
    nova = (f'<c r="{ref}" s="{estilo_quando_vazio}"'
            + (f' t="{tipo}"' if tipo is not None else "") + f'><v>{valor}</v></c>')
    # célula ausente: entra na POSIÇÃO da coluna (o Excel exige as <c> em
    # ordem crescente; anexar no fim deixaria B/D/E depois de F–V)
    sem_fim = corpo.rstrip()[:-len("</row>")]
    pos = len(sem_fim)
    for m in re.finditer(rf'<c r="([A-Z]+){num_linha}"', sem_fim):
        if m.group(1) > letra:
            pos = m.start()
            break
    return sem_fim[:pos] + nova + sem_fim[pos:] + "</row>"


def _tipo_celula(corpo: str, letra: str, num_linha: int) -> str | None:
    """Atributo t= da célula ("s", "str", ...); None quando não tem."""
    m = re.search(rf'<c r="{letra}{num_linha}"([^>]*)>', corpo)
    if m is None:
        return None
    t = re.search(r'\bt="([^"]*)"', m.group(1))
    return t.group(1) if t else None


def _protocolo_igual(atual: str | None, novo) -> bool:
    """Mesmo protocolo? Texto numérico e número contam igual ('17099679' =
    17099679): a base antiga guarda protocolos como texto e não vale reescrever
    célula igual — nem tirar o item de texto do cache à toa."""
    if atual is None or atual.strip() == "":
        return False
    a = atual.strip()
    try:
        return float(a) == float(str(novo).strip())
    except (TypeError, ValueError):
        return a == str(novo).strip()


def _upsert_bd1(xml_bd1: str, df_wpd: pd.DataFrame, remessas_existentes: set,
                strings) -> tuple[str, list[dict], int] | None:
    """UPSERT das remessas do WPD que JÁ existem na BD1: preenche/atualiza o
    Protocolo (B), Vencimento (D), Entrega (E), a Baixa (F) e os valores
    (I–Q) das linhas existentes. Campo vazio no WPD NÃO desfaz o que já está
    gravado. Células vazias recebem o estilo DOMINANTE da coluna na própria
    base (mapa de _estilos_dominantes). Retorna (xml_novo, mudanças, células
    alteradas) ou None se nada mudou. Cada mudança: {remessa_norm, num_linha,
    dados (de _converter_linha_wpd), campos}."""
    linhas = _linhas_bd1(xml_bd1, strings)
    estilos = _estilos_dominantes(xml_bd1, "ABCDEFGHIJKLMNOPQRSTUV")
    por_linha: dict[int, tuple[str, str]] = {}   # num_linha -> (abertura, corpo_novo)
    mudancas: list[dict] = []
    n_celulas = 0
    for _, linha in df_wpd.iterrows():
        rem_norm = _normalizar_remessa(linha["Remessa"])
        if rem_norm not in remessas_existentes or rem_norm not in linhas:
            continue
        dados = _converter_linha_wpd(linha)
        num_linha, abertura, corpo_novo = linhas[rem_norm]
        campos = []
        for col, letra in _COL_UPSERT.items():
            novo = dados[col]
            if novo is None:
                continue  # sem valor no WPD: preserva o que está na planilha
            atual = _valor_celula(corpo_novo, letra, num_linha)
            if col in COLUNAS_DATA:  # Baixa, Vencimento, Entrega: data -> serial
                serial = _numero((novo - SERIAL_EPOCA).days)
                if _float_iguais(atual, serial):
                    continue
                corpo_novo = _trocar_celula_valor(corpo_novo, letra, num_linha,
                                                  serial,
                                                  estilo_quando_vazio=estilos[letra]["valor"])
            elif col == "Protocolo":
                atual_p = atual
                if atual is not None and _tipo_celula(corpo_novo, letra,
                                                      num_linha) == "s":
                    # t="s" guarda o ÍNDICE no SST, não o texto: resolve antes
                    # de comparar, senão todo protocolo de texto seria reescrito
                    try:
                        atual_p = strings.texto_de_indice(int(atual))
                    except (IndexError, ValueError):
                        atual_p = atual
                if _protocolo_igual(atual_p, novo):
                    continue
                corpo_novo = _trocar_celula_valor(
                    corpo_novo, letra, num_linha, _numero(novo),
                    estilo_quando_vazio=estilos[letra]["valor"],
                    tipo=None if isinstance(novo, numbers.Real) else "str")
            else:
                canon = _numero(novo)
                if _float_iguais(atual, canon):
                    continue
                corpo_novo = _trocar_celula_valor(corpo_novo, letra, num_linha,
                                                  canon,
                                                  estilo_quando_vazio=estilos[letra]["valor"])
            campos.append(col)
            n_celulas += 1
        if campos:
            por_linha[num_linha] = (abertura, corpo_novo)
            mudancas.append({"remessa_norm": rem_norm, "num_linha": num_linha,
                             "dados": dados, "campos": campos})
    if not mudancas:
        return None
    # UMA varredura do xml inteiro (o sheet5 real tem 36k+ rows): cada
    # substituição isolada com re.subn custaria O(n) — juntas seriam O(n²).
    trocadas: list[int] = []

    def _troca_row(m):
        par = por_linha.get(int(m.group(1)))
        if par is None:
            return m.group(0)
        trocadas.append(int(m.group(1)))
        abertura, corpo_novo = par
        return abertura + corpo_novo + "</row>"
    xml_bd1 = re.sub(r'<row r="(\d+)"[^>]*>.*?</row>', _troca_row,
                     xml_bd1, flags=re.DOTALL)
    if len(trocadas) != len(por_linha):
        raise RuntimeError(f"upsert BD1: {len(por_linha) - len(trocadas)} "
                           f"row(s) não localizada(s)")
    return xml_bd1, mudancas, n_celulas


# ==============================================================================
# BD1 — RECONCILIAÇÃO: remove o que saiu do WPD (11/11/2026)
# ==============================================================================
def _remover_ausentes_bd1(xml_bd1: str, df_wpd: pd.DataFrame, strings,
                          desde: date = RECONCILIACAO_DESDE,
                          ) -> tuple[str, int, list[str]] | None:
    """Remove da BD1 as remessas que SAÍRAM do WPD do dia — sem baixa e com
    vencimento >= `desde`. Preserva as remessas presentes no WPD, as que têm
    Baixa (histórico de pagamento) e as de vencimento anterior ao corte (base
    de origem). Renumera rows/refs/fórmulas seguintes e a dimension, como a
    inserção de _editar_bd1. Retorna (xml_novo, fim_novo, removidas) ou None.
    """
    linhas = _linhas_bd1(xml_bd1, strings)
    presentes = {_normalizar_remessa(r) for r in df_wpd["Remessa"].dropna()}
    alvos: dict[int, str] = {}
    for remessa, (num, _abertura, corpo) in linhas.items():
        if remessa in presentes:
            continue
        if _valor_celula(corpo, "F", num) is not None:  # baixa preenchida
            continue
        venc = _valor_celula(corpo, "D", num)
        if venc is None:
            continue
        try:
            data_venc = SERIAL_EPOCA + timedelta(days=float(venc))
        except ValueError:
            try:
                data_venc = datetime.fromisoformat(venc).date()
            except ValueError:
                continue
        if data_venc < desde:
            continue
        alvos[num] = remessa
    if not alvos:
        return None

    xml_bd1 = _materializar_shared(xml_bd1)
    removidos = sorted(alvos)

    def d(n: int) -> int:
        return -sum(1 for a in removidos if a < n)

    _RE_REF_F = re.compile(r"([A-Z]{1,2})(\d+)")
    _COLS_FORMULA = set("ABCDEFGHIJKLMNOPQRSTUV")

    def _renum_row(m):
        num = int(m.group(1))
        if num in alvos:
            return ""
        k = d(num)
        if k == 0:
            return m.group(0)
        corpo = re.sub(r' r="([A-Z]+)(\d+)"',
                       lambda mm: f' r="{mm.group(1)}{int(mm.group(2)) + k}"',
                       m.group(3))

        def _renum_f(fm):
            interno = _RE_REF_F.sub(
                lambda r2: (f"{r2.group(1)}{int(r2.group(2)) + k}"
                            if r2.group(1) in _COLS_FORMULA else r2.group(0)),
                fm.group(2))
            return f"<f{fm.group(1) or ''}>{interno}</f>"

        # Fórmulas com atributos (ex.: <f ca="1"> que o Excel grava em
        # TODAY()) também precisam ser renumeradas. O padrão exclui tags
        # self-closing (<f .../>) para não engolir as células seguintes.
        corpo = re.sub(r'<f([^>]*[^/])?>(.*?)</f>', _renum_f, corpo,
                       flags=re.DOTALL)
        return f'<row r="{num + k}"{m.group(2)}>{corpo}</row>'

    texto = re.sub(r'<row r="(\d+)"([^>]*)>(.*?)</row>', _renum_row,
                   xml_bd1, flags=re.DOTALL)
    fim_novo = _ultima_linha(texto)
    texto = _substituir_ou_falhar(
        r'<dimension ref="A1:V(\d+)"/>',
        f'<dimension ref="A1:V{fim_novo}"/>', texto,
        "dimension da BD1 (reconciliação)")
    return texto, fim_novo, [alvos[n] for n in removidos]


def _remover_records_bd1(cache: pc.CachePivot, remessas: list[str]) -> None:
    """Remove do cache da BD1 os records das remessas removidas da planilha —
    localizados pela entrada 0 (x-ref da Remessa), como no upsert: a posição
    do record não serve de chave em trechos antigos dessincronizados."""
    if not remessas:
        return
    blocos = cache.blocos()
    por_entrada0 = {}
    for i, b in enumerate(blocos):
        m0 = re.match(r'<r><x v="(\d+)"/>', b)
        if m0:
            por_entrada0[int(m0.group(1))] = i
    itens_remessa = cache.indices_por_valor("Remessa")
    indices = set()
    for rem in remessas:
        chaves = [("n", rem), ("s", rem)]
        if re.fullmatch(r"\d+", rem):
            chaves.insert(1, ("n", rem + ".0"))
        candidatos = [itens_remessa[k] for k in chaves if k in itens_remessa]
        indice = next((por_entrada0[i] for i in candidatos
                       if i in por_entrada0), None)
        if indice is None:
            raise RuntimeError(
                f"remessa {rem!r} removida da planilha mas não localizada "
                f"nos records do cache BD1")
        indices.add(indice)
    cache.remover_registros(indices)


# ==============================================================================
# BD2 — bloco obsoleto, normalização da coluna A e bloco novo
# ==============================================================================
def _bloco_bd2(xlsx_limpo: str) -> list[dict] | None:
    """Lê as colunas A–I do 'Não Identificado limpo' a partir da linha 2
    (equivale ao End(xlUp) na coluna A do motor COM)."""
    df = pd.read_excel(xlsx_limpo, sheet_name=0, header=None)
    col_a = df.iloc[:, 0]
    ultima = col_a.last_valid_index()
    if ultima is None or ultima < 1:
        return None
    bloco = []
    for i in range(1, ultima + 1):
        linha = df.iloc[i, 0:9]
        conv = linha.iloc[0]
        convenio = "" if pd.isna(conv) else str(conv).strip()  # sem preenchimento de 35 chars
        data_v = linha.iloc[1]
        if pd.isna(data_v):
            continue  # linha sem data não entra no bloco
        valores = [None if pd.isna(v) else float(v) for v in linha.iloc[2:9]]
        bloco.append({"convenio": convenio,
                      "data": (pd.Timestamp(data_v).date() - SERIAL_EPOCA).days,
                      "valores": valores})
    return bloco if bloco else None


def _linha_bd2(num_linha: int, convenio: str, data_serial: int,
               valores: list, strings, estilos: dict) -> str:
    """Uma <row> da BD2 com os estilos DOMINANTES das linhas existentes da
    base (mapa de _estilos_dominantes): A/B/C–I/J herdam o visual da própria
    base — índices fixos quebram quando a base é reestilizada."""
    cels = [_celula(f"A{num_linha}", estilos["A"]["valor"],
                    str(strings.obter_indice(convenio)), tipo="s"),
            _celula(f"B{num_linha}", estilos["B"]["valor"], str(data_serial))]
    for i, v in enumerate(valores):  # C..I
        cels.append(_celula(f"{chr(ord('C') + i)}{num_linha}",
                            estilos["C"]["valor"], _numero(v)))
    cels.append(_celula(f"J{num_linha}", estilos["J"]["valor"], "1"))
    return f'<row r="{num_linha}">{"".join(cels)}</row>'


_RE_CEL_CI = re.compile(r'<c r="([C-I])(\d+)"([^>]*)>(?:(?:<v>([^<]*)</v>)?</c>|/>)')
_COLS_CI = ["C", "D", "E", "F", "G", "H", "I"]


def _float_iguais(a, b) -> bool:
    """Mesmo número: `a` é a string bruta do XML (ou None), `b` a canônica.
    Igualdade NUMÉRICA com tolerância relativa de 1e-9 —
    '610.41999999999996' == '610.42' (repr do Excel) e 928.95 ≈
    928.9499999999999 (ruído de float do WPD) não reescrevem a célula."""
    if a is None or b is None:
        return a is None and b is None
    try:
        fa, fb = float(a), float(b)
        return abs(fa - fb) <= 1e-9 * max(1.0, abs(fa), abs(fb))
    except ValueError:
        return a == b


def _valores_c_i(corpo: str) -> dict:
    """{coluna C-I: (valor bruto do <v>, é string t='s')} de uma row da BD2 —
    célula ausente ou <v> vazio → (None, False)."""
    return {m.group(1): (m.group(4) or None, 't="s"' in (m.group(3) or ""))
            for m in _RE_CEL_CI.finditer(corpo)}


def _upsert_c_i(corpo: str, linha: int, novos: list, estilo_ci: int) -> str:
    """Atualiza/injeta as células C-I de uma row: `novos[i]` é o valor
    canônico novo (None preserva a posição). Só células NUMÉRICAS com valor
    numericamente diferente são reescritas (preservando o estilo original);
    células t='s' (strings históricas) e reprs de float equivalentes são
    intocadas; células que faltam são criadas antes de </row> com `estilo_ci`
    (o estilo dominante da coluna C na própria base)."""
    def _troca(m):
        col, attrs, atual = m.group(1), m.group(3) or "", m.group(4)
        i = ord(col) - ord("C")
        novo = novos[i] if i < len(novos) else None
        if novo is None or _float_iguais(atual, novo):
            return m.group(0)
        if 't="s"' in attrs:
            # string de espaços convertida pela quitação (valor real do NI):
            # a célula inteira vira numérica com o estilo dominante da coluna
            attrs_novos = re.sub(r'\s+t="s"', "", attrs)
            attrs_novos = re.sub(r'\s+s="\d+"', "", attrs_novos) + f' s="{estilo_ci}"'
            return f'<c r="{col}{linha}"{attrs_novos}><v>{novo}</v></c>'
        if m.group(4) is None:  # célula sem <v>
            if m.group(0).endswith("/>"):
                return m.group(0)[:-2] + f'><v>{novo}</v></c>'
            return m.group(0).replace("</c>", f"<v>{novo}</v></c>", 1)
        return m.group(0).replace(f"<v>{m.group(4)}</v>", f"<v>{novo}</v>", 1)
    corpo_novo = _RE_CEL_CI.sub(_troca, corpo)
    presentes = {m.group(1) for m in _RE_CEL_CI.finditer(corpo_novo)}
    criadas = [f'<c r="{_COLS_CI[i]}{linha}" s="{estilo_ci}"><v>{novo}</v></c>'
               for i, novo in enumerate(novos)
               if novo is not None and _COLS_CI[i] not in presentes]
    return corpo_novo + "".join(criadas)


def _ano_do_serial(serial: str | None) -> int | None:
    """Ano da data em serial do Excel (None para serial ausente/inválido)."""
    if serial is None:
        return None
    try:
        return (SERIAL_EPOCA + timedelta(days=int(float(serial)))).year
    except (ValueError, OverflowError):
        return None


def _editar_bd2(xml_bd2: str, bloco: list[dict] | None, strings) -> tuple[str | None, int | None, int, dict, list, list]:
    """(1) normaliza a coluna A (tira o preenchimento de espaços,
    sincronizando sharedStrings); (2) UPSERT das linhas do bloco pela chave
    (Convênio, Data): chave nova anexa no fim; chave existente com valores
    iguais é pulada (dedupe); chave existente com valores diferentes ATUALIZA
    as células C-I da linha existente — a edição do usuário no NI prevalece
    sem reescrever o restante da base (a BD2 é o histórico curado, nunca
    regenerado do WPD); (3) atualiza a dimension.
    Retorna (xml_novo, fim_novo, células t="s" novas, mapeamento da
    normalização, linhas novas do bloco, atualizações) ou (None, None, 0,
    {}, [], []). O mapeamento {original: limpo} permite à FASE 3c
    renormalizar o cache embutido da BD2 no lugar; as linhas novas alimentam
    os records novos do cache (mesma ordem das linhas da planilha) e as
    atualizações são {linha, record, valores, valores_antigos} posicionais
    C-I (None preserva a posição) para o upsert do record correspondente."""
    fim_atual = _ultima_linha(xml_bd2)
    mudou = False
    mapeamento = {}

    # estilos dominantes derivados da PRÓPRIA base (valor x vazio por coluna):
    # as rows novas e as células criadas no upsert herdam o visual das linhas
    # existentes — índices fixos quebram quando a base é reestilizada
    estilos = _estilos_dominantes(xml_bd2, "ABCDEFGHIJ")

    # chaves já presentes: (Convênio sem padding, serial da data em B) -> (linha, corpo)
    existentes: dict[tuple, tuple[int, str]] = {}
    for m in re.finditer(r'<row r="(\d+)"[^>]*>(.*?)</row>', xml_bd2, flags=re.DOTALL):
        num = int(m.group(1))
        if num < 2:
            continue
        corpo = m.group(2)
        convenio = None
        ca = re.search(r'<c r="A\d+"[^>]*?>(?:<v>([^<]*)</v>|<t[^>]*>([^<]*)</t>)?</c>', corpo)
        if ca and ca.group(1) is not None and 't="s"' in ca.group(0):
            convenio = strings.texto_de_indice(int(ca.group(1))).strip()
        elif ca and ca.group(2) is not None:
            convenio = ca.group(2).strip()
        cb = re.search(r'<c r="B\d+"[^>]*?><v>([^<]*)</v></c>', corpo)
        serial = None if cb is None else cb.group(1)
        if convenio is not None:
            existentes.setdefault((convenio, serial), (num, corpo))

    novas: list[dict] = []
    atualizacoes: list[dict] = []
    if bloco:
        vistos = set()
        for b in bloco:
            chave = (b["convenio"], str(b["data"]))
            if chave in vistos:
                continue  # duplicata dentro do próprio bloco
            vistos.add(chave)
            if chave in existentes:
                linha, corpo = existentes[chave]
                novos_vals = [None if v is None else _numero(v) for v in b["valores"]]
                atuais = _valores_c_i(corpo)
                vals, antigos = [], []
                for i, novo in enumerate(novos_vals):
                    v_bruto, eh_str = atuais.get(_COLS_CI[i], (None, False))
                    if eh_str:
                        # string histórica: converte para número SÓ quando o NI
                        # traz valor real (≠ 0) e a string é só espaços —
                        # quitação registrada no NI aparece; vazios históricos
                        # (NI=0) e textos reais ficam intocados.
                        if (novo is not None and not _float_iguais("0", novo)
                                and (v_bruto is None
                                     or strings.texto_de_indice(int(v_bruto)).strip() == "")):
                            vals.append(novo)
                            antigos.append(None)  # record guarda a string inline
                        else:
                            vals.append(None)
                            antigos.append(None)
                        continue
                    if _float_iguais(v_bruto, novo):
                        # mesmo número não reescreve
                        vals.append(None)
                        antigos.append(None)
                        continue
                    vals.append(novo)
                    antigos.append(v_bruto)
                if any(v is not None for v in vals):
                    atualizacoes.append({
                        "linha": linha,
                        "record": linha - 2,  # records ordenados: record_idx = linha - 2
                        "valores": vals,
                        "valores_antigos": antigos,
                    })
                continue
            novas.append(b)

    def _normalizar_coluna_a(m):
        nonlocal mudou
        num = int(m.group(1))
        if num < 2:
            return m.group(0)
        cel = re.search(r'<c r="A\d+"[^>]*?><v>(\d+)</v></c>', m.group(3))
        if not cel or 't="s"' not in cel.group(0):
            return m.group(0)
        original = strings.texto_de_indice(int(cel.group(1)))
        limpo = original.strip()
        if limpo == original:
            return m.group(0)
        novo = strings.obter_indice(limpo)
        mapeamento[original] = limpo
        cel_nova = cel.group(0).replace(f"<v>{cel.group(1)}</v>", f"<v>{novo}</v>")
        mudou = True
        return f'<row r="{num}"{m.group(2)}>{m.group(3).replace(cel.group(0), cel_nova, 1)}</row>'

    texto = re.sub(r'<row r="(\d+)"([^>]*)>(.*?)</row>', _normalizar_coluna_a, xml_bd2, flags=re.DOTALL)

    if atualizacoes:
        mudou = True
        for att in atualizacoes:
            linha, vals = att["linha"], att["valores"]

            def _troca_row(m):
                return f'<row r="{linha}"{m.group(1)}>{_upsert_c_i(m.group(2), linha, vals, estilos["C"]["valor"])}</row>'
            texto, n = re.subn(rf'<row r="{linha}"([^>]*)>(.*?)</row>', _troca_row,
                               texto, count=1, flags=re.DOTALL)
            if n != 1:
                raise RuntimeError(f"upsert: linha {linha} da BD2 não localizada")

    novas_celulas = 0
    if novas:
        mudou = True
        novas_celulas = len(novas)

        # ---- posições de inserção: as linhas novas entram na ordem da base
        # (bloco do ANO ordenado por (Convênio, Data), como o motor antigo);
        # ano sem linhas entra antes do bloco do ano seguinte ou no fim ----
        fisicas = sorted(((linha, chave[0], chave[1])
                          for chave, (linha, _) in existentes.items()),
                         key=lambda t: t[0])
        novas_ord = sorted(novas, key=lambda b: (b["convenio"], str(b["data"])))
        insercoes: list[tuple[int | None, dict]] = []  # (pos_apos, b)
        for b in novas_ord:
            chave = (b["convenio"], str(b["data"]))
            ano = _ano_do_serial(str(b["data"]))
            do_ano = [(linha, c, s) for linha, c, s in fisicas
                      if _ano_do_serial(s) == ano]
            pos: int | None
            if do_ano:
                pos = do_ano[-1][0]  # padrão: fim do bloco do ano
                for i, (linha, c, s) in enumerate(do_ano):
                    if (c, s) > chave:
                        pos = do_ano[i - 1][0] if i > 0 else do_ano[0][0] - 1
                        break
            else:
                maiores = [linha for linha, c, s in fisicas
                           if (ano is None
                               or (_ano_do_serial(s) is not None
                                   and _ano_do_serial(s) > ano))]
                pos = min(maiores) - 1 if maiores else None  # None = fim
            insercoes.append((pos, b))

        deslocs = sorted(p for p, _ in insercoes if p is not None)

        def d(n):
            return sum(1 for p in deslocs if p < n)

        # 1) renumerar as rows existentes deslocadas pelas inserções
        def _renum_row(m):
            num = int(m.group(1))
            k = d(num)
            if k == 0:
                return m.group(0)
            corpo = re.sub(r' r="([A-Z]+)(\d+)"',
                           lambda mm: f' r="{mm.group(1)}{int(mm.group(2)) + k}"',
                           m.group(3))
            return f'<row r="{num + k}"{m.group(2)}>{corpo}</row>'

        texto = re.sub(r'<row r="(\d+)"([^>]*)>(.*?)</row>', _renum_row,
                       texto, flags=re.DOTALL)

        # 2) inserir as rows novas UMA A UMA (ordem do NI ordenado) — empates
        # de posição entram em sequência; a âncora desloca com as já aplicadas
        for i, (pos, b) in enumerate(insercoes):
            if pos is None:
                final = fim_atual + 1 + len(deslocs)
            else:
                # d(pos) já desloca a âncora por TODAS as inserções anteriores;
                # só os EMPATES exatos aplicados antes deslocam além disso
                alvo = (pos + d(pos)
                        + sum(1 for pj, _ in insercoes[:i] if pj == pos))
                final = alvo + 1
            row_xml = _linha_bd2(final, b["convenio"], b["data"],
                                 b["valores"], strings, estilos)
            if pos is None:
                idx = texto.rfind("</sheetData>")
                texto = texto[:idx] + row_xml + texto[idx:]
            else:
                m = re.search(rf'<row r="{alvo}"[^>]*>.*?</row>',
                              texto, flags=re.DOTALL)
                if not m:
                    raise RuntimeError(
                        f"inserção BD2: âncora da row {alvo} não localizada")
                texto = texto[:m.end()] + row_xml + texto[m.end():]
            b["_linha_final"] = final
            # posição do record no cache (NÃO renumerado): imediatamente após
            # o record da linha-âncora (linha pos -> record pos-2)
            b["_record_pos"] = pos - 1 if pos is not None else None

        # 3) as atualizações (upsert) acompanham a renumeração
        for att in atualizacoes:
            att["linha"] = att["linha"] + d(att["linha"])
            att["record"] = att["linha"] - 2
        novo_fim = fim_atual + len(novas)
    else:
        novo_fim = fim_atual

    if not mudou:
        return None, None, 0, {}, [], []
    texto = _substituir_ou_falhar(
        r'<dimension ref="A1:J(\d+)"/>',
        f'<dimension ref="A1:J{novo_fim}"/>', texto, "dimension da BD2")
    return texto, novo_fim, novas_celulas, mapeamento, novas, atualizacoes


def _num_celula(corpo: str, letra: str, num: int, strings) -> float | None:
    """Valor numérico de uma célula da BD2. Strings compartilhadas históricas
    (só espaços) contam como 0 — é o "sem valor" da planilha."""
    m = re.search(rf'<c r="{letra}{num}"([^>]*?)(?:/>|>(.*?)</c>)', corpo,
                  flags=re.DOTALL)
    if m is None:
        return None
    attrs, interno = m.group(1), m.group(2) or ""
    v = re.search(r"<v>([^<]*)</v>", interno)
    if v is None:
        return None
    if 't="s"' in attrs:
        try:
            texto = strings.texto_de_indice(int(v.group(1)))
        except (IndexError, ValueError):
            return None
        texto = texto.strip()
        if not texto:
            return 0.0
        try:
            return float(texto.replace(",", "."))
        except ValueError:
            return None
    try:
        return float(v.group(1))
    except ValueError:
        return None


def _convenio_bd2(corpo: str, num: int, strings) -> str | None:
    """Convênio da linha da BD2 (sem padding): shared string ou texto inline."""
    m = re.search(rf'<c r="A{num}"([^>]*?)(?:/>|>(.*?)</c>)', corpo,
                  flags=re.DOTALL)
    if m is None:
        return None
    attrs, interno = m.group(1), m.group(2) or ""
    if 't="s"' in attrs:
        v = re.search(r"<v>([^<]*)</v>", interno)
        if v is None:
            return None
        try:
            return strings.texto_de_indice(int(v.group(1))).strip()
        except (IndexError, ValueError):
            return None
    t = re.search(r"<t[^>]*>(.*?)</t>", interno, re.DOTALL)
    return t.group(1).strip() if t else None


def _remover_orfaos_bd2(xml_bd2: str, bloco: list[dict] | None, strings,
                        ) -> tuple[str, int, list[dict]] | None:
    """Remove da BD2 a linha órfã de reclassificação de convênio (11/11/2026).

    A BD2 é upsert por (Convênio, Data): quando o faturamento lança o depósito
    no convênio errado e corrige depois, a chave nova é anexada e a antiga fica
    para sempre (BRADESCO SEGUROS 04/11/2026, R$ 1.637,71, ao lado da
    BRADESCO OPERADORA PLANO correta). A regra exige TODAS as condições:
    Não Identificado > 0; Quitação vazia/0 (depósito nunca casado); data
    dentro do período que o NI cobre (menor..maior data do bloco); chave
    (Convênio, Data) ausente do NI do dia; e contrapartida no mesmo dia — outra
    linha da BD2 (ou o próprio NI) com Quitação igual ao valor do órfão, prova
    de que o dinheiro foi reclassificado para o convênio certo. Sem a
    contrapartida a linha FICA e o processamento registra o aviso.

    Renumera as rows seguintes e a dimension. Retorna (xml_novo, fim_novo,
    removidas) com removidas[{linha, convenio, data, valor}] ou None.
    """
    if not bloco:
        return None
    datas = [b["data"] for b in bloco if b.get("data") is not None]
    if not datas:
        return None
    menor, maior = min(datas), max(datas)
    chaves_ni = {(b["convenio"].strip(), str(b["data"])) for b in bloco}

    linhas: list[dict] = []
    for m in re.finditer(r'<row r="(\d+)"([^>]*)>(.*?)</row>', xml_bd2,
                         flags=re.DOTALL):
        num = int(m.group(1))
        if num < 2:
            continue
        corpo = m.group(3)
        convenio = _convenio_bd2(corpo, num, strings)
        cb = re.search(rf'<c r="B{num}"[^>]*?><v>([^<]*)</v></c>', corpo)
        if convenio is None or cb is None:
            continue
        serial_bruto = cb.group(1)  # mesma forma da chave de _editar_bd2
        try:
            serial = int(float(serial_bruto))
        except ValueError:
            continue
        linhas.append({
            "num": num,
            "convenio": convenio,
            "serial": serial,
            "serial_bruto": serial_bruto,
            "quitacao": _num_celula(corpo, "E", num, strings),
            "nao_id": _num_celula(corpo, "F", num, strings),
        })

    def _perto(a, b) -> bool:
        return a is not None and b is not None and abs(a - b) <= 0.005

    alvos: list[dict] = []
    for r in linhas:
        if r["nao_id"] is None or r["nao_id"] <= 0.005:
            continue
        if r["quitacao"] is not None and abs(r["quitacao"]) > 0.005:
            continue
        if not (menor <= r["serial"] <= maior):
            continue
        if (r["convenio"], r["serial_bruto"]) in chaves_ni:
            continue
        # contrapartida na BD2 (linha já quitada com o mesmo valor e dia)...
        contrapartida = any(
            o["num"] != r["num"] and o["serial"] == r["serial"]
            and _perto(o["quitacao"], r["nao_id"])
            for o in linhas)
        # ...ou no próprio NI (a linha corrigida chegando nesta execução)
        if not contrapartida:
            contrapartida = any(
                b["data"] == r["serial"]
                and _perto(b["valores"][2] if len(b["valores"]) > 2 else None,
                           r["nao_id"])
                for b in bloco)
        if not contrapartida:
            data_txt = (SERIAL_EPOCA
                        + timedelta(days=r["serial"])).strftime("%d/%m/%Y")
            print(f"[FASE 3] BD2: linha órfã sem contrapartida — "
                  f"{r['convenio']} {data_txt} R$ {r['nao_id']:,.2f} "
                  f"(mantida; confira no Manual)")
            continue
        alvos.append(r)
    if not alvos:
        return None

    nums = {r["num"] for r in alvos}

    def d(n: int) -> int:
        return -sum(1 for a in nums if a < n)

    def _renum_row(m):
        num = int(m.group(1))
        if num in nums:
            return ""
        k = d(num)
        if k == 0:
            return m.group(0)
        corpo = re.sub(r' r="([A-Z]+)(\d+)"',
                       lambda mm: f' r="{mm.group(1)}{int(mm.group(2)) + k}"',
                       m.group(3))
        return f'<row r="{num + k}"{m.group(2)}>{corpo}</row>'

    texto = re.sub(r'<row r="(\d+)"([^>]*)>(.*?)</row>', _renum_row,
                   xml_bd2, flags=re.DOTALL)
    fim_novo = _ultima_linha(texto)
    texto = _substituir_ou_falhar(
        r'<dimension ref="A1:J(\d+)"/>',
        f'<dimension ref="A1:J{fim_novo}"/>', texto,
        "dimension da BD2 (reconciliação)")
    removidas = [{
        "linha": r["num"],
        "convenio": r["convenio"],
        "data": SERIAL_EPOCA + timedelta(days=r["serial"]),
        "valor": r["nao_id"],
    } for r in alvos]
    for r in removidas:
        print(f"[FASE 3] BD2: linha órfã removida — {r['convenio']} "
              f"{r['data'].strftime('%d/%m/%Y')} R$ {r['valor']:,.2f} "
              f"(linha {r['linha']})")
    return texto, fim_novo, removidas


# ==============================================================================
# Ajustes das partes auxiliares
# ==============================================================================
def _ajustar_tabela(xml: str, prefixo: str, novo_fim: int) -> str:
    """Atualiza ref/autoFilter de uma tabela (table1.xml: 'A1:V'; table2.xml:
    'A1:J' — a tabela real da BD2 inclui a coluna J/FLAG)."""
    return re.sub(rf'ref="{re.escape(prefixo)}(\d+)"',
                  lambda m: f'ref="{prefixo}{novo_fim}"', xml)


def _ajustar_cache1(xml: str, novo_fim: int) -> str:
    """Atualiza o ref do cache da BD2 (worksheetSource com ref="A1:I...")."""
    return _substituir_ou_falhar(
        r'(worksheetSource[^>]*?\bref="A1:I)(\d+)(")',
        lambda m: f'{m.group(1)}{novo_fim}{m.group(3)}', xml,
        "worksheetSource do cache da BD2")


def _ajustar_refs_bd2(partes: dict, substituicoes: dict,
                      fim_bd2_novo: int) -> None:
    """Tabela e worksheetSource do cache da BD2 acompanham o novo fim — vale
    também quando a BD2 só perdeu linhas (reconciliação, sem inserções)."""
    substituicoes["xl/tables/table2.xml"] = _ajustar_tabela(
        partes["xl/tables/table2.xml"], "A1:J", fim_bd2_novo)
    parte_cache_bd2 = _parte_cache_bd2(partes)
    if parte_cache_bd2 is None:
        raise RuntimeError(
            "Cache da BD2 não encontrado (nenhum pivot cache com "
            "worksheetSource ref A1:I) — abortando para não gravar "
            "uma saída incorreta.")
    substituicoes[parte_cache_bd2] = _ajustar_cache1(
        partes[parte_cache_bd2], fim_bd2_novo)


def _parte_cache_bd2(partes: dict) -> str | None:
    """Nome da parte de pivot cache cuja fonte é a BD2 (worksheetSource com
    ref="A1:I..."). O Excel pode renumerar as partes ao salvar (caso real de
    02/09/2026: cacheDefinition 1↔2) — a seleção é pelo conteúdo, não pelo
    nome do arquivo."""
    for nome in sorted(partes):
        if re.fullmatch(r"xl/pivotCache/pivotCacheDefinition\d+\.xml", nome):
            if re.search(r'worksheetSource[^>]*\bref="A1:I\d+"', partes[nome]):
                return nome
    return None


# ==============================================================================
# FASE 3c — caches embutidos + timeline + slicers (pivot_cache.py)
# ==============================================================================
def _iso_cache(v: date | None) -> str | None:
    """Data no formato dos <d v> dos caches (ISO + T00:00:00)."""
    return f"{v.isoformat()}T00:00:00" if v is not None else None


def _x_ref(cache: pc.CachePivot, campo: str, tipo: str, valor) -> str:
    return f'<x v="{cache.obter_indice(campo, tipo, valor)}"/>'


def _x_ref_ou_blank(cache: pc.CachePivot, campo: str, tipo: str, valor) -> str:
    """valor None → x-ref do item em branco (se o campo o tiver) ou <m/> inline."""
    if valor is None:
        if cache.tem_blank(campo):
            return f'<x v="{cache.obter_indice(campo, "m", None)}"/>'
        return "<m/>"
    return _x_ref(cache, campo, tipo, valor)


def _n_inline(v) -> str:
    return f'<n v="{_numero(v)}"/>' if v is not None else "<m/>"


def _d_inline(v: date | None) -> str:
    return f'<d v="{_iso_cache(v)}"/>' if v is not None else "<m/>"


def _record_bd1(dados: dict, cache: pc.CachePivot, hoje: date) -> str:
    """Um <r> de 22 entradas para o cache da BD1, no formato exato do Excel
    (referência 03/09): Remessa/Protocolo/Vencimento/Entrega/Baixa/Convênio/
    Tipo x-ref; Emissão <d> inline; NF <m/>; demais <n> inline. Os campos
    calculados (17–20) são avaliados aqui com TODAY() = data de geração."""
    remessa = dados["Remessa"]
    recurso = str(remessa).strip().endswith("(R)")
    if pd.api.types.is_number(remessa):
        numero = int(remessa) if float(remessa).is_integer() else float(remessa)
        e_remessa = _x_ref(cache, "Remessa", "n", _numero(numero))
    else:
        e_remessa = _x_ref(cache, "Remessa", "s", str(remessa))
    protocolo = dados["Protocolo"]
    e_protocolo = (_x_ref(cache, "Protocolo", "s", protocolo)
                   if isinstance(protocolo, str)
                   else _x_ref_ou_blank(cache, "Protocolo", "n", _numero(protocolo)))
    convenio = "" if dados["Convênio"] is None else str(dados["Convênio"])
    vlr_guia = dados["Vlr Guia"]
    vencimento = dados["Vencimento"]
    baixa = dados["Baixa"]
    # fórmulas R–V da planilha, avaliadas para o record do cache:
    atrasado = ((vlr_guia or 0) if (vencimento is not None and vencimento < hoje
                                    and baixa is None) else 0)
    a_vencer = ((vlr_guia or 0) if (vencimento is not None and vencimento > hoje
                                    and baixa is None) else 0)
    recurso_v = (vlr_guia or 0) if recurso else 0
    recurso_pago = (dados["Valor Pago"] or 0) if recurso_v != 0 else 0
    entradas = [
        e_remessa,                                                             # 0
        e_protocolo,                                                           # 1
        _d_inline(dados["Emissão"]),                                           # 2
        _x_ref_ou_blank(cache, "Vencimento", "d", _iso_cache(vencimento)),     # 3
        _x_ref_ou_blank(cache, "Entrega", "d", _iso_cache(dados["Entrega"])),  # 4
        _x_ref_ou_blank(cache, "Baixa", "d", _iso_cache(baixa)),               # 5
        "<m/>",                                                                # 6 NF
        _x_ref(cache, "Convênio", "s", convenio),                              # 7
        _n_inline(dados["Faturado"]),                                          # 8
        _n_inline(dados["Valor Pago"]),                                        # 9
        _n_inline(dados["Valor ISS"]),                                         # 10
        _n_inline(vlr_guia),                                                   # 11
        _n_inline(dados["% Pré-glosa"]),                                       # 12
        _n_inline(dados["Valor Glosa"]),                                       # 13
        _n_inline(dados["% Glosa"]),                                           # 14
        _n_inline(dados["Atraso"]),                                            # 15
        _n_inline(dados["Faturas"]),                                           # 16
        _n_inline(atrasado),                                                   # 17
        _n_inline(a_vencer),                                                   # 18
        _n_inline(recurso_v),                                                  # 19
        _n_inline(recurso_pago),                                               # 20
        _x_ref(cache, "Tipo de remessa", "s",
               "Recurso" if recurso else "Comum"),                             # 21
    ]
    return "<r>" + "".join(entradas) + "</r>"


def _atualizar_records_bd1(cache: pc.CachePivot, mudancas: list[dict],
                           hoje: date) -> None:
    """Upsert dos records do cache da BD1: o record é localizado pelo x-ref da
    Remessa (entrada 0) — o cache da base vem dessincronizado das linhas da
    planilha em trechos antigos, então a posição NÃO serve de chave. Só as
    posições dos campos alterados são reescritas (1 = Protocolo; 3–4 =
    Vencimento/Entrega; 5 = Baixa, via x-ref novo no sharedItems; 8–16 =
    valores <n>); 17–20 (calculados R–U) são reavaliados com TODAY() = data de
    geração, como em _record_bd1."""
    if not mudancas:
        return
    blocos = cache.blocos()
    # mapas numa passada: entrada 0 (x-ref da Remessa) -> índice do record,
    # e itens do campo Remessa -> índice (o uso repetido de indice_existente/
    # substituir_record sobre 36k records seria O(n²)).
    por_entrada0 = {}
    for i, b in enumerate(blocos):
        m0 = re.match(r'<r><x v="(\d+)"/>', b)
        if m0:
            por_entrada0[int(m0.group(1))] = i
    itens_remessa = cache.indices_por_valor("Remessa")
    mapa: dict[int, str] = {}
    for mudanca in mudancas:
        rem = mudanca["remessa_norm"]
        # o mesmo número pode existir DUAS vezes no sharedItems (como <n> e
        # como <s>, ex.: 150689 nos índices 37193 e 37315) e o record pode
        # apontar para qualquer um dos dois — então vale o primeiro índice
        # que realmente tenha record.
        chaves = [("n", rem), ("s", rem)]
        if re.fullmatch(r"\d+", rem):
            chaves.insert(1, ("n", rem + ".0"))
        indices = [itens_remessa[k] for k in chaves if k in itens_remessa]
        if not indices:
            raise RuntimeError(
                f"remessa {rem!r} não localizada no sharedItems do cache BD1")
        indice_record = next(
            (por_entrada0[i] for i in indices if i in por_entrada0), None)
        if indice_record is None:
            raise RuntimeError(
                f"remessa {rem!r} não localizada nos records do cache BD1")
        entradas = re.findall(r"<(?:x|n|s|d|m)\b[^>]*/>", blocos[indice_record])
        while len(entradas) < 22:
            entradas.append("<m/>")
        campos = set(mudanca["campos"])
        dados = mudanca["dados"]
        if "Protocolo" in campos:
            protocolo = dados["Protocolo"]
            entradas[1] = (_x_ref(cache, "Protocolo", "s", protocolo)
                           if isinstance(protocolo, str)
                           else _x_ref_ou_blank(cache, "Protocolo", "n",
                                                _numero(protocolo)))
        for i, col in enumerate(("Vencimento", "Entrega")):
            if col in campos:
                entradas[3 + i] = _x_ref_ou_blank(cache, col, "d",
                                                  _iso_cache(dados[col]))
        if "Baixa" in campos:
            entradas[5] = _x_ref_ou_blank(cache, "Baixa", "d",
                                          _iso_cache(dados["Baixa"]))
        for i, col in enumerate(_COLS_UPSERT_APOS_BAIXA):
            if col in campos:
                entradas[8 + i] = _n_inline(dados[col])
        # fórmulas R–U da planilha, avaliadas para o record do cache:
        vlr_guia = dados["Vlr Guia"]
        vencimento = dados["Vencimento"]
        baixa = dados["Baixa"]
        recurso = str(dados["Remessa"]).strip().endswith("(R)")
        atrasado = ((vlr_guia or 0) if (vencimento is not None and vencimento < hoje
                                        and baixa is None) else 0)
        a_vencer = ((vlr_guia or 0) if (vencimento is not None and vencimento > hoje
                                        and baixa is None) else 0)
        recurso_v = (vlr_guia or 0) if recurso else 0
        recurso_pago = (dados["Valor Pago"] or 0) if recurso_v != 0 else 0
        entradas[17] = _n_inline(atrasado)
        entradas[18] = _n_inline(a_vencer)
        entradas[19] = _n_inline(recurso_v)
        entradas[20] = _n_inline(recurso_pago)
        mapa[indice_record] = "<r>" + "".join(entradas) + "</r>"
    cache.substituir_records(mapa)


def _record_bd2(item: dict, cache: pc.CachePivot) -> str:
    """Um <r> de 9 entradas para o cache da BD2: Convênio/Data x-ref,
    valores <n> inline (formato do Excel na referência 03/09)."""
    data_iso = (SERIAL_EPOCA + timedelta(days=item["data"])).isoformat() + "T00:00:00"
    entradas = [
        _x_ref(cache, "Convênio", "s", item["convenio"]),
        _x_ref(cache, "Data", "d", data_iso),
    ] + [_n_inline(v) for v in item["valores"]]
    return "<r>" + "".join(entradas) + "</r>"


def _fase_3c(partes: dict, substituicoes: dict, novas: pd.DataFrame,
             bloco: list[dict] | None, mapeamento_bd2: dict,
             fim_bd1_novo: int | None, fim_bd2_novo: int | None,
             novas_bd2: list, atualizacoes_bd2: list,
             mudancas_bd1: list | None = None,
             posicoes_bd1: list | None = None,
             remessas_removidas_bd1: list | None = None,
             remocoes_bd2: list | None = None) -> None:
    """Regenera os caches embutidos (BD1/BD2) com os dados finais — determinístico
    a cada rodada (sem depender de o Excel recalcular ao abrir). Timeline e
    slicers do arquivo do usuário são PRESERVADOS (sem filtros forçados)."""
    hoje = date.today()
    nome_def_bd1 = pc.parte_cache_bd1(partes)
    nome_def_bd2 = pc.parte_cache_bd2(partes)
    nome_rec_bd1 = pc.nome_da_rel(partes, nome_def_bd1)
    nome_rec_bd2 = pc.nome_da_rel(partes, nome_def_bd2)
    cache_bd1 = pc.CachePivot(partes[nome_def_bd1], partes[nome_rec_bd1])
    # a FASE 3b pode já ter atualizado o worksheetSource do def da BD2
    cache_bd2 = pc.CachePivot(substituicoes.get(nome_def_bd2, partes[nome_def_bd2]),
                              partes[nome_rec_bd2])
    n_inicial_bd2 = cache_bd2.n_registros

    # -- BD1: records das remessas removidas pela reconciliação saem ANTES de
    # qualquer inserção — as posições de posicoes_bd1 já são as finais (o
    # cache acompanha a planilha depois desta remoção) --
    if remessas_removidas_bd1:
        _remover_records_bd1(cache_bd1, remessas_removidas_bd1)

    # -- BD1: um record por remessa nova, na POSIÇÃO da linha inserida --
    # (a base é agrupada por convênio; os records novos entram junto dos
    # records do mesmo convênio — ordem decrescente para não deslocar as
    # posições seguintes já calculadas)
    if posicoes_bd1:
        for rec_pos, dados in sorted(
                posicoes_bd1,
                key=lambda t: -(t[0] if t[0] is not None else 10**9)):
            cache_bd1.inserir_registros(
                rec_pos if rec_pos is not None else cache_bd1.n_registros,
                [_record_bd1(dados, cache_bd1, hoje)])

    # -- BD1: upsert dos records das remessas existentes atualizadas --
    # (os itens de data novos entram no sharedItems do campo Baixa ANTES de
    # novos_por_campo() alimentar as pivôs 1–3)
    if mudancas_bd1:
        _atualizar_records_bd1(cache_bd1, mudancas_bd1, hoje)

    # -- BD2: records das linhas órfãs removidas saem ANTES de qualquer
    # inserção — as posições _record_pos calculadas pela FASE 3b já são as
    # finais (a planilha já está sem essas linhas; record = linha - 2) --
    if remocoes_bd2:
        cache_bd2.remover_registros({r["linha"] - 2 for r in remocoes_bd2})

    # -- BD2: records das linhas novas + normalização dos convênios + upsert
    # das linhas editadas — as demais linhas da base permanecem intactas na
    # planilha e no cache; entram só as linhas do bloco sem chave repetida
    # (mesma ordem das linhas da planilha) e as atualizações pontuais (edição
    # do usuário no NI prevalece sobre o valor antigo).
    if fim_bd2_novo is not None:
        if mapeamento_bd2:
            cache_bd2.substituir_strings("Convênio", mapeamento_bd2)
        if novas_bd2:
            # records novos entram imediatamente após o record da linha-âncora
            # (o cache não é renumerado — posição = pos_apos - 1), em ordem
            # decrescente para não deslocar as posições já calculadas; ANTES
            # do upsert, porque os índices das atualizações já são os finais
            for b in sorted(novas_bd2, key=lambda x: -x["_linha_final"]):
                pos = (b["_record_pos"]
                       if b["_record_pos"] is not None
                       else cache_bd2.n_registros)
                cache_bd2.inserir_registros(pos, [_record_bd2(b, cache_bd2)])
        if atualizacoes_bd2:
            for att in atualizacoes_bd2:
                cache_bd2.atualizar_registro(att["record"], att["valores"],
                                             att["valores_antigos"])

    # -- timeline "Entrega" e slicer "Tipo de remessa": PRESERVADOS do arquivo
    # do usuário — sem a janela do mês de fechamento e sem a restrição "só
    # Comum" (filtros forçados escondiam as baixas e os recursos no relatório)

    # -- slicers "Convênio": novos itens entram marcados (BD1→tabs 3/6/11; BD2→tab 8) --
    novos_conv_bd1 = cache_bd1.novos_indices("Convênio")
    novos_conv_bd2 = cache_bd2.novos_indices("Convênio")
    for nome in pc.partes_slicer_convenio(partes, [3, 6, 11]):
        if novos_conv_bd1:
            substituicoes[nome] = pc.anexar_itens_slicer(partes[nome], novos_conv_bd1)
    for nome in pc.partes_slicer_convenio(partes, [8]):
        if novos_conv_bd2:
            substituicoes[nome] = pc.anexar_itens_slicer(partes[nome], novos_conv_bd2)

    # -- pivôs 1–3 (cache BD1): itens novos por campo; convênios colapsados --
    novos_por_campo_bd1 = cache_bd1.novos_por_campo()
    for i in (1, 2, 3):
        nome = f"xl/pivotTables/pivotTable{i}.xml"
        xml = partes[nome]
        for idx, nome_campo in enumerate(cache_bd1.campos_ordenados()):
            if nome_campo not in novos_por_campo_bd1 or not pc.campo_tem_itens(xml, idx):
                continue
            com_sd = nome_campo == "Convênio"
            xml = pc.anexar_itens_pivot(xml, idx, novos_por_campo_bd1[nome_campo],
                                        com_sd=com_sd)
            if com_sd:
                xml = pc.colapsar_itens_pivot(xml, idx)
        substituicoes[nome] = xml

    # -- o pivô NÃO pode esconder o Protocolo "(Em branco)": as abas Data
    # Entrega e Data Vencimento filtravam o branco e o subtotal de cada
    # convênio saía só com as remessas protocoladas. O certo é somar COM e SEM
    # protocolo (a aba Data Recebimento já fazia assim). 10/11/2026 --
    idx_protocolo = cache_bd1.campos_ordenados().index("Protocolo")
    for i in (1, 2, 3):
        nome = f"xl/pivotTables/pivotTable{i}.xml"
        substituicoes[nome] = pc.marcar_refresh_on_load(
            pc.mostrar_itens_pivot(substituicoes[nome], idx_protocolo))

    # -- pivô 4 (À Quitar, cache BD2): campos 0 (Convênio) e 1 (Data) --
    # o filtro de data forçado (setembro/2026) sai: a aba do usuário não tem
    # filtro e soma o Não Identificado inteiro
    nome_p4 = "xl/pivotTables/pivotTable4.xml"
    xml_p4 = pc.remover_filtros_pivot(partes[nome_p4])
    novos_por_campo_bd2 = cache_bd2.novos_por_campo()
    for idx, nome_campo in enumerate(cache_bd2.campos_ordenados()):
        if nome_campo not in novos_por_campo_bd2 or not pc.campo_tem_itens(xml_p4, idx):
            continue
        com_sd = nome_campo == "Convênio"
        xml_p4 = pc.anexar_itens_pivot(xml_p4, idx, novos_por_campo_bd2[nome_campo],
                                       com_sd=com_sd)
        if com_sd:
            xml_p4 = pc.colapsar_itens_pivot(xml_p4, idx)
    substituicoes[nome_p4] = pc.marcar_refresh_on_load(xml_p4)

    # -- a LINHA DO TEMPO do À Quitar volta a "sem seleção": no template ela
    # estava parada em setembro/2026 e o arquivo do usuário não tem filtro —
    # a aba soma o Não Identificado inteiro. As demais timelines (Entrega/
    # Vencimento/Baixa) já vêm sem seleção e ficam intocadas. 10/11/2026 --
    nome_pivot4 = pc.nome_do_pivot(partes[nome_p4])
    nome_tl_p4 = (pc.parte_timeline_do_pivot(partes, nome_pivot4)
                  if nome_pivot4 else None)
    if nome_tl_p4 is not None:
        substituicoes[nome_tl_p4] = pc.limpar_selecao_timeline(
            partes[nome_tl_p4])

    # -- grava os caches regenerados (com recálculo ao abrir) --
    substituicoes[nome_def_bd1], substituicoes[nome_rec_bd1] = cache_bd1.para_xml()
    substituicoes[nome_def_bd2], substituicoes[nome_rec_bd2] = cache_bd2.para_xml()
    for nome_def in (nome_def_bd1, nome_def_bd2):
        substituicoes[nome_def] = pc.marcar_refresh_on_load(
            substituicoes[nome_def])

    esperado_bd2 = (n_inicial_bd2 - len(remocoes_bd2 or []) + len(novas_bd2)
                    if fim_bd2_novo is not None else None)
    _validar_pivos(substituicoes, partes, cache_bd1, cache_bd2,
                   fim_bd1_novo, esperado_bd2)


def _validar_pivos(substituicoes: dict, partes: dict, cache_bd1: pc.CachePivot,
                   cache_bd2: pc.CachePivot, fim_bd1_novo: int | None,
                   esperado_bd2: int | None) -> None:
    """Gate pré-gravação: os estados críticos têm de estar como o esperado —
    aborta ANTES de escrever uma saída errada."""
    erros = []
    for i in (1, 2, 3, 4):
        xml = substituicoes.get(f"xl/pivotTables/pivotTable{i}.xml")
        if xml is not None and "refreshOnLoad" not in xml:
            erros.append(f"pivotTable{i} sem refreshOnLoad (abriria com "
                         f"números velhos)")
    for nome_def in (pc.parte_cache_bd1(partes), pc.parte_cache_bd2(partes)):
        xml = substituicoes.get(nome_def)
        if xml is not None and "refreshOnLoad" not in xml:
            erros.append(f"{nome_def} sem refreshOnLoad")
    p4 = substituicoes.get("xl/pivotTables/pivotTable4.xml")
    if p4 is not None and "<filters" in p4:
        erros.append("pivotTable4 ainda tem filtro de data (À Quitar)")
    if p4 is not None:
        nome_pivot4 = pc.nome_do_pivot(p4)
        tl = (pc.parte_timeline_do_pivot(partes, nome_pivot4)
              if nome_pivot4 else None)
        if tl is not None and "<selection" in substituicoes.get(tl, ""):
            erros.append("linha do tempo do À Quitar ainda com seleção")
    if fim_bd1_novo is not None and cache_bd1.n_registros != fim_bd1_novo - 1:
        erros.append(f"cache BD1 com {cache_bd1.n_registros} records ≠ planilha "
                     f"({fim_bd1_novo - 1} linhas de dados)")
    if esperado_bd2 is not None and cache_bd2.n_registros != esperado_bd2:
        erros.append(f"cache BD2 com {cache_bd2.n_registros} records ≠ esperado "
                     f"({esperado_bd2} = inicial − removidas + novas)")
    if erros:
        raise RuntimeError("Falha no gate dos pivôs: " + "; ".join(erros))


def _ajustar_workbook(xml: str, fim_bd1_novo: int | None, calc_completo: bool) -> str:
    """fullCalcOnLoad (recalcula BD1 ao abrir) e o nome definido _FilterDatabase da BD1."""
    if calc_completo and "fullCalcOnLoad" not in xml:
        xml = _substituir_ou_falhar(
            r'(<calcPr\b[^>]*?)(/?>)',
            r'\1 fullCalcOnLoad="1"\2', xml, "calcPr do workbook")
    if fim_bd1_novo is not None:
        xml = _substituir_ou_falhar(
            r"(definedName[^>]*>'BD1'!\$A\$1:\$V\$)(\d+)",
            lambda m: m.group(1) + str(fim_bd1_novo), xml,
            "definedName do workbook")
    return xml


def _ajustar_core(xml: str) -> str:
    """Atualiza o carimbo dcterms:modified do docProps/core.xml."""
    agora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return re.sub(r"<dcterms:modified([^>]*)>[^<]*</dcterms:modified>",
                  lambda m: f"<dcterms:modified{m.group(1)}>{agora}</dcterms:modified>",
                  xml, count=1)


# ==============================================================================
# Gravação cirúrgica e gate de validação
# ==============================================================================
def _gravar_zip_cirurgico(caminho_origem: str, caminho_destino: str,
                          substituicoes: dict[str, str]) -> None:
    """Copia o zip parte por parte preservando ordem/metadados; as partes em
    `substituicoes` entram com o novo conteúdo. [Content_Types].xml e .rels
    NUNCA são tocados (nenhuma parte é criada ou removida)."""
    with zipfile.ZipFile(caminho_origem, "r") as zin, \
         zipfile.ZipFile(caminho_destino, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            dados = substituicoes.get(item.filename)
            if dados is None:
                dados = zin.read(item.filename)
            else:
                dados = dados.encode("utf-8")
            zout.writestr(item, dados)


def _validar_saida(caminho: str) -> None:
    """Gate leve: zip íntegro + openpyxl abre em modo LEITURA
    (o openpyxl jamais grava o Hias — só lê, respeitando a restrição global)."""
    ruim = zipfile.ZipFile(caminho).testzip()
    if ruim is not None:
        raise RuntimeError(f"Zip corrompido na parte {ruim}")
    from openpyxl import load_workbook  # import tardio: só o gate exige
    load_workbook(caminho, read_only=True)
    print("[GATE] Arquivo final validado (zip íntegro + openpyxl read-only OK).")


# ==============================================================================
# FLUXO PRINCIPAL — espelha as fases 2–4 do motor COM original
# ==============================================================================
def processar_fases_2_3_4_hias(xlsx_nao_identificado_limpo, xlsx_hias_base,
                               xlsx_hias_final, pasta_raiz, pasta_saida,
                               xlsx_wpd_limpo) -> None:
    """
    Integra os dados do dia no arquivo Hias sem tocar pivôs/slicers.

    pasta_raiz é mantida por compatibilidade com o contrato do runner
    (integracao_runner.py) — não é usada aqui.
    """
    backup = criar_backup_hias(xlsx_hias_base, pasta_saida)
    print(f"[FASE 2] Backup criado: {backup}")

    partes = _partes_de(xlsx_hias_base)
    strings = _StringsCompartilhadas(partes["xl/sharedStrings.xml"])

    substituicoes = {}
    novas_celulas = 0
    fim_bd1_novo = None
    houve_mudanca_bd1 = False
    mudancas_bd1: list = []
    posicoes_bd1: list = []

    # ---- FASE 3a0: BD1 — reconciliação: remove o que saiu do WPD ----
    # (a base do site é encadeada e o upsert só toca remessas que estão no
    # WPD — sem esta fase, a remessa que sai do relatório fica na base para
    # sempre: 62 guias de out–dez/2026, R$ 265.040,35 em 11/11/2026)
    xml_bd1_atual = partes["xl/worksheets/sheet5.xml"]
    df_wpd = pd.read_excel(xlsx_wpd_limpo)
    remessas_removidas_bd1: list = []
    resultado_remocao = _remover_ausentes_bd1(xml_bd1_atual, df_wpd, strings)
    if resultado_remocao is not None:
        xml_bd1_atual, fim_bd1_novo, remessas_removidas_bd1 = resultado_remocao
        substituicoes["xl/worksheets/sheet5.xml"] = xml_bd1_atual
        houve_mudanca_bd1 = True
        print(f"[FASE 3] BD1: {len(remessas_removidas_bd1)} remessa(s) "
              f"removida(s) (saíram do WPD, sem baixa) — fim {fim_bd1_novo}.")

    # ---- FASE 3a: BD1 — anexa as remessas novas do WPD ----
    remessas_existentes = _remessas_bd1(xml_bd1_atual, strings)
    novas = _linhas_novas_originais(df_wpd, remessas_existentes)
    if len(novas) == 0:
        print("[FASE 3] BD1: nenhuma remessa nova no WPD — nada a anexar.")
    else:
        resultado = _editar_bd1(xml_bd1_atual, novas, strings)
        xml_bd1, fim_bd1_novo, refs, posicoes_bd1 = resultado
        substituicoes["xl/worksheets/sheet5.xml"] = xml_bd1
        novas_celulas += refs
        houve_mudanca_bd1 = True
        print(f"[FASE 3] BD1: {len(novas)} remessa(s) anexada(s) — fim {fim_bd1_novo}.")
    if fim_bd1_novo is not None:
        substituicoes["xl/tables/table1.xml"] = _ajustar_tabela(
            partes["xl/tables/table1.xml"], "A1:V", fim_bd1_novo)

    # ---- FASE 3a2: BD1 — upsert de baixa/valores das remessas existentes ----
    resultado_upsert = _upsert_bd1(
        substituicoes.get("xl/worksheets/sheet5.xml",
                          partes["xl/worksheets/sheet5.xml"]),
        df_wpd, remessas_existentes, strings)
    if resultado_upsert is not None:
        xml_bd1, mudancas_bd1, n_cels_upsert = resultado_upsert
        substituicoes["xl/worksheets/sheet5.xml"] = xml_bd1
        houve_mudanca_bd1 = True
        print(f"[FASE 3] BD1: {len(mudancas_bd1)} remessa(s) existente(s) "
              f"atualizada(s) — {n_cels_upsert} célula(s).")

    # ---- FASE 3b: BD2 — reconciliação (linha órfã de reclassificação) e
    # bloco novo do Não Identificado (R5: tolera limpo=None) ----
    bloco = None
    mapeamento_bd2 = {}
    fim_bd2_novo = None
    novas_bd2: list = []
    atualizacoes_bd2: list = []
    remocoes_bd2: list = []
    if xlsx_nao_identificado_limpo is not None:
        bloco = _bloco_bd2(xlsx_nao_identificado_limpo)
        xml_bd2_atual = partes["xl/worksheets/sheet6.xml"]
        resultado_remocao_bd2 = _remover_orfaos_bd2(xml_bd2_atual, bloco, strings)
        if resultado_remocao_bd2 is not None:
            xml_bd2_atual, fim_bd2_novo, remocoes_bd2 = resultado_remocao_bd2
            substituicoes["xl/worksheets/sheet6.xml"] = xml_bd2_atual
        resultado = _editar_bd2(xml_bd2_atual, bloco, strings)
        if resultado[0] is not None:
            xml_bd2, fim_bd2_novo, refs, mapeamento_bd2, novas_bd2, atualizacoes_bd2 = resultado
            substituicoes["xl/worksheets/sheet6.xml"] = xml_bd2
            novas_celulas += refs
            _ajustar_refs_bd2(partes, substituicoes, fim_bd2_novo)
            print(f"[FASE 3] BD2: {len(novas_bd2)} linha(s) nova(s), "
                  f"{len(atualizacoes_bd2)} atualizada(s) — fim {fim_bd2_novo}.")
        elif remocoes_bd2:
            # só a remoção: tabela e ref do cache também acompanham
            _ajustar_refs_bd2(partes, substituicoes, fim_bd2_novo)
            print(f"[FASE 3] BD2: {len(remocoes_bd2)} linha(s) órfã(s) "
                  f"removida(s) — fim {fim_bd2_novo}.")
        else:
            print("[FASE 3] BD2: nada a mudar.")
    else:
        print("[FASE 3] BD2: integração pulada (limpo não informado).")

    # ---- FASE 3c: caches embutidos + timeline + slicers ----
    mudou_alguma_coisa = ("xl/worksheets/sheet5.xml" in substituicoes
                          or "xl/worksheets/sheet6.xml" in substituicoes)
    if mudou_alguma_coisa:
        _fase_3c(partes, substituicoes, novas, bloco, mapeamento_bd2,
                 fim_bd1_novo, fim_bd2_novo, novas_bd2, atualizacoes_bd2,
                 mudancas_bd1, posicoes_bd1, remessas_removidas_bd1,
                 remocoes_bd2)

    # ---- FASE 4: gravação ----
    if mudou_alguma_coisa:
        substituicoes["docProps/core.xml"] = _ajustar_core(partes["docProps/core.xml"])
        substituicoes["xl/sharedStrings.xml"] = strings.para_xml(novas_celulas=novas_celulas)
    if houve_mudanca_bd1:
        substituicoes["xl/workbook.xml"] = _ajustar_workbook(
            partes["xl/workbook.xml"], fim_bd1_novo, calc_completo=True)
    # -- BD1/BD2 sempre abrem no topo do arquivo gerado (rolagem da base
    #    ignorada) — a aba que não mudou entra só com o ajuste da posição --
    if mudou_alguma_coisa:
        for nome_aba in ("xl/worksheets/sheet5.xml", "xl/worksheets/sheet6.xml"):
            substituicoes[nome_aba] = _abrir_no_topo(
                substituicoes.get(nome_aba, partes[nome_aba]))
    _gravar_zip_cirurgico(xlsx_hias_base, xlsx_hias_final, substituicoes)
    print(f"[FASE 4] Arquivo final gravado: {xlsx_hias_final}")
    if mudou_alguma_coisa:
        _validar_saida(xlsx_hias_final)

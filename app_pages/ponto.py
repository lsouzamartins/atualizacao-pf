"""PÁGINA: PONTO — banco de horas pessoal (dashboard e lançamento manual)."""
import calendar
from collections import Counter
from datetime import date, time, timedelta
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import banco
import ponto_core
from ui_comum import RODAPE_HTML, VERSAO, formatar_data_br, formatar_data_hora_br, icone

MESES_NOMES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
               "Julho", "Agosto", "Setembro", "Outubro", "Novembro",
               "Dezembro"]
DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
ROTULOS_PARA_TIPO = {"Trabalho": "trabalho", "Férias": "ferias",
                     "Feriado": "feriado", "Atestado": "atestado"}
TIPOS_PARA_ROTULO = {valor: rotulo for rotulo, valor in ROTULOS_PARA_TIPO.items()}


def _conexao():
    return banco.conectar()


def _flash(mensagem, tipo="success"):
    st.session_state["ponto_flash"] = (tipo, mensagem)


def _mostrar_flash():
    item = st.session_state.pop("ponto_flash", None)
    if item:
        getattr(st, item[0])(item[1])


def _mes_clave(dia):
    return f"{dia.year:04d}-{dia.month:02d}"


def _mes_rotulo(chave):
    ano, mes = chave.split("-")
    return f"{MESES_NOMES[int(mes) - 1]}/{ano}"


def _periodo_da_chave(chave):
    ano, mes = map(int, chave.split("-"))
    inicio = date(ano, mes, 1)
    if mes == 12:
        fim = date(ano, 12, 31)
    else:
        fim = date(ano, mes + 1, 1) - timedelta(days=1)
    return inicio, fim


def _mes_padrao(registros, hoje):
    batidas = [r["data"] for r in registros
               if (r["entrada"] or r["saida"]) and r["data"] <= hoje]
    if batidas:
        return _mes_clave(max(batidas))
    passados = [r["data"] for r in registros if r["data"] <= hoje]
    return _mes_clave(max(passados) if passados else hoje)


def _ultima_atualizacao(registros, upload):
    candidatos = []
    if upload:
        candidatos.append((
            upload["enviado_em"],
            f"planilha {upload['nome_arquivo']} · "
            f"{formatar_data_hora_br(upload['enviado_em'])} · {upload['usuario']}"))
    for registro in registros:
        if registro["origem"] == "manual" and registro["atualizado_em"]:
            candidatos.append((
                registro["atualizado_em"],
                f"lançamento manual · "
                f"{formatar_data_hora_br(registro['atualizado_em'])} · "
                f"{registro['atualizado_por']}"))
    return max(candidatos)[1] if candidatos else ""


def _kpi(coluna, rotulo, valor, subtitulo="", cor=None):
    with coluna:
        with st.container(border=True):
            st.caption(rotulo)
            estilo = f"color:{cor};" if cor else ""
            st.markdown(
                f'<div style="font-size:1.65rem;font-weight:700;'
                f'line-height:1.2;{estilo}">{valor}</div>',
                unsafe_allow_html=True)
            if subtitulo:
                st.caption(subtitulo)


def _hora_de(texto):
    if not texto:
        return None
    horas, minutos = texto.split(":")
    return time(int(horas), int(minutos))


def _hora_texto(valor):
    """Time (do banco) ou texto -> 'HH:MM' para o campo de digitação."""
    if valor is None:
        return ""
    if isinstance(valor, time):
        return valor.strftime("%H:%M")
    return str(valor).strip()


def _texto_para_hora(texto):
    """Aceita '8:00', '08:00' e '0800'; vazio -> None; inválido -> ValueError."""
    texto = (texto or "").strip().replace("h", ":").replace("H", ":") \
        .replace(".", ":")
    if not texto:
        return None
    if ":" in texto:
        partes = texto.split(":")
        if len(partes) != 2:
            raise ValueError("hora inválida")
        horas, minutos = partes
    elif len(texto) == 3:
        horas, minutos = texto[0], texto[1:]
    elif len(texto) == 4:
        horas, minutos = texto[:2], texto[2:]
    else:
        raise ValueError("hora inválida")
    try:
        horas, minutos = int(horas), int(minutos)
    except ValueError as erro:
        raise ValueError("hora inválida") from erro
    if not (0 <= horas <= 23 and 0 <= minutos <= 59):
        raise ValueError("hora inválida")
    return time(horas, minutos)


def _anos_disponiveis(registros, hoje):
    """Anos oferecidos no seletor: em volta de hoje e os que já têm ponto."""
    anos = {hoje.year - 1, hoje.year, hoje.year + 1}
    anos.update(r["data"].year for r in registros)
    return sorted(anos)


def _seletor_data(rotulo, chave, valor, anos):
    """Data em Dia/Mês/Ano em português.

    O calendário do st.date_input é fixo em inglês (verificado no Streamlit
    1.60), então a página usa seletores próprios. Devolve a data escolhida ou
    None quando o dia não existe no mês/ano.
    """
    if rotulo:
        st.caption(rotulo)
    coluna_dia, coluna_mes, coluna_ano = st.columns([1, 1.6, 1])
    dia = coluna_dia.selectbox("Dia", list(range(1, 32)),
                               index=valor.day - 1, key=f"{chave}_dia")
    nome_mes = coluna_mes.selectbox("Mês", MESES_NOMES,
                                    index=valor.month - 1,
                                    key=f"{chave}_mes")
    if valor.year not in anos:
        anos = sorted(set(anos) | {valor.year})
    ano = coluna_ano.selectbox("Ano", anos, index=anos.index(valor.year),
                               key=f"{chave}_ano")
    mes = MESES_NOMES.index(nome_mes) + 1
    if dia > calendar.monthrange(ano, mes)[1]:
        st.error(f"Dia {dia} não existe em {nome_mes} de {ano}. "
                 "Escolha um dia válido.")
        return None
    return date(ano, mes, dia)


def _linhas_tabela(dias, de, ate):
    linhas = []
    for dia in ponto_core.filtrar_periodo(dias, de, ate):
        # Só dia efetivamente computado tem horas/atraso. Data futura com
        # batida completa fica "—": a situação é "futuro" e não entra no saldo.
        tem_batida = dia.situacao in ("positivo", "trabalhado", "negativo", "extra")
        especial = dia.tipo in ponto_core.TIPOS_ESPECIAIS
        linhas.append({
            "Data": formatar_data_br(dia.data.isoformat()),
            "Dia": DIAS_SEMANA[dia.data.weekday()],
            "Entrada": "—" if especial else ponto_core.minutos_para_hhmm(dia.entrada),
            "Saída": "—" if especial else ponto_core.minutos_para_hhmm(dia.saida),
            "Jornada": ponto_core.minutos_para_hhmm(dia.jornada),
            "Horas trabalhadas": (ponto_core.formatar_horas(dia.trabalhados)
                                  if tem_batida else "—"),
            "Atraso": (ponto_core.formatar_horas(dia.atraso)
                       if tem_batida else "—"),
            "Saldo do dia": (ponto_core.formatar_horas(dia.saldo)
                             if dia.computado else "—"),
            "Saldo acumulado": ponto_core.formatar_horas(dia.saldo_acumulado),
            "Situação": ponto_core.rotulo_situacao(dia.situacao),
            "Observação": dia.observacao or "—",
        })
    return linhas


def _csv(tabela):
    return tabela.to_csv(sep=";", index=False).encode("utf-8-sig")


CALENDARIO_CSS = """
<style>
.ponto-grade { display:grid; grid-template-columns:repeat(7,1fr); gap:4px;
               margin-top:8px; }
.ponto-cabecalho { font-size:.75rem; color:#64748B; text-align:center;
                   padding:4px 0; font-weight:600; }
.ponto-celula { min-height:64px; border-radius:8px; padding:6px;
                display:flex; flex-direction:column; gap:2px;
                font-size:.75rem; box-sizing:border-box; }
.ponto-celula.fora { background:#FFFFFF; border:1px solid transparent; }
.ponto-celula.vazia { background:#FFFFFF; border:1px solid #E2E8F0; }
.ponto-num { font-weight:600; font-size:.85rem; }
.ponto-marca { opacity:.9; }
.ponto-legenda { display:flex; flex-wrap:wrap; gap:12px; margin-top:10px;
                 font-size:.75rem; color:#64748B; }
.ponto-legenda span { display:inline-flex; align-items:center; gap:4px; }
.ponto-legenda i { width:10px; height:10px; border-radius:2px;
                   display:inline-block; }
</style>
"""


BOTOES_CSS = """
<style>
/* 06/11/2026 (a pedido): botões mais compactos na página Ponto. */
.stApp div.stButton > button[kind],
.stApp div[data-testid="stFormSubmitButton"] > button,
.stApp div[data-testid="stDownloadButton"] > button {
    padding: .35rem .9rem !important;
    min-height: 2.1rem !important;
    height: auto !important;
    font-size: .85rem !important;
    line-height: 1.25 !important;
    border-radius: 8px !important;
}
</style>
"""


def _cores_celula(dia):
    mapa = {
        "trabalhado": ("#DBEAFE", "#1C5A8A", "1px solid #DBEAFE"),
        "positivo": ("#DCFCE7", "#15803D", "1px solid #DCFCE7"),
        "negativo": ("#FEE2E2", "#DC2626", "1px solid #FEE2E2"),
        "extra": ("#DCFCE7", "#15803D", "1px solid #DCFCE7"),
        "pendente": ("#FEF3C7", "#B45309", "1px solid #FEF3C7"),
        "outro": ("#FEF3C7", "#B45309", "1px solid #FEF3C7"),
        "falta": ("#FECACA", "#991B1B", "1px solid #FECACA"),
        "ferias": ("#E0F2FE", "#0369A1", "1px solid #E0F2FE"),
        "feriado": ("#F1F5F9", "#64748B", "1px solid #F1F5F9"),
        "atestado": ("#F3E8FF", "#6B21A8", "1px solid #F3E8FF"),
        "futuro": ("#FFFFFF", "#64748B", "1px dashed #E2E8F0"),
        "hoje": ("#FFFFFF", "#1C5A8A", "1px solid #1C5A8A"),
        "fim_de_semana": ("#F8FAFC", "#64748B", "1px solid #F8FAFC"),
    }
    return mapa.get(dia.situacao, ("#FFFFFF", "#64748B", "1px solid #E2E8F0"))


def _marca_celula(dia):
    if dia.situacao in ("positivo", "trabalhado", "negativo", "extra"):
        return ponto_core.formatar_horas(dia.saldo)
    if dia.situacao in ("futuro", "fim_de_semana"):
        return ""
    return ponto_core.rotulo_situacao(dia.situacao)


def _calendario_html(dias, ano, mes):
    por_data = {d.data: d for d in dias
                if d.data.year == ano and d.data.month == mes}
    primeiro = date(ano, mes, 1)
    ultimo = (date(ano, 12, 31) if mes == 12
              else date(ano, mes + 1, 1) - timedelta(days=1))
    partes = ['<div class="ponto-grade">']
    partes.extend(f'<div class="ponto-cabecalho">{nome}</div>'
                  for nome in DIAS_SEMANA)
    for _ in range(primeiro.weekday()):
        partes.append('<div class="ponto-celula fora"></div>')
    cursor = primeiro
    while cursor <= ultimo:
        dia = por_data.get(cursor)
        if dia is None:
            partes.append(
                f'<div class="ponto-celula vazia">'
                f'<span class="ponto-num">{cursor.day}</span></div>')
        else:
            fundo, cor, borda = _cores_celula(dia)
            especial = dia.tipo in ponto_core.TIPOS_ESPECIAIS
            entrada_txt = ("—" if especial
                           else ponto_core.minutos_para_hhmm(dia.entrada))
            saida_txt = ("—" if especial
                         else ponto_core.minutos_para_hhmm(dia.saida))
            horas_txt = ("—" if dia.situacao not in
                         ("positivo", "trabalhado", "negativo", "extra")
                         else ponto_core.formatar_horas(dia.trabalhados))
            saldo_txt = (ponto_core.formatar_horas(dia.saldo)
                         if dia.computado else "—")
            dica = (f"{formatar_data_br(dia.data.isoformat())} · "
                    f"Entrada {entrada_txt} · Saída {saida_txt} · "
                    f"Horas {horas_txt} · Saldo {saldo_txt}")
            if dia.observacao:
                dica += f" · {dia.observacao}"
            partes.append(
                f'<div class="ponto-celula" '
                f'style="background:{fundo};color:{cor};border:{borda}" '
                f'title="{escape(dica)}">'
                f'<span class="ponto-num">{cursor.day}</span>'
                f'<span class="ponto-marca">{escape(_marca_celula(dia))}</span>'
                f'</div>')
        cursor += timedelta(days=1)
    partes.append("</div>")
    return "".join(partes)


def _legenda_calendario():
    itens = [("Trabalhado", "#DBEAFE"), ("Positivo", "#DCFCE7"),
             ("Negativo", "#FEE2E2"), ("Pendente", "#FEF3C7"),
             ("Falta", "#FECACA"), ("Férias", "#E0F2FE"),
             ("Feriado", "#F1F5F9"), ("Atestado", "#F3E8FF"),
             ("Fim de semana", "#F8FAFC")]
    spans = "".join(
        f'<span><i style="background:{cor};border:1px solid #E2E8F0"></i>'
        f'{nome}</span>' for nome, cor in itens)
    return f'<div class="ponto-legenda">{spans}</div>'


def _secao_graficos(dias, de, ate, hoje):
    coluna_linha, coluna_barras = st.columns(2)
    with coluna_linha:
        st.markdown("**Evolução do saldo acumulado**")
        pontos = ponto_core.evolucao_saldo(dias, ate=ate, hoje=hoje)
        if pontos:
            figura = go.Figure(go.Scatter(
                x=[p[0] for p in pontos],
                y=[p[2] / 60 for p in pontos],
                customdata=[p[1] / 60 for p in pontos],
                mode="lines+markers",
                line={"color": "#1C5A8A", "width": 2},
                marker={"size": 4, "color": "#1C5A8A"},
                hovertemplate=("%{x|%d/%m/%Y}<br>Saldo do dia: "
                               "%{customdata:.2f} h<br>Acumulado: "
                               "%{y:.2f} h<extra></extra>")))
            figura.update_layout(
                height=300, margin=dict(l=8, r=8, t=8, b=8),
                yaxis_title="horas",
                plot_bgcolor="#FFFFFF", paper_bgcolor="#FFFFFF",
                font={"family": "Segoe UI", "color": "#0F172A"})
            figura.add_hline(y=0, line_color="#E2E8F0", line_width=1)
            st.plotly_chart(figura, key="ponto_grafico_evolucao",
                            width="stretch")
        else:
            st.caption("Sem dias computados no período.")
    with coluna_barras:
        st.markdown("**Saldo por mês**")
        meses = ponto_core.saldo_por_mes(dias, hoje=hoje)
        if meses:
            cores = ["#15803D" if saldo > 0 else "#DC2626"
                     if saldo < 0 else "#64748B" for _, saldo in meses]
            figura = go.Figure(go.Bar(
                x=[_mes_rotulo(mes) for mes, _ in meses],
                y=[saldo / 60 for _, saldo in meses],
                customdata=[ponto_core.formatar_horas(saldo)
                            for _, saldo in meses],
                marker_color=cores,
                hovertemplate="%{x}<br>Saldo: %{customdata}<extra></extra>"))
            figura.update_layout(
                height=300, margin=dict(l=8, r=8, t=8, b=8),
                yaxis_title="horas",
                plot_bgcolor="#FFFFFF", paper_bgcolor="#FFFFFF",
                font={"family": "Segoe UI", "color": "#0F172A"})
            figura.add_hline(y=0, line_color="#E2E8F0", line_width=1)
            st.plotly_chart(figura, key="ponto_grafico_meses",
                            width="stretch")
        else:
            st.caption("Sem meses para exibir.")


def _salvar_manual(dia, tipo, entrada, saida, observacao, login, dono):
    if tipo != "trabalho":
        entrada = saida = None  # férias/feriado/atestado não guardam horário
        # Força o bloco de sync no rerun: ele recarrega do banco (entrada/
        # saída NULL no dia especial) e zera os horários antes de os widgets
        # serem criados. Atribuir direto a ponto_form_entrada/ponto_form_saida
        # aqui não funciona: os widgets já foram instanciados neste run.
        st.session_state.pop("ponto_form_data_anterior", None)
    conn = _conexao()
    try:
        banco.inicializar_banco(conn)
        banco.salvar_registro_manual(
            conn, dia,
            entrada.strftime("%H:%M") if entrada else None,
            saida.strftime("%H:%M") if saida else None,
            tipo, (observacao or "").strip() or None, login, dono=dono)
    finally:
        conn.close()
    _flash(f"Dia {formatar_data_br(dia.isoformat())} salvo.")
    st.rerun()


def _excluir(dia, dono):
    conn = _conexao()
    try:
        banco.inicializar_banco(conn)
        banco.excluir_registro_ponto(conn, dono, dia)
    finally:
        conn.close()
    for chave in ("ponto_form_data_anterior", "ponto_form_tipo",
                  "ponto_form_entrada", "ponto_form_saida", "ponto_form_obs",
                  "ponto_excluir_confirmar"):
        st.session_state.pop(chave, None)
    _flash(f"Registro de {formatar_data_br(dia.isoformat())} excluído.")
    st.rerun()


def _previa_importacao(leitura, registros, nome_arquivo, dono):
    manuais = {r["data"] for r in registros if r["origem"] == "manual"}
    preservados = sum(1 for r in leitura.registros if r["data"] in manuais)
    pendentes = sum(1 for r in leitura.registros
                    if bool(r["entrada"]) != bool(r["saida"]))
    st.markdown(f"**Prévia de {escape(nome_arquivo)}**")
    st.write(
        f"Período: {formatar_data_br(leitura.periodo_de.isoformat())} a "
        f"{formatar_data_br(leitura.periodo_ate.isoformat())} · "
        f"{leitura.linhas} linha(s) · {pendentes} pendência(s)")
    contagem = Counter(r["tipo"] for r in leitura.registros)
    st.caption(" · ".join(f"{ponto_core.rotulo_tipo(tipo)}: {quantidade}"
                          for tipo, quantidade in sorted(contagem.items())))
    sobrescrever = st.checkbox(
        "Sobrescrever também os dias editados manualmente",
        key="ponto_sobrescrever")
    if preservados:
        if sobrescrever:
            st.warning(f"{preservados} dia(s) com lançamento manual serão "
                       "sobrescritos pelo conteúdo da planilha.")
        else:
            st.info(f"{preservados} dia(s) com lançamento manual serão "
                    "preservados.")
    if leitura.avisos:
        st.warning("\n".join(f"- {aviso}" for aviso in leitura.avisos))
    coluna_confirmar, coluna_cancelar = st.columns(2)
    if coluna_confirmar.button("Confirmar importação", type="primary",
                               key="ponto_confirmar_importacao"):
        conn = _conexao()
        try:
            banco.inicializar_banco(conn)
            banco.salvar_importacao_ponto(
                conn, st.session_state["usuario"]["login"], nome_arquivo,
                leitura.registros, leitura.periodo_de, leitura.periodo_ate,
                leitura.avisos, sobrescrever_manuais=sobrescrever, dono=dono)
        finally:
            conn.close()
        st.session_state["ponto_upload_nonce"] = st.session_state.get(
            "ponto_upload_nonce", 0) + 1
        st.session_state.pop("ponto_sobrescrever", None)
        _flash("Planilha importada.")
        st.rerun()
    if coluna_cancelar.button("Cancelar", key="ponto_cancelar_importacao"):
        st.session_state["ponto_upload_nonce"] = st.session_state.get(
            "ponto_upload_nonce", 0) + 1
        st.session_state.pop("ponto_sobrescrever", None)
        st.rerun()


def _rotulo_pessoa(login, nome=None):
    return f"{nome} ({login})" if nome and nome != login else login


def _dono_do_ponto(usuario):
    """Login dono do ponto exibido: o próprio, ou o escolhido pelo admin.

    09/11/2026: cada usuário alimenta e vê o próprio ponto; o admin vê todos
    e escolhe a pessoa no seletor.
    """
    proprio = usuario["login"]
    if not usuario.get("admin"):
        return proprio
    conn = _conexao()
    try:
        banco.inicializar_banco(conn)
        pessoas = [r for r in banco.listar_usuarios(conn)
                   if r["admin"] or r["acesso_ponto"]]
    finally:
        conn.close()
    logins = [r["login"] for r in pessoas]
    nomes = {r["login"]: r["nome"] for r in pessoas}
    if proprio not in logins:
        logins.insert(0, proprio)
        nomes[proprio] = proprio
    if st.session_state.get("ponto_pessoa") not in logins:
        st.session_state.pop("ponto_pessoa", None)
    indice = logins.index(proprio)
    return st.selectbox(
        "Pessoa", logins, index=indice, key="ponto_pessoa",
        format_func=lambda login: _rotulo_pessoa(login, nomes.get(login)))


def _lancar_periodo(mapa, anos, hoje, usuario, dono):
    """Lança vários dias de uma vez (ex.: o mês inteiro de férias)."""
    st.markdown("**Lançar um período**")
    st.caption("Marca vários dias de uma vez — por exemplo, o mês inteiro "
               "de férias.")
    primeiro = date(hoje.year, hoje.month, 1)
    ultimo = date(hoje.year, hoje.month,
                  calendar.monthrange(hoje.year, hoje.month)[1])
    de_periodo = _seletor_data("De", "ponto_periodo_de", primeiro, anos)
    ate_periodo = _seletor_data("Até", "ponto_periodo_ate", ultimo, anos)
    rotulo_periodo = st.selectbox(
        "Situação do período", ["Férias", "Feriado", "Atestado"],
        key="ponto_periodo_tipo")
    somente_uteis = st.checkbox(
        "Somente dias úteis (segunda a sexta)", value=True,
        key="ponto_periodo_uteis")
    substituir = st.checkbox(
        "Substituir os dias que já têm registro",
        key="ponto_periodo_substituir")
    if de_periodo is None or ate_periodo is None:
        return
    if de_periodo > ate_periodo:
        st.warning("A data inicial deve ser anterior ou igual à data final.")
        return
    dias_periodo = []
    cursor = de_periodo
    while cursor <= ate_periodo:
        if not somente_uteis or cursor.weekday() < 5:
            dias_periodo.append(cursor)
        cursor += timedelta(days=1)
    if not dias_periodo:
        st.info("Nenhum dia no intervalo com os filtros escolhidos.")
        return
    existentes = sum(1 for dia in dias_periodo if dia in mapa)
    texto = (f"{len(dias_periodo)} dia(s) de "
             f"{formatar_data_br(de_periodo.isoformat())} a "
             f"{formatar_data_br(ate_periodo.isoformat())} como "
             f"{rotulo_periodo}.")
    if existentes:
        if substituir:
            texto += (f" {existentes} dia(s) com registro serão "
                      "substituídos.")
        else:
            texto += f" {existentes} dia(s) com registro serão preservados."
    else:
        texto += " Nenhum deles tem registro ainda."
    st.caption(texto)
    if st.button("Lançar período", type="primary", key="ponto_lancar_periodo"):
        conn = _conexao()
        try:
            banco.inicializar_banco(conn)
            resultado = banco.salvar_periodo_manual(
                conn, dias_periodo, ROTULOS_PARA_TIPO[rotulo_periodo], None,
                usuario["login"], dono=dono, substituir=substituir)
        finally:
            conn.close()
        mensagem = (f"{resultado['criados']} dia(s) lançado(s) como "
                    f"{rotulo_periodo}.")
        if resultado["substituidos"]:
            mensagem += f" {resultado['substituidos']} substituído(s)."
        if resultado["preservados"]:
            mensagem += f" {resultado['preservados']} preservado(s)."
        _flash(mensagem)
        st.rerun()


usuario = st.session_state.get("usuario", {})
if not (usuario.get("admin") or usuario.get("acesso_ponto")):
    st.error("Acesso restrito ao Controle de Ponto.")
    st.stop()

st.markdown(f"### {icone('clock', 20, '#1C5A8A')} Controle de Ponto",
            unsafe_allow_html=True)
st.markdown(BOTOES_CSS, unsafe_allow_html=True)
_mostrar_flash()

dono = _dono_do_ponto(usuario)
if st.session_state.get("ponto_dono_anterior") != dono:
    # Trocar de pessoa não pode herdar data, horários, confirmação de
    # exclusão nem a planilha carregada na prévia da pessoa anterior.
    for chave in ("ponto_form_data_anterior", "ponto_form_tipo",
                  "ponto_form_entrada", "ponto_form_saida", "ponto_form_obs",
                  "ponto_excluir_confirmar", "ponto_sobrescrever",
                  "ponto_periodo"):
        st.session_state.pop(chave, None)
    st.session_state["ponto_upload_nonce"] = st.session_state.get(
        "ponto_upload_nonce", 0) + 1
    st.session_state["ponto_dono_anterior"] = dono

hoje = date.today()
conn = _conexao()
try:
    banco.inicializar_banco(conn)
    registros = banco.registros_ponto(conn, dono)
    uploads = banco.listar_uploads_ponto(conn, dono, limite=20)
finally:
    conn.close()
dias = ponto_core.calcular_dias(registros, hoje=hoje)

de = ate = None
chave_csv = "tudo"
mes_calendario = _mes_clave(hoje)
if registros:
    meses = sorted({_mes_clave(r["data"]) for r in registros}, reverse=True)
    opcoes = ["Tudo"] + [_mes_rotulo(mes) for mes in meses]
    padrao = _mes_padrao(registros, hoje)
    indice = 1 + meses.index(padrao) if padrao in meses else 0
    escolha = st.selectbox("Período", opcoes, index=indice, key="ponto_periodo")
    if escolha == "Tudo":
        mes_calendario = _mes_padrao(registros, hoje)
    else:
        mes_calendario = meses[opcoes.index(escolha) - 1]
        de, ate = _periodo_da_chave(mes_calendario)
        chave_csv = mes_calendario
    ultima = _ultima_atualizacao(registros, uploads[0] if uploads else None)
    if ultima:
        st.caption(f"Última atualização: {ultima}")
    totais = ponto_core.totais_periodo(dias, de, ate, hoje=hoje)
    c1, c2, c3, c4, c5 = st.columns(5)
    _kpi(c1, "Saldo acumulado", ponto_core.formatar_horas(totais["saldo"]),
         "desde a primeira data importada",
         "#15803D" if totais["saldo"] >= 0 else "#DC2626")
    _kpi(c2, "Horas no período", ponto_core.formatar_horas(totais["trabalhados"]),
         f"{totais['dias_trabalhados']} dias · jornada "
         f"{ponto_core.formatar_horas(totais['jornada'])}")
    _kpi(c3, "Atrasos", ponto_core.formatar_horas(totais["atraso"]), "informativo")
    _kpi(c4, "Faltas", str(totais["faltas"]), "dias no período")
    _kpi(c5, "Pendências", str(totais["pendencias"]), "batidas incompletas")
    _secao_graficos(dias, de, ate, hoje)
    ano_calendario, mes_calendario_num = map(int, mes_calendario.split("-"))
    st.markdown(CALENDARIO_CSS, unsafe_allow_html=True)
    st.markdown(_calendario_html(dias, ano_calendario, mes_calendario_num)
                + _legenda_calendario(), unsafe_allow_html=True)
else:
    st.info("Nenhum ponto registrado ainda. Lance o primeiro dia no "
            "formulário abaixo ou importe a planilha em "
            "**Importar nova planilha**.")

with st.expander("Lançar/editar ponto", expanded=not registros):
    mapa = {r["data"]: r for r in registros}
    anos = _anos_disponiveis(registros, hoje)
    data_escolhida = _seletor_data("Data", "ponto_form_data", hoje, anos)
    if data_escolhida is None:
        st.caption("O lançamento de um dia fica disponível quando a data "
                   "for válida.")
    else:
        if st.session_state.get("ponto_form_data_anterior") != data_escolhida:
            registro = mapa.get(data_escolhida) or {}
            st.session_state["ponto_form_tipo"] = TIPOS_PARA_ROTULO.get(
                registro.get("tipo", "trabalho"), "Trabalho")
            st.session_state["ponto_form_entrada"] = _hora_texto(
                registro.get("entrada"))
            st.session_state["ponto_form_saida"] = _hora_texto(
                registro.get("saida"))
            st.session_state["ponto_form_obs"] = (
                registro.get("observacao") or "")
            # Sem esta limpeza, um "Confirmo excluir" marcado na data anterior
            # continuaria valendo para a nova data selecionada.
            st.session_state.pop("ponto_excluir_confirmar", None)
            st.session_state["ponto_form_data_anterior"] = data_escolhida
        if uploads:
            periodo_de_importado = date.fromisoformat(uploads[0]["periodo_de"])
            periodo_ate_importado = date.fromisoformat(
                uploads[0]["periodo_ate"])
            if not (periodo_de_importado <= data_escolhida
                    <= periodo_ate_importado):
                st.warning("Esta data está fora do período da última planilha "
                           "importada. O lançamento é permitido.")
        # Fora do form: dentro dele os widgets só atualizam ao clicar em
        # Enviar, e o horário precisa desabilitar no mesmo instante em que a
        # situação muda.
        rotulo_tipo = st.selectbox(
            "Situação", list(ROTULOS_PARA_TIPO), key="ponto_form_tipo",
            help="Férias, Feriado e Atestado não usam horário de entrada/saída.")
        if rotulo_tipo != "Trabalho":
            st.caption("Horários indisponíveis nesta situação. "
                       "Para lançar entrada/saída, escolha **Trabalho**.")
        # Campo de texto em vez do seletor de 1.440 horários: o usuário digita
        # "08:00" direto (o combobox antigo abria uma lista enorme e travava
        # quem não sabia que dava para digitar).
        for chave_hora in ("ponto_form_entrada", "ponto_form_saida"):
            if not isinstance(st.session_state.get(chave_hora), str):
                st.session_state[chave_hora] = _hora_texto(
                    st.session_state.get(chave_hora))
        with st.form("ponto_manual"):
            entrada_txt = st.text_input(
                "Entrada", key="ponto_form_entrada", placeholder="HH:mm",
                max_chars=5, disabled=rotulo_tipo != "Trabalho",
                help="Digite no formato HH:mm, por exemplo 08:00.")
            saida_txt = st.text_input(
                "Saída", key="ponto_form_saida", placeholder="HH:mm",
                max_chars=5, disabled=rotulo_tipo != "Trabalho",
                help="Digite no formato HH:mm, por exemplo 17:00.")
            observacao = st.text_input("Observação", key="ponto_form_obs")
            salvar = st.form_submit_button("Salvar", type="primary")
        if salvar:
            tipo = ROTULOS_PARA_TIPO[rotulo_tipo]
            try:
                entrada = (_texto_para_hora(entrada_txt)
                           if tipo == "trabalho" else None)
                saida = (_texto_para_hora(saida_txt)
                         if tipo == "trabalho" else None)
            except ValueError:
                st.error("Hora inválida. Digite no formato HH:mm, "
                         "por exemplo 08:00.")
            else:
                if tipo == "trabalho" and entrada is None and saida is None:
                    st.error("Informe a entrada e/ou a saída do dia.")
                elif (tipo == "trabalho" and entrada is not None
                      and saida is not None and saida <= entrada):
                    st.error("A saída deve ser maior que a entrada.")
                else:
                    _salvar_manual(data_escolhida, tipo, entrada, saida,
                                   observacao, usuario["login"], dono)
        confirmar = st.checkbox("Confirmo excluir o dia selecionado",
                                key="ponto_excluir_confirmar",
                                disabled=data_escolhida not in mapa)
        if st.button("Excluir dia",
                     disabled=not confirmar or data_escolhida not in mapa):
            _excluir(data_escolhida, dono)
    st.divider()
    _lancar_periodo(mapa, anos, hoje, usuario, dono)

if registros:
    linhas = _linhas_tabela(dias, de, ate)
    if linhas:
        tabela = pd.DataFrame(linhas)
        st.dataframe(tabela, hide_index=True, width="stretch", height=420)
        st.download_button("Baixar CSV", data=_csv(tabela),
                           file_name=f"ponto-{chave_csv}.csv", mime="text/csv")
    else:
        st.info("Sem dias no período selecionado. Troque o mês no seletor.")

with st.expander("Importar nova planilha", expanded=not registros):
    st.caption("Envie o Controle de Ponto em .xlsx ou .xls (até 5 MB). "
               "O site não guarda a senha do arquivo: se ele estiver "
               "protegido, salve uma cópia sem senha no Excel e envie a cópia.")
    nonce = st.session_state.get("ponto_upload_nonce", 0)
    upload = st.file_uploader("Planilha de ponto", type=["xlsx", "xls"],
                              key=f"ponto_upload_{nonce}")
    if upload is not None:
        try:
            leitura = ponto_core.ler_planilha(upload.getvalue(), upload.name)
        except ponto_core.PontoError as erro:
            st.error(str(erro))
        else:
            _previa_importacao(leitura, registros, upload.name, dono)
    if uploads:
        st.markdown("**Envios recentes**")
        st.dataframe(pd.DataFrame([{
            "Enviado em": formatar_data_hora_br(u["enviado_em"]),
            "Usuário": u["usuario"],
            "Arquivo": u["nome_arquivo"],
            "Período": (f"{formatar_data_br(u['periodo_de'])} a "
                        f"{formatar_data_br(u['periodo_ate'])}"),
            "Linhas": u["linhas"],
        } for u in uploads]), hide_index=True, width="stretch")
    else:
        st.caption("Nenhum envio registrado.")

st.markdown(f'<div class="app-footer">{RODAPE_HTML}</div>', unsafe_allow_html=True)

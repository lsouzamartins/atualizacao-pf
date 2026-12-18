"""PAGINA: Quitacao no Fathos - painel de acompanhamento dos lotes do robo."""
import sqlite3
from pathlib import Path

import streamlit as st

from ui_comum import VERSAO, icone

CAMINHO_BD = "/opt/atualizacao-pf/dados/quitacao.db"

st.markdown(
    f"### {icone('scroll-text', 20, '#1C5A8A')} QUITACAO NO FATHOS",
    unsafe_allow_html=True,
)
st.caption("Acompanhe os lotes executados pelo robo no notebook do escritorio.")

if not Path(CAMINHO_BD).exists():
    st.info("Nenhum lote recebido ainda. Rode o robo com --painel para enviar os resultados.")
    st.markdown(f'<div class="app-footer">{VERSAO}</div>', unsafe_allow_html=True)
    st.stop()

conexao = sqlite3.connect(f"file:{CAMINHO_BD}?mode=ro", uri=True)
conexao.row_factory = sqlite3.Row
lotes = conexao.execute("SELECT * FROM lotes ORDER BY id DESC LIMIT 30").fetchall()

if not lotes:
    st.info("Nenhum lote recebido ainda. Rode o robo com --painel para enviar os resultados.")
else:
    for lote in lotes:
        guias = conexao.execute(
            "SELECT * FROM guias WHERE lote_id = ? ORDER BY id", (lote["id"],)
        ).fetchall()
        quitadas = sum(1 for g in guias if g["status"] == "quitada")
        ja_quitadas = sum(1 for g in guias if g["status"] == "ja_quitada")
        problemas = sum(
            1 for g in guias
            if g["status"] in ("divergencia", "paciente_divergente", "verificar", "nao_encontrada")
            or str(g["status"]).startswith("erro") or str(g["status"]).startswith("excecao")
        )
        rotulo = (
            f"Lote {lote['id']} - {Path(str(lote['arquivo'])).name} - "
            f"{lote['status']} ({len(guias)} guias)"
        )
        with st.expander(rotulo):
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Guias", len(guias))
            c2.metric("Quitadas", quitadas)
            c3.metric("Ja quitadas", ja_quitadas)
            c4.metric("Problemas", problemas)
            st.caption(
                f"Maquina: {lote['maquina'] or '-'} | Inicio: {lote['iniciado_em'] or '-'} | "
                f"Fim: {lote['finalizado_em'] or '-'} | Data de baixa: {lote['data_baixa'] or '-'}"
            )
            if lote["resumo"]:
                st.text(lote["resumo"])
            if guias:
                st.dataframe(
                    [
                        {
                            "Guia": g["guia"],
                            "Fatura": g["fatura"],
                            "Status": g["status"],
                            "Paciente": g["paciente"],
                            "Esperado": g["valor_esperado"],
                            "Pago": g["valor_pago"],
                            "Debito no Fathos": g["total_debito"],
                        }
                        for g in guias
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
            caminho_dacm = lote["dacm_caminho"]
            if caminho_dacm and Path(caminho_dacm).is_file():
                st.download_button(
                    "Baixar DACM atualizado",
                    data=Path(caminho_dacm).read_bytes(),
                    file_name=Path(caminho_dacm).name,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    key=f"dacm_{lote['id']}",
                )

conexao.close()
st.markdown(f'<div class="app-footer">{VERSAO}</div>', unsafe_allow_html=True)

"""PÁGINA: COMO FUNCIONA — guia do portal e das plataformas NexFlow."""
import streamlit as st

from ui_comum import RODAPE_HTML, VERSAO

st.markdown("### Como funciona o portal NexFlow")
st.caption("Guia rápido das plataformas e do que cada uma faz")

st.info(
    "**Resumo:** o portal reúne as plataformas em um só lugar. Cada cartão abre "
    "o sistema correspondente, com login e permissão próprios; dentro de cada "
    "plataforma há também um botão **Como funciona** com o passo a passo."
)

st.markdown("""
#### 1. Portal (Início)
O **Início** mostra somente os cartões das plataformas liberadas para o seu
usuário. O administrador marca as permissões em **Administração → Acessos das
plataformas**. Se nenhuma estiver marcada, aparece a página **Sem acesso**.
A aba **Privacidade** traz o aviso de tratamento de dados (LGPD).

#### 2. Atualização da Posição Financeira (PF)
- **Processamento:** envia os relatórios **WPD-26** e **Não_Identificado**,
  executa as fases da atualização e gera a base do dia. A opção *Atualizar
  também a Plataforma de Cobrança* importa os mesmos relatórios para a Cobrança.
- **Resumo do dia:** valores diários por convênio.
- **Histórico:** consulta dos resumos diários já salvos.

#### 3. Controle de Ponto
- **Ponto:** calendário, saldo, atrasos e pendências.
- **Lançar/editar ponto:** escolha a data, a **Situação** e digite a entrada e a
  saída no formato **HH:mm** (ex.: `08:00`). Os horários valem apenas para a
  situação **Trabalho**; Férias, Feriado e Atestado não usam horário.
- **Importar nova planilha:** envia o arquivo de ponto em `.xlsx` ou `.xls`.

#### 4. Quitação no Fathos
Painel do robô de quitação: acompanha os lotes, o andamento e permite baixar o
DACM atualizado. Visível para administradores.

#### 5. Outras plataformas
Cada uma abre em sua própria tela e tem o botão **Como funciona** no topo:
- **DACM × FATURAMENTO** — cruza o demonstrativo do convênio com o Faturamento.
- **Conciliador de Convênios** — concilia DACM × BAIXAS por convênio.
- **Recursos de Glosa** — fila de glosas e demonstrativos da Amil.
- **Cobrança** — cobrança dos convênios a partir dos relatórios do WPD.
- **Contratos** — busca nos contratos dos convênios.
- **Auditoria pré-envio** — confere o XML da Amil e da Porto Saúde antes do envio (na Porto, o lote também pode ser transmitido pelo webservice TISS).
- **Painel de Gestão** — atendimentos do hospital: visão executiva, fluxo e operação e visão do diretor.

#### 6. Ajuda e privacidade
- **Como funciona** (esta página): visão geral do portal.
- **Privacidade:** aviso completo de tratamento de dados pessoais e de saúde,
  conforme a LGPD (Lei nº 13.709/2018).
""")

st.markdown(f'<div class="app-footer">{RODAPE_HTML}</div>', unsafe_allow_html=True)

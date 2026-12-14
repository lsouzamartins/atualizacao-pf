"""PÁGINA: PRIVACIDADE E LGPD — aviso de tratamento de dados pessoais.

Cobre todas as plataformas do NexFlow. O texto é um aviso operacional e
deve ser validado pelo jurídico/Encarregado de Dados (DPO) da instituição
controladora antes de qualquer divulgação externa.
"""
import streamlit as st

from ui_comum import RODAPE_HTML, VERSAO

ATUALIZADO = "09/12/2026"
VERSAO_AVISO = "1.0"

st.markdown("### Privacidade e Proteção de Dados (LGPD)")
st.caption(
    f"Aviso de tratamento de dados pessoais · Lei nº 13.709/2018 (LGPD) · "
    f"Versão {VERSAO_AVISO} · Atualizado em {ATUALIZADO}"
)

st.info(
    "**Resumo:** tratamos apenas os dados necessários ao faturamento, à "
    "conferência de glosas, à gestão de contratos, à cobrança e ao controle "
    "de acesso. O acesso é individual e por permissão, a conexão é "
    "criptografada e os dados de pacientes não são vendidos nem usados para "
    "marketing."
)

st.markdown("""
#### 1. A quem este aviso se aplica
Este aviso vale para todas as plataformas do NexFlow: Portal, Posição
Financeira (PF), Contratos, Auditoria pré-envio, DACM × Faturamento,
Conciliador de Convênios, Recursos de Glosa, Cobrança e Controle de Ponto.

#### 2. Quem é responsável pelos dados
A instituição de saúde que utiliza estas plataformas (a seguir, **Instituição**)
é a **controladora** dos dados pessoais: é ela que define as finalidades e os
critérios do tratamento. O NexFlow é a plataforma tecnológica por meio da qual
o tratamento é realizado; a equipe técnica responsável atua como **operadora**,
seguindo as instruções da Instituição e as obrigações de segurança e
confidencialidade da LGPD.

#### 3. Quais dados são tratados
- **Usuários do sistema:** nome, login, foto, eventual e-mail, credenciais
  (senha guardada apenas como hash) e registros de acesso.
- **Faturamento e glosas:** dados de pacientes necessários à conferência e ao
  envio de guias — nome, número de guia, convênio, procedimentos, códigos
  TUSS/TISS, datas, valores, glosas e recursos.
- **Contratos:** partes, vigência, valores e documentos dos contratos com
  operadoras e prestadores.
- **Financeiro e cobrança:** remessas, depósitos, baixas, valores em aberto e
  posição financeira por convênio.

#### 4. Para que os dados são usados
- Conferir, auditar e enviar guias ao convênio; acompanhar e recorrer de glosas.
- Conciliar pagamentos, apurar a posição financeira e apoiar a cobrança.
- Organizar e pesquisar contratos e seus documentos.
- Controlar o acesso às plataformas e proteger o ambiente contra uso indevido.
- Cumprir obrigações legais, fiscais e regulatórias aplicáveis ao hospital.

As bases legais variam conforme o caso concreto e incluem, entre outras, a
execução de contrato ou de procedimentos preliminares (art. 7º, V), o
cumprimento de obrigação legal ou regulatória (art. 7º, II), a tutela da saúde
(art. 11, II, "f") e o legítimo interesse para segurança e prevenção a fraudes
(art. 7º, IX), quando aplicável. **Dados de saúde são dados pessoais sensíveis**
(art. 5º, II) e recebem proteção reforçada pela LGPD.

#### 5. Com quem os dados podem ser compartilhados
- **Operadoras de saúde e demais convênios**, para faturamento, conferência e
  recurso de glosa.
- **Prestadores de tecnologia e hospedagem**, que atuam como operadores e
  seguem instruções de segurança e confidencialidade.
- **Bases de referência de preços** (por exemplo, Brasíndice), apenas para
  consulta de tabelas de procedimentos e materiais, sem envio de dados de
  pacientes.
- **Autoridades públicas**, quando houver obrigação legal ou ordem válida.

Os dados pessoais **não são vendidos, alugados ou cedidos** para marketing ou
para finalidades alheias às descritas neste aviso.

#### 6. Como os dados são protegidos
- Conexão criptografada por HTTPS entre o navegador e as plataformas.
- Login individual. No portal, a senha é guardada como hash bcrypt, há bloqueio
  temporário após tentativas erradas e a sessão tem prazo de validade; o token
  do "Lembrar de mim" fica no banco apenas como hash.
- Permissões por plataforma: cada usuário vê somente o que lhe foi liberado, e
  a administração é restrita aos administradores.
- Acesso ao servidor e aos bancos restrito à equipe técnica; a pasta de rede do
  hospital é consultada em modo somente leitura.
- Rotinas de backup e registro de execução para recuperação e rastreabilidade.

Nenhum sistema é totalmente imune a falhas. Incidentes de segurança confirmados
são tratados e comunicados na forma da LGPD e das normas aplicáveis.

#### 7. Por quanto tempo os dados ficam guardados
Os dados são mantidos pelo tempo necessário às finalidades acima e pelos prazos
legais, fiscais, regulatórios, contratuais e de prestação de contas. Depois
disso, são eliminados ou anonimizados, salvo quando a lei exigir ou autorizar a
guarda por prazo maior.

#### 8. Direitos do titular
A LGPD garante ao titular, entre outros direitos (art. 18): confirmação da
existência de tratamento, acesso aos dados, correção de dados incompletos ou
desatualizados, anonimização, bloqueio ou eliminação de dados desnecessários ou
tratados em desconformidade, portabilidade, informação sobre compartilhamentos,
revogação do consentimento (quando essa for a base legal) e oposição a
tratamentos realizados sem consentimento, nos casos previstos em lei.

Para exercer esses direitos, o titular deve procurar o **Encarregado de Dados
(DPO) da Instituição**, pelos canais oficiais do hospital. O NexFlow encaminha
à Instituição as solicitações que receber e apoia o atendimento. Usuários das
plataformas também podem falar com o administrador do sistema para corrigir
seus dados cadastrais.

#### 9. Cookies e sessão
As plataformas usam apenas cookies essenciais de sessão — por exemplo,
`pf_sessao` no portal e `aud_sessao` na Auditoria pré-envio. A opção
**Lembrar de mim** mantém a sessão do portal por até 7 dias; a confirmação de
senha da Auditoria dura 8 horas. Não usamos cookies de publicidade ou de
rastreamento de comportamento.

#### 10. Alterações deste aviso
Este aviso pode ser atualizado para refletir mudanças nas plataformas ou na
legislação. A data e a versão no topo indicam a última revisão; mudanças
relevantes serão comunicadas no portal.

#### 11. Legislação aplicável
Lei nº 13.709/2018 (LGPD), regulamentos da Autoridade Nacional de Proteção de
Dados (ANPD) e demais normas aplicáveis ao setor de saúde.
""")

st.divider()
st.caption(
    "Dúvidas sobre este aviso ou sobre o tratamento de dados pessoais devem ser "
    "dirigidas ao Encarregado de Dados (DPO) da Instituição."
)

st.markdown(f'<div class="app-footer">{RODAPE_HTML}</div>', unsafe_allow_html=True)

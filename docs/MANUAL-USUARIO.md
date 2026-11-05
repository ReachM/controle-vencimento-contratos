# Manual do usuário

**Controle de Vencimentos de Contratos — SEPLAN-TO.** Desenvolvido por Moisés de Castro — SEPLAN-TO.

O cadastro é manual: cada processo do SGD é informado uma vez, e o sistema acompanha vencimentos e pagamentos e
avisa quando é hora de providenciar um termo aditivo.

## 1. Entrar no sistema

- **Primeira vez:** na tela de login, clique em **Solicitar cadastro** e preencha seus dados, com o e-mail
  `@seplan.to.gov.br`. Você só consegue entrar depois que um administrador autorizar.
- **Entrar:** informe usuário e senha. Marque **Manter conectado** apenas no seu computador. Depois de 5 senhas
  erradas, o login fica bloqueado por 15 minutos.
- **Esqueceu a senha:** procure um administrador. A senha que ele definir precisará ser trocada no seu próximo acesso.
- **Trocar a senha:** **Configurações > Alterar minha senha**. Mínimo de 8 caracteres.

## 2. Cadastrar um processo

Em **Processos**, clique em **+ Novo processo** e preencha os dados do SGD.

- **Parcela mensal e dia do pagamento:** são eles que geram as parcelas e o extrato. Se o mês tiver menos dias, vale o
  último dia do mês.
- **Valor já pago antes do cadastro:** informe o que foi pago antes de o processo entrar no sistema.
- **Gestor do contrato:** escolha o usuário. Se a pessoa não tiver conta, digite só o nome; nesse caso, os avisos por
  e-mail vão para quem cadastrou.
- **Lembretes automáticos:** deixe marcado para receber avisos 120, 90, 60 e 30 dias antes do vencimento.

**Quem pode editar:** todos consultam todos os processos. Editam o gestor, quem cadastrou, os administradores e as
pessoas autorizadas em **Quem pode editar > Gerenciar**, na descrição do contrato.

Os valores em R$ só aparecem ao abrir o contrato. O Painel, a lista, o calendário e os lembretes mostram apenas datas,
quantidades e porcentagens.

## 3. Registrar um termo aditivo

Abra o processo e clique em **+ Registrar aditivo**.

- **Prazo:** informe a nova data de vencimento. A vigência é atualizada, e a data anterior fica guardada.
- **Valor:** informe o valor acrescido, que soma no valor total do contrato. Só este tipo conta para o limite de
  25% (art. 125 da Lei 14.133/2021).
- **Prazo e valor:** faz as duas coisas.

Deixe marcada a opção de recriar os lembretes para que eles acompanhem a nova vigência. Só um administrador exclui
aditivos; excluir um aditivo de prazo restaura a data anterior, começando sempre pelo mais recente.

## 4. Registrar um pagamento

No processo, em **Valor do contrato e pagamentos**, clique em **✔ Registrar** na parcela (ou em **✔ Pago** no Painel).

Confira o valor sugerido, informe a data e o documento (OB, NL ou NE). A janela mostra o valor devedor antes e depois,
e cada parcela paga é subtraída dele. Por exemplo, em um contrato de R$ 2.000.000,00 com parcela de R$ 250.000,00:
R$ 1.750.000,00 depois da 1ª, R$ 1.500.000,00 depois da 2ª, e assim por diante.

**Ordem bancária (OB):** anexe o comprovante (**PDF, JPG ou PNG, até 20 MB**) já na janela do pagamento ou depois, em
**📎 Anexar OB** na linha da parcela. Quem pode ver o processo clica em **📄 Abrir OB**. Anexou o arquivo errado? Use
**Trocar OB**; o arquivo anterior é apagado.

Registrou errado? Clique em **Desfazer** na linha da parcela. A OB anexada a ela também é apagada.

**Avisos do extrato:**

- **Atrasada:** venceu e não foi registrada. Parcelas anteriores à data de cadastro não contam como atraso.
- **"O valor devedor não cobre as parcelas restantes":** avalie um termo aditivo de valor.

## 5. Anexar a publicação do Diário Oficial

No processo, clique em **📎 Anexar publicação** (ou em **📎 Anexar** na linha do aditivo). Indique a que ela se
refere, o tipo, a edição, a data e a página, e anexe o arquivo **PDF, JPG ou PNG, até 20 MB**, e/ou o link.

O sistema avisa quais documentos faltam: "Extrato do contrato não anexado" e "Sem publicação no Diário Oficial
anexada". Esses avisos não colocam o processo na lista de atenção.

## 6. Lembretes

A aba **Lembretes** lista pendentes, atrasados, concluídos e todos. O número vermelho na aba indica os de hoje e os
atrasados.

- **Novo lembrete:** clique em **+ Novo lembrete**, escolha o processo, o texto (há sugestões) e a data (há atalhos de
  +7, +15 e +30 dias).
- **Concluir:** marque a caixa ao lado do lembrete.
- **Editar ou excluir:** abra o processo e use os botões na lista de lembretes.
- **↺ Automáticos** (na descrição do contrato): recria os lembretes automáticos conforme o vencimento atual.

## 7. Onde acompanhar

- **Painel:** avisos do dia, indicadores, processos que precisam de atenção, pagamentos, lembretes e vencimentos dos
  próximos 12 meses. Clique em um indicador para ver os processos correspondentes.
- **Processos:** busca, filtros e ordenação. Clique em uma linha para abrir a descrição do contrato.
- **Calendário:** vencimentos em vermelho, lembretes em azul e pagamentos em verde (riscados quando concluídos).
- **Configurações:** sua conta, prazos de alerta e exportação em Excel ou CSV. Administradores também autorizam
  cadastros, gerenciam usuários, importam planilhas e consultam a auditoria.

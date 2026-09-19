# Playbook Operacional — Conciliação Bancária

Guia passo a passo para o operador financeiro rodar uma conciliação real, do
recebimento dos arquivos até a exportação do relatório final. Vale para as
duas versões da ferramenta:

- **Standalone** (`conciliacao.html`) — duplo-clique, sem servidor.
- **Servidor** (FastAPI) — `python -m uvicorn reconciliation.api.app:app`.

O fluxo operacional é idêntico nas duas.

---

## Visão geral do fluxo

```
0. Preparar arquivos  →  1. Importar  →  2. Revisar automático
        →  3. Resolver pendências (split-screen)  →  4. Avaliar sugestões
        →  5. Baixar tarifas/despesas  →  6. Conferir âncora de saldo
        →  7. Exportar e arquivar
```

Meta de cada conciliação: **zerar as pendências** (banco e ERP) e fechar com o
**saldo final do OFX** batendo, deixando cada lançamento com um status
auditável.

---

## Fase 0 — Preparar os arquivos (pré-requisitos)

A qualidade da conciliação automática depende diretamente da qualidade dos
arquivos. Antes de importar, garanta:

### Extrato bancário (.OFX) — obrigatório
- [ ] Exportar do internet banking **no formato OFX** (não PDF/print).
- [ ] Cobrir exatamente o **período que será conciliado** (ex.: mês fechado).
- [ ] O arquivo precisa conter o **saldo final** (`<LEDGERBAL>`) — é a âncora de
      auditoria. Se o banco não exportar saldo, a importação falha de propósito.

### Contas a Pagar e a Receber (.CSV ou .XLSX) — opcionais, mas recomendados
- [ ] Exportar do ERP **o mesmo período** do extrato (idealmente com alguns dias
      de folga no fim, por causa da compensação).
- [ ] Usar a data de **pagamento/recebimento (baixa)**, não a de emissão — é ela
      que bate com a data do banco.
- [ ] Ter, no mínimo, uma coluna de **data** e uma de **valor**.

**A ferramenta reconhece as colunas automaticamente pelo nome do cabeçalho.**
Use nomes próximos a estes (não precisa ser exato, e acento/maiúscula não
importam):

| Campo | Nomes de coluna reconhecidos (exemplos) |
| :--- | :--- |
| **Data** (obrigatória) | `Data Pagamento`, `Data Recebimento`, `Data Compensação`, `Data Baixa`, `Data Liquidação`, `Data Vencimento`, `Data` |
| **Valor** (obrigatório) | `Valor Pago`, `Valor Recebido`, `Valor Líquido`, `Valor Título`, `Valor` |
| Documento | `Número do Documento`, `Documento`, `Título`, `NSU`, `ID` |
| Histórico | `Histórico`, `Descrição`, `Observação` |
| Fornecedor/Cliente | `Fornecedor`, `Cliente`, `Favorecido`, `Sacado`, `Pagador`, `Razão Social`, `Nome` |
| CNPJ/CPF | `CNPJ`, `CPF`, `CNPJ/CPF` |

> **Sinal do valor é automático:** você não precisa colocar sinal negativo. O
> arquivo de **Contas a Pagar** vira negativo e o de **Contas a Receber** vira
> positivo, alinhando com débito/crédito do banco.

**Formatos aceitos sem precisar converter:**
- Datas: `31/01/2024`, `2024-01-31`, `31-01-2024`, e datas nativas do Excel.
- Valores: formato brasileiro (`1.234,56`) e americano (`1234.56`), com ou sem `R$`.

### 💡 Como aumentar o % de baixa automática
O motor casa melhor quando consegue **cruzar uma referência**. Ordem de impacto:
1. **Valor + data iguais** já resolvem a maioria (Tier 1/2) — priorize datas de baixa corretas.
2. Se o **memo do extrato** trouxer o número do documento / NSU / CNPJ, o motor
   casa com 100% de confiança (Tier 1). Isso costuma vir do banco; quando vier,
   aproveite.

---

## Fase 1 — Importar

1. Abra a ferramenta (duplo-clique no `conciliacao.html` **ou** a URL do servidor).
2. No topo, preencha o **nome do operador** (fica registrado no log de auditoria).
3. Selecione os arquivos nos três campos:
   - **Extrato Bancário (.OFX)** — obrigatório.
   - **Contas a Pagar** — opcional.
   - **Contas a Receber** — opcional.
4. Clique em **Conciliar**.

O motor roda na hora e leva você ao painel. Se algum arquivo tiver problema, uma
mensagem vermelha explica o quê (ver [Troubleshooting](#troubleshooting)).

---

## Fase 2 — Revisar a conciliação automática

No painel de topo, confira:

- **% Conciliado automático** — quanto o motor já baixou sozinho.
- **Pendente Banco vs Pendente ERP** — o que sobrou dos dois lados.
- **Faixa de âncoras** — saldo inicial (derivado) e saldo final (OFX). *Não muda.*

Abra a aba **Conciliados** e dê uma passada de olho nos matches automáticos.
Cada um mostra a regra que o gerou:

| Badge | Regra | Significa |
| :--- | :--- | :--- |
| **Tier 1 · Exact Match** | Valor + data idênticos **e** referência (doc/NSU/CNPJ) achada no memo | Match mais forte, 100% de confiança |
| **Tier 2 · Temporal Match** | Valor idêntico, data até 3 dias úteis de diferença | Compensação normal, baixa automática |

> Confiou no automático? Siga para as pendências. Achou algum match automático
> errado? Veja [Como desfazer](#desfazer).

---

## Fase 3 — Resolver pendências (tela dividida)

Aba **Pendências**. À esquerda, os lançamentos do **banco** sem correspondente;
à direita, os **títulos do ERP** sem correspondente. Este é o coração do trabalho.

**Para conciliar manualmente:**
1. Clique em **1 lançamento do banco** (esquerda) — ele fica destacado.
2. Clique em **1 ou mais títulos do ERP** (direita) — pode marcar vários (ex.: um
   depósito que quita 3 boletos).
3. A barra inferior mostra **Banco x ERP** e avisa se os valores batem ou qual a
   diferença.
4. Clique em **Confirmar Match**.

**Dicas:**
- Use o campo **Filtrar…** de cada lado para achar por valor ou nome
  (ex.: digite `780` ou `gamma`).
- A ferramenta **permite conciliar com diferença de valor** (ex.: recebimento com
  tarifa embutida). A diferença é registrada no relatório e no log — use com
  critério.
- Um lançamento já conciliado sai da fila automaticamente; ele não pode ser
  reusado sem antes desfazer.

---

## Fase 4 — Avaliar sugestões (Tier 3 e 4)

Aba **Sugestões**. Aqui ficam os casos que o motor **não baixou sozinho**, mas
achou um forte candidato. Cada sugestão traz o motivo e o % de confiança.

| Badge | Regra | Quando aparece |
| :--- | :--- | :--- |
| **Tier 3 · Fuzzy** | Valor com diferença ≤ R$ 0,05 **e** nome/histórico parecido (≥ 80%) | Pequena divergência de centavos + texto semelhante |
| **Tier 4 · Combinatorial** | 1 lançamento do banco = **soma** de N títulos do ERP (até 5 dias úteis) | Lote de cartão/Pix, repasse de várias parcelas |

Para cada uma:
- **Confirmar** — se você validou que é o mesmo lançamento.
- **Rejeitar** — se não for; os itens voltam para a fila de pendências.

> Sugestão **nunca** baixa sozinha. A decisão é sempre do operador — é o que
> mantém a conciliação determinística e auditável.

---

## Fase 5 — Baixar tarifas e despesas bancárias

Débitos do extrato que **não têm título no ERP** (tarifa de manutenção, IOF,
juros, tarifa de Pix/TED, impostos) não devem virar título — baixe direto como
despesa:

1. Na fila do **banco** (Pendências), passe o mouse na linha e clique em **Tarifa**.
2. Escolha a **categoria** (Tarifas Bancárias, IOF, Juros/Encargos, etc.).
3. (Opcional) escreva uma observação.
4. Clique em **Baixar despesa**.

O lançamento sai das pendências com status **Tarifa Bancária** e entra no log.

---

## Fase 6 — Conferir o fechamento (âncora de saldo)

Antes de exportar, valide o fechamento:

- [ ] **Pendente Banco = 0** (todos os lançamentos do extrato têm um destino:
      conciliado ou baixado como despesa).
- [ ] **Pendente ERP** analisado — títulos que sobraram são, de fato, aqueles que
      ainda **não passaram pelo banco** (ex.: pagamento agendado que não
      compensou no período). Isso é esperado; documente.
- [ ] A **faixa de âncoras** confere com o extrato oficial do banco (o **saldo
      final** exibido é o que veio do OFX, intocado).

> Regra de ouro: **todo lançamento do extrato precisa de um destino.** Nenhum
> lançamento do banco deve ficar “pendente” no fechamento — ou concilia com um
> título, ou é baixado como despesa.

---

## Fase 7 — Exportar e arquivar

1. Clique em **Exportar Excel** (recomendado) ou **Exportar CSV**.
2. O relatório sai com o status de cada linha:
   - `Conciliado Automatico`
   - `Conciliado Manual`
   - `Tarifa Bancaria`
   - `Sugestao Pendente`
   - `Pendente Banco`
   - `Pendente ERP`
3. No Excel, há **3 abas**: **Conciliação** (linha a linha), **Resumo**
   (métricas) e **Auditoria** (quem fez o quê, quando).
4. Arquive o relatório junto com o OFX e as planilhas de origem do período.

---

## Checklist rápido (imprimível)

**Antes de importar**
- [ ] OFX do período, com saldo final
- [ ] Planilhas do ERP com data de baixa e valor
- [ ] Mesmo período nos três arquivos

**Durante**
- [ ] Revisei os matches automáticos
- [ ] Resolvi todas as pendências do banco
- [ ] Avaliei todas as sugestões (confirmei ou rejeitei)
- [ ] Baixei tarifas/impostos como despesa
- [ ] Nome do operador preenchido

**Antes de fechar**
- [ ] Pendente Banco = 0
- [ ] Pendências do ERP justificadas
- [ ] Saldo final bate com o extrato oficial
- [ ] Exportei o relatório e arquivei

---

## <a name="troubleshooting"></a>Troubleshooting

| Sintoma | Causa provável | O que fazer |
| :--- | :--- | :--- |
| “Arquivo OFX sem `<LEDGERBAL>`” | Banco não exportou o saldo | Reexporte o OFX marcando saldo, ou peça outro formato ao banco |
| Abriu o modal “Mapear colunas” | Cabeçalho de data/valor com nome fora do padrão | Aponte, nos seletores, qual coluna é a **Data** e qual é o **Valor** (os demais são opcionais) e confirme — não precisa renomear a planilha |
| “Formato de data não reconhecido” | Data como texto estranho na planilha | Padronize para `dd/mm/aaaa` ou data real do Excel |
| % automático muito baixo | Datas de emissão em vez de baixa; valores divergentes | Use a data de pagamento/recebimento; confira arredondamentos |
| Recebimento de cartão não casa | Banco deposita o lote líquido; ERP tem as parcelas | Deixe o **Tier 4** sugerir, ou faça match manual 1→N |
| Diferença de centavos | Tarifa/juros embutidos | Confirme a **sugestão Tier 3** ou faça match manual aceitando a diferença |
| Standalone: XLSX só leu parte | Dados fora da **1ª aba** da planilha | Deixe os dados na primeira aba, ou salve como CSV |
| Standalone: fontes “diferentes” offline | Sem internet para o Google Fonts | Cosmético; a ferramenta funciona igual com a fonte do sistema |

---

## <a name="desfazer"></a>Desfazer ações

- **Tarifa baixada por engano:** aba **Conciliados** → botão **Desfazer** na linha
  da tarifa. O lançamento volta para as pendências.
- **Sugestão confirmada/match manual errado:** reimporte os arquivos e refaça a
  conciliação (a versão atual não reabre um match manual individual — está no
  [roadmap](ROADMAP_TECNICO.md)).
- **Recomeçar do zero:** botão **Nova** na barra de abas.

---

## Boas práticas

- **Um período por conciliação** (ex.: fechar mês a mês) — facilita a compensação
  e o arquivamento.
- **Preencha sempre o operador** — sem isso o log perde valor de auditoria.
- **Não force matches** com diferença grande de valor só para “zerar a tela”:
  investigue a divergência.
- **Guarde os 3 arquivos de origem** junto com o relatório exportado; o OFX é a
  prova do saldo.
- **Padronize a exportação do ERP** com os clientes (mesmo layout de colunas
  sempre) — o ganho de automação é enorme ao longo do tempo.

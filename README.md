# Conciliação Bancária (OFX x ERP)

Ferramenta determinística para cruzar extrato bancário (OFX) com relatórios
de Contas a Pagar e Contas a Receber exportados do ERP.

## Documentação

- 📗 **[Playbook Operacional](docs/PLAYBOOK_OPERACIONAL.md)** — passo a passo para
  o operador rodar uma conciliação real, com checklist e troubleshooting.
- 🛠️ **[Roadmap Técnico](docs/ROADMAP_TECNICO.md)** — plano de evolução para
  produção (persistência, motor, deploy, integrações, segurança).

## Estrutura do projeto

```
reconciliation/
├── __init__.py
├── models.py             # BankTransaction, OFXStatement, ERPEntry, MatchResult, MatchingResult
├── normalization.py      # normalização de texto, data e valores; to_cents, business_days_between
├── audit.py              # log auditável append-only (quem, quando, tipo de match)
├── session.py            # ReconciliationSession: orquestra ingestão + engine + ações manuais
├── parsers/
│   ├── ofx_parser.py     # parser de extrato OFX (SGML/XML)
│   └── erp_parser.py     # parser de planilhas de ERP (CSV/XLSX)
├── matching/
│   └── engine.py         # motor de matching em 4 camadas (Tier 1 a 4)
├── export/
│   └── report.py         # relatório consolidado (Excel/CSV) + trilha de auditoria
└── api/
    ├── app.py            # backend FastAPI
    └── static/           # frontend HTML/CSS/JS (estilo Consulting Now)
        ├── index.html
        ├── styles.css
        └── app.js

tests/
├── test_ofx_parser.py
├── test_erp_parser.py
├── test_matching_engine.py
├── test_session.py
├── test_export.py
└── test_api.py

sample_data/               # arquivos de exemplo usados nos testes
├── extrato_exemplo.ofx
├── contas_pagar_exemplo.csv
└── contas_receber_exemplo.csv
```

## Instalação

```bash
pip install -r requirements.txt
```

## Modo rápido de teste — abrir o HTML direto (sem servidor)

Para testar sem instalar nada, dê **duplo-clique em `conciliacao.html`**. É um
arquivo único e autossuficiente que roda 100% no navegador (parsing, motor
Tier 1-4, ações manuais, baixa de tarifa e exportação) e guarda a sessão
no `localStorage` — igual ao Gerador de DRE.

- Importa **OFX**, **CSV** e **XLSX**.
- Exporta **CSV** e **Excel** (workbook com abas Conciliação / Resumo / Auditoria).
- Não precisa de rede: a biblioteca de planilhas (SheetJS/xlsx 0.18.5, Apache-2.0)
  está embutida no próprio arquivo, então import/export de Excel funciona offline.

## Interface web (FastAPI + HTML/CSS/JS)

```bash
python -m uvicorn reconciliation.api.app:app --reload
```

Abra <http://127.0.0.1:8000> no navegador. A tela inicial pede os 3 arquivos
(OFX obrigatório; Contas a Pagar e a Receber opcionais). Ao clicar em
**Conciliar**, o motor roda automaticamente e o dashboard mostra:

- **Faixa de âncoras**: saldo inicial (derivado) e saldo final do OFX (inalterável).
- **KPIs**: total de transações, % conciliado automático/total, valor pendente banco vs ERP.
- **Pendências (split-screen)**: extrato do banco à esquerda, títulos do ERP à direita.
  Selecione 1 do banco + N do ERP e clique em **Confirmar Match** para conciliar
  manualmente; ou **Tarifa** numa linha do banco para baixá-la como despesa.
- **Sugestões**: Tier 3/4 aguardando **Confirmar** ou **Rejeitar**.
- **Conciliados** e **Auditoria** (trilha de quem/quando/tipo).
- **Exportar Excel/CSV**: relatório consolidado com status por linha.

> O estado fica em memória no processo do servidor (ferramenta local de uso
> individual) — reiniciar o servidor limpa a sessão.

## Rodando os testes

```bash
python -m pytest tests/ -v
```

## Uso dos parsers (exemplo)

```python
from reconciliation.parsers.ofx_parser import parse_ofx
from reconciliation.parsers.erp_parser import parse_erp_file

extrato = parse_ofx("extrato.ofx")
pagar = parse_erp_file("contas_a_pagar.xlsx", kind="PAGAR")
receber = parse_erp_file("contas_a_receber.csv", kind="RECEBER")
```

- `extrato.closing_balance` / `extrato.closing_balance_date`: saldo final do
  OFX (`<LEDGERBAL>`), tratado como âncora inalterável de auditoria.
- `extrato.opening_balance`: derivado (`closing_balance - soma das transações`),
  já que o OFX padrão não traz saldo de abertura explícito.
- `pagar`/`receber`: valores sempre com o sinal forçado pela convenção contábil
  (Contas a Pagar negativo, Contas a Receber positivo), independente do sinal
  original na planilha do ERP.

## Motor de matching (exemplo)

```python
from reconciliation.matching.engine import run_matching_engine

resultado = run_matching_engine(extrato.transactions, pagar + receber)

for match in resultado.matches:
    print(match.tier, match.rule_name, match.status, match.confidence, match.reason)

print("Sem match no banco:", len(resultado.unmatched_bank))
print("Sem match no ERP:", len(resultado.unmatched_erp))
```

Camadas, em ordem de execução (cada uma só enxerga o que sobrou da anterior):

| Tier | Regra | Critério | Ação |
| :--- | :--- | :--- | :--- |
| 1 | Exact Match | Valor + data idênticos + referência (doc/NSU/CNPJ) no memo | `AUTO` (confiança 1.0) |
| 2 | Temporal Match | Valor idêntico, data a até 5 dias úteis (considera feriados bancários nacionais) | `AUTO` (≤3 dias úteis) ou `SUGGESTED` (4-5) |
| 3 | Fuzzy Reference Match | Valor ±R$0,05 + similaridade textual (rapidfuzz) ≥ 80% | sempre `SUGGESTED` |
| 4 | Combinatorial Match | 1 lançamento do banco = soma exata de N títulos do ERP (subset sum) | sempre `SUGGESTED` |

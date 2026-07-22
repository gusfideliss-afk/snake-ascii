# Conciliação Bancária (OFX x ERP)

Ferramenta determinística para cruzar extrato bancário (OFX) com relatórios
de Contas a Pagar e Contas a Receber exportados do ERP.

## Estrutura do projeto

```
reconciliation/
├── __init__.py
├── models.py            # BankTransaction, OFXStatement, ERPEntry
├── normalization.py      # normalização de texto, data e valores monetários
└── parsers/
    ├── __init__.py
    ├── ofx_parser.py     # parser de extrato OFX (SGML/XML)
    └── erp_parser.py     # parser de planilhas de ERP (CSV/XLSX)

tests/
├── test_ofx_parser.py
└── test_erp_parser.py

sample_data/               # arquivos de exemplo usados nos testes
├── extrato_exemplo.ofx
├── contas_pagar_exemplo.csv
└── contas_receber_exemplo.csv
```

Ainda a implementar (próximas etapas do plano):

- `reconciliation/matching/` — motor de matching em 4 camadas (Tier 1 a 4).
- `reconciliation/export/` — geração do relatório final conciliado (Excel/CSV).
- Interface Streamlit de upload e conciliação manual por exceção.
- Log auditável das conciliações.

## Instalação

```bash
pip install -r requirements.txt
```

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

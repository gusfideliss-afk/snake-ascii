from pathlib import Path

import pytest

from reconciliation.parsers.ofx_parser import parse_ofx

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def test_parse_ofx_extracts_transactions():
    stmt = parse_ofx(SAMPLE_DIR / "extrato_exemplo.ofx")

    assert stmt.bank_id == "001"
    assert stmt.account_id == "12345-6"
    assert stmt.currency == "BRL"
    assert stmt.period_start == "2024-01-01"
    assert stmt.period_end == "2024-01-31"
    assert len(stmt.transactions) == 3

    first = stmt.transactions[0]
    assert first.fitid == "202401050001"
    assert first.date == "2024-01-05"
    assert first.amount == -1500.00
    assert first.memo == "PAGAMENTO FORNECEDOR ACME LTDA"
    assert first.trn_type == "DEBIT"


def test_parse_ofx_balance_anchors():
    stmt = parse_ofx(SAMPLE_DIR / "extrato_exemplo.ofx")

    # Ancora inalteravel: saldo final vem direto do <LEDGERBAL>.
    assert stmt.closing_balance == 10000.00
    assert stmt.closing_balance_date == "2024-01-31"

    # Saldo inicial derivado = saldo final - soma das transacoes do periodo.
    soma_transacoes = sum(t.amount for t in stmt.transactions)
    assert soma_transacoes == pytest.approx(1654.10)
    assert stmt.opening_balance == pytest.approx(10000.00 - 1654.10)


def test_parse_ofx_transactions_sorted_by_date():
    stmt = parse_ofx(SAMPLE_DIR / "extrato_exemplo.ofx")
    dates = [t.date for t in stmt.transactions]
    assert dates == sorted(dates)


def test_parse_ofx_missing_ledgerbal_raises():
    content = """
    <OFX>
    <BANKMSGSRSV1>
    <STMTTRNRS>
    <STMTRS>
    <BANKTRANLIST>
    <STMTTRN>
    <TRNTYPE>DEBIT
    <DTPOSTED>20240105
    <TRNAMT>-10.00
    <FITID>1
    <MEMO>TESTE
    </STMTTRN>
    </BANKTRANLIST>
    </STMTRS>
    </STMTTRNRS>
    </BANKMSGSRSV1>
    </OFX>
    """
    with pytest.raises(ValueError, match="LEDGERBAL"):
        parse_ofx(content)

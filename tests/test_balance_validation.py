from pathlib import Path

from reconciliation.parsers.ofx_parser import parse_ofx
from reconciliation.session import ReconciliationSession

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def test_statement_records_sum_and_no_duplicates():
    stmt = parse_ofx(SAMPLE_DIR / "extrato_exemplo.ofx")
    assert stmt.sum_transactions == round(-1500.00 + 3200.00 - 45.90, 2)
    assert stmt.duplicate_fitids == []
    # Aritmetica da ancora: inicial + soma = final.
    assert round(stmt.opening_balance + stmt.sum_transactions, 2) == stmt.closing_balance


def test_statement_detects_duplicate_fitids():
    stmt = parse_ofx(SAMPLE_DIR / "extrato_duplicado.ofx")
    assert stmt.duplicate_fitids == ["DUP001"]
    assert len(stmt.transactions) == 3  # duplicata e mantida no extrato, apenas sinalizada


def test_summary_balance_breakdown_and_ok_flag():
    s = ReconciliationSession()
    s.load_ofx(SAMPLE_DIR / "extrato_exemplo.ofx")
    summ = s.summary()
    assert summ["sum_credits"] == 3200.00
    assert summ["sum_debits"] == round(-1500.00 - 45.90, 2)
    assert summ["duplicate_fitids_count"] == 0
    assert summ["balance_ok"] is True


def test_summary_balance_ok_false_on_duplicate():
    s = ReconciliationSession()
    s.load_ofx(SAMPLE_DIR / "extrato_duplicado.ofx")
    summ = s.summary()
    assert summ["duplicate_fitids_count"] == 1
    assert summ["balance_ok"] is False

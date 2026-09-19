from pathlib import Path

import pytest

from reconciliation.session import ReconciliationSession

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def _loaded_session() -> ReconciliationSession:
    s = ReconciliationSession()
    s.load_ofx(SAMPLE_DIR / "extrato_exemplo.ofx")
    s.load_erp(SAMPLE_DIR / "contas_pagar_exemplo.csv", kind="PAGAR")
    s.load_erp(SAMPLE_DIR / "contas_receber_exemplo.csv", kind="RECEBER")
    return s


def test_ingestao_gera_ids_sinteticos():
    s = _loaded_session()
    assert set(s.bank_by_id) == {"B0", "B1", "B2"}
    assert set(s.erp_by_id) == {"E0", "E1", "E2", "E3"}
    assert s.statement.closing_balance == 10000.00


def test_run_engine_gera_matches_automaticos_e_audita():
    s = _loaded_session()
    s.run_engine(user="operador")

    auto = [m for m in s.matches if m.status == "AUTO"]
    assert len(auto) == 2
    # Cada baixa automatica deixa um registro de auditoria.
    auto_audits = [e for e in s.audit.entries if e.action == "AUTO_MATCH"]
    assert len(auto_audits) == 2
    assert all(a.user == "operador" for a in auto_audits)


def test_write_off_bank_fee_remove_pendencia_e_audita():
    s = _loaded_session()
    s.run_engine(user="operador")

    tarifa_id = next(b for b in s.pending_bank() if "TARIFA" in s.bank_by_id[b].memo)
    fee = s.write_off_bank_fee(tarifa_id, "Tarifas Bancarias", user="operador", detail="manutencao")

    assert fee.category == "Tarifas Bancarias"
    assert tarifa_id not in s.pending_bank()
    assert s.summary()["bank_fees_count"] == 1
    assert any(e.action == "BANK_FEE" for e in s.audit.entries)


def test_write_off_bank_fee_requer_categoria():
    s = _loaded_session()
    s.run_engine()
    tarifa_id = next(b for b in s.pending_bank() if "TARIFA" in s.bank_by_id[b].memo)
    with pytest.raises(ValueError, match="[Cc]ategoria"):
        s.write_off_bank_fee(tarifa_id, "   ", user="operador")


def test_manual_match_concilia_e_bloqueia_reuso():
    s = _loaded_session()
    s.run_engine(user="operador")

    # E1 (Gamma, -780.50) e E3 (Delta, 950.00) ficam pendentes no ERP; B2 e a tarifa.
    pend_bank = s.pending_bank()
    pend_erp = s.pending_erp()
    assert pend_erp == ["E1", "E3"]

    b = pend_bank[0]
    record = s.manual_match([b], [pend_erp[0]], user="operador")
    assert record.status == "MANUAL"
    assert record.user == "operador"

    # Reusar o mesmo lancamento deve falhar.
    with pytest.raises(ValueError, match="ja esta conciliado"):
        s.manual_match([b], [pend_erp[1]], user="operador")


def test_confirm_e_reject_de_sugestao():
    # Monta um cenario que gera sugestao (Tier 3 fuzzy): valor com centavo de
    # diferenca + memo parecido, para exercitar confirm/reject.
    from reconciliation.models import BankTransaction, ERPEntry
    from reconciliation.normalization import normalize_text

    s = ReconciliationSession()
    s.statement = None
    bank = BankTransaction(
        fitid="F1", date="2024-03-01", amount=-1000.03,
        memo=normalize_text("Pgto Fornecedor Omega Ltda"),
        memo_raw="Pgto Fornecedor Omega Ltda", trn_type="DEBIT",
    )
    erp = ERPEntry(
        doc_id="7001", date="2024-03-01", amount=-1000.00,
        description=normalize_text("Pagamento Omega"), description_raw="Pagamento Omega",
        party=normalize_text("Omega Ltda"), party_raw="Omega Ltda",
        document_ref="", kind="PAGAR", source_file="t",
    )
    s.bank_by_id = {"B0": bank}
    s.erp_by_id = {"E0": erp}
    s.run_engine(user="operador")

    sugestoes = s.suggestions()
    assert len(sugestoes) == 1
    match_id = sugestoes[0].id

    # Confirmar transforma em CONFIRMED e remove das pendencias.
    s.confirm_match(match_id, user="ana")
    assert s.pending_bank() == [] and s.pending_erp() == []
    assert next(m for m in s.matches if m.id == match_id).status == "CONFIRMED"


def test_reject_devolve_itens_para_pendencia():
    from reconciliation.models import BankTransaction, ERPEntry
    from reconciliation.normalization import normalize_text

    s = ReconciliationSession()
    bank = BankTransaction(
        fitid="F1", date="2024-03-01", amount=-1000.03,
        memo=normalize_text("Pgto Fornecedor Omega Ltda"),
        memo_raw="Pgto Fornecedor Omega Ltda", trn_type="DEBIT",
    )
    erp = ERPEntry(
        doc_id="7001", date="2024-03-01", amount=-1000.00,
        description=normalize_text("Pagamento Omega"), description_raw="Pagamento Omega",
        party=normalize_text("Omega Ltda"), party_raw="Omega Ltda",
        document_ref="", kind="PAGAR", source_file="t",
    )
    s.bank_by_id = {"B0": bank}
    s.erp_by_id = {"E0": erp}
    s.run_engine()

    match_id = s.suggestions()[0].id
    s.reject_match(match_id, user="ana")

    assert "B0" in s.pending_bank()
    assert "E0" in s.pending_erp()
    assert s.suggestions() == []


def test_run_engine_preserva_conciliacoes_manuais():
    s = _loaded_session()
    s.run_engine(user="operador")
    pend_bank = s.pending_bank()
    pend_erp = s.pending_erp()
    s.manual_match([pend_bank[0]], [pend_erp[0]], user="operador")

    # Reexecutar o motor nao deve desfazer o match manual.
    s.run_engine(user="operador")
    assert any(m.status == "MANUAL" for m in s.matches)


def test_summary_percentuais_e_ancoras():
    s = _loaded_session()
    s.run_engine(user="operador")
    summ = s.summary()
    assert summ["total_bank_transactions"] == 3
    assert summ["auto_reconciled_count"] == 2
    assert summ["pct_auto_reconciled"] == pytest.approx(66.7, abs=0.1)
    assert summ["opening_balance"] == pytest.approx(10000.00 - 1654.10)
    assert summ["closing_balance"] == 10000.00

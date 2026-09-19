from reconciliation.matching.engine import (
    MatchingConfig,
    match_tier1_exact,
    match_tier2_temporal,
    match_tier3_fuzzy,
    match_tier4_combinatorial,
    run_matching_engine,
)
from reconciliation.models import BankTransaction, ERPEntry
from reconciliation.normalization import normalize_text


def _bank(fitid, date, amount, memo_raw, trn_type="DEBIT"):
    return BankTransaction(
        fitid=fitid, date=date, amount=amount,
        memo=normalize_text(memo_raw), memo_raw=memo_raw, trn_type=trn_type,
    )


def _erp(doc_id, date, amount, description, party, kind, document_ref=""):
    return ERPEntry(
        doc_id=doc_id, date=date, amount=amount,
        description=normalize_text(description), description_raw=description,
        party=normalize_text(party), party_raw=party,
        document_ref=document_ref, kind=kind, source_file="teste",
    )


# ---------------------------------------------------------------- Tier 1 ---

def test_tier1_exact_match_by_document_reference_in_memo():
    bank = _bank("B1", "2024-01-05", -1500.00, "Pagamento Fornecedor ACME LTDA Doc 1001")
    erp = _erp("1001", "2024-01-05", -1500.00, "Pagamento NF 123", "ACME LTDA", "PAGAR")

    matches, rem_bank, rem_erp = match_tier1_exact([bank], [erp])

    assert len(matches) == 1
    match = matches[0]
    assert match.tier == 1
    assert match.status == "AUTO"
    assert match.confidence == 1.0
    assert match.delta_days == 0
    assert rem_bank == [] and rem_erp == []


def test_tier1_no_match_without_reference_in_memo():
    bank = _bank("B1", "2024-01-05", -1500.00, "Pagamento Diversos")
    erp = _erp("1001", "2024-01-05", -1500.00, "Pagamento NF 123", "ACME LTDA", "PAGAR")

    matches, rem_bank, rem_erp = match_tier1_exact([bank], [erp])

    assert matches == []
    assert rem_bank == [bank] and rem_erp == [erp]


# ---------------------------------------------------------------- Tier 2 ---

def test_tier2_temporal_match_within_auto_window():
    bank = _bank("B2", "2024-01-12", 3200.00, "TED Recebimento Beta SA", trn_type="CREDIT")
    erp = _erp("5001", "2024-01-10", 3200.00, "Recebimento NF 456", "Beta SA", "RECEBER")

    matches, rem_bank, rem_erp = match_tier2_temporal([bank], [erp], MatchingConfig())

    assert len(matches) == 1
    match = matches[0]
    assert match.tier == 2
    assert match.delta_days == 2
    assert match.status == "AUTO"
    assert rem_bank == [] and rem_erp == []


def test_tier2_no_match_outside_max_window():
    bank = _bank("B2", "2024-01-20", 3200.00, "TED Recebimento Beta SA", trn_type="CREDIT")
    erp = _erp("5001", "2024-01-10", 3200.00, "Recebimento NF 456", "Beta SA", "RECEBER")

    matches, rem_bank, rem_erp = match_tier2_temporal([bank], [erp], MatchingConfig())

    assert matches == []
    assert rem_bank == [bank] and rem_erp == [erp]


# ---------------------------------------------------------------- Tier 3 ---

def test_tier3_fuzzy_match_within_value_tolerance():
    bank = _bank("B3", "2024-01-20", -780.53, "Pgto Gamma Comercio Ltda")
    erp = _erp("1002", "2024-01-20", -780.50, "Pagamento Gamma Comercio", "Gamma Comercio", "PAGAR")

    matches, rem_bank, rem_erp = match_tier3_fuzzy([bank], [erp], MatchingConfig())

    assert len(matches) == 1
    match = matches[0]
    assert match.tier == 3
    assert match.status == "SUGGESTED"
    assert match.delta_value == 0.03
    assert rem_bank == [] and rem_erp == []


def test_tier3_no_match_below_similarity_threshold():
    bank = _bank("B3", "2024-01-20", -780.53, "Pagamento Diversos XYZ 999")
    erp = _erp("1002", "2024-01-20", -780.50, "Pagamento Gamma Comercio", "Gamma Comercio", "PAGAR")

    matches, rem_bank, rem_erp = match_tier3_fuzzy([bank], [erp], MatchingConfig())

    assert matches == []
    assert rem_bank == [bank] and rem_erp == [erp]


# ---------------------------------------------------------------- Tier 4 ---

def test_tier4_combinatorial_subset_sum_match():
    bank = _bank("B4", "2024-01-25", 1730.00, "Deposito Lote Cartao", trn_type="CREDIT")
    erp_a = _erp("6001", "2024-01-24", 950.00, "Recebimento Cartao", "Adquirente X", "RECEBER")
    erp_b = _erp("6002", "2024-01-25", 780.00, "Recebimento Cartao", "Adquirente X", "RECEBER")

    matches, rem_bank, rem_erp = match_tier4_combinatorial([bank], [erp_a, erp_b], MatchingConfig())

    assert len(matches) == 1
    match = matches[0]
    assert match.tier == 4
    assert match.status == "SUGGESTED"
    assert {e.doc_id for e in match.erp_entries} == {"6001", "6002"}
    assert rem_bank == [] and rem_erp == []


def test_tier4_no_match_when_no_subset_sums_exactly():
    bank = _bank("B4", "2024-01-25", 1730.00, "Deposito Lote Cartao", trn_type="CREDIT")
    erp_a = _erp("6001", "2024-01-24", 900.00, "Recebimento Cartao", "Adquirente X", "RECEBER")
    erp_b = _erp("6002", "2024-01-25", 800.00, "Recebimento Cartao", "Adquirente X", "RECEBER")

    matches, rem_bank, rem_erp = match_tier4_combinatorial([bank], [erp_a, erp_b], MatchingConfig())

    assert matches == []
    assert rem_bank == [bank]
    assert rem_erp == [erp_a, erp_b]


# ----------------------------------------------------------- Integration ---

def test_run_matching_engine_full_pipeline():
    bank_exact = _bank("B1", "2024-01-05", -1500.00, "Pagamento Fornecedor ACME LTDA Doc 1001")
    erp_exact = _erp("1001", "2024-01-05", -1500.00, "Pagamento NF 123", "ACME LTDA", "PAGAR")

    bank_temporal = _bank("B2", "2024-01-12", 3200.00, "TED Recebimento Beta SA", trn_type="CREDIT")
    erp_temporal = _erp("5001", "2024-01-10", 3200.00, "Recebimento NF 456", "Beta SA", "RECEBER")

    bank_fuzzy = _bank("B3", "2024-01-20", -780.53, "Pgto Gamma Comercio Ltda")
    erp_fuzzy = _erp("1002", "2024-01-20", -780.50, "Pagamento Gamma Comercio", "Gamma Comercio", "PAGAR")

    bank_combo = _bank("B4", "2024-01-25", 1730.00, "Deposito Lote Cartao", trn_type="CREDIT")
    erp_combo_a = _erp("6001", "2024-01-24", 950.00, "Recebimento Cartao", "Adquirente X", "RECEBER")
    erp_combo_b = _erp("6002", "2024-01-25", 780.00, "Recebimento Cartao", "Adquirente X", "RECEBER")

    bank_no_match = _bank("B9", "2024-02-01", -99.99, "Compra Diversa Nao Identificada")
    erp_no_match = _erp("9001", "2024-02-15", -500.00, "Pagamento Especial", "Fornecedor Z", "PAGAR")

    bank_transactions = [bank_exact, bank_temporal, bank_fuzzy, bank_combo, bank_no_match]
    erp_entries = [erp_exact, erp_temporal, erp_fuzzy, erp_combo_a, erp_combo_b, erp_no_match]

    result = run_matching_engine(bank_transactions, erp_entries)

    assert sorted(m.tier for m in result.matches) == [1, 2, 3, 4]
    assert result.unmatched_bank == [bank_no_match]
    assert result.unmatched_erp == [erp_no_match]

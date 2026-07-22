import io
from pathlib import Path

import pytest

from reconciliation.parsers.erp_parser import parse_erp_file

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def test_parse_contas_a_pagar_forces_negative_amount():
    entries = parse_erp_file(SAMPLE_DIR / "contas_pagar_exemplo.csv", kind="PAGAR")

    assert len(entries) == 2
    first = entries[0]
    assert first.amount == -1500.00
    assert first.date == "2024-01-05"
    assert first.party == "ACME LTDA"
    assert first.description == "PAGAMENTO NF 123"
    assert first.document_ref == "12345678000199"
    assert first.kind == "PAGAR"


def test_parse_contas_a_receber_forces_positive_amount():
    entries = parse_erp_file(SAMPLE_DIR / "contas_receber_exemplo.csv", kind="RECEBER")

    assert len(entries) == 2
    first = entries[0]
    assert first.amount == 3200.00
    assert first.date == "2024-01-10"
    assert first.party == "BETA SA"
    assert first.kind == "RECEBER"


def test_parse_erp_file_invalid_kind_raises():
    with pytest.raises(ValueError):
        parse_erp_file(SAMPLE_DIR / "contas_pagar_exemplo.csv", kind="INVALIDO")  # type: ignore[arg-type]


def test_parse_erp_file_missing_required_columns_raises():
    csv_content = "Coluna Inutil;Outra Coluna\nabc;def\n"
    buffer = io.StringIO(csv_content)
    buffer.name = "sem_colunas.csv"

    with pytest.raises(ValueError, match="obrigatorias"):
        parse_erp_file(buffer, kind="PAGAR", source_file="sem_colunas.csv")


def test_parse_erp_file_amount_sign_is_forced_regardless_of_source_sign():
    csv_content = "Data;Valor;Documento;Fornecedor;Historico;CNPJ\n05/01/2024;-1500.00;1;ACME;NF;123\n"
    buffer = io.StringIO(csv_content)

    entries = parse_erp_file(buffer, kind="PAGAR", source_file="teste.csv")
    assert entries[0].amount == -1500.00

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reconciliation.api import app as app_module
from reconciliation.parsers.erp_parser import inspect_erp_columns, parse_erp_file

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"
FORA = SAMPLE_DIR / "pagar_fora_do_padrao.csv"


def test_inspect_detects_standard_columns():
    info = inspect_erp_columns(SAMPLE_DIR / "contas_pagar_exemplo.csv")
    assert info["missing_required"] == []
    assert info["auto_map"]["date"] is not None
    assert info["auto_map"]["amount"] is not None


def test_inspect_flags_missing_on_non_standard_header():
    info = inspect_erp_columns(FORA)
    assert set(info["headers"]) == {"Competencia", "Montante", "Ref", "Beneficiario"}
    assert info["missing_required"] == ["date", "amount"]
    assert info["auto_map"]["date"] is None
    assert info["auto_map"]["amount"] is None


def test_inspect_with_column_map_resolves():
    info = inspect_erp_columns(FORA, column_map={"date": "Competencia", "amount": "Montante"})
    assert info["missing_required"] == []


def test_parse_with_manual_column_map():
    mp = {"date": "Competencia", "amount": "Montante", "doc_id": "Ref", "party": "Beneficiario"}
    entries = parse_erp_file(FORA, kind="PAGAR", column_map=mp)
    assert len(entries) == 2
    assert entries[0].date == "2024-01-05"
    assert entries[0].amount == -1500.00       # PAGAR forca negativo
    assert entries[0].party == "ACME LTDA"
    assert entries[0].doc_id == "NF123"


def test_parse_without_map_still_raises_on_non_standard():
    with pytest.raises(ValueError, match="obrigatorias"):
        parse_erp_file(FORA, kind="PAGAR")


# ------------------------------------------------------------------- API -----


@pytest.fixture()
def client():
    app_module.reset_session()
    return TestClient(app_module.app)


def test_api_erp_inspect_endpoint(client):
    with open(FORA, "rb") as f:
        res = client.post("/api/erp/inspect", files={"arquivo": ("pagar.csv", f, "text/csv")})
    assert res.status_code == 200
    body = res.json()
    assert body["missing_required"] == ["date", "amount"]
    assert "Competencia" in body["headers"]


def test_api_upload_with_column_map(client):
    mp = {"date": "Competencia", "amount": "Montante", "party": "Beneficiario"}
    with open(SAMPLE_DIR / "extrato_exemplo.ofx", "rb") as ofx, open(FORA, "rb") as pagar:
        res = client.post(
            "/api/upload",
            files={
                "ofx": ("e.ofx", ofx, "application/octet-stream"),
                "pagar": ("pagar.csv", pagar, "text/csv"),
            },
            data={"user": "gustavo", "pagar_map": json.dumps(mp)},
        )
    assert res.status_code == 200
    summ = res.json()["summary"]
    assert summ["total_erp_entries"] == 2  # as 2 linhas foram lidas com o mapa manual


def test_api_upload_without_map_returns_400_on_non_standard(client):
    with open(SAMPLE_DIR / "extrato_exemplo.ofx", "rb") as ofx, open(FORA, "rb") as pagar:
        res = client.post(
            "/api/upload",
            files={
                "ofx": ("e.ofx", ofx, "application/octet-stream"),
                "pagar": ("pagar.csv", pagar, "text/csv"),
            },
            data={"user": "gustavo"},
        )
    assert res.status_code == 400
    assert "obrigatorias" in res.json()["detail"]

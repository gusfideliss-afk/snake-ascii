from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reconciliation.api import app as app_module

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


@pytest.fixture()
def client():
    app_module.reset_session()
    return TestClient(app_module.app)


def _upload(client):
    with (
        open(SAMPLE_DIR / "extrato_exemplo.ofx", "rb") as ofx,
        open(SAMPLE_DIR / "contas_pagar_exemplo.csv", "rb") as pagar,
        open(SAMPLE_DIR / "contas_receber_exemplo.csv", "rb") as receber,
    ):
        return client.post(
            "/api/upload",
            files={
                "ofx": ("extrato.ofx", ofx, "application/octet-stream"),
                "pagar": ("pagar.csv", pagar, "text/csv"),
                "receber": ("receber.csv", receber, "text/csv"),
            },
            data={"user": "gustavo"},
        )


def test_index_serve_html(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "Conciliação Bancária" in res.text


def test_upload_roda_engine(client):
    res = _upload(client)
    assert res.status_code == 200
    data = res.json()
    assert data["summary"]["total_bank_transactions"] == 3
    assert data["summary"]["auto_reconciled_count"] == 2
    assert len(data["pending_bank"]) == 1


def test_bank_fee_e_undo(client):
    _upload(client)
    state = client.get("/api/state").json()
    tarifa = next(b for b in state["pending_bank"] if "TARIFA" in b["memo"])

    res = client.post(
        "/api/bank-fee",
        json={"bank_id": tarifa["id"], "category": "Tarifas Bancarias", "user": "gustavo"},
    )
    assert res.status_code == 200
    assert res.json()["summary"]["bank_fees_count"] == 1

    fee_id = res.json()["bank_fees"][0]["id"]
    undo = client.request("DELETE", f"/api/bank-fee/{fee_id}", params={"user": "gustavo"})
    assert undo.status_code == 200
    assert undo.json()["summary"]["bank_fees_count"] == 0


def test_match_manual_e_erro_de_validacao(client):
    _upload(client)
    state = client.get("/api/state").json()
    bank_livre = next(b for b in state["pending_bank"] if "TARIFA" in b["memo"])
    erp_livre = state["pending_erp"][0]

    ok = client.post(
        "/api/match/manual",
        json={"bank_ids": [bank_livre["id"]], "erp_ids": [erp_livre["id"]], "user": "gustavo"},
    )
    assert ok.status_code == 200

    # Reusar o mesmo lancamento deve retornar 400 com detalhe.
    dup = client.post(
        "/api/match/manual",
        json={"bank_ids": [bank_livre["id"]], "erp_ids": [erp_livre["id"]], "user": "gustavo"},
    )
    assert dup.status_code == 400
    assert "detail" in dup.json()


def test_export_xlsx_e_csv(client):
    _upload(client)

    xlsx = client.get("/api/export", params={"fmt": "xlsx"})
    assert xlsx.status_code == 200
    assert xlsx.content[:2] == b"PK"
    assert "attachment" in xlsx.headers["content-disposition"]

    csv = client.get("/api/export", params={"fmt": "csv"})
    assert csv.status_code == 200
    assert b"Status" in csv.content


def test_export_sem_dados_retorna_400(client):
    res = client.get("/api/export", params={"fmt": "xlsx"})
    assert res.status_code == 400

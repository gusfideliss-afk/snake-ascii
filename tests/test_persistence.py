import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reconciliation.api import app as app_module
from reconciliation.session import PROJECT_FORMAT, PROJECT_VERSION, ReconciliationSession

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def _worked_session() -> ReconciliationSession:
    s = ReconciliationSession()
    s.load_ofx(SAMPLE_DIR / "extrato_exemplo.ofx")
    s.load_erp(SAMPLE_DIR / "contas_pagar_exemplo.csv", kind="PAGAR")
    s.load_erp(SAMPLE_DIR / "contas_receber_exemplo.csv", kind="RECEBER")
    s.run_engine(user="gustavo")
    tarifa = next(b for b in s.pending_bank() if "TARIFA" in s.bank_by_id[b].memo)
    s.write_off_bank_fee(tarifa, "Tarifas Bancarias", user="gustavo")
    return s


def test_to_project_has_versioned_header():
    proj = _worked_session().to_project(operator="gustavo")
    assert proj["format"] == PROJECT_FORMAT
    assert proj["version"] == PROJECT_VERSION
    assert proj["operator"] == "gustavo"
    assert "statement" in proj and "matches" in proj and "audit" in proj


def test_roundtrip_preserves_state():
    s1 = _worked_session()
    # Serializa e desserializa via JSON de verdade (garante que e tudo serializavel).
    blob = json.dumps(s1.to_project(operator="gustavo"), ensure_ascii=False)
    s2 = ReconciliationSession.from_project(json.loads(blob))

    assert s2.summary() == s1.summary()
    assert [m.to_dict() for m in s2.matches] == [m.to_dict() for m in s1.matches]
    assert [f.to_dict() for f in s2.bank_fees] == [f.to_dict() for f in s1.bank_fees]
    assert s2.audit.to_list() == s1.audit.to_list()
    assert s2.pending_bank() == s1.pending_bank()
    assert s2.pending_erp() == s1.pending_erp()


def test_roundtrip_allows_further_actions():
    s2 = ReconciliationSession.from_project(_worked_session().to_project())
    # Continuar trabalhando apos abrir: novo match manual usa a sequencia correta.
    pend_bank = s2.pending_bank()
    pend_erp = s2.pending_erp()
    if pend_bank and pend_erp:
        rec = s2.manual_match([pend_bank[0]], [pend_erp[0]], user="ana")
        assert rec.id not in {m.id for m in s2.matches if m is not rec}  # id unico


def test_from_project_rejects_bad_format():
    with pytest.raises(ValueError, match="formato"):
        ReconciliationSession.from_project({"format": "outra-coisa", "version": 1})


def test_from_project_rejects_bad_version():
    with pytest.raises(ValueError, match="[Vv]ersao"):
        ReconciliationSession.from_project({"format": PROJECT_FORMAT, "version": 999})


# ------------------------------------------------------------------- API -----


@pytest.fixture()
def client():
    app_module.reset_session()
    return TestClient(app_module.app)


def _upload(client):
    with open(SAMPLE_DIR / "extrato_exemplo.ofx", "rb") as ofx, \
         open(SAMPLE_DIR / "contas_pagar_exemplo.csv", "rb") as pg, \
         open(SAMPLE_DIR / "contas_receber_exemplo.csv", "rb") as rc:
        return client.post("/api/upload", files={
            "ofx": ("e.ofx", ofx, "application/octet-stream"),
            "pagar": ("p.csv", pg, "text/csv"),
            "receber": ("r.csv", rc, "text/csv"),
        }, data={"user": "gustavo"})


def test_api_save_then_load_roundtrip(client):
    _upload(client)
    before = client.get("/api/state").json()["summary"]

    saved = client.get("/api/save", params={"user": "gustavo"})
    assert saved.status_code == 200
    assert "attachment" in saved.headers["content-disposition"]
    project = saved.json()
    assert project["format"] == PROJECT_FORMAT

    # Zera e recarrega a partir do arquivo salvo.
    client.post("/api/reset")
    assert client.get("/api/state").json()["summary"]["total_bank_transactions"] == 0

    loaded = client.post("/api/load", files={"projeto": ("conciliacao.concil.json", json.dumps(project).encode(), "application/json")})
    assert loaded.status_code == 200
    assert loaded.json()["summary"] == before


def test_api_load_rejects_invalid_json(client):
    res = client.post("/api/load", files={"projeto": ("x.json", b"nao-e-json{", "application/json")})
    assert res.status_code == 400


def test_api_save_without_data_returns_400(client):
    res = client.get("/api/save")
    assert res.status_code == 400

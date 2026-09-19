from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest

from reconciliation.export.report import (
    STATUS_AUTO,
    STATUS_FEE,
    STATUS_PENDING_ERP,
    build_audit_dataframe,
    build_report_dataframe,
    export_report,
)
from reconciliation.session import ReconciliationSession

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


def _reconciled_session() -> ReconciliationSession:
    s = ReconciliationSession()
    s.load_ofx(SAMPLE_DIR / "extrato_exemplo.ofx")
    s.load_erp(SAMPLE_DIR / "contas_pagar_exemplo.csv", kind="PAGAR")
    s.load_erp(SAMPLE_DIR / "contas_receber_exemplo.csv", kind="RECEBER")
    s.run_engine(user="operador")
    tarifa_id = next(b for b in s.pending_bank() if "TARIFA" in s.bank_by_id[b].memo)
    s.write_off_bank_fee(tarifa_id, "Tarifas Bancarias", user="operador")
    return s


def test_report_dataframe_tem_todos_os_status():
    s = _reconciled_session()
    df = build_report_dataframe(s)

    statuses = set(df["Status"])
    assert STATUS_AUTO in statuses
    assert STATUS_FEE in statuses
    assert STATUS_PENDING_ERP in statuses

    # 2 auto + 1 tarifa + 2 pendencias ERP = 5 linhas.
    assert len(df) == 5


def test_report_dataframe_valores_conciliados_batem():
    s = _reconciled_session()
    df = build_report_dataframe(s)
    auto = df[df["Status"] == STATUS_AUTO]
    for _, row in auto.iterrows():
        assert row["Valor Banco"] == row["Valor ERP"]


def test_audit_dataframe_lista_eventos():
    s = _reconciled_session()
    df = build_audit_dataframe(s)
    assert "Acao" in df.columns
    assert (df["Acao"] == "AUTO_MATCH").sum() == 2
    assert (df["Acao"] == "BANK_FEE").sum() == 1


def test_export_xlsx_gera_workbook_com_abas():
    s = _reconciled_session()
    payload = export_report(s, None, fmt="xlsx")
    assert payload[:2] == b"PK"  # assinatura de arquivo zip/xlsx

    sheets = pd.read_excel(BytesIO(payload), sheet_name=None)
    assert set(sheets) == {"Conciliacao", "Resumo", "Auditoria"}


def test_export_csv_grava_arquivo(tmp_path):
    s = _reconciled_session()
    destino = tmp_path / "relatorio.csv"
    payload = export_report(s, destino, fmt="csv")
    assert destino.exists()
    assert destino.read_bytes() == payload
    assert b"Status" in payload


def test_export_formato_invalido_levanta_erro():
    s = _reconciled_session()
    with pytest.raises(ValueError, match="Formato"):
        export_report(s, None, fmt="pdf")

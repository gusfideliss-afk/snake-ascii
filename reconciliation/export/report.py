"""Relatorio final de conciliacao consolidado (Excel/CSV) + trilha de auditoria.

Gera uma visao linha-a-linha com o status de cada lancamento:
  - Conciliado Automatico  (baixa do motor, Tier 1/2)
  - Conciliado Manual      (sugestao confirmada ou match manual)
  - Tarifa Bancaria        (debito do banco baixado como despesa)
  - Sugestao Pendente      (Tier 3/4 aguardando decisao)
  - Pendente Banco         (lancamento do banco sem correspondente)
  - Pendente ERP           (titulo do ERP sem correspondente)
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Dict, List, Optional, Union

import pandas as pd

from reconciliation.session import ReconciliationSession

STATUS_AUTO = "Conciliado Automatico"
STATUS_MANUAL = "Conciliado Manual"
STATUS_FEE = "Tarifa Bancaria"
STATUS_SUGGESTED = "Sugestao Pendente"
STATUS_PENDING_BANK = "Pendente Banco"
STATUS_PENDING_ERP = "Pendente ERP"

REPORT_COLUMNS = [
    "Status",
    "Origem",
    "Data",
    "Documento",
    "Descricao",
    "Contraparte",
    "Valor Banco",
    "Valor ERP",
    "Regra",
    "Confianca",
    "Diferenca Valor",
    "Usuario",
    "Observacao",
]


def _match_status_label(status: str) -> str:
    return STATUS_AUTO if status == "AUTO" else STATUS_MANUAL


def _rule_label(tier: Optional[int], rule_name: str) -> str:
    return f"Tier {tier} - {rule_name}" if tier else rule_name


def build_report_rows(session: ReconciliationSession) -> List[Dict]:
    rows: List[Dict] = []
    fee_by_bank = {f.bank_id: f for f in session.bank_fees}

    # 1) Matches (banco x ERP) - automaticos e manuais/confirmados/sugestoes.
    for m in session.matches:
        bank_txns = [session.bank_by_id[b] for b in m.bank_ids]
        erp_entries = [session.erp_by_id[e] for e in m.erp_ids]
        bank_value = round(sum(t.amount for t in bank_txns), 2)
        erp_value = round(sum(e.amount for e in erp_entries), 2)

        if m.status == "SUGGESTED":
            status_label = STATUS_SUGGESTED
        elif m.status == "AUTO":
            status_label = STATUS_AUTO
        else:
            status_label = STATUS_MANUAL

        primary_bank = bank_txns[0] if bank_txns else None
        contraparte = " + ".join(
            e.party_raw or e.description_raw or e.doc_id for e in erp_entries
        )
        documento = ", ".join(t.fitid for t in bank_txns) or ", ".join(e.doc_id for e in erp_entries)

        rows.append(
            {
                "Status": status_label,
                "Origem": "Banco x ERP",
                "Data": primary_bank.date if primary_bank else (erp_entries[0].date if erp_entries else ""),
                "Documento": documento,
                "Descricao": primary_bank.memo_raw if primary_bank else "",
                "Contraparte": contraparte,
                "Valor Banco": bank_value,
                "Valor ERP": erp_value,
                "Regra": _rule_label(m.tier, m.rule_name),
                "Confianca": f"{round(m.confidence * 100)}%",
                "Diferenca Valor": m.delta_value,
                "Usuario": m.user,
                "Observacao": m.reason,
            }
        )

    # 2) Tarifas bancarias baixadas como despesa.
    for fee in session.bank_fees:
        t = session.bank_by_id[fee.bank_id]
        rows.append(
            {
                "Status": STATUS_FEE,
                "Origem": "Banco",
                "Data": t.date,
                "Documento": t.fitid,
                "Descricao": t.memo_raw,
                "Contraparte": fee.category,
                "Valor Banco": t.amount,
                "Valor ERP": "",
                "Regra": "Baixa direta",
                "Confianca": "",
                "Diferenca Valor": "",
                "Usuario": fee.user,
                "Observacao": fee.detail,
            }
        )

    # 3) Pendencias do banco (sem correspondente e nao baixadas).
    for bid in session.pending_bank():
        t = session.bank_by_id[bid]
        if bid in fee_by_bank:
            continue
        rows.append(
            {
                "Status": STATUS_PENDING_BANK,
                "Origem": "Banco",
                "Data": t.date,
                "Documento": t.fitid,
                "Descricao": t.memo_raw,
                "Contraparte": "",
                "Valor Banco": t.amount,
                "Valor ERP": "",
                "Regra": "",
                "Confianca": "",
                "Diferenca Valor": "",
                "Usuario": "",
                "Observacao": "",
            }
        )

    # 4) Pendencias do ERP (titulos sem correspondente no banco).
    for eid in session.pending_erp():
        e = session.erp_by_id[eid]
        rows.append(
            {
                "Status": STATUS_PENDING_ERP,
                "Origem": f"ERP ({e.kind})",
                "Data": e.date,
                "Documento": e.doc_id,
                "Descricao": e.description_raw,
                "Contraparte": e.party_raw,
                "Valor Banco": "",
                "Valor ERP": e.amount,
                "Regra": "",
                "Confianca": "",
                "Diferenca Valor": "",
                "Usuario": "",
                "Observacao": "",
            }
        )

    return rows


def build_report_dataframe(session: ReconciliationSession) -> pd.DataFrame:
    rows = build_report_rows(session)
    df = pd.DataFrame(rows, columns=REPORT_COLUMNS)
    return df


def build_audit_dataframe(session: ReconciliationSession) -> pd.DataFrame:
    records = session.audit.to_list()
    columns = ["timestamp", "user", "action", "match_type", "bank_fitids", "erp_doc_ids", "amount", "detail"]
    df = pd.DataFrame(records, columns=columns)
    for col in ("bank_fitids", "erp_doc_ids"):
        if col in df.columns:
            df[col] = df[col].apply(lambda v: ", ".join(v) if isinstance(v, list) else v)
    df = df.rename(
        columns={
            "timestamp": "Data/Hora (UTC)",
            "user": "Usuario",
            "action": "Acao",
            "match_type": "Tipo de Match",
            "bank_fitids": "FITIDs Banco",
            "erp_doc_ids": "Docs ERP",
            "amount": "Valor",
            "detail": "Detalhe",
        }
    )
    return df


def build_summary_dataframe(session: ReconciliationSession) -> pd.DataFrame:
    summary = session.summary()
    labels = {
        "total_bank_transactions": "Total de transacoes (banco)",
        "total_erp_entries": "Total de titulos (ERP)",
        "auto_reconciled_count": "Conciliados automaticamente",
        "settled_bank_count": "Total conciliado/baixado (banco)",
        "pct_auto_reconciled": "% conciliado automatico",
        "pct_settled": "% conciliado total",
        "suggestions_count": "Sugestoes pendentes",
        "pending_bank_count": "Pendencias banco",
        "pending_erp_count": "Pendencias ERP",
        "pending_bank_value": "Valor pendente (banco)",
        "pending_erp_value": "Valor pendente (ERP)",
        "bank_fees_count": "Tarifas baixadas",
        "opening_balance": "Saldo inicial (ancora)",
        "closing_balance": "Saldo final (ancora)",
        "closing_balance_date": "Data do saldo final",
        "currency": "Moeda",
    }
    rows = [{"Metrica": labels.get(k, k), "Valor": v} for k, v in summary.items()]
    return pd.DataFrame(rows, columns=["Metrica", "Valor"])


def export_report(
    session: ReconciliationSession,
    destination: Optional[Union[str, Path]] = None,
    fmt: str = "xlsx",
) -> bytes:
    """Gera o relatorio consolidado. Retorna os bytes; grava em arquivo se `destination`.

    fmt="xlsx": workbook com abas Conciliacao / Resumo / Auditoria.
    fmt="csv" : apenas a tabela de conciliacao (CSV nao tem multiplas abas).
    """
    fmt = fmt.lower()
    report_df = build_report_dataframe(session)

    if fmt == "csv":
        payload = report_df.to_csv(index=False, sep=";").encode("utf-8-sig")
    elif fmt == "xlsx":
        buffer = BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            report_df.to_excel(writer, sheet_name="Conciliacao", index=False)
            build_summary_dataframe(session).to_excel(writer, sheet_name="Resumo", index=False)
            build_audit_dataframe(session).to_excel(writer, sheet_name="Auditoria", index=False)
        payload = buffer.getvalue()
    else:
        raise ValueError(f"Formato nao suportado: {fmt!r} (use 'xlsx' ou 'csv')")

    if destination is not None:
        Path(destination).write_bytes(payload)

    return payload

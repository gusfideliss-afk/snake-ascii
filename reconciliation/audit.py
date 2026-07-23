"""Log auditavel das conciliacoes: quem conciliou, quando e por qual regra.

Requisito de seguranca/auditoria do plano: toda baixa (automatica ou manual)
gera um registro imutavel append-only. O log nao pode ser editado, apenas
acrescido, e serve de trilha para o relatorio final.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional


@dataclass(frozen=True)
class AuditLogEntry:
    """Um evento de conciliacao, imutavel."""

    timestamp: str  # ISO 8601 UTC
    user: str  # operador responsavel
    action: str  # ex: AUTO_MATCH, MANUAL_MATCH, BANK_FEE, UNDO
    match_type: str  # ex: "Tier 1 - Exact Match", "Manual", "Tarifa Bancaria"
    bank_fitids: tuple  # FITIDs do banco envolvidos
    erp_doc_ids: tuple  # doc_ids do ERP envolvidos
    amount: float  # valor total do lancamento conciliado
    detail: str = ""  # observacao livre / motivo

    def to_dict(self) -> Dict:
        data = asdict(self)
        data["bank_fitids"] = list(self.bank_fitids)
        data["erp_doc_ids"] = list(self.erp_doc_ids)
        return data


class AuditLog:
    """Colecao append-only de AuditLogEntry."""

    def __init__(self) -> None:
        self._entries: List[AuditLogEntry] = []

    def record(
        self,
        *,
        user: str,
        action: str,
        match_type: str,
        bank_fitids: Optional[List[str]] = None,
        erp_doc_ids: Optional[List[str]] = None,
        amount: float = 0.0,
        detail: str = "",
        timestamp: Optional[str] = None,
    ) -> AuditLogEntry:
        entry = AuditLogEntry(
            timestamp=timestamp or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            user=user or "sistema",
            action=action,
            match_type=match_type,
            bank_fitids=tuple(bank_fitids or ()),
            erp_doc_ids=tuple(erp_doc_ids or ()),
            amount=round(float(amount), 2),
            detail=detail,
        )
        self._entries.append(entry)
        return entry

    @property
    def entries(self) -> List[AuditLogEntry]:
        return list(self._entries)

    def to_list(self) -> List[Dict]:
        return [e.to_dict() for e in self._entries]

    @classmethod
    def from_list(cls, rows: Optional[List[Dict]]) -> "AuditLog":
        """Reconstroi um AuditLog a partir da lista serializada (to_list)."""
        log = cls()
        for r in rows or []:
            log._entries.append(
                AuditLogEntry(
                    timestamp=r.get("timestamp", ""),
                    user=r.get("user", "sistema"),
                    action=r.get("action", ""),
                    match_type=r.get("match_type", ""),
                    bank_fitids=tuple(r.get("bank_fitids", []) or ()),
                    erp_doc_ids=tuple(r.get("erp_doc_ids", []) or ()),
                    amount=round(float(r.get("amount", 0.0) or 0.0), 2),
                    detail=r.get("detail", ""),
                )
            )
        return log

    def __len__(self) -> int:
        return len(self._entries)

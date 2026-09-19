"""Camada de orquestracao da conciliacao (agnostica de UI/framework).

Junta ingestao (parsers) + motor de matching + acoes manuais do operador +
log de auditoria + metricas de resumo, mantendo todo o estado em memoria.
A API (FastAPI) e uma futura UI consomem esta classe; ela nao importa
nada de web, entao pode ser testada isoladamente.

Identificadores estaveis: como doc_id do ERP e FITID do banco podem se
repetir ou vir vazios, cada lancamento recebe um id sintetico ("B0", "B1"
para banco; "E0", "E1" para ERP) no momento da carga. Todas as acoes e
respostas usam esses ids.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Dict, List, Optional, Union

from reconciliation.audit import AuditLog
from reconciliation.matching.engine import MatchingConfig, run_matching_engine
from reconciliation.models import BankTransaction, ERPEntry, OFXStatement
from reconciliation.normalization import to_cents
from reconciliation.parsers.erp_parser import parse_erp_file
from reconciliation.parsers.ofx_parser import parse_ofx

SETTLED_STATUSES = ("AUTO", "CONFIRMED", "MANUAL")

# Formato do arquivo de projeto salvo (.concil.json). Compartilhado entre a
# versao FastAPI e a standalone, para que um projeto salvo em uma abra na outra.
PROJECT_FORMAT = "conciliacao-bancaria"
PROJECT_VERSION = 1


@dataclass
class MatchRecord:
    """Uma associacao entre lancamentos do banco e do ERP dentro da sessao."""

    id: str
    tier: Optional[int]  # None quando criado manualmente
    rule_name: str
    status: str  # AUTO | SUGGESTED | CONFIRMED | MANUAL
    bank_ids: List[str]
    erp_ids: List[str]
    confidence: float
    delta_value: float
    delta_days: int
    reason: str
    user: str = ""

    def to_dict(self) -> Dict:
        return {
            "id": self.id,
            "tier": self.tier,
            "rule_name": self.rule_name,
            "status": self.status,
            "bank_ids": list(self.bank_ids),
            "erp_ids": list(self.erp_ids),
            "confidence": self.confidence,
            "delta_value": self.delta_value,
            "delta_days": self.delta_days,
            "reason": self.reason,
            "user": self.user,
        }


@dataclass
class BankFeeRecord:
    """Um lancamento do banco baixado diretamente como despesa (tarifa/IOF/juros)."""

    id: str
    bank_id: str
    category: str
    user: str
    detail: str = ""

    def to_dict(self) -> Dict:
        return {
            "id": self.id,
            "bank_id": self.bank_id,
            "category": self.category,
            "user": self.user,
            "detail": self.detail,
        }


@dataclass
class ReconciliationSession:
    """Estado completo de uma conciliacao em andamento."""

    config: MatchingConfig = field(default_factory=MatchingConfig)
    statement: Optional[OFXStatement] = None
    bank_by_id: Dict[str, BankTransaction] = field(default_factory=dict)
    erp_by_id: Dict[str, ERPEntry] = field(default_factory=dict)
    matches: List[MatchRecord] = field(default_factory=list)
    bank_fees: List[BankFeeRecord] = field(default_factory=list)
    audit: AuditLog = field(default_factory=AuditLog)
    _match_seq: int = 0
    _fee_seq: int = 0

    # --------------------------------------------------------------- Ingestao ---

    def load_ofx(self, source: Union[str, Path, bytes, IO]) -> OFXStatement:
        self.statement = parse_ofx(source)
        self.bank_by_id = {f"B{i}": t for i, t in enumerate(self.statement.transactions)}
        return self.statement

    def load_erp(
        self,
        source: Union[str, Path, bytes, IO],
        kind: str,
        source_file: str = "",
        column_map: Optional[Dict[str, str]] = None,
    ) -> List[ERPEntry]:
        entries = parse_erp_file(
            source, kind=kind, source_file=source_file, column_map=column_map  # type: ignore[arg-type]
        )
        start = len(self.erp_by_id)
        for offset, entry in enumerate(entries):
            self.erp_by_id[f"E{start + offset}"] = entry
        return entries

    # --------------------------------------------------------------- Matching ---

    def run_engine(self, user: str = "sistema") -> None:
        """Roda o motor e registra as baixas automaticas no log de auditoria.

        Reexecutar substitui apenas os matches gerados pelo motor (AUTO e
        SUGGESTED); matches confirmados/manuais e tarifas ja lancadas sao
        preservados, e seus lancamentos ficam de fora do pool do motor.
        """
        self.matches = [m for m in self.matches if m.status in ("CONFIRMED", "MANUAL")]
        self._match_seq = len(self.matches)

        consumed_bank = self._consumed_bank_ids()
        consumed_erp = self._consumed_erp_ids()

        bank_pool = [t for bid, t in self.bank_by_id.items() if bid not in consumed_bank]
        erp_pool = [e for eid, e in self.erp_by_id.items() if eid not in consumed_erp]

        result = run_matching_engine(bank_pool, erp_pool, self.config)

        bank_id_of = {id(t): bid for bid, t in self.bank_by_id.items()}
        erp_id_of = {id(e): eid for eid, e in self.erp_by_id.items()}

        for m in result.matches:
            bank_ids = [bank_id_of[id(t)] for t in m.bank_transactions]
            erp_ids = [erp_id_of[id(e)] for e in m.erp_entries]
            record = self._new_match_record(
                tier=m.tier,
                rule_name=m.rule_name,
                status=m.status,
                bank_ids=bank_ids,
                erp_ids=erp_ids,
                confidence=m.confidence,
                delta_value=m.delta_value,
                delta_days=m.delta_days,
                reason=m.reason,
            )
            if record.status == "AUTO":
                self.audit.record(
                    user=user,
                    action="AUTO_MATCH",
                    match_type=f"Tier {m.tier} - {m.rule_name}",
                    bank_fitids=[self.bank_by_id[b].fitid for b in bank_ids],
                    erp_doc_ids=[self.erp_by_id[e].doc_id for e in erp_ids],
                    amount=sum(self.bank_by_id[b].amount for b in bank_ids),
                    detail=m.reason,
                )

    # ---------------------------------------------------------- Acoes manuais ---

    def confirm_match(self, match_id: str, user: str) -> MatchRecord:
        """Aceita uma sugestao (Tier 3/4) transformando-a em conciliacao manual."""
        record = self._get_match(match_id)
        if record.status != "SUGGESTED":
            raise ValueError(f"Match {match_id} nao esta em estado de sugestao (atual: {record.status})")
        record.status = "CONFIRMED"
        record.user = user
        self.audit.record(
            user=user,
            action="CONFIRM_MATCH",
            match_type=f"Tier {record.tier} - {record.rule_name} (confirmado)",
            bank_fitids=[self.bank_by_id[b].fitid for b in record.bank_ids],
            erp_doc_ids=[self.erp_by_id[e].doc_id for e in record.erp_ids],
            amount=sum(self.bank_by_id[b].amount for b in record.bank_ids),
            detail=record.reason,
        )
        return record

    def reject_match(self, match_id: str, user: str) -> None:
        """Rejeita uma sugestao; os lancamentos voltam para a fila de pendencias."""
        record = self._get_match(match_id)
        if record.status not in ("SUGGESTED",):
            raise ValueError(f"Somente sugestoes podem ser rejeitadas (match {match_id}: {record.status})")
        self.matches = [m for m in self.matches if m.id != match_id]
        self.audit.record(
            user=user,
            action="REJECT_MATCH",
            match_type=f"Tier {record.tier} - {record.rule_name} (rejeitado)",
            bank_fitids=[self.bank_by_id[b].fitid for b in record.bank_ids],
            erp_doc_ids=[self.erp_by_id[e].doc_id for e in record.erp_ids],
            amount=sum(self.bank_by_id[b].amount for b in record.bank_ids),
            detail="Sugestao rejeitada pelo operador",
        )

    def manual_match(self, bank_ids: List[str], erp_ids: List[str], user: str) -> MatchRecord:
        """Concilia manualmente 1 item do banco com 1..N titulos do ERP.

        Valida que os lancamentos existem e ainda estao livres. Nao exige
        valor exato (o operador pode conciliar com diferenca, ex: tarifa
        embutida), mas registra a diferenca de valor no record e no log.
        """
        if not bank_ids or not erp_ids:
            raise ValueError("Informe ao menos um lancamento do banco e um do ERP")

        free_bank = self._free_bank_ids()
        free_erp = self._free_erp_ids()
        for bid in bank_ids:
            if bid not in self.bank_by_id:
                raise ValueError(f"Lancamento de banco inexistente: {bid}")
            if bid not in free_bank:
                raise ValueError(f"Lancamento de banco {bid} ja esta conciliado/baixado")
        for eid in erp_ids:
            if eid not in self.erp_by_id:
                raise ValueError(f"Titulo de ERP inexistente: {eid}")
            if eid not in free_erp:
                raise ValueError(f"Titulo de ERP {eid} ja esta conciliado")

        bank_total = sum(self.bank_by_id[b].amount for b in bank_ids)
        erp_total = sum(self.erp_by_id[e].amount for e in erp_ids)
        delta_value = round(abs(to_cents(bank_total) - to_cents(erp_total)) / 100, 2)

        record = self._new_match_record(
            tier=None,
            rule_name="Manual",
            status="MANUAL",
            bank_ids=list(bank_ids),
            erp_ids=list(erp_ids),
            confidence=1.0,
            delta_value=delta_value,
            delta_days=0,
            reason=f"Conciliacao manual por {user}"
            + (f"; diferenca de valor R$ {delta_value:.2f}" if delta_value else ""),
            user=user,
        )
        self.audit.record(
            user=user,
            action="MANUAL_MATCH",
            match_type="Manual",
            bank_fitids=[self.bank_by_id[b].fitid for b in bank_ids],
            erp_doc_ids=[self.erp_by_id[e].doc_id for e in erp_ids],
            amount=bank_total,
            detail=record.reason,
        )
        return record

    def write_off_bank_fee(
        self, bank_id: str, category: str, user: str, detail: str = ""
    ) -> BankFeeRecord:
        """Baixa um lancamento do banco como despesa bancaria (tarifa/IOF/juros).

        Usado para debitos do OFX sem titulo correspondente no ERP.
        """
        if bank_id not in self.bank_by_id:
            raise ValueError(f"Lancamento de banco inexistente: {bank_id}")
        if bank_id not in self._free_bank_ids():
            raise ValueError(f"Lancamento de banco {bank_id} ja esta conciliado/baixado")
        if not category.strip():
            raise ValueError("Categoria da despesa e obrigatoria")

        self._fee_seq += 1
        record = BankFeeRecord(
            id=f"F{self._fee_seq}",
            bank_id=bank_id,
            category=category.strip(),
            user=user,
            detail=detail,
        )
        self.bank_fees.append(record)
        self.audit.record(
            user=user,
            action="BANK_FEE",
            match_type="Tarifa Bancaria",
            bank_fitids=[self.bank_by_id[bank_id].fitid],
            erp_doc_ids=[],
            amount=self.bank_by_id[bank_id].amount,
            detail=f"Categoria: {category}" + (f" - {detail}" if detail else ""),
        )
        return record

    def undo_bank_fee(self, fee_id: str, user: str) -> None:
        record = next((f for f in self.bank_fees if f.id == fee_id), None)
        if record is None:
            raise ValueError(f"Tarifa inexistente: {fee_id}")
        self.bank_fees = [f for f in self.bank_fees if f.id != fee_id]
        self.audit.record(
            user=user,
            action="UNDO",
            match_type="Tarifa Bancaria (desfeita)",
            bank_fitids=[self.bank_by_id[record.bank_id].fitid],
            erp_doc_ids=[],
            amount=self.bank_by_id[record.bank_id].amount,
            detail=f"Baixa de tarifa desfeita ({record.category})",
        )

    # --------------------------------------------------------------- Consultas ---

    def pending_bank(self) -> List[str]:
        free = self._free_bank_ids()
        return [bid for bid in self.bank_by_id if bid in free]

    def pending_erp(self) -> List[str]:
        free = self._free_erp_ids()
        return [eid for eid in self.erp_by_id if eid in free]

    def suggestions(self) -> List[MatchRecord]:
        return [m for m in self.matches if m.status == "SUGGESTED"]

    def summary(self) -> Dict:
        """Metricas de topo do painel de resumo."""
        total_bank = len(self.bank_by_id)
        total_erp = len(self.erp_by_id)

        settled_matches = [m for m in self.matches if m.status in SETTLED_STATUSES]
        auto_matches = [m for m in self.matches if m.status == "AUTO"]

        auto_bank_count = sum(len(m.bank_ids) for m in auto_matches)
        settled_bank_count = sum(len(m.bank_ids) for m in settled_matches) + len(self.bank_fees)

        pending_bank_ids = self.pending_bank()
        pending_erp_ids = self.pending_erp()
        pending_bank_value = round(sum(self.bank_by_id[b].amount for b in pending_bank_ids), 2)
        pending_erp_value = round(sum(self.erp_by_id[e].amount for e in pending_erp_ids), 2)

        pct_auto = round(100 * auto_bank_count / total_bank, 1) if total_bank else 0.0
        pct_settled = round(100 * settled_bank_count / total_bank, 1) if total_bank else 0.0

        summary: Dict = {
            "total_bank_transactions": total_bank,
            "total_erp_entries": total_erp,
            "auto_reconciled_count": auto_bank_count,
            "settled_bank_count": settled_bank_count,
            "pct_auto_reconciled": pct_auto,
            "pct_settled": pct_settled,
            "suggestions_count": len(self.suggestions()),
            "pending_bank_count": len(pending_bank_ids),
            "pending_erp_count": len(pending_erp_ids),
            "pending_bank_value": pending_bank_value,
            "pending_erp_value": pending_erp_value,
            "bank_fees_count": len(self.bank_fees),
        }
        if self.statement is not None:
            stmt = self.statement
            summary["opening_balance"] = stmt.opening_balance
            summary["closing_balance"] = stmt.closing_balance
            summary["closing_balance_date"] = stmt.closing_balance_date
            summary["currency"] = stmt.currency
            # Validacao/transparencia da ancora: aritmetica saldo inicial +
            # creditos - debitos = saldo final, e alerta de FITID duplicado.
            sum_credits = round(sum(t.amount for t in stmt.transactions if t.amount > 0), 2)
            sum_debits = round(sum(t.amount for t in stmt.transactions if t.amount < 0), 2)
            summary["sum_credits"] = sum_credits
            summary["sum_debits"] = sum_debits
            summary["sum_transactions"] = stmt.sum_transactions
            summary["duplicate_fitids"] = list(stmt.duplicate_fitids)
            summary["duplicate_fitids_count"] = len(stmt.duplicate_fitids)
            # Consistencia: saldo inicial + soma == saldo final (com tolerancia de 1 centavo).
            summary["balance_ok"] = (
                abs(to_cents(stmt.opening_balance + stmt.sum_transactions) - to_cents(stmt.closing_balance)) <= 1
                and not stmt.duplicate_fitids
            )
        return summary

    def state_dict(self) -> Dict:
        """Snapshot serializavel do estado, consumido pela API/UI."""
        return {
            "summary": self.summary(),
            "matches": [m.to_dict() for m in self.matches],
            "bank_fees": [f.to_dict() for f in self.bank_fees],
            "pending_bank": [
                self._bank_dict(bid) for bid in self.pending_bank()
            ],
            "pending_erp": [
                self._erp_dict(eid) for eid in self.pending_erp()
            ],
            "bank_by_id": {bid: self._bank_dict(bid) for bid in self.bank_by_id},
            "erp_by_id": {eid: self._erp_dict(eid) for eid in self.erp_by_id},
            "audit": self.audit.to_list(),
        }

    # ------------------------------------------------------------- Persistencia ---

    def to_project(self, operator: str = "") -> Dict:
        """Serializa a sessao inteira para o formato .concil.json (versionado).

        Preserva o estado completo - extrato, titulos, matches, tarifas e log
        de auditoria - para retomar a conciliacao exatamente de onde parou.
        """
        return {
            "format": PROJECT_FORMAT,
            "version": PROJECT_VERSION,
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "operator": operator,
            "config": asdict(self.config),
            "statement": asdict(self.statement) if self.statement is not None else None,
            "bank_by_id": {bid: asdict(t) for bid, t in self.bank_by_id.items()},
            "erp_by_id": {eid: asdict(e) for eid, e in self.erp_by_id.items()},
            "matches": [m.to_dict() for m in self.matches],
            "bank_fees": [f.to_dict() for f in self.bank_fees],
            "audit": self.audit.to_list(),
            "match_seq": self._match_seq,
            "fee_seq": self._fee_seq,
        }

    @classmethod
    def from_project(cls, data: Dict) -> "ReconciliationSession":
        """Reconstroi uma sessao a partir de um projeto .concil.json."""
        if not isinstance(data, dict) or data.get("format") != PROJECT_FORMAT:
            raise ValueError("Arquivo de projeto invalido (formato nao reconhecido).")
        version = data.get("version")
        if version != PROJECT_VERSION:
            raise ValueError(f"Versao de projeto nao suportada: {version}")

        session = cls()
        if data.get("config"):
            session.config = MatchingConfig(**data["config"])

        stmt_data = data.get("statement")
        if stmt_data:
            stmt_fields = {k: v for k, v in stmt_data.items() if k != "transactions"}
            transactions = [BankTransaction(**t) for t in stmt_data.get("transactions", [])]
            session.statement = OFXStatement(transactions=transactions, **stmt_fields)

        session.bank_by_id = {bid: BankTransaction(**t) for bid, t in (data.get("bank_by_id") or {}).items()}
        session.erp_by_id = {eid: ERPEntry(**e) for eid, e in (data.get("erp_by_id") or {}).items()}
        session.matches = [MatchRecord(**m) for m in (data.get("matches") or [])]
        session.bank_fees = [BankFeeRecord(**f) for f in (data.get("bank_fees") or [])]
        session.audit = AuditLog.from_list(data.get("audit"))
        session._match_seq = data.get("match_seq", len(session.matches))
        session._fee_seq = data.get("fee_seq", len(session.bank_fees))
        return session

    # ----------------------------------------------------------------- Internos ---

    def _new_match_record(self, **kwargs) -> MatchRecord:
        self._match_seq += 1
        record = MatchRecord(id=f"M{self._match_seq}", **kwargs)
        self.matches.append(record)
        return record

    def _get_match(self, match_id: str) -> MatchRecord:
        record = next((m for m in self.matches if m.id == match_id), None)
        if record is None:
            raise ValueError(f"Match inexistente: {match_id}")
        return record

    def _consumed_bank_ids(self) -> set:
        """Ids de banco presos em matches confirmados/manuais ou tarifas."""
        ids = set()
        for m in self.matches:
            if m.status in ("CONFIRMED", "MANUAL"):
                ids.update(m.bank_ids)
        ids.update(f.bank_id for f in self.bank_fees)
        return ids

    def _consumed_erp_ids(self) -> set:
        ids = set()
        for m in self.matches:
            if m.status in ("CONFIRMED", "MANUAL"):
                ids.update(m.erp_ids)
        return ids

    def _free_bank_ids(self) -> set:
        """Banco disponivel: fora de qualquer match (inclusive sugestoes) e tarifas."""
        used = set()
        for m in self.matches:
            used.update(m.bank_ids)
        used.update(f.bank_id for f in self.bank_fees)
        return set(self.bank_by_id) - used

    def _free_erp_ids(self) -> set:
        used = set()
        for m in self.matches:
            used.update(m.erp_ids)
        return set(self.erp_by_id) - used

    def _bank_dict(self, bid: str) -> Dict:
        t = self.bank_by_id[bid]
        return {
            "id": bid,
            "fitid": t.fitid,
            "date": t.date,
            "amount": t.amount,
            "memo": t.memo_raw,
            "trn_type": t.trn_type,
        }

    def _erp_dict(self, eid: str) -> Dict:
        e = self.erp_by_id[eid]
        return {
            "id": eid,
            "doc_id": e.doc_id,
            "date": e.date,
            "amount": e.amount,
            "description": e.description_raw,
            "party": e.party_raw,
            "document_ref": e.document_ref,
            "kind": e.kind,
        }

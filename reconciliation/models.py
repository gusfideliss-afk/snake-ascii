"""Estruturas de dados compartilhadas entre parsers, matching engine e UI."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Literal, Optional

ERPKind = Literal["PAGAR", "RECEBER"]


@dataclass
class BankTransaction:
    """Uma linha <STMTTRN> do extrato OFX, ja normalizada."""

    fitid: str
    date: str  # YYYY-MM-DD (DTPOSTED)
    amount: float  # negativo = debito, positivo = credito
    memo: str  # normalizado (maiusculo, sem acento)
    memo_raw: str
    trn_type: str = ""  # DEBIT, CREDIT, FEE, INT, etc. (campo OFX TRNTYPE)
    source: str = "OFX"


@dataclass
class OFXStatement:
    """Extrato bancario completo, com as ancoras de saldo preservadas."""

    bank_id: str
    account_id: str
    currency: str
    period_start: Optional[str]
    period_end: Optional[str]
    closing_balance: float  # LEDGERBAL do OFX - ancora inalteravel
    closing_balance_date: Optional[str]
    opening_balance: float  # derivado: closing_balance - soma(transacoes)
    transactions: List[BankTransaction] = field(default_factory=list)
    sum_transactions: float = 0.0  # soma dos valores das transacoes do periodo
    duplicate_fitids: List[str] = field(default_factory=list)  # FITIDs repetidos (alerta de auditoria)


@dataclass
class ERPEntry:
    """Um titulo de Contas a Pagar ou Contas a Receber do ERP, normalizado."""

    doc_id: str
    date: str  # YYYY-MM-DD (data de pagamento/recebimento ou vencimento)
    amount: float  # negativo para PAGAR, positivo para RECEBER
    description: str  # normalizado
    description_raw: str
    party: str  # cliente/fornecedor, normalizado
    party_raw: str
    document_ref: str  # NSU/CNPJ/CPF/numero do documento, apenas digitos
    kind: ERPKind
    source_file: str


MatchStatus = Literal["AUTO", "SUGGESTED"]
MatchTier = Literal[1, 2, 3, 4]


@dataclass
class MatchResult:
    """Resultado de uma regra do motor de matching (Tier 1 a 4)."""

    tier: MatchTier
    rule_name: str
    bank_transactions: List[BankTransaction]
    erp_entries: List[ERPEntry]
    confidence: float  # 0.0 a 1.0
    status: MatchStatus  # AUTO = baixa automatica, SUGGESTED = fila de sugestoes
    delta_value: float  # diferenca absoluta entre soma banco e soma ERP
    delta_days: int  # diferenca em dias uteis entre as datas usadas no match
    reason: str  # explicacao legivel, usada no log de auditoria


@dataclass
class MatchingResult:
    """Saida completa de uma execucao do motor de matching."""

    matches: List[MatchResult] = field(default_factory=list)
    unmatched_bank: List[BankTransaction] = field(default_factory=list)
    unmatched_erp: List[ERPEntry] = field(default_factory=list)

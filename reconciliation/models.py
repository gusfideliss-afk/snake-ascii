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

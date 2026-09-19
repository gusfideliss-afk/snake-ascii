"""Parser de extrato bancario OFX.

Implementado via extracao por regex em vez de uma biblioteca de terceiros
(ofxparse) porque a maioria dos bancos brasileiros exporta OFX 1.x em SGML,
com tags sem fechamento (ex: ``<DTPOSTED>20240115``). Regex sobre o texto
bruto lida com esse formato e com o OFX 2.x (XML) igualmente, de forma
100% deterministica.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import IO, List, Optional, Union

from reconciliation.models import BankTransaction, OFXStatement
from reconciliation.normalization import normalize_amount, normalize_text, parse_date_to_iso

_STMTTRN_RE = re.compile(r"<STMTTRN>(.*?)</STMTTRN>", re.IGNORECASE | re.DOTALL)
_BANKTRANLIST_RE = re.compile(r"<BANKTRANLIST>(.*?)</BANKTRANLIST>", re.IGNORECASE | re.DOTALL)
_LEDGERBAL_RE = re.compile(r"<LEDGERBAL>(.*?)</LEDGERBAL>", re.IGNORECASE | re.DOTALL)
_BANKACCTFROM_RE = re.compile(r"<(?:BANKACCTFROM|CCACCTFROM)>(.*?)</(?:BANKACCTFROM|CCACCTFROM)>", re.IGNORECASE | re.DOTALL)


def _tag(block: str, tag: str) -> Optional[str]:
    """Extrai o conteudo de uma tag SGML/XML nao necessariamente fechada."""
    match = re.search(rf"<{tag}>\s*([^<\r\n]*)", block, re.IGNORECASE)
    if not match:
        return None
    value = match.group(1).strip()
    return value or None


def _read_text(source: Union[str, Path, bytes, IO]) -> str:
    if isinstance(source, (str, Path)) and not str(source).lstrip().startswith("<"):
        raw = Path(source).read_bytes()
    elif isinstance(source, bytes):
        raw = source
    elif hasattr(source, "read"):
        raw = source.read()
        if isinstance(raw, str):
            return raw
    else:
        # String que ja contem o conteudo do OFX (nao um caminho de arquivo).
        return str(source)

    for encoding in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_transaction(block: str) -> BankTransaction:
    fitid = _tag(block, "FITID") or ""
    dtposted = _tag(block, "DTPOSTED")
    trnamt = _tag(block, "TRNAMT")
    memo = _tag(block, "MEMO") or _tag(block, "NAME") or _tag(block, "PAYEE") or ""
    trn_type = (_tag(block, "TRNTYPE") or "").upper()

    if dtposted is None:
        raise ValueError(f"STMTTRN sem DTPOSTED: {block!r}")
    if trnamt is None:
        raise ValueError(f"STMTTRN sem TRNAMT (FITID={fitid}): {block!r}")

    return BankTransaction(
        fitid=fitid,
        date=parse_date_to_iso(dtposted),
        amount=normalize_amount(trnamt),
        memo=normalize_text(memo),
        memo_raw=memo,
        trn_type=trn_type,
    )


def parse_ofx(source: Union[str, Path, bytes, IO]) -> OFXStatement:
    """Le um arquivo OFX e retorna um OFXStatement com transacoes normalizadas.

    O saldo final (closing_balance) e a data-base (closing_balance_date) sao
    lidos diretamente de <LEDGERBAL> do arquivo e tratados como ancora
    inalteravel. O saldo inicial (opening_balance) e derivado subtraindo a
    soma das transacoes do saldo final, pois o OFX padrao nao traz um saldo
    de abertura explicito.
    """
    content = _read_text(source)

    transactions = [_parse_transaction(m) for m in _STMTTRN_RE.findall(content)]
    transactions.sort(key=lambda t: (t.date, t.fitid))

    tranlist_match = _BANKTRANLIST_RE.search(content)
    period_start = period_end = None
    if tranlist_match:
        tranlist_block = tranlist_match.group(1)
        header = tranlist_block.split("<STMTTRN>")[0]
        dtstart = _tag(header, "DTSTART")
        dtend = _tag(header, "DTEND")
        period_start = parse_date_to_iso(dtstart) if dtstart else None
        period_end = parse_date_to_iso(dtend) if dtend else None

    ledger_match = _LEDGERBAL_RE.search(content)
    if not ledger_match:
        raise ValueError("Arquivo OFX sem <LEDGERBAL> - saldo final e obrigatorio como ancora de auditoria")
    ledger_block = ledger_match.group(1)
    balamt = _tag(ledger_block, "BALAMT")
    dtasof = _tag(ledger_block, "DTASOF")
    if balamt is None:
        raise ValueError("<LEDGERBAL> sem <BALAMT>")
    closing_balance = normalize_amount(balamt)
    closing_balance_date = parse_date_to_iso(dtasof) if dtasof else None

    sum_transactions = normalize_amount(sum(t.amount for t in transactions))
    opening_balance = normalize_amount(closing_balance - sum_transactions)

    # Validacao de integridade: FITIDs repetidos indicam a mesma transacao
    # importada duas vezes, o que corromperia a soma e o saldo derivado.
    # FITIDs vazios sao ignorados (alguns bancos nao preenchem).
    seen: set = set()
    duplicate_fitids: List[str] = []
    for t in transactions:
        if not t.fitid:
            continue
        if t.fitid in seen and t.fitid not in duplicate_fitids:
            duplicate_fitids.append(t.fitid)
        seen.add(t.fitid)

    acct_match = _BANKACCTFROM_RE.search(content)
    bank_id = _tag(acct_match.group(1), "BANKID") if acct_match else None
    account_id = _tag(acct_match.group(1), "ACCTID") if acct_match else None
    currency = _tag(content, "CURDEF") or "BRL"

    return OFXStatement(
        bank_id=bank_id or "",
        account_id=account_id or "",
        currency=currency,
        period_start=period_start,
        period_end=period_end,
        closing_balance=closing_balance,
        closing_balance_date=closing_balance_date,
        opening_balance=opening_balance,
        transactions=transactions,
        sum_transactions=sum_transactions,
        duplicate_fitids=duplicate_fitids,
    )

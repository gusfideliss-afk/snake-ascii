"""Motor de matching determinístico: extrato OFX x titulos do ERP.

Executa, nesta ordem, as 4 camadas descritas no plano de conciliacao. Cada
camada so enxerga o que sobrou das camadas anteriores, e a ordem de
iteracao e sempre a mesma (ordenada por data e depois por identificador),
de modo que o mesmo par de arquivos produz sempre o mesmo resultado.

Tier 1 - Exact Match: valor e data identicos + referencia (doc/NSU/CNPJ)
         localizada no memo do banco. Baixa automatica (confianca 1.0).
Tier 2 - Temporal Match: valor identico, data proxima (janela de dias
         uteis). Baixa automatica dentro da janela curta, sugestao na
         janela estendida.
Tier 3 - Fuzzy Reference Match: valor dentro de tolerancia (<= R$ 0,05) e
         similaridade textual (Levenshtein/rapidfuzz) acima do limiar.
         Sempre vai para a fila de sugestoes.
Tier 4 - Combinatorial Match (subset sum): uma transacao do banco cujo
         valor e igual a soma de N titulos do ERP dentro de uma janela de
         dias. Sempre vai para a fila de sugestoes.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import date, timedelta
from typing import List, Optional, Tuple

from rapidfuzz import fuzz

from reconciliation.models import BankTransaction, ERPEntry, MatchingResult, MatchResult
from reconciliation.normalization import normalize_text, only_digits


@dataclass
class MatchingConfig:
    tier2_auto_business_days: int = 3
    tier2_max_business_days: int = 5
    tier3_value_tolerance: float = 0.05
    tier3_similarity_threshold: float = 80.0
    tier4_max_business_days: int = 5
    tier4_max_combination_size: int = 6
    tier4_max_candidates: int = 20


def _cents(amount: float) -> int:
    return int(round(amount * 100))


def _business_days_delta(date_a: str, date_b: str) -> int:
    """Numero de dias uteis (seg-sex) estritamente entre duas datas ISO."""
    d1 = date.fromisoformat(date_a)
    d2 = date.fromisoformat(date_b)
    if d1 > d2:
        d1, d2 = d2, d1
    days = 0
    current = d1
    while current < d2:
        current += timedelta(days=1)
        if current.weekday() < 5:
            days += 1
    return days


def _reference_matches(bank: BankTransaction, erp: ERPEntry) -> Optional[str]:
    """Retorna a referencia encontrada (para o log) ou None se nao houver."""
    bank_digits = only_digits(bank.memo_raw) or only_digits(bank.fitid)

    if erp.document_ref and bank_digits and erp.document_ref in bank_digits:
        return erp.document_ref

    if erp.doc_id:
        doc_digits = only_digits(erp.doc_id)
        if doc_digits and bank_digits and doc_digits in bank_digits:
            return erp.doc_id
        doc_norm = normalize_text(erp.doc_id)
        if doc_norm and doc_norm in bank.memo:
            return erp.doc_id

    return None


def _text_similarity(bank: BankTransaction, erp: ERPEntry) -> float:
    candidates = [text for text in (erp.party, erp.description) if text]
    if not candidates or not bank.memo:
        return 0.0
    return max(fuzz.token_set_ratio(bank.memo, text) for text in candidates)


def match_tier1_exact(
    bank_pool: List[BankTransaction], erp_pool: List[ERPEntry]
) -> Tuple[List[MatchResult], List[BankTransaction], List[ERPEntry]]:
    """Valor exato + data identica + referencia (doc/NSU/CNPJ) no memo."""
    matches: List[MatchResult] = []
    matched_bank_ids = set()
    matched_erp_ids = set()

    sorted_bank = sorted(bank_pool, key=lambda t: (t.date, t.fitid))
    sorted_erp = sorted(erp_pool, key=lambda e: (e.date, e.doc_id))

    for bank in sorted_bank:
        for erp in sorted_erp:
            if id(erp) in matched_erp_ids:
                continue
            if erp.date != bank.date or _cents(erp.amount) != _cents(bank.amount):
                continue
            reference = _reference_matches(bank, erp)
            if reference is None:
                continue

            matches.append(
                MatchResult(
                    tier=1,
                    rule_name="Exact Match",
                    bank_transactions=[bank],
                    erp_entries=[erp],
                    confidence=1.0,
                    status="AUTO",
                    delta_value=0.0,
                    delta_days=0,
                    reason=f"Valor e data identicos; referencia '{reference}' localizada no memo do banco.",
                )
            )
            matched_bank_ids.add(id(bank))
            matched_erp_ids.add(id(erp))
            break

    remaining_bank = [t for t in bank_pool if id(t) not in matched_bank_ids]
    remaining_erp = [e for e in erp_pool if id(e) not in matched_erp_ids]
    return matches, remaining_bank, remaining_erp


def match_tier2_temporal(
    bank_pool: List[BankTransaction],
    erp_pool: List[ERPEntry],
    config: MatchingConfig,
) -> Tuple[List[MatchResult], List[BankTransaction], List[ERPEntry]]:
    """Valor exato + data dentro da janela de compensacao (dias uteis)."""
    matches: List[MatchResult] = []
    matched_bank_ids = set()
    matched_erp_ids = set()

    sorted_bank = sorted(bank_pool, key=lambda t: (t.date, t.fitid))
    sorted_erp = sorted(erp_pool, key=lambda e: (e.date, e.doc_id))

    for bank in sorted_bank:
        best_erp: Optional[ERPEntry] = None
        best_delta = None

        for erp in sorted_erp:
            if id(erp) in matched_erp_ids or _cents(erp.amount) != _cents(bank.amount):
                continue
            delta = _business_days_delta(bank.date, erp.date)
            if delta > config.tier2_max_business_days:
                continue
            if best_delta is None or delta < best_delta:
                best_erp, best_delta = erp, delta

        if best_erp is None:
            continue

        status = "AUTO" if best_delta <= config.tier2_auto_business_days else "SUGGESTED"
        confidence = 0.95 if status == "AUTO" else 0.85

        matches.append(
            MatchResult(
                tier=2,
                rule_name="Temporal Match",
                bank_transactions=[bank],
                erp_entries=[best_erp],
                confidence=confidence,
                status=status,
                delta_value=0.0,
                delta_days=best_delta,
                reason=(
                    f"Valor identico; datas {bank.date} (banco) e {best_erp.date} (ERP) "
                    f"distam {best_delta} dia(s) util(eis)."
                ),
            )
        )
        matched_bank_ids.add(id(bank))
        matched_erp_ids.add(id(best_erp))

    remaining_bank = [t for t in bank_pool if id(t) not in matched_bank_ids]
    remaining_erp = [e for e in erp_pool if id(e) not in matched_erp_ids]
    return matches, remaining_bank, remaining_erp


def match_tier3_fuzzy(
    bank_pool: List[BankTransaction],
    erp_pool: List[ERPEntry],
    config: MatchingConfig,
) -> Tuple[List[MatchResult], List[BankTransaction], List[ERPEntry]]:
    """Valor dentro de tolerancia + similaridade textual acima do limiar."""
    matches: List[MatchResult] = []
    matched_bank_ids = set()
    matched_erp_ids = set()

    tolerance_cents = _cents(config.tier3_value_tolerance)
    sorted_bank = sorted(bank_pool, key=lambda t: (t.date, t.fitid))
    sorted_erp = sorted(erp_pool, key=lambda e: (e.date, e.doc_id))

    for bank in sorted_bank:
        best_erp: Optional[ERPEntry] = None
        best_similarity = -1.0
        best_delta_value = 0.0

        for erp in sorted_erp:
            if id(erp) in matched_erp_ids:
                continue
            if (erp.amount > 0) != (bank.amount > 0):
                continue
            delta_cents = abs(_cents(erp.amount) - _cents(bank.amount))
            if delta_cents > tolerance_cents:
                continue
            similarity = _text_similarity(bank, erp)
            if similarity < config.tier3_similarity_threshold:
                continue
            if similarity > best_similarity:
                best_erp, best_similarity = erp, similarity
                best_delta_value = delta_cents / 100

        if best_erp is None:
            continue

        matches.append(
            MatchResult(
                tier=3,
                rule_name="Fuzzy Reference Match",
                bank_transactions=[bank],
                erp_entries=[best_erp],
                confidence=round(min(best_similarity, 99.0) / 100, 2),
                status="SUGGESTED",
                delta_value=round(best_delta_value, 2),
                delta_days=_business_days_delta(bank.date, best_erp.date),
                reason=(
                    f"Similaridade textual {best_similarity:.0f}% entre memo do banco e "
                    f"'{best_erp.party or best_erp.description}'; diferenca de valor R$ {best_delta_value:.2f}."
                ),
            )
        )
        matched_bank_ids.add(id(bank))
        matched_erp_ids.add(id(best_erp))

    remaining_bank = [t for t in bank_pool if id(t) not in matched_bank_ids]
    remaining_erp = [e for e in erp_pool if id(e) not in matched_erp_ids]
    return matches, remaining_bank, remaining_erp


def match_tier4_combinatorial(
    bank_pool: List[BankTransaction],
    erp_pool: List[ERPEntry],
    config: MatchingConfig,
) -> Tuple[List[MatchResult], List[BankTransaction], List[ERPEntry]]:
    """1 lote do banco = soma exata de N titulos do ERP (subset sum)."""
    matches: List[MatchResult] = []
    matched_bank_ids = set()
    matched_erp_ids = set()

    sorted_bank = sorted(bank_pool, key=lambda t: (t.date, t.fitid))

    for bank in sorted_bank:
        candidates = sorted(
            (
                erp
                for erp in erp_pool
                if id(erp) not in matched_erp_ids
                and (erp.amount > 0) == (bank.amount > 0)
                and _business_days_delta(bank.date, erp.date) <= config.tier4_max_business_days
            ),
            key=lambda e: (e.date, e.doc_id),
        )

        if len(candidates) < 2 or len(candidates) > config.tier4_max_candidates:
            continue

        target_cents = _cents(bank.amount)
        max_size = min(len(candidates), config.tier4_max_combination_size)
        found_combo: Optional[Tuple[ERPEntry, ...]] = None

        for size in range(2, max_size + 1):
            for combo in itertools.combinations(candidates, size):
                if sum(_cents(e.amount) for e in combo) == target_cents:
                    found_combo = combo
                    break
            if found_combo is not None:
                break

        if found_combo is None:
            continue

        doc_ids = ", ".join(e.doc_id or "?" for e in found_combo)
        matches.append(
            MatchResult(
                tier=4,
                rule_name="Combinatorial Match",
                bank_transactions=[bank],
                erp_entries=list(found_combo),
                confidence=0.75,
                status="SUGGESTED",
                delta_value=0.0,
                delta_days=max(_business_days_delta(bank.date, e.date) for e in found_combo),
                reason=f"Soma de {len(found_combo)} titulo(s) do ERP ({doc_ids}) bate com o lote do banco.",
            )
        )
        matched_bank_ids.add(id(bank))
        matched_erp_ids.update(id(e) for e in found_combo)

    remaining_bank = [t for t in bank_pool if id(t) not in matched_bank_ids]
    remaining_erp = [e for e in erp_pool if id(e) not in matched_erp_ids]
    return matches, remaining_bank, remaining_erp


def run_matching_engine(
    bank_transactions: List[BankTransaction],
    erp_entries: List[ERPEntry],
    config: Optional[MatchingConfig] = None,
) -> MatchingResult:
    """Executa Tier 1 a 4 em sequencia, cada um sobre o que sobrou do anterior."""
    config = config or MatchingConfig()

    all_matches: List[MatchResult] = []
    bank_pool, erp_pool = list(bank_transactions), list(erp_entries)

    for tier_fn in (
        match_tier1_exact,
        lambda b, e: match_tier2_temporal(b, e, config),
        lambda b, e: match_tier3_fuzzy(b, e, config),
        lambda b, e: match_tier4_combinatorial(b, e, config),
    ):
        tier_matches, bank_pool, erp_pool = tier_fn(bank_pool, erp_pool)
        all_matches.extend(tier_matches)

    return MatchingResult(matches=all_matches, unmatched_bank=bank_pool, unmatched_erp=erp_pool)

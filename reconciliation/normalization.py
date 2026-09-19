"""Normalizacao determinística de texto, datas e valores monetários.

Todo dado que entra no motor de matching passa por aqui primeiro, para que
Tier 1/2/3/4 comparem sempre o mesmo formato (string maiuscula sem acento,
data ISO, valor float com 2 casas).
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional, Union

_WHITESPACE_RE = re.compile(r"\s+")
_NON_ALNUM_SPACE_RE = re.compile(r"[^A-Z0-9 ]")

# Formatos de data aceitos, na ordem em que sao tentados.
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d/%m/%y",
    "%Y/%m/%d",
    "%Y%m%d",
)


def remove_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def normalize_text(text: Optional[str]) -> str:
    """Maiusculo, sem acento, sem pontuacao, espacos colapsados."""
    if text is None:
        return ""
    text = remove_accents(str(text)).upper()
    text = _NON_ALNUM_SPACE_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def parse_date_to_iso(value: Union[str, date, datetime, None]) -> str:
    """Converte data (string em varios formatos, date/datetime/Timestamp) para YYYY-MM-DD.

    Levanta ValueError se a data nao puder ser reconhecida - o motor de
    conciliacao e determinístico e nao deve inferir datas ambiguas.
    """
    if value is None:
        raise ValueError("Data ausente")

    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()

    text = str(value).strip()
    if not text:
        raise ValueError("Data vazia")

    # OFX costuma trazer DTPOSTED como 20240115120000[-3:BRT] ou 20240115.
    ofx_match = re.match(r"^(\d{8})", text)
    if ofx_match and len(text) >= 8 and text[:8].isdigit():
        candidate = ofx_match.group(1)
        try:
            return datetime.strptime(candidate, "%Y%m%d").date().isoformat()
        except ValueError:
            pass

    for fmt in _DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        year = parsed.year
        if fmt == "%d/%m/%y" and year < 100:
            year += 2000 if year < 70 else 1900
        return date(year, parsed.month, parsed.day).isoformat()

    raise ValueError(f"Formato de data nao reconhecido: {value!r}")


def normalize_amount(value: Union[str, int, float, Decimal, None], *, force_sign: Optional[int] = None) -> float:
    """Converte valor monetario para float com 2 casas decimais.

    Aceita formato BR ("1.234,56"), formato OFX/US ("1234.56", "-100.00")
    e tipos numericos nativos.

    force_sign: se +1 forca valor positivo (recebimento), se -1 forca
    valor negativo (pagamento). O valor absoluto do dado original e
    preservado; apenas o sinal e ajustado, conforme a convencao contabil
    do relatorio de origem (Contas a Pagar sempre negativo, Contas a
    Receber sempre positivo).
    """
    if value is None:
        raise ValueError("Valor ausente")

    if isinstance(value, (int, float, Decimal)):
        decimal_value = Decimal(str(value))
    else:
        text = str(value).strip()
        if not text:
            raise ValueError("Valor vazio")
        text = text.replace("R$", "").replace(" ", "")
        if "," in text and "." in text:
            # Formato BR: milhar com ponto, decimal com virgula.
            text = text.replace(".", "").replace(",", ".")
        elif "," in text:
            text = text.replace(",", ".")
        try:
            decimal_value = Decimal(text)
        except Exception as exc:  # noqa: BLE001 - repassa como erro de dominio
            raise ValueError(f"Valor monetario invalido: {value!r}") from exc

    decimal_value = decimal_value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if force_sign is not None:
        decimal_value = abs(decimal_value) * (1 if force_sign >= 0 else -1)

    return float(decimal_value)


def only_digits(text: Optional[str]) -> str:
    """Extrai apenas digitos (uso em CNPJ/CPF/documentos)."""
    if not text:
        return ""
    return re.sub(r"\D", "", str(text))


def to_cents(amount: float) -> int:
    """Converte valor float para inteiro de centavos, evitando erros de ponto flutuante.

    Comparacoes de valor monetario no motor de matching sao feitas em
    centavos inteiros para serem exatas e deterministicas.
    """
    return int(round(amount * 100))


def business_days_between(date_a: str, date_b: str, skip_holidays: bool = True) -> int:
    """Numero de dias uteis estritamente entre duas datas ISO.

    A ordem das datas nao importa; o resultado e sempre >= 0. Alem dos fins
    de semana, pula feriados bancarios nacionais (skip_holidays=True), pois
    a compensacao no Brasil nao ocorre nesses dias. Passe skip_holidays=False
    para o comportamento antigo (apenas seg-sex).
    """
    # Import local para evitar ciclo (holidays nao depende de normalization).
    from reconciliation.holidays import is_holiday

    d1 = date.fromisoformat(date_a)
    d2 = date.fromisoformat(date_b)
    if d1 > d2:
        d1, d2 = d2, d1
    days = 0
    current = d1
    while current < d2:
        current += timedelta(days=1)
        if current.weekday() >= 5:
            continue
        if skip_holidays and is_holiday(current):
            continue
        days += 1
    return days

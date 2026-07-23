"""Feriados bancarios nacionais brasileiros, para o calculo de dias uteis.

O motor de matching usa a janela de compensacao em dias uteis (Tier 2 e 4).
No Brasil a compensacao nao ocorre em fins de semana nem em feriados
bancarios nacionais, entao considerar apenas seg-sex subestima a janela
real (ex.: um pagamento na sexta antes do Carnaval so compensa na
quarta-feira seguinte).

Escopo: feriados NACIONAIS (fixos + moveis derivados da Pascoa) e os
feriados bancarios moveis que os bancos nao operam (Carnaval seg/ter,
Sexta-feira Santa, Corpus Christi). Feriados estaduais/municipais ficam
fora - variam por praca e nao sao deterministicos sem tabela regional.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import FrozenSet


def easter_sunday(year: int) -> date:
    """Domingo de Pascoa (algoritmo Anonimo Gregoriano / Meeus-Jones-Butcher)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@lru_cache(maxsize=None)
def national_holidays(year: int) -> FrozenSet[date]:
    """Conjunto de feriados bancarios nacionais no ano informado."""
    fixed = {
        date(year, 1, 1),    # Confraternizacao Universal
        date(year, 4, 21),   # Tiradentes
        date(year, 5, 1),    # Dia do Trabalho
        date(year, 9, 7),    # Independencia
        date(year, 10, 12),  # Nossa Senhora Aparecida
        date(year, 11, 2),   # Finados
        date(year, 11, 15),  # Proclamacao da Republica
        date(year, 12, 25),  # Natal
    }
    if year >= 2024:
        # Consciencia Negra virou feriado nacional (Lei 14.759/2023).
        fixed.add(date(year, 11, 20))

    easter = easter_sunday(year)
    movable = {
        easter - timedelta(days=48),  # Carnaval (segunda)
        easter - timedelta(days=47),  # Carnaval (terca)
        easter - timedelta(days=2),   # Sexta-feira Santa
        easter + timedelta(days=60),  # Corpus Christi
    }
    return frozenset(fixed | movable)


def is_holiday(d: date) -> bool:
    return d in national_holidays(d.year)


def is_business_day(d: date) -> bool:
    """Dia util = seg-sex e nao feriado nacional."""
    return d.weekday() < 5 and not is_holiday(d)

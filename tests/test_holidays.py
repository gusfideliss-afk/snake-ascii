from datetime import date

from reconciliation.holidays import easter_sunday, is_business_day, is_holiday, national_holidays
from reconciliation.normalization import business_days_between


def test_easter_sunday_known_years():
    assert easter_sunday(2024) == date(2024, 3, 31)
    assert easter_sunday(2025) == date(2025, 4, 20)
    assert easter_sunday(2023) == date(2023, 4, 9)


def test_fixed_national_holidays():
    hs = national_holidays(2025)
    assert date(2025, 1, 1) in hs      # Confraternizacao
    assert date(2025, 4, 21) in hs     # Tiradentes
    assert date(2025, 12, 25) in hs    # Natal
    assert date(2025, 9, 7) in hs      # Independencia


def test_movable_holidays_2024():
    hs = national_holidays(2024)
    # Pascoa 2024 = 31/03. Carnaval ter = 13/02, Sexta Santa = 29/03, Corpus Christi = 30/05.
    assert date(2024, 2, 12) in hs     # Carnaval segunda
    assert date(2024, 2, 13) in hs     # Carnaval terca
    assert date(2024, 3, 29) in hs     # Sexta-feira Santa
    assert date(2024, 5, 30) in hs     # Corpus Christi


def test_consciencia_negra_only_from_2024():
    assert date(2024, 11, 20) in national_holidays(2024)
    assert date(2023, 11, 20) not in national_holidays(2023)


def test_is_business_day():
    assert is_business_day(date(2024, 2, 14)) is True   # quarta comum
    assert is_business_day(date(2024, 2, 13)) is False  # Carnaval
    assert is_business_day(date(2024, 2, 10)) is False  # sabado
    assert is_holiday(date(2024, 12, 25)) is True


def test_business_days_between_skips_carnaval():
    # Sexta 09/02 -> quarta 14/02/2024: pula sab, dom, Carnaval seg e ter -> 1 dia util.
    assert business_days_between("2024-02-09", "2024-02-14") == 1
    # Sem feriados (comportamento antigo): seg, ter, qua = 3.
    assert business_days_between("2024-02-09", "2024-02-14", skip_holidays=False) == 3


def test_business_days_between_order_independent():
    assert business_days_between("2024-02-14", "2024-02-09") == business_days_between("2024-02-09", "2024-02-14")

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from name_std import TYPES, name_date, name_ok, propose_name, title  # noqa: E402


def fact(**kw):
    base = {"doc_type": "Письмо", "subject": "О проведении слёта", "direction": "исходящий",
            "number": "12", "correspondent": "Гомельский государственный университет", "add_addressee": True,
            "name_date": "2026-03-05", "date_end": "", "signed_scan": False}
    base.update(kw)
    return base


# --- сборка имени: ожидаемые значения ---

def test_outgoing_letter_with_number_and_addressee():
    n = propose_name(fact(), "scan.pdf")
    assert n == "2026-03-05_Исх-012_Письмо_О-Проведении-Слёта_для_Гомельский-Государственный.pdf"


def test_incoming_without_number_uses_bare_mark():
    n = propose_name(fact(direction="входящий", number="", add_addressee=False), "a.docx")
    assert n.startswith("2026-03-05_Вх_Письмо_")
    assert "_из_Гомельский-Государственный" in n


def test_number_is_zero_padded_to_three_digits():
    assert "_Исх-007_" in propose_name(fact(number="7"), "a.pdf")
    assert "_Исх-012_" in propose_name(fact(number="№ 12"), "a.pdf")


def test_prochee_type_is_dropped_from_name():
    n = propose_name(fact(doc_type="Прочее"), "a.pdf")
    assert "_Прочее" not in n
    assert "_Письмо_" not in n


def test_signed_scan_suffix():
    assert propose_name(fact(signed_scan=True), "a.pdf").endswith("_скан.pdf")


def test_date_range_same_month():
    n = propose_name(fact(name_date="2026-01-05", date_end="2026-01-09"), "a.pdf")
    assert n.startswith("2026-01-05--09_")


def test_date_range_other_month():
    n = propose_name(fact(name_date="2026-01-05", date_end="2026-02-09"), "a.pdf")
    assert n.startswith("2026-01-05--02-09_")


def test_missing_date_with_file_mtime_is_marked_approximate():
    n = propose_name(fact(name_date=""), "a.pdf", modified="2025-06-01")
    assert n.startswith("Исх-012_") or "_(около-2025)" in n
    assert "_(около-2025)" in n


def test_no_subject_or_type_gives_empty_name():
    assert propose_name(fact(subject=""), "a.pdf") == ""
    assert propose_name(fact(doc_type=""), "a.pdf") == ""


def test_extension_is_kept():
    assert propose_name(fact(), "photo.JPG").endswith(".JPG")


# --- title(): заглавные буквы ---

@pytest.mark.parametrize("src, expected", [
    ("о-проведении-слёта", "О-Проведении-Слёта"),
    ("план-работы-на-год", "План-Работы-на-Год"),
    ("гпо-ГОСТ-Р", "Гпо-ГОСТ-Р"),
    ("и-в-на", "И-в-на"),
])
def test_title_case_rules(src, expected):
    assert title(src) == expected


# --- инварианты: любое собранное имя должно проходить проверку шаблона ---

@pytest.mark.parametrize("f", [
    fact(),
    fact(direction="входящий", number="", add_addressee=False),
    fact(name_date="", direction=""),
    fact(name_date="2026", date_end=""),
    fact(name_date="2026-07", date_end=""),
    fact(name_date="2026-01-05", date_end="2026-01-09", signed_scan=True),
    fact(doc_type="Протокол", subject="Заседание совета, часть 2: итоги / решения", number="3"),
    fact(doc_type="Приказ", subject="Об утверждении положения " * 6, correspondent="ОО " * 20),
])
def test_generated_name_passes_name_ok(f):
    n = propose_name(f, "file.pdf")
    assert n, "имя не сгенерировано"
    assert name_ok(n), n


@pytest.mark.parametrize("typ", TYPES)
def test_every_known_type_produces_valid_name(typ):
    n = propose_name(fact(doc_type=typ, add_addressee=False, correspondent=""), "a.pdf")
    assert name_ok(n), n


def test_name_length_limit_respected_for_long_subject():
    n = propose_name(fact(subject="очень длинная тема " * 20), "a.pdf", limit=90)
    assert len(n) <= 90
    assert name_ok(n)


def test_subject_is_not_cut_on_preposition():
    n = propose_name(fact(subject="отчёт о работе в " + "слово-" * 20 + "в"), "a.pdf", limit=60)
    assert not n.split("_")[3].endswith("-в.pdf")


# --- name_ok(): плохие имена должны отклоняться ---

@pytest.mark.parametrize("bad", [
    "без расширения",
    "2026-03-05_Исх-12_Письмо_Тема.pdf",
    "2026-03-05_Письмо_Тема мест.pdf",
    "2026-03-05_Письмо_Тема.pdf" + "x" * 100,
])
def test_name_ok_rejects_bad_names(bad):
    assert not name_ok(bad)


@pytest.mark.parametrize("bad", [
    "2026-13-45_Письмо_Тема.pdf",
    "2026-02-30_Письмо_Тема.pdf",
    "2026-04-31_Письмо_Тема.pdf",
    "2026-01-05--02-30_Письмо_Тема.pdf",
    "2026-01-05--32_Письмо_Тема.pdf",
    "2026-00_Письмо_Тема.pdf",
])
def test_name_ok_rejects_impossible_dates(bad):
    assert not name_ok(bad)


@pytest.mark.parametrize("good", [
    "2024-02-29_Письмо_Тема.pdf",
    "2026-12-31_Письмо_Тема.pdf",
    "2026-01-05--09_Письмо_Тема.pdf",
    "2026-01-05--02-09_Письмо_Тема.pdf",
    "2026-07_Письмо_Тема.pdf",
])
def test_name_ok_accepts_valid_dates(good):
    assert name_ok(good)


def test_name_ok_rejects_doubled_date():
    assert not name_ok("2026-03-05_2026-03-05_Письмо_Тема.pdf")


def test_name_ok_accepts_known_good_name():
    assert name_ok("2026-03-05_Исх-012_Письмо_О-Проведении-Слёта_для_ГГУ.pdf")
    assert name_ok("Тема.pdf")

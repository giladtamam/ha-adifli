"""The aisles: the cases of the phone app's
`apps/customer-mobile/test/shopping_mode_aisles_test.dart`, copied."""

from __future__ import annotations

import pytest

from custom_components.adifli.aisles import AISLES, aisle_for

BY_TYPE = {
    "עגבניות": "produce",
    "בננות": "produce",
    "קיווי צהוב": "produce",
    "לחם": "bakery",
    "צנימים": "bakery",
    "יוגורט": "dairy",
    "גבינה בולגרית": "dairy",
    "לאבנה": "dairy",
    "פסטרמה": "meat",
    "סלמי": "meat",
    "פסטה": "pantry",
    "טונה": "pantry",
    "מיונז": "pantry",
    "קפסולות קפה": "pantry",
    "סוכריות גומי": "snacks",
    "שוקולד מריר": "snacks",
    "חטיף חלבון": "snacks",
    "משקה מוגז": "drinks",
    "משקה אנרגיה": "drinks",
    "יין אדום": "drinks",
    "בירה": "drinks",
    "גלידת שמנת": "frozen",
    "נייר טואלט": "household",
    "מפיות נייר": "household",
    "כדוריות סבון לאסלה": "household",
    "סבון נוזלי": "care",
    "מים מיסלריים": "care",
}

BY_NAME = {
    "חלב טרי 3%": "dairy",
    "שקיות אשפה L  עם ידי": "household",
    "דגי תנובה נתחי פילה": "meat",
    "שעועית שחורה 439 גרם": "pantry",
    "קטשופ היינץ 907 גרם": "pantry",
    'בירה 1664 בלאנק רביעייה 330 מ"ל פחית': "drinks",
}


@pytest.mark.parametrize(("concept", "aisle"), BY_TYPE.items())
def test_a_product_type_names_its_aisle(concept: str, aisle: str) -> None:
    assert aisle_for(name="מוצר", concept=concept) == aisle


@pytest.mark.parametrize(("name", "aisle"), BY_NAME.items())
def test_a_name_alone_names_the_aisle(name: str, aisle: str) -> None:
    assert aisle_for(name=name) == aisle


def test_the_product_type_goes_before_a_misleading_name() -> None:
    # "שוקו" in a chocolate bar's name reads as dairy alone.
    name = "שוקולד חלב פרה עלית 100 גרם"
    assert aisle_for(name=name, concept="שוקולד חלב") == "snacks"


def test_a_type_that_names_no_aisle_leaves_it_to_the_name() -> None:
    assert aisle_for(name="עגבניות שרי", concept="מוצר מזון") == "produce"


def test_whole_words_and_word_starts() -> None:
    assert aisle_for(name="שום") == "produce"
    assert aisle_for(name="חזה עוף 3% שומן") == "meat"
    assert aisle_for(name="סוכריות קרמל") == "snacks"


def test_nothing_known_or_nothing_matching_is_other_and_other_is_last() -> None:
    assert aisle_for(name="סט מצעים זוגי", concept="סט מצעים") == "other"
    assert aisle_for() == "other"
    assert aisle_for(name="", concept="  ") == "other"
    assert AISLES[-1] == "other"
    assert len(AISLES) == 11


# ---- the port itself: what the copied cases do not pin ----


def test_the_type_is_read_before_the_name() -> None:
    assert aisle_for(name="חלב") == "dairy"
    assert aisle_for(name="חלב", concept="במבה") == "snacks"


def test_final_letters_case_and_word_breaks_are_as_in_the_app() -> None:
    # "מלפפון" is a prefix of "מלפפונים" only with the final nun folded.
    assert aisle_for(name="מלפפונים") == "produce"
    assert aisle_for(name="MILK 3%") == "dairy"
    # Digits, % and quotes end a word: the next one starts a new word.
    assert aisle_for(name="1%חלב") == "dairy"
    assert aisle_for(name='500"לחם') == "bakery"
    assert aisle_for(name="אבקה(כביסה)") == "household"

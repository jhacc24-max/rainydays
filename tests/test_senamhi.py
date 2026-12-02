from datetime import datetime
from unittest import TestCase

from scripts.senamhi import LIMA, parse


class TestDistrictCards(TestCase):
    def setUp(self):
        self.stamp = datetime(2026, 12, 31, 23, 45, tzinfo=LIMA)
        self.cards = [dict(date=label, high="29°", low="25°",
                           icon="assets/images/icons/icon004.png",
                           place="Pronóstico para TRUJILLO")
                      for label in ("31 Dic", "1 Ene", "2 Ene")]

    def test_dates_cross_new_year_in_peru(self):
        days = parse(self.cards, self.stamp)["days"]
        self.assertEqual(days[-1], dict(date="2027-01-02", high=29, low=25, icon="004"))

    def test_reject_wrong_city_or_incomplete_cards(self):
        for field, bad in (("place", "Pronóstico para LIMA"), ("date", "30 Dic"),
                           ("low", "35°"), ("high", "—"), ("icon", "")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse([dict(self.cards[0], **{field: bad}), *self.cards[1:]], self.stamp)
        with self.assertRaises(ValueError):
            parse(self.cards[:2], self.stamp)

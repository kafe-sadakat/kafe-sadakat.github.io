"""python -m unittest discover -s tools"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import build_directory as bd

URL = "https://kafe.example"
DAY = {"open": "09:00", "close": "18:00"}
WEEK = [DAY, DAY, DAY, DAY, {"open": "18:00", "close": "02:00"}, DAY, None]
INFO = {"status": "success", "business_name": "Kafe", "sector": "food_coffee", "category": "coffee",
        "amenities": {"wifi": True, "garden": "evet", "havuz": True}, "hours": WEEK}


def cafe(**overrides):
    return bd.to_directory_cafe(URL, {**INFO, **overrides}, {})


class VenueProfileTest(unittest.TestCase):
    def test_carries_hours_amenities_and_category(self):
        c = cafe()
        self.assertEqual((c["category"], c["categoryLabel"]), ("coffee", "Kahve"))
        self.assertEqual(c["hours"], WEEK)
        self.assertEqual(c["amenities"], {"wifi": True, "work": False, "garden": False, "parking": False,
                                          "vegan": False, "meeting": False})

    def test_open_state_is_never_written(self):
        c = cafe()
        self.assertIsNone(c["isOpen"])
        self.assertEqual(c["openHours"], "")

    def test_old_server_gives_same_values_as_before(self):
        old = {k: v for k, v in INFO.items() if k not in ("category", "amenities", "hours")}
        c = bd.to_directory_cafe(URL, old, {})
        self.assertEqual((c["category"], c["categoryLabel"], c["hours"]), ("", "Yeme-içme", None))
        self.assertFalse(any(c["amenities"].values()))

    def test_malformed_hours_are_dropped(self):
        for bad in ("09:00", [DAY] * 6, [None] * 7, [{"open": "25:00", "close": "18:00"}] + [None] * 6,
                    [{"open": 9, "close": 18}] + [None] * 6, ["x"] * 7, [{"open": "09:00\n", "close": "18:00"}] * 7):
            with self.subTest(bad=bad):
                self.assertIsNone(cafe(hours=bad)["hours"])

    def test_unknown_or_conflicting_category_falls_back_to_sector(self):
        for category, sector in (("bar", "food_coffee"), (["coffee"], "food_coffee"), ("coffee", "local_shop")):
            with self.subTest(category=category, sector=sector):
                c = cafe(category=category, sector=sector)
                self.assertEqual((c["category"], c["categoryLabel"]), ("", bd.SECTOR_LABELS[sector]))

    def test_unreachable_server_keeps_hours(self):
        def down(_url):
            raise OSError("kapalı")
        now = datetime(2026, 12, 22, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "isletmeler.json", Path(tmp) / "dizin.json"
            source.write_text(json.dumps({"isletmeler": [{"url": URL}]}), encoding="utf-8")
            output.write_text(json.dumps({"cafes": [cafe()]}), encoding="utf-8")
            data, _ = bd.build(now, down, source, output)
            self.assertEqual(data["cafes"][0]["hours"], WEEK)
            output.write_text(json.dumps(data), encoding="utf-8")
            data, _ = bd.build(now + timedelta(days=bd.STALE_DROP_DAYS + 1), down, source, output)
            self.assertEqual(data["cafes"], [])


if __name__ == "__main__":
    unittest.main()

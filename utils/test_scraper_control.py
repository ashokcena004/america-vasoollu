import unittest

from utils.scraper_control import (
    build_movie_catalog,
    load_slot_assignment,
    merge_movie_catalog,
)


class FakeReference:
    def __init__(self, database, path):
        self.database = database
        self.path = path

    def get(self):
        return self.database.values.get(self.path)

    def set(self, value):
        self.database.values[self.path] = value


class FakeDatabase:
    def __init__(self, values=None):
        self.values = values or {}

    def reference(self, path):
        return FakeReference(self, path)


class ScraperControlTests(unittest.TestCase):
    def test_catalog_uses_config_release_dates_and_disables_removed_movies(self):
        source = build_movie_catalog({
            "jailer-2": {"release_date": "2027-03-10"},
        })
        merged = merge_movie_catalog(
            {
                "old-film": {
                    "title": "Old Film",
                    "release_date": "2026-01-01",
                    "enabled": True,
                }
            },
            source,
        )

        self.assertEqual(source["jailer-2"]["title"], "Jailer 2")
        self.assertEqual(source["jailer-2"]["release_date"], "2027-03-10")
        self.assertFalse(merged["old-film"]["enabled"])
        self.assertTrue(merged["jailer-2"]["enabled"])

    def test_slot_assignment_defaults_force_update_to_false(self):
        database = FakeDatabase({
            "scraper_control/overseas/slots/slot_ist_20": {
                "definition": {"scraper_id": "america-vasoollu"},
                "assignment": {
                    "global_slug": "jailer-2",
                    "show_date": "2027-03-09",
                },
            }
        })

        self.assertEqual(
            load_slot_assignment(
                database,
                "slot_ist_20",
                "america-vasoollu",
                {"jailer-2": {"release_date": "2027-03-10"}},
            ),
            ("jailer-2", "2027-03-09", False),
        )

    def test_slot_assignment_preserves_manual_force_update(self):
        database = FakeDatabase({
            "scraper_control/overseas/slots/slot_ist_20": {
                "definition": {"scraper_id": "america-vasoollu"},
                "assignment": {
                    "global_slug": "jailer-2",
                    "show_date": "2027-03-09",
                },
                "settings": {"force_update_advance": True},
            }
        })

        self.assertEqual(
            load_slot_assignment(
                database,
                "slot_ist_20",
                "america-vasoollu",
                {"jailer-2": {"release_date": "2027-03-10"}},
            ),
            ("jailer-2", "2027-03-09", True),
        )

    def test_slot_assignment_rejects_dates_before_release_minus_one_day(self):
        database = FakeDatabase({
            "scraper_control/overseas/slots/slot_ist_20": {
                "definition": {"scraper_id": "america-vasoollu"},
                "assignment": {
                    "global_slug": "jailer-2",
                    "show_date": "2027-03-08",
                },
            }
        })

        with self.assertRaisesRegex(ValueError, "before the allowed minimum"):
            load_slot_assignment(
                database,
                "slot_ist_20",
                "america-vasoollu",
                {"jailer-2": {"release_date": "2027-03-10"}},
            )

    def test_slot_assignment_rejects_a_different_repo_slot(self):
        database = FakeDatabase()

        with self.assertRaisesRegex(ValueError, "not assigned to scraper"):
            load_slot_assignment(
                database,
                "slot_ist_00",
                "america-vasoollu",
                {},
            )


if __name__ == "__main__":
    unittest.main()

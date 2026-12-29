"""Synthetic checks for the weekly forecast comparison."""
import unittest
from datetime import date, timedelta

if __package__:
    from .check_service import METHODS, TARGETS, best_methods, forecast_summary
else:
    from check_service import METHODS, TARGETS, best_methods, forecast_summary


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(method=m, target=t, wape=str((i + j) / 100),
                 origin=(date(2025, 3, 24) + timedelta(weeks=i)).isoformat())
            for i in range(17) for j, m in enumerate(METHODS) for t in TARGETS
        ]

    def test_means_and_new_winner(self):
        scores = forecast_summary(reversed(self.rows))
        self.assertAlmostEqual(scores[METHODS[0], TARGETS[0]], 8.0)
        for target in TARGETS:
            self.assertEqual(best_methods(scores, target), (METHODS[0],))
        for r in self.rows:
            if r["target"] == TARGETS[1]:
                r["wape"] = "0.2"
        scores = forecast_summary(self.rows)
        self.assertEqual(best_methods(scores, TARGETS[1]), METHODS)
        self.assertEqual(best_methods(scores, TARGETS[2]), (METHODS[0],))

    def test_grid(self):
        for rows in (self.rows[1:], self.rows + self.rows[:1],
                     self.rows[:-1] + self.rows[1:2]):
            with self.assertRaises(ValueError):
                forecast_summary(rows)

    def test_corrupt_entry(self):
        for k, v in (("wape", None), ("wape", "nan"), ("wape", "inf"),
                     ("wape", "-1"), ("method", "new"), ("target", "new"),
                     ("origin", "2025-03-23")):
            with self.subTest(k=k, v=v), self.assertRaises(ValueError):
                forecast_summary([{**self.rows[0], k: v}] + self.rows[1:])


if __name__ == "__main__":
    unittest.main()

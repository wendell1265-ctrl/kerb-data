#!/usr/bin/env python3
"""fetch-results.py의 순위표 줄 해석 테스트. 실행: python3 tools/test_fetch_results.py (pypdf·네트워크 불필요)"""
import importlib.util, os, sys, unittest

sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("fetch_results", os.path.join(os.path.dirname(__file__), "fetch-results.py"))
fr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fr)

HEAD = "NO DRIVER NAT ENTRANT LAPS TIME GAP INT KM/H FASTEST ON PTS\n"
WINNER = "1 12 Kimi ANTONELLI\nMercedes-AMG PETRONAS F1 Team 58 1:26:07.469 220.000 1:27.000 50 25\n"


def parse(not_classified):
    return fr.parse_classification(HEAD + WINNER + "NOT CLASSIFIED\n" + not_classified)


class ShortRows(unittest.TestCase):
    def check(self, row, status):
        self.assertTrue(row["nc"])
        self.assertIsNone(row["pos"])
        self.assertEqual(row["status"], status)
        self.assertEqual(row["laps"], 0)
        self.assertIsNone(row["time"])
        self.assertIsNone(row["fast"])
        self.assertEqual((row["on"], row["pts"]), (0, 0))

    def test_zero_lap_dnf(self):   # 2026 아부다비
        row = parse("41 Arvid LINDBLAD\nVisa Cash App Racing Bulls F1 Team 0 DNF\n")[1]
        self.assertEqual(row["team"], "Visa Cash App Racing Bulls F1 Team")
        self.check(row, "DNF")

    def test_dns(self):   # 2026 라스베이거스
        row = parse("23 Alexander ALBON\nAtlassian Williams F1 Team 0 DNS\n")[1]
        self.assertEqual(row["team"], "Atlassian Williams F1 Team")
        self.check(row, "DNS")

    def test_nc(self):
        self.check(parse("23 Alexander ALBON\nAtlassian Williams F1 Team 0 NC\n")[1], "NC")


if __name__ == "__main__":
    unittest.main()

import unittest

import dates


class DatesTest(unittest.TestCase):
    def found(self, text, written="2026-12-30", on="2026-12-31"):
        # 2026-12-30 is a Wednesday.
        return [(p["words"], p["days"]) for p in dates.proposed(text, written, on)]

    def test_clear_dates(self):
        for text, day in {
                "pay by 2027-01-05.": "2027-01-05", "due 2027.1.5": "2027-01-05", "Send it on March 5th": "2027-03-05",
                "by Sept. 9, 2027": "2027-09-09", "the 3rd of May": "2027-05-03", "on 2 Jan": "2027-01-02",
                "1월 5일까지 제출": "2027-01-05", "2028년 2월 29일": "2028-02-29", "Feb 29": "2028-02-29",
                "내일까지": "2026-12-31", "모레 전화": "2027-01-01", "3일 뒤에 확인": "2027-01-02", "in 10 days": "2027-01-09",
                "call on Friday": "2027-01-01", "다음 주 금요일 회의": "2027-01-08", "이번 주 금요일": "2027-01-01",
                "25/12/2027": "2027-12-25"}.items():
            with self.subTest(text):
                self.assertEqual([days for _, days in self.found(text)], [[day]])

    def test_unclear_dates_give_every_meaning(self):
        for text, days in {
                "3/4": ["2027-03-04", "2027-04-03"], "next Friday": ["2027-01-01", "2027-01-08"],
                "on Wednesday": ["2027-01-06"]}.items():
            with self.subTest(text):
                self.assertEqual([d for _, d in self.found(text)], [days])
        self.assertEqual(self.found("on Wednesday", on="2026-12-30"), [("Wednesday", ["2026-12-30", "2027-01-06"])])

    def test_what_is_not_a_coming_date(self):
        for text in ("version 1.2.3", "met on 2026-01-05", "on 13/45", "2027-02-30", "tomorrow" * 2, "a/b 10/20/30", "may be 5",
                     "https://example.org/2027/01/05", "월요일" * 0, "in 999999 days", "마감일"):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])

    def test_an_added_line_counts_from_its_own_day(self):
        text = "call them tomorrow\n\n[2027-01-10] call again tomorrow"
        self.assertEqual(self.found(text, on="2027-01-10"), [("tomorrow", ["2027-01-11"])])

    def test_limits(self):
        self.assertEqual(len(self.found(" ".join(f"2027-01-{d:02}" for d in range(1, 29)))), dates.LIMIT)
        self.assertEqual(self.found("1" * 200_000 + " tomorrow"), [])


if __name__ == "__main__":
    unittest.main()

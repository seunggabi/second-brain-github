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

    def test_the_past_days_that_a_question_names(self):
        # 2026-12-30 is a Wednesday.
        week, month = ("2026-12-21", "2026-12-28"), ("2026-11-01", "2026-12-01")
        either = "2026-12-21", "2026-12-31"
        for text, days, rest in (
                ("what did we decide yesterday?", ("2026-12-29", "2026-12-30"), "what did we decide?"),
                ("weather today", ("2026-12-30", "2026-12-31"), "weather"), ("last week's meeting", either, "meeting"),
                ("notes of this week", ("2026-12-28", "2027-01-04"), "notes of"), ("Last Month budget", month, "budget"),
                ("this month: costs", ("2026-12-01", "2027-01-01"), ": costs"),
                ("costs in the last 3 days", ("2026-12-27", "2026-12-31"), "costs in the"),
                ("어제 회의", ("2026-12-29", "2026-12-30"), "회의"), ("오늘은 뭐 했지", ("2026-12-30", "2026-12-31"), "뭐 했지"),
                ("지난주에 정한 것", week, "정한 것"), ("지난 주 회의", week, "회의"), ("저번달 지출", month, "지출"),
                ("이번 달 지출", ("2026-12-01", "2027-01-01"), "지출"), ("최근 2주간 메모", ("2026-12-16", "2026-12-31"), "메모")):
            with self.subTest(text):
                found = dates.asked(text, "2026-12-30")
                self.assertEqual(((found["after"], found["before"]), found["rest"]), (days, rest))
        self.assertEqual(dates.asked("last month costs", "2027-01-31")["after"], "2026-12-01")

    def test_what_a_question_does_not_clearly_say(self):
        for text in ("the day before yesterday", "changes since last week", "the last week of March", "costs vs last month",
                     '"last week" song', "last week and this week", "yesterday", "last-week plan", "the last month at school",
                     "오늘의집 쿠폰", "지난주부터 한 일", "지난주 이후 변경", "이번 주말 계획", "지지난주 회의", "지난 3일 회의"):
            with self.subTest(text):
                self.assertIsNone(dates.asked(text, "2026-12-30"))

    def test_an_added_line_counts_from_its_own_day(self):
        text = "call them tomorrow\n\n[2027-01-10] call again tomorrow"
        self.assertEqual(self.found(text, on="2027-01-10"), [("tomorrow", ["2027-01-11"])])

    def test_limits(self):
        self.assertEqual(len(self.found(" ".join(f"2027-01-{d:02}" for d in range(1, 29)))), dates.LIMIT)
        self.assertEqual(self.found("1" * 200_000 + " tomorrow"), [])


if __name__ == "__main__":
    unittest.main()

import sys
import time
import unittest
from pathlib import Path

import dates

sys.path.append(str(Path(__file__).resolve().parents[1] / "benchmarks"))
import sentences  # noqa: E402


class DatesTest(unittest.TestCase):
    def found(self, text, written="2026-12-30", on="2026-12-31"):
        # 2026-12-30 is a Wednesday.
        return [(p["words"], p["days"]) for p in dates.proposed(text, written, on)]

    def test_the_words_around_a_date_are_whole(self):
        around = lambda text: dates.proposed(text, "2026-12-30", "2026-12-31")[0]["around"]
        self.assertEqual(around("The library books are due every second week, next on 2027-03-05, and nobody may forget that again"),
                         "every second week, next on 2027-03-05, and nobody may forget that")
        self.assertEqual(around("Pay by 2027-01-05."), "Pay by 2027-01-05.")
        self.assertIn("2027-01-05", around("x" * 50 + " by 2027-01-05"))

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

    def test_a_day_that_is_said_to_repeat_after_it_is_no_offer(self):
        for text in ("화분은 일요일마다 물을 준다", "일요일 마다 청소", "일요일 아침마다 산책", "일요일 아침 7시마다 산책", "2월 3일마다 점검", "일요일에마다 확인",
                     "일요일마다는 쉰다", "on Sunday every week", "on Sunday every other week", "on Sunday each week", "March 3 every month", "Monday, every week", "Sunday weekly.",
                     "격주 목요일에 분리수거를 한다", "격월 3월 5일 점검", "격주로 목요일 회의", "2주마다 목요일에 회의", "2주에 한 번 목요일에", "3개월마다 6월 5일",
                     "every other Thursday", "every second Thursday", "every 2 weeks on Thursday", "every other week on Thursday", "every week on Monday"):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])
        # Words that only look alike.
        for text, day in (("일요일 마당 청소", "일요일"), ("일요일 마다가스카르로 출발", "일요일"), ("일요일에 집집마다 전단", "일요일"), ("Send the Friday weekly report", "Friday"),
                          ("on Sunday every time slot is taken", "Sunday"), ("Friday, each weekend helper comes", "Friday"),
                          ("on the second Thursday", "Thursday"), ("2주 뒤 목요일", "목요일")):
            with self.subTest(text):
                self.assertEqual([words for words, _ in self.found(text)], [day])

    def test_birthdays_ranges_and_versions_are_no_offer(self):
        for text in ("Kim's birthday is June 5", "Mina: birthday on Jan. 5", "생일은 6월 5일", "born on June 5", "Pay tax every year on June 5", "every Friday", "매주 금요일",
                     "Trip June 5-7", "Trip June 5 – June 9", "Trip June 5 to June 9", "from June 5 until June 9", "between June 5 and June 9",
                     "5 to 7 June", "2027-06-05 - 2027-06-09", "6월 5일부터 7일까지", "6월 5일~7일", "6월 5일(토) ~ 6월 7일(월)", "6/5~6/7", "Monday to Friday", "월~금요일", "3~5일 뒤",
                     "version 2027.6.5", "Python 2027.06.05", "Upgrade to 2027.6.5", "버전 2027.6.5 설치", "빌드 2027.6.5", "2027.6.5 버전 설치", "2027.6.5.1 설치", "2027.6.5rc1 설치",
                     "API version 2027-06-05", "I may 5 times", "away since June 5",
                     "DOB 2027-06-05", "bday June 5", "date of birth: 2027-06-05", "6월 5일생", "작년 6월 5일에 이사", "지난 금요일에 만남", "지난주 금요일 회의", "moved on June 5 last year", "last Friday", "last year on June 5",
                     "API-Version: 2027-02-03", "image:2027-02-03", "ghcr.io/me/app:2027-02-03", "chapter 5/13", "내일배움카드 신청", "3일 후기 작성"):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])

    def test_words_nearby_do_not_hide_a_clear_date(self):
        for text in ("Mina has a birthday soon. Send the report by June 5", "Send the report by June 5. Her birthday was nice", "Buy a birthday gift by June 5", "Birthday party on June 5", "Order flowers for her birthday by June 5", "생일 선물 6월 5일까지 사기", "June 5 - call Kim", "June 5 - 14:00 dentist", "June 5 to call Kim",
                     "due:2027-06-05", "Date: 2027-06-05", "2027.6.5까지 제출", "제출 ~6월 5일", "6월 5일부터 시작", "due 2027.6.5"):
            with self.subTest(text):
                self.assertEqual([days for _, days in self.found(text)], [["2027-06-05"]])
        self.assertEqual([days for _, days in self.found("pay May 3 and June 5")], [["2027-05-03"], ["2027-06-05"]])

    def test_a_date_beside_other_words_is_offered(self):
        for text in ("dentist:2027-06-05", "Lunch, dentist:2027-06-05", "bday party June 5", "b-day dinner on June 5", "6월 5일생일파티", "6월 5일생일 선물 사기",
                     "Read USA Today on June 5", "Call Kim on June 5 about report.pdf"):
            with self.subTest(text):
                self.assertEqual([days for _, days in self.found(text)], [["2027-06-05"]])
        self.assertEqual(self.found("tomorrow, last year he forgot"), [("tomorrow", ["2026-12-31"])])
        # A written day beside "last year" is one of that year.
        for text in ("June 5, last year we had the dentist", "Dentist June 5, last year I was late"):
            self.assertEqual(self.found(text), [])
        # Nobody looks at a day that is set, so one that could also be a version stays an offer.
        self.assertIsNone(dates.certain("dentist:2027-06-05", "2027-01-01"))
        for text in ("dentist: 2027-06-05", "party:June 5"):
            self.assertEqual(dates.certain(text, "2027-01-01")["date"], "2027-06-05")

    def test_a_day_of_something_cancelled_is_no_offer(self):
        for text in ("The dentist on June 5 is cancelled", "Dentist June 5 canceled", "Cancelled: dentist on June 5", "Kim cancelled the dentist on June 5", "The trip on June 5 was called off", "We called off the June 5 trip",
                     "The June 5 trip fell through", "Dentist on June 5 is cancelled. Call them", "6월 5일 회의 취소", "6월 5일 회의는 취소되었다", "6월 5일 회의 취소됨", "취소: 6월 5일 회의", "취소된 6월 5일 회의", "6월 5일 여행 무산"):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])
        for text in ("Cancel the gym by June 5", "Cancel the gym on June 5", "The dentist is cancelled. New one on June 5", "Dentist cancelled, now June 5", "The refund for the cancelled trip comes by June 5", "Refund on June 5 for the cancelled trip",
                     "Tell Kim on June 5 that the trip is cancelled", "The dentist on June 5 is not cancelled", "If the trip on June 5 is cancelled, call Kim", "Postponed to June 5",
                     "6월 5일까지 구독 취소", "6월 5일 구독 취소하기", "회의 취소, 6월 5일 환불", "6월 5일 회의가 취소되면 전화"):
            with self.subTest(text):
                self.assertEqual([days for _, days in self.found(text)], [["2027-06-05"]])

    def test_a_name_with_a_date_in_it_is_no_date(self):
        for text in ("2027-06-05.log", "report 2027-06-05.pdf", "2027-06-05_report.pdf", "2027-06-05_backup", "Screenshot 2027-06-05 at 10.30.15.png", "June 5.pdf", "6월 5일.hwp", "build 2027-06-05", "upgrade to 2027-06-05",
                     "node:2027-06-05", "my-app:2027-06-05", "me/app:2027-06-05", "a-very-long-name-of-an-app:2027-06-05", "USA Today", "The Today Show", "Black Friday", "Friday the 13th"):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])
        self.assertEqual(self.found("I fly to the USA today", on="2026-12-30"), [("today", ["2026-12-30"])])

    def test_only_a_later_day_that_is_clear_is_told(self):
        clear = lambda text: [(d["words"], d["date"]) for d in dates.clear(text, "2027-01-01")]
        self.assertEqual(clear("Call Kim on June 5, then again tomorrow"), [("June 5", "2027-06-05"), ("tomorrow", "2027-01-02")])
        self.assertEqual(clear("Pay on December 28, 2027"), [("December 28, 2027", "2027-12-28")])
        for text in ("Met Kim today", "Met Kim on 2026-12-20", "Met Kim on December 28", "Lunch on 3/4", "next Friday"):
            with self.subTest(text):
                self.assertEqual(clear(text), [])

    def test_a_day_is_set_only_when_nothing_speaks_against_it(self):
        day = lambda text, on="2027-01-01": (dates.certain(text, on) or {}).get("date")
        for text in ("Call Kim on June 5", "Met Kim today. Call him on June 5", "Signed on 2026-12-20, pay by June 5", "Don't forget the dentist on June 5", "Pay no later than June 5",
                     "It's Kim's party on June 5, don’t forget", "Bring 'Dune' by June 5", "- [ ] Pay by June 5", "    - Pay by June 5", "```\ncode\n```\nPay by June 5", "Run `make`, then ship by June 5",
                     "June 5: dentist. Leave early on June 5", "6월 5일 안과 예약", "6월 5일 회의, 잊지 말 것", "6월 5일 가족 경주 여행", "6월 5일 냉장고 배송", "Gift for Kim by June 5", "Invoice no. 4 is due June 5"):
            with self.subTest(text):
                self.assertEqual(day(text), "2027-06-05")
        for text in ("The meeting on June 5 is cancelled", "The meeting on June 5 was canceled", "Meeting June 5\nKim called it off", "6월 5일 회의 취소됨", "Not on June 5", "I can't come on June 5", "I cant come on June 5",
                     "No meeting on June 5", "6월 5일 말고 다른 날", "6월 5일은 안 됨", "6월 5일 회의 없음",
                     "> See you on June 5", "- > See you on June 5", 'Kim said "see you on June 5"', "Kim: 'see you on June 5'", "Kim said “see you\non June 5” again", "김: '6월 5일에 봐'라고 함", "「6월 5일」 노래", "~~Pay by June 5~~",
                     "```\ndue = June 5\n```", "```\ndue = June 5", "Set `June 5` there", "Like this:\n\n    due June 5", "June 5" + " word" * 5_000,
                     "The meeting on June 5 is postponed", "The meeting moved from June 5 to June 9", "회의가 6월 5일에서 6월 9일로 연기", "Moved from 2026-12-28 to June 5",
                     "The June 5 trip fell through", "We skip June 5", "Maybe June 5", "If it rains on June 5", "Closed on June 5", "Kim says he comes on June 5", "6월 5일 약속 깨짐", "6월 5일 모임 파토",
                     "6월 5일은 패스", "아마 6월 5일", "6월 5일쯤 방문", "6월 5일 휴무", "6월 5일에 온다고 민수가 말함",
                     "June 5 or June 8", "June 5 or 3/4", "June 5 or next Friday", "Pay by June 5 or December 28", "June 5 or 2027-02-30"):
            with self.subTest(text):
                self.assertIsNone(day(text))
        # One meaning of 3/4 has passed, but it still has two.
        self.assertIsNone(day("Pay by 3/4/2027", "2027-03-20"))
        self.assertEqual(dates.clear("Pay by 3/4/2027", "2027-03-20")[0]["date"], "2027-04-03")
        for text, clock in (("Dentist on June 5 at 3pm", "3pm"), ("Dentist June 5, 14:00", "14:00"), ("6월 5일 오후 3시 치과", "오후 3시"), ("6월 5일 회의 3시간 걸림", None), ("Dentist on June 5", None)):
            with self.subTest(text):
                self.assertEqual(dates.certain(text, "2027-01-01").get("time_not_set"), clock)

    def test_a_day_is_set_only_for_something_to_do(self):
        day = lambda text: (dates.certain(text, "2027-01-01") or {}).get("date")
        for text in ("Barber June 5", "Feed the cat on June 5", "I have an exam on June 5", "Dentist\nJune 5", "Dentist\n\nJune 5, 14:00", "6월 5일 고양이 병원", "회의는 6월 5일", "6월 5일 치과 예약했음", "운동 일지 6월 5일까지 제출"):
            with self.subTest(text):
                self.assertEqual(day(text), "2027-06-05")
        for text in ("The strike begins on June 5", "Kim owes me the money by June 5", "Kim has a test on June 5", "Which party is on June 5", "They hold the race on June 5", "June 5 is the backup date", "Is the exam on\nJune 5", "Rome\nJune 5",
                     "민수가 6월 5일까지 돈 갚기로 함", "옆집은 6월 5일 이사", "6월 5일에 비 소식", "6월 5일 공연 포스터를 봤다", "6월 5일부터 수영 강습"):
            with self.subTest(text):
                self.assertIsNone(day(text))

    def test_a_day_beside_last_year_is_not_set_and_one_after_some_days_is(self):
        day = lambda text: (dates.certain(text, "2027-01-01") or {}).get("date")
        for text in ("Call mum tomorrow, last year we forgot", "Dentist on June 5, we missed it last year", "6월 5일 치과, 작년에는 놓침", "6월 5일 뒤에 책 반납", "금요일 후에 책 반납"):
            with self.subTest(text):
                self.assertIsNone(day(text))
        for text in ("10일 뒤에 책 반납", "10일 후 책 반납"):
            self.assertEqual(day(text), "2027-01-11")

    def test_the_sentences_written_before_the_words(self):
        for half in ("work", "measured"):
            right, of, wrong, _ = sentences.result("due", half)
            self.assertEqual((right, wrong), (of, 0))

    def test_the_words_count_from_the_day_of_the_text(self):
        day = lambda text, written: (dates.certain(text, "2027-01-04", written) or {}).get("date")
        self.assertEqual([day("dentist tomorrow", "2027-01-01"), day("dentist in 10 days", "2027-01-01"), day("Call Kim on January 3", "2027-01-01"), day("dentist tomorrow", "")],
                         [None, "2027-01-11", None, "2027-01-05"])

    def test_a_long_text_of_dates_takes_no_time(self):
        for text in ("every June 5 ", "born June 5 ", "2027.6.5 ", "June 5-7 ", "June 5. "):
            with self.subTest(text):
                start = time.process_time()
                self.found(text * 2000)
                self.assertLess(time.process_time() - start, 1)
        for text in ("June 5 cancelled ", "cancelled June 5 ", "6월 5일 회의 취소 ", "a:2027-06-05 ", "June 5_", "from yesterday ", "'yesterday ", "“", "「", "'a", "‘a’"):
            with self.subTest(text):
                start = time.process_time()
                self.found(text * 2000)
                dates.asked(text * 2000, "2026-12-31")
                self.assertLess(time.process_time() - start, 1)
        for text in ("가", "가은 ", "a", "ed ", "- ", " ", "갈지", "deadline for ", "I'm "):
            with self.subTest(text):
                start = time.process_time()
                dates.certain(f"June 5 {text * (19_000 // len(text))}", "2026-12-31")
                dates.certain(f"{text * (19_000 // len(text))} June 5", "2026-12-31")
                self.assertLess(time.process_time() - start, 0.5)
        for text in ("5 - June 7{}June 9", "June 5{}- June 9", "June 5{}until", "5{}June 7", "last{}June 5", "version{}2027-06-05", "2027.6.5{}버전", "June 5 {}last year", "birthday{}June 5"):
            with self.subTest(text):
                start = time.process_time()
                self.found(text.format(" " * 19_000))
                dates.asked(text.format(" " * 19_000) + " garden", "2026-12-31")
                self.assertLess(time.process_time() - start, 0.5)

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

    def test_a_short_word_with_an_apostrophe_opens_no_quote(self):
        for text in ("'twas last week when the dogs' food came", "’Twas last week when the dogs’ food came"):
            self.assertEqual(dates.asked(text, "2027-01-01")["words"], "last week")
        for text in ("the song 'last week'", "'notes from last week' as a title"):
            self.assertIsNone(dates.asked(text, "2027-01-01"))

    def test_notes_from_a_day(self):
        yesterday = "2026-12-29", "2026-12-30"
        for text, days, rest in (
                ("notes from yesterday", yesterday, "notes"), ("what is from yesterday?", yesterday, "what is?"), ("Kim's notes from yesterday's meeting", yesterday, "Kim's notes meeting"),
                ("notes from last week", ("2026-12-21", "2026-12-31"), "notes"), ("tasks from last month", ("2026-11-01", "2026-12-01"), "tasks"), ("notes from the past week", ("2026-12-23", "2026-12-31"), "notes from the"),
                ("notes from June 5", ("2026-06-05", "2026-06-06"), "notes"), ("어제자 메모", yesterday, "메모"), ("최근 일주일 메모", ("2026-12-23", "2026-12-31"), "메모"), ("지난 한 달 지출", ("2026-11-30", "2026-12-31"), "지출"),
                ("don't forget what the kids' plan was yesterday", yesterday, "don't forget what the kids' plan was"), ("Kim's 'red' lamp yesterday", yesterday, "Kim's 'red' lamp")):
            with self.subTest(text):
                found = dates.asked(text, "2026-12-30")
                self.assertEqual(((found["after"], found["before"]), found["rest"]), (days, rest))
        for text in ("from yesterday", "what changed from yesterday to today", "all from yesterday until now", "changes from last week on", "notes from yesterday onwards", "what changed from last week", "3 days from today",
                     "trip from June 5 to June 9", "changes from June 5 on", "어제부터 적은 것",
                     "'yesterday' song", "the note 'last week' in the garden", "‘yesterday’ song", "“yesterday” song", "'어제'라는 노래", "「어제」 노래", "the film 'June 5'", "'Kim's yesterday' song",
                     "USA Today article", "what does Psychology Today say", "the Today Show"):
            with self.subTest(text):
                self.assertIsNone(dates.asked(text, "2026-12-30"))

    def test_what_a_question_does_not_clearly_say(self):
        for text in ("the day before yesterday", "changes since last week", "the last week of March", "costs vs last month",
                     '"last week" song', "last week and this week", "yesterday", "last-week plan", "the last month at school",
                     "오늘의집 쿠폰", "지난주부터 한 일", "지난주 이후 변경", "이번 주말 계획", "지지난주 회의", "지난 3일 회의"):
            with self.subTest(text):
                self.assertIsNone(dates.asked(text, "2026-12-30"))

    def test_a_date_that_a_question_writes_out(self):
        june = "2026-06-05", "2026-06-06"
        for text, words, days, rest in (
                ("what did we decide on June 5?", "on June 5", june, "what did we decide?"), ("June 5 meeting", "June 5", june, "meeting"), ("June 5 notes", "June 5", june, "notes"), ("June 5 bus ticket", "June 5", june, "bus ticket"),
                ("the meeting of June 5", "June 5", june, "the meeting of"), ("roof, the 5th of June", "5th of June", june, "roof, the"),
                ("who came on 5 June to dinner", "on 5 June", june, "who came to dinner"), ("last June 5 trip", "last June 5", june, "trip"),
                ("budget around the 5th of June", "around the 5th of June", ("2026-06-02", "2026-06-09"), "budget"),
                ("6월 5일 기준금리", "6월 5일", ("2026-06-05", "2026-06-06"), "기준금리"), ("6월 5일 아니메", "6월 5일", ("2026-06-05", "2026-06-06"), "아니메"), ("6월 5일 아니스", "6월 5일", ("2026-06-05", "2026-06-06"), "아니스"),
                ("budget around June 5", "around June 5", ("2026-06-02", "2026-06-09"), "budget"),
                ("roof 5 June 2024", "5 June 2024", ("2024-06-05", "2024-06-06"), "roof"), ("June 5th, 2024 roof", "June 5th, 2024", ("2024-06-05", "2024-06-06"), "roof"),
                ("budget June 2026", "June 2026", ("2026-06-01", "2026-07-01"), "budget"),
                ("costs in December 2026", "in December 2026", ("2026-12-01", "2027-01-01"), "costs"),
                ("lunch on May 5 with Kim", "on May 5", ("2026-05-05", "2026-05-06"), "lunch with Kim"),
                ("Feb 29 party", "Feb 29", ("2024-02-29", "2024-03-01"), "party"), ("Jan 1 walk", "Jan 1", ("2027-01-01", "2027-01-02"), "walk"),
                ("6월 5일 전체 회의", "6월 5일", june, "전체 회의"), ("6월 5일에 정한 것", "6월 5일에", june, "정한 것"),
                ("지난 6월 5일의 메모", "지난 6월 5일의", june, "메모"), ("6월 5일쯤 산 것", "6월 5일쯤", ("2026-06-02", "2026-06-09"), "산 것"),
                ("2026년 6월 지출", "2026년 6월", ("2026-06-01", "2026-07-01"), "지출"),
                ("2025년 6월 5일 지출", "2025년 6월 5일", ("2025-06-05", "2025-06-06"), "지출")):
            with self.subTest(text):
                found = dates.asked(text, "2027-01-01")
                self.assertEqual((found["words"], (found["after"], found["before"]), found["rest"]), (words, days, rest))
        # Without a year, what is due on the next such day belongs to it too.
        self.assertEqual(dates.asked("6월 5일 회의", "2027-01-01")["coming"], dict(after="2027-06-05", before="2027-06-06"))
        for text in ("6월 5일 전기 요금", "6월 5일 후기", "6월 5일 외식", "6월 5일 이사", "May 2026 budget"):
            self.assertIsNotNone(dates.asked(text, "2027-01-01"), text)
        # The next year can begin inside the days around a date.
        self.assertEqual(dates.asked("walk around Jan 1", "2026-12-30")["after"], "2026-12-29")
        for text in ("June 5, 2026 roof", "last June 5 trip", "2026년 6월 지출"):
            self.assertNotIn("coming", dates.asked(text, "2027-01-01"))

    def test_words_for_past_days_come_before_a_written_date(self):
        for text, words, rest in (("지난주에 정한 6월 5일 행사", "지난주에", "정한 6월 5일 행사"),
                                  ("what did we decide yesterday about the June 5 trip", "yesterday", "what did we decide about the June 5 trip")):
            found = dates.asked(text, "2027-01-01")
            self.assertEqual((found["words"], found["rest"]), (words, rest))
        self.assertIsNone(dates.asked("last week and yesterday, not on the trip of June 5", "2027-01-01"))

    def test_what_only_looks_like_a_written_date(self):
        for text in ("what may happen", "march on Rome", "in March on the road", "the 5 June bugs", "version 6.5 changes", "June 5.2 release",
                     "3월의 라이온", "3월 라이온", "it may 5 times fail", "the 3rd may be late", "which 5 may fail", "march 5 miles a day",
                     "changes before June 5", "since June 5 2026", "as of June 5 prices", "the week of June 5", "every June 5 party",
                     "between June 5 and June 8", "June 5-7 trip", "June 5 to 7 trip", "June 5 and 6 trip", "June 5 last year party",
                     "June 5 or later costs", "June 5% growth", "June 31 roof", '"June 5" song', "June 5",
                     "6월 5일부터 한 일", "6월 5일 이후 변경", "6월 5일까지 할 일", "6월 5일 전 변경", "6월 5일~7일 여행", "6월 5일생 친구",
                     "작년 6월 5일 회의", "16월 5일 표", "2026년 13월 표", "2026년 6월호 잡지", "0000년 6월 표",
                     "call Jun 5 times", "April 3 kids", "what may 2026 bring", "march 2000 steps", "around the 5 June bugs", "2024 June 5 roof",
                     "roof not June 5", "all except June 5", "all except on June 5", "trips excluding June 5", "June 5 onwards costs",
                     *(f"{day} {words} 적은 것" for day in ("6월 5일", "2026년 6월") for words in (
                         "전에", "전의", "전에는", "후에", "후로", "뒤에", "이전에", "이후로", "이후의", "까지의", "부터", "이틀 전", "3일 뒤에",
                         "말고", "빼고", "제외하고", "외에", "이외에", "이내", "이내에", "기준", "아니요", "아니고", "아니죠", "아니잖아", "아니던데"))):
            with self.subTest(text):
                self.assertIsNone(dates.asked(text, "2027-01-01"))

    def test_an_added_line_counts_from_its_own_day(self):
        text = "call them tomorrow\n\n[2027-01-10] call again tomorrow"
        self.assertEqual(self.found(text, on="2027-01-10"), [("tomorrow", ["2027-01-11"])])

    def test_limits(self):
        self.assertEqual(len(self.found(" ".join(f"2027-01-{d:02}" for d in range(1, 29)))), dates.LIMIT)
        self.assertEqual(self.found("1" * 200_000 + " tomorrow"), [])


if __name__ == "__main__":
    unittest.main()

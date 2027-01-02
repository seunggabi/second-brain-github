"""A table of invented secrets and harmless texts. Token formats are assembled so scanners ignore this file."""
import time
import unittest

import guard

A, H, D = "a1B2" * 16, "0a1b" * 16, "a1" * 24
CARD, RRN = "4111 1111 1111 1111", "900101-1234567"
C = CARD.replace(" ", "")
PGP = "-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nlQOYBFake+Line/One\nSecondfakeline==\n-----END PGP PRIVATE KEY BLOCK-----"

# Random IDs of notes, commits, checksums and a UUID, whose digits pass for a card or a resident number.
IDS = [
    "c3034515972939b0db43738610d5fe14",
    "f5866403982355990f7265191ed14e6a",
    "598a0001232894264ec94d1c0e287a3c",
    "ad423356-1970-487b-9890-d7346d0144ef",
    "78aa4cf6-4572-4702-8857-3920347ea6dd",
    "a9b1ebeac013aa4273628944281d36ff57c2ba31",
    "4afde9c8a6475a2a3019301350689c4034be06f5",
    "4ce27a6d61fcf6c6664195260983533c376d4c1c1e65a7287c2a201b30bd007b",
]

# (text, the part that must not survive redaction)
B, HEX = "a1B2c3D4" * 6, "a1b2c3d4" * 8
# One invented value of each format that find knows by its start.
FORMATS = ["sk-" + B, *(f"gh{c}_{B}" for c in "pousr"), "github_pat_" + B, *(f"xox{c}-{B}" for c in "abprs"), "AKIA" + "ABCD1234" * 2, "ASIA" + "ABCD1234" * 2,
           "AIza" + B, "npm_" + B, "glpat-" + B, "hf_" + B, *(f"{k}_{m}_{B}" for k in ("sk", "rk") for m in ("live", "test")), "dop_v1_" + HEX, "doo_v1_" + HEX, "dor_v1_" + HEX,
           "dapi" + HEX[:32], *(f"{k}_{HEX[:32]}" for k in ("shpat", "shpca", "shppa", "shpss")), "AGE-SECRET-KEY-1" + "ABCD1234" * 7 + "AB", f"eyJ{B}.eyJ{B}.{B}"]
NAMES = ["Garden-Club-Spring-Meeting-2026-Final-Notes", "Garden_Club_Spring_Meeting_2026_Final_Notes", "2026-Desk-Booking-System-Migration-Plan-v2", "Task-Force_Risk-Review-2026-Q1-Summary-Draft",
         "Garden\u2011Club-Spring-Meeting-2026-Final-Notes", "See Ask-The-Experts-2026-Autumn-Session-Three.pdf\nand tell them"]


SECRETS = [
    # Provider tokens
    ("key sk-" + "a1" * 12, "a1a1a1"), ("ghp_" + A[:36], A[:36]), ("github_pat_" + A[:30], A[:30]),
    ("xoxb-" + "1234567890-" + D[:20], D[:20]), ("AKIA" + "ABCDEFGH" * 2, "ABCDEFGH"), ("AIza" + A[:35], A[:35]),
    ("npm_" + A[:36], A[:36]), ("glpat-" + D[:20], D[:20]), ("hf_" + A[:34], A[:34]), ("sk_live_" + D[:24], D[:24]),
    ("dop_v1_" + H, H), ("doo_v1_" + H, H), ("token dapi" + H[:32], H[:32]), ("dapi" + H[:32] + "-2", H[:32]),
    ("shpat_" + H[:32], H[:32]), ("shpss_" + H[:32], H[:32]), ("AGE-SECRET-KEY-1" + "QPZRY9X8" * 7 + "QP", "QPZRY9X8"),
    ("https://discord.com/api/webhooks/123456789012345678/" + A[:60], A[:60]),
    ("https://discordapp.com/api/webhooks/123456789012345678/" + D, D),
    ("https://hooks.slack.com/services/T0/B0/abc", "T0/B0/abc"),
    ("eyJ" + A[:12] + "." + A[:12] + "." + A[:12], A[:12]),
    # Tokens wrapped onto a second line
    ("sk-" + "a1" * 6 + "\n" + "b2" * 8, "b2b2b2"), ("ghp_" + A[:10] + "\n" + A[10:36], A[10:36]),
    ("dop_v1_" + H[:30] + "\n" + H[30:], H[30:]), ("AKIA" + "ABCD1234\nEFGH5678", "EFGH5678"),
    ("eyJ" + A[:12] + "." + A[:12] + "\n" + A[:8] + "." + A[:12], A[:8]),
    # A number that only looks like a part of an ID: glued to text, another length, no letter, or beside an ID
    ("a" * 15 + C, C), ("a" * 17 + C, C), ("a" * 23 + C, C), ("g" + "a" * 15 + C, C), ("a" * 16 + C + "z", C), ("카드" + "a" * 16 + C, C),
    ("x_" + "a" * 16 + C, C), (C[:8] + "-" + "-".join([C[8:12]] * 3) + "-" + "0" * 12, C[:8]),
    (IDS[0] + " " + CARD, CARD), (CARD + " " + IDS[0], CARD), (IDS[0] + "-" + C, C), (IDS[0] + "\n" + RRN, RRN), (IDS[3] + " " + C, C),
    # The data of a card's stripe, and a number filled up to the length of an ID
    *((text.ljust(size, "F"), C) for text in (C + "D30121010000", C + "d3012101000000000") for size in (32, 40, 64) if len(text) <= size),
    *((C + pad * 16, C) for pad in "fF"),
    # The groups of a UUID, but without its version
    ("cafe" + "-".join(["4111", "1111", "1111", "1111", "a" * 12]), "4111-1111-1111-1111"),
    ("a" * 28 + "4111 1111 1111 1111", "1111 1111 1111"), ("a" * 16 + "\u200b" + C, C),
    # Keys and headers
    (PGP, "Secondfakeline"), (PGP, "lQOYBFake"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIfake\n-----END RSA PRIVATE KEY-----", "MIIfake"),
    ("-----BEGIN PRIVATE KEY-----\nabcfake", "abcfake"),
    ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"), ("Bearer " + A[:30], A[:30]),
    # Assignments and commands
    ('tool --password Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('gh login --token Zebra-Lamp-4821 --host h', 'Zebra-Lamp-4821'),
    ('app --api-key "Zebra Lamp-4821"', 'Lamp-4821'),
    ("x --db-password 'Zebra-Lamp-4821'", 'Zebra-Lamp-4821'),
    ('tool --password \\\n  Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('<password>Zebra-Lamp-4821</password>', 'Zebra-Lamp-4821'),
    ('tool --password $DB" Zebra-Lamp-4821"', 'Zebra-Lamp-4821'),
    ('bash -c "login --token $TOKEN" --password Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('tool --password $DB@Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('tool --password "a\\"b 1 Zebra-Lamp-4821"', 'Zebra-Lamp-4821'),
    ('tool --password ab1\\ Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ("tool --password 'ab1'Zebra-Lamp-4821", 'Zebra-Lamp-4821'),
    ('tool --password $(echo Zebra-Lamp-4821)', 'Zebra-Lamp-4821'),
    ('tool --password `echo Zebra-Lamp-4821`', 'Zebra-Lamp-4821'),
    ('tool --password "Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('<password>\n  Zebra-Lamp-4821\n</password>', 'Zebra-Lamp-4821'),
    ('<token type="s">Zebra-Lamp-4821</token>', 'Zebra-Lamp-4821'),
    ("DB_PASSWORD=hunter", "hunter"), ("DB_PASS=hunter2x", "hunter2x"), ("export MYSQL_PASS='s3cretpw'", "s3cretpw"),
    ("smtp_pass = qwerty99", "qwerty99"), ("REDIS_PW=zxcvbn12", "zxcvbn12"),
    ("curl -u admin:s3cretpw https://example.com", "s3cretpw"), ("curl -sS --user 'bob:hunterx' http://h", "hunterx"),
    ("mysql -uroot -ps3cretpw db", "s3cretpw"), ("mysqldump -h db -pHunterTwo app", "HunterTwo"),
    ("postgres://u:pw9x@h/db", "pw9x"), ('{"password": "correct horse"}', "correct horse"),
    ("password = 'correct horse'", "correct horse"), ('if token == "tok-9f8e7d": pass', "tok-9f8e7d"),
    ("PASSWORD=${DB_PASSWORD:-hunter2}", "hunter2"), ("password: Tr0ub4dor&3", "Tr0ub4dor"),
    # Korean
    ("비번: qwer1234", "qwer1234"), ("비번 = letmein", "letmein"), ("비밀번호: hunterxx", "hunterxx"),
    ("비밀번호가 qwer1234 입니다", "qwer1234"), ("비밀번호는 abcd1234입니다", "abcd1234"),
    ("암호는 zxcv!2345", "zxcv!2345"), ("비번은 1234야", "1234"), ("패스워드가 pa55word", "pa55word"),
    # Resident numbers
    (RRN, "1234567"), ("900101 1234567", "1234567"), ("900101.1234567", "1234567"), ("900101–1234567", "1234567"),
    ("900101—1234567", "1234567"), ("900101 - 1234567", "1234567"), ("9001011234568", "1234568"),
    ("주민번호 9001011234567", "1234567"), ("주민등록번호: 0502283123456", "3123456"),
    # Cards
    (CARD, "1111 1111"), ("4111.1111.1111.1111", "1111.1111"), ("4111\n1111\n1111\n1111", "1111\n1111"),
    ("4111 1111\n1111 1111", "1111 1111"), ("3782.822463.10005", "822463"), ("5555-5555-5555-4444", "5555-4444"),
    ("4111–1111–1111–1111", "1111–1111"), ("card 4012888888881881", "88888888"),
    # Invisible characters must not let a finding survive redaction
    (CARD + "\u200b5", "1111 1111"), ("note\u200bsk-" + "a1" * 12, "a1a1a1"), ("pass\u200bword: abcd1234", "abcd1234"),
    ("password: ab\u200bcd1234", "cd1234"), ("x\u200b" + RRN, "1234567"),
    # Exemptions for harmless code must not cover a secret
    ('password = os.getenv("DB_PASSWORD", "Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = get_secret("Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = make_password("Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password: 7%Zebra-Lamp48', 'Zebra-Lamp48'),
    ('비밀번호: 3일Zebra-4821', 'Zebra-4821'),
    ('password: 12주Kite-9931', 'Kite-9931'),
    ('password = $(echo Zebra-Lamp-4821)', 'Zebra-Lamp-4821'),
    ('password = {{ "Zebra-Lamp-4821" }}', 'Zebra-Lamp-4821'),
    ('password = {{Zebra-Lamp-4821}}', 'Zebra-Lamp-4821'),
    ('password = getpass.getpass() # Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password = getpass.getpass(); password = "Zebra-Lamp-4821"', 'Zebra-Lamp-4821'),
    ('password = os.environ["X"] or "Zebra-Lamp-4821"', 'Zebra-Lamp-4821'),
    ('password = os.getenv("Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = os.environ.get("DB", "Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = os.getenv(\n    "DB",\n    "Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = getpass.getpass("Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = os.environ["Zebra-Lamp-4821"]', 'Zebra-Lamp-4821'),
    ('secret = load(key="Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('token = decode(b"Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = hash.make().update("Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password: get_secret("Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = $(printf Zebra-Lamp-4821)', 'Zebra-Lamp-4821'),
    ('password = $(cat /run/secrets/db; echo Zebra-Lamp-4821)', 'Zebra-Lamp-4821'),
    ('password = $(cat "Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password = $(cat /run/secrets/db) Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password: $(echo Zebra-Lamp-4821)', 'Zebra-Lamp-4821'),
    ('password = {{ x | default("Zebra-Lamp-4821") }}', 'Zebra-Lamp-4821'),
    ('password = {{ vault.db }} Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password = ${DB_PASSWORD}Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password = $DB_PASSWORD:Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password = $ECRETZebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password = <Zebra-Lamp-4821>', 'Zebra-Lamp-4821'),
    ('password = ******** Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password = None or "Zebra-Lamp-4821"', 'Zebra-Lamp-4821'),
    ('password = None # Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('if password == Zebra-Lamp-4821:', 'Zebra-Lamp-4821'),
    ('if token == x: token = "Zebra-Lamp-4821"', 'Zebra-Lamp-4821'),
    ('password: 90일Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('비밀번호는 3개-Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('비밀번호: 2027년Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('curl -u admin:${PASS}Zebra-Lamp-4821 https://h', 'Zebra-Lamp-4821'),
    ('curl -u "admin:$PASS Zebra-Lamp-4821" https://h', 'Zebra-Lamp-4821'),
    ('mysql -p${DB_PASS}Zebra-Lamp-4821 app', 'Zebra-Lamp-4821'),
    ("mysql -p'${DB_PASS} Zebra-Lamp-4821' app", 'Zebra-Lamp-4821'),
    ('postgres://u:${PASS}Zebra-Lamp-4821@host/db', 'Zebra-Lamp-4821'),
    ('DB_PASS=${DB_PASS}Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password = fn(")",\n"Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ('password != "Zebra-Lamp-4821"', 'Zebra-Lamp-4821'),
    ('비밀번호: 90일 Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('비밀번호: 48213번', '48213'),
    ('password: 918273%!@#', '918273'),
    ('비밀번호는 1987년!@#', '1987'),
    ('1.900101-1234567', '1234567'),
    ('2.900101 1234567', '1234567'),
    ('CorrectHorseBatteryStapleOrange2024', 'Staple'),
    ('password=x) token=f(\n"Zebra-Lamp-4821")', 'Zebra-Lamp-4821'),
    ("password=None.hunter22", "hunter22"), ("PASSWORD=${A},hunter22", "hunter22"),
    ("[[sk-" + "a1" * 12 + "]]", "a1a1a1"), ("[[" + "aZ3kQ9xW" * 5 + "]]", "aZ3kQ9xW"),
]

HARMLESS = [
    'tool --password $DB_PASSWORD',
    'gh login --token <your-token>',
    'tool --token $(gh auth token)',
    'tool --password --port 5432',
    'Run "gh login --token value" and wait 5 seconds',
    'bash -c "login --token $TOKEN" --port 5432',
    'tool --token $(get_token) --port 5432',
    'the --token option takes 1 value',
    '--max-tokens 4096',
    'tool --password-file /run/secret1',
    '<token>...</token>',
    # Code and placeholders
    "password = getpass.getpass()", "password = os.getenv('DB_PASSWORD')", 'token = os.environ["API_TOKEN"]',
    "if token == x:", "if password != confirm:", "DB_PASSWORD=${DB_PASSWORD}", "export API_TOKEN=$API_TOKEN",
    "password: <your-password>", "api_key = <API_KEY>", "token: {{ secrets.TOKEN }}", "password = None",
    "password: ********", "PGPASSWORD=$(cat /run/secrets/db)", "secret = get_secret()", "token = self.next_token()",
    "redis://user:${REDIS_PASSWORD}@host/0", "postgres://app:<password>@localhost/db",
    "curl -u $USER:$TOKEN https://example.com", "curl -u admin https://example.com",
    "mysql -u root -p mydb", "mysql -uroot -p${DB_PASS} app", "mkdir -p build/out", "ssh -p 2222 host",
    "docker run -p 8080:80 nginx", "mysqldump --port=3306 app", "DB_PASS=${DB_PASS}", "passenger=3", "bypass=1",
    "first_pass = true", "tests pass: 10", "max_tokens=4096", "tokenizer=cl100k_base", "token_count=5",
    "password_policy = strict", "secretary = Kim", "password_reset_enabled=true", "TOKEN_TYPE=jwt",
    # Korean
    "비밀번호 변경 방법", "비밀번호는 90일마다 바꾼다", "비밀번호가 8자 이상이어야 한다", "비밀번호는 2027년부터 필수",
    "암호는 10자리 이상", "비밀번호가 틀리면 3회까지 재시도", "비번: 다음 회의에서 정함", "비밀번호: 변경 예정",
    "암호화는 AES-256 사용", "토큰 만료는 3600초", "주민센터 9시에 방문", "주문번호 1234567890123",
    "회의는 2026.12.31 14:00, 참석 12명", "매출 1,234,567원, 전년 대비 8.5% 증가",
    "연도별: 2023 2024 2025 2026", "2023.2024.2025.2026", "2023\n2024\n2025\n2026",
    "금액\n1000\n2500\n3000\n4200", "서버 192.168.100.200 점검", "버전 1.2.3 -> 1.2.4",
    # Numbers and identifiers
    "id 550e8400-e29b-41d4-a716-446655440000", "order 1234567890123", "timestamp 1798638075000",
    "epoch ms 1801011234567", "barcode 8801234567893", "call 010-1234-5678 or 02-123-4567",
    "2026-12-30 14 05 17 2026-12-31", "period 260101-261231", "range 100000 - 200000", "pi 3.14159265358979",
    "commit " + "0123456789abcdef" * 2 + "01234567", *IDS, *(f"[2026-06-17] Correction “a” (source {i}): b" for i in IDS),
    " ".join(IDS), IDS[3].upper(), "src/components/settings/AccountPanel2/IndexFile.tsx",
    # Prose
    "How to reset a password", "Password: required for login", "The token budget is 2000 per call",
    "Secret: the cafe behind the station", "Run sk-learn\nthen read the 2 examples",
    "A bearer of bad news arrived", "-----BEGIN PUBLIC KEY-----\nabc",
    # Values that are only references
    'password = os.environ.get("DB_PASSWORD")',
    'password = getenv("API_KEY")',
    'password = input_password()',
    'if token == expected_token:',
    'password = ${DB_PASSWORD},',
    'password = {{ db_password }}',
    'password = $(pass show prod/db)',
    'token = $(gh auth token)',
    '{"password": "<password>"}',
    'password = ${DB_PASSWORD} 로',
    'password: ${DB_PASSWORD}\nuser: app',
    'curl -u "admin:$PASS" https://example.com',
    "mysql -p'${DB_PASS}' app",
    '비밀번호는 90일마다, 8자 이상',
    '비밀번호: 2027년부터 적용',
    'if token != "":', "비밀번호: 90일 마다 변경", "비밀번호: 3개월 주기",
]


# Each repeats the start of a pattern, which is where backtracking would grow.
HOSTILE = ["--password " * 12_000, "-token x\\'' " * 8_000, '--password "' * 12_000, "--token $(" * 12_000, "--token " + "$(" * 50_000, "--a-" * 30_000, "<password>" * 12_000, "curl " * 20_000, "curl -u " * 12_000, "mysql " * 16_000, "mysql -p" * 12_000, "sk-a\n" * 20_000,
           "eyJ" + "a\n1" * 30_000, "eyJaaaaaaaa." * 8_000, "a_pass=" * 14_000, "900101 " * 14_000,
           "주민번호 " * 20_000, "4111 " * 20_000, "4111.1111\n" * 10_000, "[[" + "Ab" * 50_000, "==" * 50_000,
           "password= <" * 9_000, "token={{" * 12_000, "a.b." * 25_000, "비밀번호는 " * 15_000, " ".join(IDS) * 300, "1-" * 50_000, "a1" * 50_000]


class GuardTableTest(unittest.TestCase):
    def test_a_token_of_a_known_format_never_counts_as_a_name(self):
        """Also where find itself says only that it is a random one: behind letters, with other dashes, and over two lines."""
        unsure = set()
        for token in FORMATS:
            cut = len(token) // 2
            forms = {token, token.replace("-", "\u2011"), token.replace("-", "\u2013"), token.replace("-", "\u2212"), *(token[:n] + "\n" + token[n:] for n in (cut, len(token) - 12))}
            for form in forms:
                for before in ("", "My_", "My-", "The_Team_", "Team-2026_my_", "My\u2010", "see:", "Key.", "see/", "a+", "My_\u200b"):
                    for text in (before + form, f"{NAMES[0]} and {before}{form} here"):
                        with self.subTest(text):
                            if guard.find(text):
                                self.assertFalse(guard.name_only(text))
                                if guard.find(text) == [guard.RANDOM]:
                                    unsure.add(token)
        # The cases that find is not sure about were really met.
        self.assertGreater(len(unsure), 20, unsure)

    def test_an_ordinary_long_name_counts_as_one(self):
        for name in NAMES:
            with self.subTest(name):
                self.assertEqual(guard.find(name), [guard.RANDOM])
                self.assertTrue(guard.name_only(name))
        self.assertTrue(guard.name_only("\n".join(NAMES)))
        self.assertFalse(guard.name_only("plain words"))

    def test_a_labelled_password_behind_letters_is_no_name(self):
        for text in ("my_pwd: abcd1234", "the_bearer a1B2c3D4e5F6g7H8", "x_curl -u me:abcd1234 https://example.org"):
            with self.subTest(text):
                self.assertFalse(guard.name_only(f"{NAMES[0]}\n{text}"))

    def test_a_jwt_with_a_very_long_first_part_is_no_name(self):
        for size, dots, name in ((1999, True, False), (2001, True, False), (9000, True, False), (50, False, True)):
            with self.subTest(size=size, dots=dots):
                text = f"{NAMES[0]}\nmy_eyJ" + ("ab1" * size)[:size] + ".abcdefgh12.abcdefgh12" * dots
                self.assertEqual(guard.JOINED["JWT"].search(text) is None, name)
                if not name:
                    self.assertFalse(guard.name_only(text))

    def test_a_long_text_is_judged_fast(self):
        """Also one in which a token could start at every sign."""
        for run in (f"{NAMES[0]} ", "_", "-", "/", "_eyJ", "_eyJaaaaaaaa", "_ghp_", "_a"):
            text = (NAMES[0] + " " * (run != "_") + run * 99_900)[:99_900]
            with self.subTest(run):
                started = time.perf_counter()
                guard.name_only(text)
                self.assertLess(time.perf_counter() - started, 5)

    def test_hostile_input_is_fast(self):
        for text in HOSTILE:
            with self.subTest(text[:12]):
                start = time.process_time()
                guard.redact(text)
                self.assertLess(time.process_time() - start, 2)

    def test_redacting_many_matches_is_fast(self):
        for unit in ("token=a( ", "password=${A} "):
            with self.subTest(unit):
                text = (unit * 20_000)[:100_000]
                start = time.process_time()
                guard.redact(text)
                self.assertLess(time.process_time() - start, 0.5)

    def test_secrets(self):
        for text, payload in SECRETS:
            with self.subTest(text[:40]):
                self.assertTrue(guard.find(text))
                self.assertNotIn(payload, guard.redact(text))
                self.assertEqual(guard.find(guard.redact(text)), [])

    def test_a_korean_word_right_before_or_after_hides_no_secret(self):
        for text, payload in SECRETS:
            for joined in ("토큰은" + text, text + "입니다"):
                with self.subTest(joined[:40]):
                    self.assertTrue(guard.find(joined))
                    self.assertNotIn(payload, guard.redact(joined))
        for text in ("sk-텔레콤-요금제-변경-안내-문서-정리-합니다", "mysql에서 -p옵션은 암호를 묻는다", "curl로 -u옵션:설명을 본다"):
            self.assertEqual(guard.find(text), [], text)

    def test_every_kind_of_blank_counts_as_one(self):
        for blank in "\x1c\x1f\x85\xa0\u1680\u2003\u2028\u2029\u3000\r\t":
            for text in ("Bearer{}" + "a1B2" * 6, "mysql{}-pHunter2pw", "curl{}-u bob:hunter2pw", "Authorization:{}Basic " + "a1B2" * 5):
                with self.subTest(ascii(blank) + text[:8]):
                    self.assertTrue(guard.find(text.format(blank)))

    def test_harmless(self):
        for text in HARMLESS:
            with self.subTest(text):
                self.assertEqual(guard.find(text), [])


if __name__ == "__main__":
    unittest.main()

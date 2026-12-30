"""A table of invented secrets and harmless texts. Token formats are assembled so scanners ignore this file."""
import time
import unittest

import guard

A, H, D = "a1B2" * 16, "0a1b" * 16, "a1" * 24
CARD, RRN = "4111 1111 1111 1111", "900101-1234567"
PGP = "-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nlQOYBFake+Line/One\nSecondfakeline==\n-----END PGP PRIVATE KEY BLOCK-----"

# (text, the part that must not survive redaction)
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
    # Keys and headers
    (PGP, "Secondfakeline"), (PGP, "lQOYBFake"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIfake\n-----END RSA PRIVATE KEY-----", "MIIfake"),
    ("-----BEGIN PRIVATE KEY-----\nabcfake", "abcfake"),
    ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"), ("Bearer " + A[:30], A[:30]),
    # Assignments and commands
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
    ('password: 30일, Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('비밀번호는 90일이고 값은 Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('비번은 6개월마다 바꾸며 지금은 Zebra-Lamp-4821 입니다', 'Zebra-Lamp-4821'),
    ('암호: 3개, qwer1234', 'qwer1234'),
    ('tool --password Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('tool --password hunterxy --host h', 'hunterxy'),
    ('gh login --token Zebra-Lamp-4821 --host h', 'Zebra-Lamp-4821'),
    ("app --api-key 'Zebra-Lamp-4821'", 'Zebra-Lamp-4821'),
    ('password: |\n  Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('secret: >-\n    Zebra-Lamp-4821\nuser: a', 'Zebra-Lamp-4821'),
    ('api_key: |\n  hunterxy', 'hunterxy'),
    ('<password>Zebra-Lamp-4821</password>', 'Zebra-Lamp-4821'),
    ('<api.token type="s">Zebra-Lamp-4821</api.token>', 'Zebra-Lamp-4821'),
    ('비밀번호 Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('비번 qwer1234 입니다', 'qwer1234'),
    ('curl https://h \\\n  -u admin:Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('curl -u \\\n  admin:Zebra-Lamp-4821 https://h', 'Zebra-Lamp-4821'),
    ("curl -sS \\\n -H 'a: b' \\\n --user bob:hunterxy h", 'hunterxy'),
    ('password = "abc\\"Zebra-Lamp-4821"', 'Zebra-Lamp-4821'),
    ("password: 'it\\'s Zebra-Lamp-4821'", 'Zebra-Lamp-4821'),
    ('{"password": "a\\"b Zebra-Lamp-4821"}', 'Zebra-Lamp-4821'),
    ('curl -u "a:x\\"y Zebra-Lamp-4821" https://h', 'Zebra-Lamp-4821'),
    ('password = "unclosed\\" Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('postgres://u:pa@Zebra-Lamp-4821@host/db', 'Zebra-Lamp-4821'),
    ('redis://:Zebra-Lamp-4821@x@h/0', 'Zebra-Lamp-4821'),
    ('postgres://u:${PASS}@Zebra-Lamp-4821@h/db', 'Zebra-Lamp-4821'),
    ('[[Correct-Horse-Battery-Staple-Orange-2024]]', 'Staple'),
    ('tool --password $(echo Zebra-Lamp-4821)', 'Zebra-Lamp-4821'),
    ('tool --password correct-horse-battery --host h', 'battery'),
    ('password: |\n  ${PLACEHOLDER}\n  Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('password: |\n  <your password>\n  Zebra-Lamp-4821', 'Zebra-Lamp-4821'),
    ('tool --password Zebra\\ Lamp-4821', 'Lamp'),
    ('DB_PASSWORD=`echo Zebra-Lamp-4821`', 'Zebra-Lamp-4821'),
    ('password = Zebra$(echo Lamp 4821)', '4821'),
    ("curl -u admin:$(printf '%s' Zebra-Lamp-4821) https://h", 'Zebra-Lamp-4821'),
    ("export API_TOKEN=Zebra'Lamp 4821' next", '4821'),
    ('mysql -u r -pZebra-\\\nLamp-4821 db', 'Lamp'),
    ('app --api-key ${X:-Zebra Lamp-4821};ls', 'Lamp'),
    ("password=None.hunter22", "hunter22"), ("PASSWORD=${A},hunter22", "hunter22"),
    ("[[sk-" + "a1" * 12 + "]]", "a1a1a1"), ("[[" + "aZ3kQ9xW" * 5 + "]]", "aZ3kQ9xW"),
]

HARMLESS = [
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
    "commit " + "0123456789abcdef" * 2 + "01234567", "src/components/settings/AccountPanel2/IndexFile.tsx",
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
    # Follow-up formats in ordinary text
    '비밀번호는 90일마다 바꾼다',
    '비밀번호는 90일마다 SHA-256 해시로 저장',
    '비밀번호는 90일, ISO27001 기준',
    'password: 30일, 이후 만료',
    'Use --password to set it',
    'the --token flag is required',
    'tool --password-file /run/pw',
    'tool --password $PASS',
    'tool --password <password>',
    'password: |\n  Ask the team lead for access',
    'description: |\n  hunterxy',
    '<password></password>',
    '<password>${DB_PASSWORD}</password>',
    '<passwordPolicy>strict</passwordPolicy>',
    '<title>Reset your password</title>',
    '비밀번호 변경 방법',
    '비밀번호 sha256sum 저장 방식',
    '비밀번호 SHA256 해시',
    'curl https://h \\\n  -u $USER:$TOKEN',
    'curl https://h \\\n  -u admin',
    'password = "${DB_PASSWORD}"',
    'postgres://app:<password>@localhost/db',
    'redis://user:${REDIS_PASSWORD}@host/0',
    'password: |\n  ${DB_PASSWORD}\nuser: app', 'password: |\n  <your password>', 'tool --password $(cat /run/pw) --host h',
    # Ordinary notes about passwords, tokens and options
    '비밀번호는 90일마다 바꾸고 argon2id 로 해시한다',
    '비밀번호는 8자 이상, bcrypt_cost12 사용',
    '비밀번호는 90일 주기, Windows2019 서버 적용',
    'run it with --password instead',
    '--token required',
    '비밀번호 oauth2.0 로 대체',
    '<token>string</token>',
    '<password>your password</password>',
    '비밀번호는 30일마다 만료되며 ssha512 방식은 쓰지 않는다',
    '비밀번호는 3회 틀리면 iso27001 절차를 따른다',
    '암호는 6개월마다 교체하고 pbkdf2 반복 횟수를 늘린다',
    'password: 90일 주기로 k8s1.29 업그레이드와 함께 점검',
    '비번은 2주마다 바꾸라는 공지가 team2024 채널에 올라왔다',
    '패스워드는 12자 이상이며 sha256sum 결과와 비교하지 않는다',
    '비밀번호 정책 v2.1 문서를 읽어 주세요',
    '비밀번호 log4j2 설정과는 무관합니다',
    '비밀번호 md5 저장은 금지',
    '패스워드 utf8mb4 컬럼에 저장',
    '비번 ipv6 접속과 상관없음',
    '비밀번호 sha3 로 전환 검토',
    '토큰 만료는 3600초이고 refresh_v2 흐름을 쓴다',
    '토큰은 1시간 뒤 만료됩니다',
    '--password 옵션은 셸 기록에 남습니다',
    'Use --password only on trusted machines',
    'The --token option was removed in version 3',
    'Pass --secret when prompted',
    'The --api-key setting is documented below',
    'We renamed --password to --password-file',
    'Never use --password; read it from stdin',
    'Does --token work with SSO',
    '<secret>description</secret> is the field name',
    '<password>required</password> marks the field',
    '<token>YOUR_TOKEN</token>',
    '<apiKey>string (optional)</apiKey>',
    '<password>비밀번호를 입력하세요</password>',
    'The password rules changed last Friday',
    'Tokens rotate every 24 hours automatically',
    'We discussed the secret santa budget',
    "Don't share your password (not even with IT",
    "password: don't reuse the old one",
    '회의에서 비밀번호 관리자 도입을 논의했다',
    '비밀번호를 잊으면 02-123-4567 로 연락',
    'API key rotation is scheduled for Q3 2027',
    'curl -u is followed by user and password',
    '설정 파일의 token 항목은 비워 둔다',
    'The secret to good bread is time',
]


# Each repeats the start of a pattern, which is where backtracking would grow.
HOSTILE = ["curl " * 20_000, "curl -u " * 12_000, "mysql " * 16_000, "mysql -p" * 12_000, "sk-a\n" * 20_000,
           "eyJ" + "a\n1" * 30_000, "eyJaaaaaaaa." * 8_000, "a_pass=" * 14_000, "900101 " * 14_000,
           "주민번호 " * 20_000, "4111 " * 20_000, "4111.1111\n" * 10_000, "[[" + "Ab" * 50_000, "==" * 50_000,
           "--password " * 9_000, "password: |\n" * 9_000, "<password " * 11_000, "<a.password>" * 9_000, "비밀번호 " + "a1" * 50_000,
           "비밀번호는 30일 " * 8_000, "curl \\\n" * 16_000, "curl -u \\\n" * 11_000, "[[" + "Ab-" * 33_000,
           'password="\\"' * 9_000, "password='" + "\\'" * 50_000, "://a:" + "@" * 99_000, "password= <" * 9_000, "token={{" * 12_000, "a.b." * 25_000, "비밀번호는 " * 15_000]


class GuardTableTest(unittest.TestCase):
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

    def test_unclosed_quote_or_bracket_hides_one_line(self):
        for opening in ("password = 'abc", "token=f(x", "tool --password $(abc", "password: {abc1"):
            with self.subTest(opening):
                self.assertTrue(guard.redact(opening + "\nkeep this line").endswith("\nkeep this line"))
        self.assertNotIn("4821", guard.redact('password=${A} x token=f(\n"Zebra-Lamp-4821")'))

    def test_secrets(self):
        for text, payload in SECRETS:
            with self.subTest(text[:40]):
                self.assertTrue(guard.find(text))
                self.assertNotIn(payload, guard.redact(text))
                self.assertEqual(guard.find(guard.redact(text)), [])

    def test_harmless(self):
        for text in HARMLESS:
            with self.subTest(text):
                self.assertEqual(guard.find(text), [])


if __name__ == "__main__":
    unittest.main()

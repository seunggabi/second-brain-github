"""Dates that a text names, as proposals for a due date. The user picks one, and nothing is set without a yes.

Also the past days that a question names, which limit a recall.
"""
import json
import re
from bisect import bisect
from datetime import date, timedelta

LIMIT = 5
TEXT_LIMIT = 20_000
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
KOREAN = "월화수목금토일"
NEAR = {"today": 0, "tomorrow": 1, "오늘": 0, "내일": 1, "모레": 2}
# The first letters come first, because trying every form of a date at each letter took most of the time for a long note.
PATTERN = re.compile(rf"""(?:(?<![\w./-])(?=[\dadfijmnostw])|(?=[\d오내모다이{KOREAN}]))(?:
    (?<![\w./-])(?:
      (?P<year>\d{{4}})[-./](?P<month>\d{{1,2}})[-./](?P<day>\d{{1,2}})(?![\d/-])
    | (?P<name>{MONTH})\ (?P<nameday>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\ (?P<nameyear>\d{{4}}))?\b
    | (?P<dayfirst>\d{{1,2}})(?:st|nd|rd|th)?\ (?:of\ )?(?P<nameafter>{MONTH})(?:,?\ (?P<yearafter>\d{{4}}))?\b
    | (?P<a>\d{{1,2}})/(?P<b>\d{{1,2}})(?:/(?P<slashyear>\d{{4}}))?(?![\d/])
    | in\ (?P<days>\d{{1,3}})\ days?\b
    | (?P<near>today|tomorrow)\b
    | (?:(?P<which>next|this)\ )?(?P<weekday>{'|'.join(WEEKDAYS)})\b
    )
    | (?<!\d)(?:(?P<koyear>\d{{4}})년\ ?)?(?P<komonth>\d{{1,2}})월\ ?(?P<koday>\d{{1,2}})일
    | (?<!\d)(?P<kodays>\d{{1,3}})일\ ?(?:뒤|후)
    | (?P<konear>오늘|내일|모레)
    | (?:(?P<kowhich>다음|이번)\ ?주\ ?)?(?P<koweekday>[{KOREAN}])요일)
    """, re.VERBOSE | re.IGNORECASE)
# Words that make a date something else than a day to do something on: a day of every year, or the number of a version.
YEARLY = re.compile(r"(?=[abde생기출태매해])(?:\b(?:(?:birthdays?|b-?day|anniversar(?:y|ies))(?!\ (?:gifts?|presents?|party|bash|cards?|cakes?|dinner|lunch|trip)\b)|born|date\ of\ birth|dob|every\ year|each\ year)\b"
                    r"|(?:생일|생신|기념일)(?!\ ?(?:선물|파티|잔치|카드|케이크|여행))|출생|태어|매년|해마다)", re.IGNORECASE)
LATEST = re.compile(r"\b(?:due|by|until|till|before|deadline)(?:\ on|:)?\s*$", re.IGNORECASE)
REPEATED = re.compile(r"(?:\b(?:(?:every|each)(?:\ (?:other|second|third|fourth|\d{1,2}))?(?:\ (?:weeks?|months?)\ on)?|since|last(?:\ year(?:\ on)?)?)"
                      r"|매주|매월|매달|격[주월]로?|\d{1,2}\ ?(?:주|개월|달)(?:마다|에\ ?한\ ?번씩?)|(?:재?작년|지난\ ?(?:주|달|해)?)에?)\s*$", re.IGNORECASE)
# The same said after the day. "weekly" only at the end, because "the Friday weekly report" names one day.
REPEATED_AFTER = re.compile(r"(?:\ ?(?:아침|점심|저녁|밤|낮|새벽|오전|오후|\d{1,2}시(?:\ ?\d{1,2}분)?))*(?:에?마다|\ 마다(?![가-힣]))"
                            r"|,?\ (?:(?:every(?:\ other)?|each)\ (?:week|month)\b|weekly(?=\s*(?:[.,;!?)]|$)))", re.IGNORECASE)
VERSION = re.compile(r"(?:\bv(?:er(?:sion)?)?\.?|버전)\s*[:=]?\s*$", re.IGNORECASE)
# image:2027-02-03, but not due:2027-02-03.
TAGGED = re.compile(r"(?<![A-Za-z])(?!(?:due|by|until|deadline|date|when|on)[:=])[a-z0-9_./-]*[a-z0-9][:=@]$")
# dentist:2027-02-03 names a day, but the words here come before the name of a version. The same with a path, a dash or a digit.
LABEL = re.compile(r"(?:^|(?<=[\s(\[,;]))(?!(?:image|tag|ver(?:sion)?|release|build|snapshot|nightly|latest|app|api|web|server|client|worker|service|docker|container|registry|package|kernel|schema"
                   r"|model|node|python|ruby|java|ubuntu|debian|alpine|nginx|redis|postgres|mysql|commit|branch|ref|rev|sha|id|key|log|file|backup):)[a-z]{2,}:$")
# Names: USA Today, the Today Show, Black Friday, Friday the 13th. "I fly to the USA today" is none, so the letter case counts.
NAME_BEFORE = re.compile(r"\b(?:USA|Psychology|Physics|History|Christianity|Black|Good|Ruby|Cyber|Easter|Ash|Palm|Whit|Super\ Bowl)\ $")
NAME_AFTER = re.compile(r"\ (?:Show\b|the\ 13th|Times\b)")
FILE = re.compile(r"_\w|(?:\ at\ \d[\d.]*(?:\ ?[ap]m)?|[\w.:()-]*)\.(?:pdf|docx?|xlsx?|pptx?|hwpx?|txt|md|csv|tsv|json|ya?ml|xml|html?|log|zip|t?gz|tar|png|jpe?g|gif|heic|svg|mov|mp[34]|wav|m4a|ics|eml|sql|py|js|sh|bak)\b",
                  re.IGNORECASE)
BUILD = re.compile(r"\b(?:build|tag|image|snapshot|(?:upgrade|update)d?\ to)\ $", re.IGNORECASE)
# What was cancelled, not what is to be cancelled: "June 5 is cancelled" and "6월 5일 회의 취소", but not "cancel the gym by June 5".
CANCEL = re.compile(r"(?=[csf취무])(?:cancell?ed|call(?:ed)?\ [\w\ ]{0,30}off|scrapped|fell\ through|취소|무산)", re.IGNORECASE)
CANCELLED_AFTER = re.compile(r"""(?:(?!\b(?:that|about|if|whether|because|not|never|may|might|could|can)\b|n['’]t\b)[^.,;!?])*?
    (?:\b(?:cancell?ed|called\ off|scrapped)\b(?=\s*(?:$|[-.,;!)\]–—]|(?:by|because|due|again|now)\b))|\b(?:(?:was|were|is|are|got|been)\ (?:cancell?ed|called\ off|scrapped)|fell\ through)\b(?!\?)
    |(?:취소|무산)(?=\s*(?:$|[-.,;!)\]])|됨|되었|됐|된|돼|했|함)(?!\w{0,3}(?:다고|다는|다면|는지)))""", re.VERBOSE | re.IGNORECASE)
CANCELLED_BEFORE = re.compile(r"""(?:(?<!\bthe\ )(?<!\ba\ )(?<!\bmy\ )(?<!\bour\ )(?<!\bnot\ )\bcancell?ed\b|\bcalled\ off\b|\bscrapped\b)(?:(?!\b(?:and|but|so|now|new|until|instead|to)\b)[^.,;!?])*$
    |(?:취소|무산)(?:됨|된|되었\w*|됐\w*)?\s*[\])]?\s*[-:–]?\s*$""", re.VERBOSE | re.IGNORECASE)
CONDITION = re.compile(r"\b(?:if|unless|when|in\ case|should)\b", re.IGNORECASE)
COUNTER = re.compile(r"(?:\b(?:chapter|ch|pages?|part|step|lesson|episode|ep|section|slide|unit|vol(?:ume)?|round|phase|scored?)\.?|챕터|단계|진도)\s*$", re.IGNORECASE)
# 6월 5일생, 내일배움카드 and 3일 후기 only begin like a date.
GOES_ON = dict(koday=re.compile(r"생(?![일신]\ ?(?:선물|파티|잔치|카드|케이크|여행))"), konear=re.compile("배움|의집"), kodays=re.compile("기"))
LAST_YEAR = re.compile(r",?\ (?:of\ )?last\ year\b", re.IGNORECASE)
# 2027.6.5 is how a date is written in Korean, and how many programs number their versions.
DOTTED = re.compile(r"\d{4}\.\d")
RELEASE = re.compile(r"(?:\b(?:release|build|tag|upgrade|update)(?:d?\ to)?|[=<>@]|릴리[스즈]|빌드|업데이트)\s*$", re.IGNORECASE)
NUMBERED = re.compile(r"\.?[a-z0-9]|[+_]|\s*(?:버전|릴리[스즈]|빌드)", re.IGNORECASE)
HANGUL = re.compile("[가-힣]")
DEADLINE = re.compile(r"\b(?:due|by|until|till|on|before|deadline)(?:\ on|:)?\s*$", re.IGNORECASE)
SENTENCE = re.compile(r"[.!?;](?<!\bjan[.!?;])(?<!\bfeb[.!?;])(?<!\bmar[.!?;])(?<!\bapr[.!?;])(?<!\bjun[.!?;])(?<!\bjul[.!?;])(?<!\baug[.!?;])(?<!\bsep[.!?;])(?<!\bsept[.!?;])(?<!\boct[.!?;])(?<!\bnov[.!?;])(?<!\bdec[.!?;])\s", re.IGNORECASE)
# "June 5 - call Kim" and "June 5 - 14:00" are one day. "June 5 - 7" is not.
UP_TO = re.compile(rf"\s*(?:\([^)]{{1,12}}\)\s*)?(?:(?:[-–—~〜]|\b(?:to|through|until|till)\b|부터)\s*(?:the\ )?(?!\d{{1,2}}(?::\d|\s?[ap]\.?m\b))(?:\d|(?:{MONTH}|{'|'.join(WEEKDAYS)})\b|[{KOREAN}]요일)|부터.{{0,20}}까지)", re.IGNORECASE)
UP_FROM = re.compile(r"(?:\d(?:st|nd|rd|th|일)?\s*(?:[-–—~〜]|\b(?:to|through|until|till)\b)|\w[~〜]|\bbetween)\s*$", re.IGNORECASE)
BETWEEN = re.compile(r"\s*(?:\([^)]{1,12}\)\s*)?,?\s*(?:[-–—~〜]|to|through|until|till|부터|and)\s*(?:the\ )?", re.IGNORECASE)
WRITTEN = re.compile(r"\[(\d{4}-\d\d-\d\d)\] ")


def on_day(year, month, day, base):
    """Return the date, or the next one from the base when the text names no year."""
    # Eight years always hold a 29 February.
    for y in [int(year)] if year else range(base.year, base.year + 9):
        try:
            found = date(y, int(month), int(day))
        except ValueError:
            continue
        if year or found >= base:
            return [found]
    return []


def meant(m, base):
    """Return every day that the words can mean."""
    month = lambda name: MONTHS.index(name[:3].lower()) + 1
    if m["year"]:
        return on_day(m["year"], m["month"], m["day"], base)
    if m["name"]:
        return on_day(m["nameyear"], month(m["name"]), m["nameday"], base)
    if m["dayfirst"]:
        return on_day(m["yearafter"], month(m["nameafter"]), m["dayfirst"], base)
    if m["komonth"]:
        return on_day(m["koyear"], m["komonth"], m["koday"], base)
    if m["a"]:
        # 3/4 is a day in March or in April, depending on the country.
        return on_day(m["slashyear"], m["a"], m["b"], base) + on_day(m["slashyear"], m["b"], m["a"], base)
    if m["days"] or m["kodays"]:
        return [base + timedelta(days=int(m["days"] or m["kodays"]))]
    if m["near"] or m["konear"]:
        return [base + timedelta(days=NEAR[(m["near"] or m["konear"]).lower()])]
    wanted = WEEKDAYS.index(m["weekday"].lower()) if m["weekday"] else KOREAN.index(m["koweekday"])
    this_week = base + timedelta(days=wanted - base.weekday())
    if m["kowhich"]:
        return [this_week + timedelta(days=7 * (m["kowhich"] == "다음"))]
    coming = base + timedelta(days=(wanted - base.weekday()) % 7)
    if (m["which"] or "").lower() == "this":
        return [this_week]
    # "Next Friday" is the coming one for some people and the one after it for others. The same goes for today's name.
    return [coming, coming + timedelta(days=7)] if m["which"] or coming == base else [coming]


def to_do_on(part):
    """Yield the matches that name one day to do something on: no birthday, no range, no version number."""
    found = list(PATTERN.finditer(part))
    if not found:
        return
    # Once for each part, because a long text can hold thousands of dates.
    ends = [e.end() for e in SENTENCE.finditer(part)]
    yearly, korean = {bisect(ends, y.start()) for y in YEARLY.finditer(part)}, HANGUL.search(part)
    cancelled, last = CANCEL.search(part), None
    for m in found:
        before, after = part[max(0, m.start() - 20):m.start()], part[m.end():m.end() + 40]
        # The rest of a range whose first day was left out.
        rest = last and 0 <= m.start() - last.end() <= 40 and BETWEEN.fullmatch(part, last.end(), m.start())
        last = None
        if rest or UP_TO.match(after) or UP_FROM.search(before):
            last = m
            continue
        if bisect(ends, m.start()) in yearly and not (LATEST.search(before) or re.match(r"\s*까지", after)) or REPEATED.search(before) or REPEATED_AFTER.match(after) or VERSION.search(before):
            continue
        if DOTTED.match(m[0]) and (not (korean or DEADLINE.search(before)) or RELEASE.search(before) or NUMBERED.match(after)):
            continue
        if m["year"] and (TAGGED.search(before) and not LABEL.search(part, max(0, m.start() - 20), m.start()) or BUILD.search(before)) or m["a"] and COUNTER.search(before):
            continue
        if not (m["near"] or m["days"]) and LAST_YEAR.match(after) or FILE.match(after) or (m["near"] or m["weekday"]) and (NAME_BEFORE.search(before) and m[0][0].isupper() or NAME_AFTER.match(after)) or any(m[k] and p.match(after) for k, p in GOES_ON.items()):
            continue
        if m["name"] and not m["nameyear"] and COUNTED.match(after):
            continue
        if cancelled and was_cancelled(part, m, ends):
            continue
        yield m


def was_cancelled(part, m, ends):
    """Tell whether the sentence says that what was on this day is cancelled."""
    at = bisect(ends, m.start())
    start, end = max(ends[at - 1] if at else 0, m.start() - 60), min(ends[at] if at < len(ends) else len(part), m.end() + 60)
    before, after = part[start:m.start()], part[m.end():end].rstrip()
    if LATEST.search(before) or re.match(r"\s*까지", after) or CONDITION.search(before):
        return False
    return bool(CANCELLED_AFTER.match(after) or CANCELLED_BEFORE.search(before))


def clear(text, on, day=""):
    """Return [{words, date}]: days after on that the words can only mean once. day: when the text was written, if not on that day."""
    found = [(d["words"], d["days"][0]) for d in proposed(text, day or on, on) if len(d["days"]) == 1]
    # In January, "December 28" is more likely the last one than the next.
    near = (date.fromisoformat(on) + timedelta(days=183)).isoformat()
    return [dict(words=words, date=day) for words, day in found if on < day and (day <= near or re.search(r"\d{4}", words))]


# ---- the setting that makes a clear day the due date ----

# Every Korean syllable with the ending of the past, such as 했 and 봤, but not 있 and 겠.
_PAST = "".join(chr(c) for c in range(0xAC00, 0xD7A4) if (c - 0xAC00) % 28 == 20 and chr(c) not in "있겠")
# Every Korean syllable that ends in the letter of a guess or a question, such as 갈 and 될.
_L_ENDING = "".join(chr(c) for c in range(0xAC00, 0xD7A4) if (c - 0xAC00) % 28 == 8)
# Nobody looks at a day before it is set, so any doubt leaves it as an offer.
CHANGED = re.compile(r"\b(?:cancel\w*|call(?:ed|ing)?\ (?:\w+\ ){0,3}off|scrapped|postpone\w*|reschedul\w*|delayed|moved|pushed|changed)\b"
                     r"|취소|무산|연기|미뤄|미룬|미룸|미뤘|보류|옮겨|옮긴|옮김|옮겼|변경|바뀌|바뀜", re.IGNORECASE)
NEGATED = re.compile(r"\b(?:not|never|cannot|neither|nor|except|no(?!\.?\s*\d))\b|\b\w+n['’]t\b|\b(?:do|does|did|is|are|was|were|wo|ca|could|should|would)nt\b"
                     r"|(?<![가-힣])안\ ?(?:됨|돼|되|된|함|해|하|감|갈|간|옴|온)|아니|아님|아닌|않|못|말고|없|제외", re.IGNORECASE)
# It may not happen, happens without the user, is no longer so, or is what somebody said or made up. Rather no day than a wrong one.
DOUBTED = re.compile(r"""\?
    | \b(?:if|unless|whether|when|in\ case|otherwise|depend\w*|permitting|provided|subject\ to|maybe|perhaps|probably|possibl[ye]|likely|might|could|would|tentative\w*|provisional\w*|pencill?ed
      |hop(?:e|es|ed|ing|efully)|wish\w*|wants?|wanted|consider\w*|think\w*|thought|guess\w*|assum\w*|suppos\w*|expect\w*|estimat\w*|seem\w*|(?:looks?|sounds?)\ like|suggest\w*|propos(?:e|ed|es|al)|options?|ideas?|candidates?|either
      |tb[acd]|to\ be\ (?:confirmed|decided|announced)|unconfirmed|undecided|unsure|unclear|not\ sure|pending|(?:a?waiting|waits?)|still\ (?:open|need\w*)|plann(?:ed|ing)
      |around|roughly|approx\w*|circa|or\ (?:so|later|earlier|thereabouts)|sometime|at\ the\ earliest|original(?:ly)?|previous(?:ly)?|former(?:ly)?|old\ (?:date|day|deadline|plan|time|appointment)|used\ to|last\ year|was|were|instead
      |skip\w*|fell\ through|closed|opens|(?:is|are)\ open|sold\ out|(?:comes?|came|is|are)\ out|away|holidays?|sa(?:id|ys)|told|heard|apparently|allegedly|rumou?r\w*|according\ to|some(?:one|body)
      |in\ (?:the|a|this|my|his|her)\ (?:novel|story|film|movie|book|play|series|game|dream))\b
    | 아마|혹시|만약|작년|지난해|[일날]\ ?(?:쯤|경|정도|전후|무렵|즈음|이후|이래|지나|넘)|(?:월\ ?\d{1,2}|요)일\ ?(?:후|뒤)(?:에|로)?(?![가-힣])|깨[졌짐진]|파토|엎어|틀어[졌짐진]|불발|패스|휴무|휴관|공휴일|연휴|매진|품절|입고|개봉|개장|발매|출시
    | [다라]고\ |(?:[온간한된]|는|[았었했갔왔됐])대(?=\s*(?:$|[.,!]))|미정|미확정|확정\ ?(?:전|안|되|필요)|잠정|가안|조율|후보|제안|고민|고려|검토\ ?중|생각\ ?중|대기|가능|물어|예상|추정|희망
    | 싶|좋겠|좋을|것\ ?같|[는을은]\ ?듯|수도?\ ?있|어때|어떨|어떤지|[는은인을]지(?![가-힣])|(?:되|하|오|으|다|이|나|리|주|보|지)면(?=[\s,])|원래|기존|예전|이었|였던|했던|대신|(?:소설|영화|드라마|만화|게임|꿈)\ ?(?:에서|속)
    """ + rf"|[{_L_ENDING}]까(?:요|\ 말까)?(?=\s*(?:$|[.,!~]))|(?!일)[{_L_ENDING}]지(?:는|도)?(?![가-힣])", re.VERBOSE | re.IGNORECASE)
# The words right before a day that make it the start of something, or only the subject.
NOT_ON = re.compile(r"\b(?:after|since|from|as\ of|about|regarding|of)\ (?:the\ )?$", re.IGNORECASE)
# No list of doubts is complete, so the words must also say that there is something to do: a day to be ready by, an
# order to oneself or an appointment. What somebody else does is none.
READY_BY = re.compile(r"\b(?:due|by|until|till|before|no(?:t)?\ later\ than|deadline(?:\ (?:for|of)\ [\w\ ]{1,40})?(?:\ is)?)(?:\ on|:)?\s*(?:the\ )?$", re.IGNORECASE)
_DO = ("add answer apply arrange ask back\\ up bake book bring buy call change check clean collect complete contact cook cut decorate defrost deliver download drop email empty exchange feed fetch file fill finish fix get give go hand install invite leave mail make meet mow move order pack"
       " paint pay phone pick plant pump post prepare print publish put register remind renew repair replace reply reserve return review ring sell send ship sign sort start study submit swap switch take talk tell text tidy transfer update upload"
       " vacuum visit wash water write").replace(" ", "|").replace("back\\|up", "back\\ up")
TO_DO = re.compile(rf"(?:^|[-:–—,.!;*\])]|\b(?:then|and|please|to|must|I['’]ll|we['’]ll))\s*(?:{_DO})\b|^\W*(?:I|we)(?:['’](?:ll|m|re)|\ (?:will|must|fly|have|leave|meet|go|move|start))\b", re.IGNORECASE)
APPOINTMENT = re.compile(r"""(?<!\bfor\ )(?<!\bfor\ the\ )(?<!\bfor\ a\ )\b(?:dentist|doctor|vet|haircut|hairdresser|check-?up|vaccination|surgery|appointment|meeting|call|interview|exam|test|lesson|class|course|workshop|training|rehearsal
      |recital|concert|play|show|theat(?:re|er)|opera|party|wedding|funeral|christening|graduation|ceremony|dinner|lunch|breakfast|brunch|picnic|barbecue|reunion|visit|trip|flight|train|ferry|holiday\ flat|check-?(?:in|out)
      |hearing|inspection|viewing|audit|delivery|pick-?up|kick-?off|off-?site|standup|retro(?:spective)?|deploy(?:ment)?|migration|review|demo|presentation|conference|marathon|race|match|parents['’]?\ evening|open\ house|book\ club|practi[cs]e|physio\w*|barber|swimming|drinks|donation|moving\ day|photo\ shoot|date\ night)\b
    | 치과|안과|내과|외과|피부과|병원|미용실|검진|접종|수술|진료|예약|시험|면접|회의|미팅|면담|상담|모임|약속|여행|출장|비행기|기차|버스|공연|콘서트|연극|결혼식|장례식|졸업식|입학식|잔치|파티|이사|계약|검사|점검|제출|납부|접수|신청|등록|배송|택배
    | 수업|강습|강의|교육|발표|마감|반납|갱신|교체|방문|면회|점심|저녁|식사|회식|킥오프|워크숍|대회|행사|예매|환불|치료|제사|집들이|분리수거|[가-힣][는은]\ 날|세미나|배포|리허설|전화|청소|정산|송금|입금|(?<=[가-힣])기(?:로\ ?함)?\s*(?:$|[.,!])|해야|할\ 것""", re.VERBOSE | re.IGNORECASE)
# An appointment that is told, shown or asked about. Booked is as good as noted.
TOLD = re.compile(r"\b(?:he|she|they|it(?!['’]s)|you|there|results?|which|what|who|where|how|any|can|shows?|lists?|dreamt|saw|went|held|hold|(?!(?:book|reserv|schedul|fix|need|sign)\w*\b)\w{3,}ed)\b|^\W*(?:is|are|do|does|did)\b"
                  rf"|(?<!예약)(?<!등록)(?<!신청)(?<!예매)(?<!잡)[{_PAST}]|아직|결과|파업|[가-힣]나(?:요)?\s*$", re.IGNORECASE)
SOMEBODY = re.compile(r"""(?<!\bI\ )(?<!\bwe\ )(?<!\bmy\ \w{4}\ )(?<!\bmy\ \w{5}\ )(?<!\bmy\ \w{6}\ )\b(?:has|have|gets?|goes|owes|turns|moves|starts|begins|ends|comes|leaves|returns|plays|needs|takes|visits|arrives|flies|travels
      |works|suits|airs|runs|finishes|gives|meets|speaks|sings|marries|brings|pays|sends|does|holds|hosts|lands|departs|expires|will)\b
    | (?:^|\s)(?:(?!고양이|강아지|어린이|아이|놀이|나들이|집들이|떡볶이|종이|휴가|평가|추가|참가|요가|국가|작가)[가-힣]{2,4}[이가]|[가-힣]+(?:씨|님)[이가은는]|그[가는]|그녀[가는])\s""", re.VERBOSE | re.IGNORECASE)
# These ask for the day all the more.
REMINDING = re.compile(r"\b(?:do\ not|don['’]?t|never|not\ to)\ (?:ever\ )?forget\b|\bn(?:o|ot)\ later\ than\b|잊지\ ?(?:말|않)[가-힣]*|늦지\ ?않[가-힣]*", re.IGNORECASE)
# Words of someone else, code, and what is struck out. An apostrophe inside a word is no quote.
OPENS = re.compile(r"[\"“„«「『‹`]|~~|(?<![A-Za-z0-9])['‘]")
CLOSES = re.compile(r"[\"”»」』›`]|~~|['’](?![A-Za-z])")
FENCE = re.compile(r"^\s*(?:```|~~~)", re.MULTILINE)
QUOTED_LINE = re.compile(r"\s*(?:[-*]\s+)?>|(?:\ {4}|\t)(?!\s*(?:[-*+]|\d+[.)])\s)")
CLOCK = re.compile(r"\b\d{1,2}(?::[0-5]\d)?\s?[ap]\.?m\b\.?|(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d(?![\d:])|\b\d{1,2}\ o['’]?clock\b|\b(?:noon|midnight)\b"
                   r"|(?:(?:오전|오후|아침|저녁|밤|새벽)\ ?)?(?<!\d)\d{1,2}시(?!간)(?:\ ?\d{1,2}분|\ ?반)?|정오|자정", re.IGNORECASE)


def to_be_done(about, before, after):
    """Tell whether the words around a day say that the user has something to do then."""
    said = REMINDING.sub("", about)
    # "회의는 6월 5일" is an appointment, "옆집은 6월 5일 이사" is that of somebody else.
    if re.match("부터", after) or any(not APPOINTMENT.search(m[1]) for m in re.finditer(r"(?:^|\s)(?!우리[는은]|저는|나는|오늘은)([가-힣]+)[은는]\s(?!날)", said)):
        return False
    return not SOMEBODY.search(said) and bool(READY_BY.search(before[-80:]) or re.match(r"\s?까지", after) or TO_DO.search(said)
                                               or APPOINTMENT.search(said) and not TOLD.search(said))


def certain(text, on, day=""):
    """Return {words, date} for the only day of a text if nothing speaks against it as the due date, or None. on, day: as in clear."""
    found = clear(text, on, day)
    if len(found) != 1 or len(text) > TEXT_LIMIT or CHANGED.search(text):
        return None
    lines, seen = text.split("\n"), 0
    for at, start, end, _, days in named(text, day or on):
        # A day that passed takes nothing from the later one. One with two meanings does, also when one of them passed.
        if len(days) == 1 and days[0] <= on:
            continue
        seen += 1
        line, before = lines[at], "\n".join([*lines[:at], lines[at][:start]])
        # A line with only the day belongs to the one above it.
        about = line if re.search(r"[^\W\d_]", CLOCK.sub("", line[:start] + line[end:])) else " ".join([*[x for x in lines[:at] if x.strip()][-1:], line])
        after = "\n".join([line[end:], *lines[at + 1:]])
        # dentist:2027-06-05 can also be the name of a version.
        if (line[start].isdigit() and TAGGED.search(before[-20:]) or seen > LIMIT or days != [found[0]["date"]] or NEGATED.search(REMINDING.sub("", about)) or DOUBTED.search(about) or NOT_ON.search(before[-20:]) or not to_be_done(about, before, line[end:]) or QUOTED_LINE.match(line)
                or len(FENCE.findall(before)) % 2 or OPENS.search(before) and CLOSES.search(after)):
            return None
    clock = CLOCK.search(text)
    return dict(found[0], **(dict(time_not_set=clock[0].strip()) if clock else {}))


def settings_file():
    import hook

    return hook.home() / "dates.json"


def sets_due():
    """Tell whether a clear later day in the text of a new note becomes its due date. A damaged file sets nothing."""
    try:
        return json.loads(settings_file().read_text("utf-8"))["set"] is True
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def set_due(value):
    import hook

    hook.replace(settings_file(), json.dumps(dict(set=value)) + "\n")


def named(text, written):
    """Yield (number of the line, start, end, where the words of the line begin, days) for each day that a text names."""
    for at, line in enumerate(text[:TEXT_LIMIT].split("\n")):
        skip = 0
        if stamp := WRITTEN.match(line):
            # An added line has its own date.
            written, skip = stamp[1], stamp.end()
        for m in to_do_on(line[skip:]):
            try:
                days = sorted({d.isoformat() for d in meant(m, date.fromisoformat(written))})
            except (ValueError, OverflowError):
                continue
            yield at, skip + m.start(), skip + m.end(), skip, days


def near(line, skip, start, end):
    """Return the words of a line with some before and after them, and no part of a word."""
    left, right = max(skip, start - 30), end + 30
    before, after = line[left:start], line[end:right]
    if left > skip and " " in before and not line[left - 1].isspace():
        before = before.partition(" ")[2]
    if " " in after and not line[right:right + 1].isspace() and right < len(line):
        after = after.rpartition(" ")[0]
    return (before + line[start:end] + after).strip()


def proposed(text, written, on):
    """Return [{words, days}] for days from on. written: the day of the text, which "tomorrow" counts from."""
    out, seen, lines = [], set(), text[:TEXT_LIMIT].split("\n")
    for at, start, end, skip, days in named(text, written):
        days = [d for d in days if d >= on]
        if days and tuple(days) not in seen:
            seen.add(tuple(days))
            out.append(dict(words=lines[at][start:end].strip(), around=near(lines[at], skip, start, end), days=days))
            if len(out) == LIMIT:
                break
    return out


# ---- days in a question ----

# Only words that mean one period. "Before yesterday", "since last week", "the last week of March" and "than last month"
# mean another one, and "지난 3일" is also the 3rd. A Korean word must end after its particle: "오늘의집" is a name.
ASKED = re.compile(r"""
    (?<![\w-])(?<!before\ )(?<!since\ )(?<!until\ )(?<!till\ )(?<!by\ )(?<!from\ )(?<!after\ )(?<!as\ of\ )(?<!than\ )(?<!to\ )(?<!vs\ )(?<!with\ )
    (?P<since>from\ )?
    (?:
      (?P<day>yesterday|today)
    | (?<!the\ )(?P<which>last|this)\ (?P<unit>week|month)
    | (?:last|past)\ (?P<count>[1-9]\d?)\ (?P<units>day|week)s?
    | past\ (?P<past>week|month)
    )(?:['’]s)?(?![\w-]|\ of\b)
    | (?<!\w)(?:
      (?P<koday>어제|오늘)
    | (?P<kowhich>지난|저번|이번)\ ?(?P<kounit>주|달)
    | 최근\ ?(?P<kocount>[1-9]\d?)(?P<kounits>일|주)(?:간|\ ?동안)?
    | (?:최근|지난)\ (?P<kopast>일주일|한\ ?달)(?:간|\ ?동안)?
    )(?:에는|에도|에|엔|의|은|는|도|자)?(?!\w|\ (?:이후|이전|전|부터|까지|보다|대비))
    """, re.VERBOSE | re.IGNORECASE)
# "Notes from yesterday" are those of the day. After these words, or with an end, it is where something begins.
BEGINS = re.compile(r"\b(?:chang\w*|differ\w*|moved?|up|down|starting|beginning|counting|increas\w*|days?|weeks?|months?)\ $", re.IGNORECASE)
GOES_TO = re.compile(r"\s*[-–—]|\ (?:to|until|till|through|onwards?|forward|up)\b|\ on\s*(?:$|[?!.,;])", re.IGNORECASE)
# Words in quotes are to be found as written. An apostrophe inside or at the end of a word is no quote.
QUOTED = re.compile(r""""[^"]*"|“[^“”]*”|「[^「」]*」|『[^『』]*』|(?<![A-Za-z0-9])['‘](?!\d0s\b|(?:twas|twere|twill|tis|til|em)\b)(?:[^'‘’]|(?<=[A-Za-z])['’](?=[A-Za-z]))*['’](?![A-Za-z])""")
# A month with its year. Alone, "may", "March" and "3월" are too often something else.
MONTHLY = re.compile(rf"(?<![\w./-])(?P<month>{MONTH})\ (?P<year>(?:19|20)\d\d)(?![\w-])|(?<!\d)(?P<koyear>\d{{4}})년\ ?(?P<komonth>\d{{1,2}})월(?!\ ?\d)",
                     re.IGNORECASE)
# Words before and after a written date that make it another period, or no date at all.
NOT_AFTER = re.compile(r"(?:\b(?:before|since|until|till|by|after|(?:as|weeks?|days?|rest)\ of|than|to|vs|with|between|next|every|each|this|year"
                       r"|not|except|excluding|without|besides|starting|within|past|beyond|ahead\ of)(?:\ (?:the|for))?|\d"
                       r"|작년|재작년|지난해|내년|올해|매년|매달|다음)\s*$", re.IGNORECASE)
NOT_BEFORE = re.compile(rf"\s*[-–—~/:]\s*\d|[.,]?\d|%|\ \d|\ (?:and|or|to|through|until|till)\ (?:\d|later\b|earlier\b|{MONTH}\ )|\ (?:onwards?|excluded|excepted|aside)\b|\ (?:of\ )?(?:last|next|every|this)\ year"
                        r"|\s*(?:이후|이전|이래|부터|까지|보다|대비|기준(?:으?로|일|에|은|의)?(?!\w)|이내|안에|내에|내로|말고|빼고|빼면|제외|외에|외의|이외|아닌|아니(?![메스])"
                        r"|(?:(?:하루|이틀|사흘|나흘|며칠|일주일|\d+\ ?(?:일|주|달))\s*)?(?:전|후|뒤)(?:에\w{0,2}|엔|의|까지|부터|으?로)?(?!\w))", re.IGNORECASE)
# More than one of something, as in "call Jun 5 times" and "March 2000 steps".
COUNTED = re.compile(r"\s+(?:(?!(?:notes|memories|tasks|meetings|events|plans|decisions|changes|was|is|has|this)\b)[a-z]+(?<![su])s|people|men|women|children)\b", re.IGNORECASE)
LEAD = re.compile(r"(?:\b(?P<around>around(?:\ the)?)|\bon|\bin|\bduring|(?P<since>\bfrom)|(?P<last>\blast|지난))\ $", re.IGNORECASE)
KOREAN_END = re.compile(r"(?P<around>\ ?(?:쯤|경|무렵|즈음|전후))?(?:에는|에도|에|엔|의|은|는|도|자|날)?(?!\w)")
AROUND = timedelta(days=3)
ENGLISH = {"어제": "yesterday", "오늘": "today", "지난": "last", "저번": "last", "이번": "this", "주": "week", "달": "month", "일": "day", "일주일": "week", "한달": "month", "한 달": "month"}


def written(question, on):
    """Return like asked for the one date that a question writes out, or None if it is not clearly one."""
    found = [*(m for m in PATTERN.finditer(question) if m["name"] or m["dayfirst"] or m["komonth"])]
    # "5 June 2026" holds "June 2026" too.
    found += [m for m in MONTHLY.finditer(question) if not any(d.start() <= m.start() < d.end() for d in found)]
    if len(found) != 1:
        return None
    m, given = found[0], found[0].groupdict()
    before, after = question[max(0, m.start() - 20):m.start()], question[m.end():m.end() + 20]
    lead, korean = LEAD.search(before), KOREAN_END.match(after) if given["komonth"] else None
    if NOT_AFTER.search(before) or lead and NOT_AFTER.search(before[:lead.start()]) or NOT_BEFORE.match(after[korean.end() if korean else 0:]) or given["komonth"] and not korean:
        return None
    if lead and lead["since"] and (BEGINS.search(before[:lead.start()]) or GOES_TO.match(after)):
        return None
    word = next(filter(None, map(given.get, ("name", "nameafter", "month"))), "")
    day = next(filter(None, map(given.get, ("nameday", "dayfirst", "koday"))), None)
    year = next(filter(None, map(given.get, ("nameyear", "yearafter", "year", "koyear"))), None)
    if day and lead and lead[0].lower() in ("in ", "during "):
        return None
    # "The 5 June bugs", "it may 5 times" and "the 3rd may be late" are no dates.
    ordinal = re.search(r"\d(?:st|nd|rd|th)", m[0], re.IGNORECASE)
    verb = word.lower().rstrip(".") in ("may", "mar", "march")
    unsure = (verb and not (given.get("name") and ordinal) and " of " not in m[0].lower()) or given.get("dayfirst") and not ordinal
    # "Around the 5 June bugs" is no date either.
    direct = lead and not lead[0].lower().endswith("the ")
    if unsure and not year and not direct and re.match(r"\s+\w", after):
        return None
    # "What may 2026 bring" has a small letter and goes on.
    if not direct and not ordinal and not (day and year) and word and (
            COUNTED.match(after) or not day and verb and word[0].islower() and re.match(r"\s+\w", after)):
        return None

    today, month = date.fromisoformat(on), int(given["komonth"] or 0) or MONTHS.index(word[:3].lower()) + 1
    margin = AROUND if day and (lead and lead["around"] or korean and korean["around"]) else timedelta(0)

    def period(years):
        for y in years:
            try:
                first = date(y, month, int(day or 1))
                end = first + timedelta(days=1) if day else (first + timedelta(days=31)).replace(day=1)
                yield dict(after=(first - margin).isoformat(), before=(end + margin).isoformat())
            except (ValueError, OverflowError):
                continue
    # Without a year it is the last such day, because a question is about what is noted already. Eight years always hold a 29 February.
    past = next((p for p in period([int(year)] if year else range(today.year + 1, today.year - 9, -1)) if year or p["after"] <= on), None)
    if not past:
        return None
    coming = None if year or lead and lead["last"] else next((p for p in period(range(today.year, today.year + 10)) if p["after"] > on), None)
    start, end = m.start() - len(lead[0] if lead else ""), m.end() + (korean.end() if korean else 0)
    return dict(words=(start, end), **past, **(dict(coming=coming) if coming else {}),
                named=re.compile(r"(?<!\d)" + r"\s*".join(map(re.escape, m[0].split())) + r"(?!\d)", re.IGNORECASE))


def asked(question, on):
    """Return dict(words, after, before, rest) for the past days that a question names, or None.

    after is the first day and before the one after the last. rest: the question without the words. on: today.
    A written date also has named, a pattern that finds it in a text, and without a year coming: the next such day, for what is due then.
    """
    plain = QUOTED.sub(lambda m: " " * len(m[0]), question)
    found = [m for m in ASKED.finditer(plain) if not (m["since"] and (BEGINS.search(plain, max(0, m.start() - 20), m.start()) or GOES_TO.match(plain, m.end())))
             and not (m["day"] and m["day"][0].isupper() and (NAME_BEFORE.search(plain, max(0, m.start("day") - 20), m.start("day")) or NAME_AFTER.match(plain, m.end())))]
    # Beside "last week", a written date is what the question is about: "the June 5 trip we planned last week".
    day = None if found else written(plain[:TEXT_LIMIT], on)
    if len(found) != 1 and not day:
        return None
    m, today = found[0] if found else None, date.fromisoformat(on)
    first, last = m.span() if m else day["words"]
    rest = re.sub(r"\s+([?!.,])", r"\1", " ".join((question[:first] + " " + question[last:]).split()))
    if not re.search(r"\w", rest):
        return None
    if day:
        return dict(day, words=question[first:last].strip(), rest=rest)
    word = lambda *names: next((ENGLISH.get(m[n], m[n].lower()) for n in names if m[n]), None)
    end = today + timedelta(days=1)
    if name := word("past", "kopast"):
        start = today - timedelta(days=30 if name == "month" else 7)
    elif name := word("day", "koday"):
        start, end = (today, end) if name == "today" else (today - timedelta(days=1), today)
    elif count := word("count", "kocount"):
        # The first of these days began before this hour, so it counts too.
        start = today - timedelta(days=int(count) * (7 if word("units", "kounits") == "week" else 1))
    elif word("unit", "kounit") == "week":
        start = today - timedelta(days=today.weekday() + 7 * (word("which", "kowhich") == "last"))
        # In English "last week" can also mean the last seven days. 지난주 does not.
        end = end if (m["which"] or "").lower() == "last" else start + timedelta(days=7)
    else:
        first = today.replace(day=1)
        start, end = first, (first + timedelta(days=31)).replace(day=1)
        if word("which", "kowhich") == "last":
            start, end = (first - timedelta(days=1)).replace(day=1), first
    return dict(words=question[m.start():m.end()], after=start.isoformat(), before=end.isoformat(), rest=rest)

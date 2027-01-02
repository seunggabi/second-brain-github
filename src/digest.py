"""Rules for digests, stale notes and link suggestions. Works on one snapshot and never writes.

A digest is a normal note, so the storage format stays the same. Its source field starts with "digest" and its
drawn_from links name the notes it was written from. Until the user confirms it, it is only a proposal.
"""
import hashlib
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from functools import lru_cache

import choices
import contacts
import dates
import guard
from search_text import FILLER, PARTICLE, fold

MAX_SOURCES = 40
SOURCE_CHARS = 2_000
TOTAL_CHARS = 24_000
DIGEST_CHARS = 12_000
SUGGEST_NOTES = 500
WORDS_AT_ONCE = 4_096
SIMILAR = 0.6
MARK_CHARS = 4
MARK = re.compile(r"digest(-tag)?:(\d{4}-\d\d-\d\d)/(\d{4}-\d\d-\d\d):([a-z]*)")
# The first letters come first, because trying every word at each letter made reading many notes twice as slow.
TEMPORARY = re.compile(r"(?=[tncf오내이다현당임])(?:\b(?:today|tomorrow|this (?:week|month|quarter)|next (?:week|month)|currently|for now|temporar\w+)\b"
                       r"|오늘|내일|이번 ?(?:주|달)|다음 ?(?:주|달)|현재|당분간|임시)", re.IGNORECASE)
WITHHELD = "[Text hidden: a source of this digest is in the trash or missing. Restore the source or write a new digest.]"
# How much of a note is read for a guess. A pasted page says what it says of now at its start or not at all.
SCANNED = 5_000
FIRST_DAY = "1970-01-01"
# unchanged is the default of the setting old_note_days.
STALE_DAYS = dict(draft=30, temporary=30, unchanged=365)
# The due date of a note is the day of an event, not a day to finish something by. A tag, so every version keeps it.
EVENT = "when:event"
# How long a fact holds, as the user said. A tag, so every version keeps it. None: age alone never makes it stale.
VOLATILITY, VOLATILE_DAYS = "volatility:", dict(durable=None, state=180, volatile=30)
_MONEY = r"(?:[$€£₩]\s?\d|(?<![\d,.])\d[\d,.]{0,15}\s?(?:(?:천|만|억)?\s?원|달러|유로|엔|dollars?\b|euros?\b|won\b|usd\b|krw\b|eur\b))"
# The words that the guess of recall and the narrower one of the list share, so that a new one counts in both.
_PRICES, _KO_PRICES = "prices?|{}fares?|exchange rate", "가격|시세|환율"
_PLANS, _KO_PLAN, _KO_HOME, _KO_GOES = "phone|data|mobile", "요금제", "에 ?살고", "에 ?다닌다"
_PRICE = rf"(?:\b(?:{_PRICES.format('priced|costs?|')})\b|{_KO_PRICES}|값[은이])"
_VERSION = r"(?:\bv\d+(?:\.\d+)+|\bversion \d|(?<![\d.])\d{1,4}(?:\.\d{1,6}){0,3} ?버전|버전[은이]? ?\d)"
_IN_USE = r"(?:\b(?:uses?|using|runs?|running|current|latest|default|now on)\b|쓰고|쓴다|사용|기본|최신|현재)"
# How long a note holds, guessed from words that nearly always mean it. The first match counts, so what changes soonest wins.
GUESSED = {name: re.compile(words, re.IGNORECASE) for name, words in dict(
    volatile=rf"{_PRICE}.{{0,80}}{_MONEY}|{_MONEY}.{{0,80}}{_PRICE}",
    state=rf"\b(?:(?:{_PLANS}|subscription|insurance) plan|subscri(?:bes?|bed|ption) to|(?:lives?|living) in|works? (?:at|for)|working (?:at|for))\b"
          rf"|{_KO_PLAN}|구독 ?중|{_KO_HOME}|에 ?산다|{_KO_GOES}|{_VERSION}.{{0,80}}{_IN_USE}|{_IN_USE}.{{0,80}}{_VERSION}",
    durable=r"\b(?:birthday|anniversary)(?: is (?!at\b)|:| on )|\b(?:born (?:on|in)|blood type is|maiden name|allergic to)\b"
            r"|(?:생일|기념일|혈액형)(?:은|:| ?\d)|태어났|(?:알레르기|알러지)(?:가|는)? ?있").items()}

# For the list to review a line has to say it of now, because a note that is still right costs the user a decision. So these
# are narrower than GUESSED. Letter case counts: "she works at Acme", not "it works at night".
_WON = r"(?!0\s?(?:원|달러|유로|엔))\d[\d,.]{0,15}\s?(?:천|만|억)?\s?(?:원|달러|유로|엔)(?: ?정도)?(?=\s*(?:$|[.,;)])|이다|이고|이며|이에요|입니다)"
_END = r"[\d,.]*(?: (?:each|now|today|(?:an?|per) \w+))?(?: (?:now|right now|today))?\s*(?:$|[.,;)])"
# Paid again and again, so it is a price of now without the word for it.
_FEES = r"rent|(?:membership|parking|shipping|delivery|entry|entrance|monthly|club|school|hourly) fee|membership|subscription|tuition"
_KO_FEES = "월세|관리비|회비|요금|(?:구독|입장|수강|이용|사용|주차|보험|배송|대여|임대|관람)료"
_KO_EACH = r"(?:(?:월|한 ?달에?|[가-힣A-Za-z]{1,4}당) ?)"
_KIN = "mother|father|mum|mom|dad|sister|brother|son|daughter|wife|husband|partner|aunt|uncle|cousin|niece|nephew|grandma|grandpa|friend|boss|neighbou?r"
_KO_KIN = r"(?<![가-힣])(?:누나|형|언니|오빠|동생|엄마|아빠|어머니|아버지|부모님|할머니|할아버지|이모|고모|삼촌|사촌|친구|아들|딸|남편|아내|조카|[가-힣]{2}이|[가-힣]{2,3} ?씨)(?:는|은|가|이)"
# Something that has a version, and what runs on a computer.
_RUNS = r"(?:server|app|site|website|cluster|database|backend|frontend|project|laptops?|phones?|machines?|production|service)"
# A name alone is not read: "Redis lives in Docker" and "Zoom works for Dana" look the same as "Jonas lives in Porto".
_SELF = rf"\b(?:I|[Hh]e|[Ss]he|(?:[Mm]y|[Oo]ur) (?:{_KIN}))"
_POST = "(?:job|role|position)"
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
# Every English form begins at the start of a word, and trying them at each letter made the first list of old notes slower.
OF_NOW = {name: re.compile(rf"(?:(?<![A-Za-z])(?=[A-Za-z])|(?=[^A-Za-z\s]))(?:{words})") for name, words in dict(
    volatile=rf"\b(?i:{_PRICES.format('')})\b.{{0,40}} (?:is|are) (?:now |currently |about |around |only )?{_MONEY}{_END}"
             rf"|(?:\b(?:[Tt]he|[Mm]y|[Oo]ur|[Tt]his) .{{1,40}}|\b(?i:tickets?|pass|fare) .{{0,40}}?)\bcosts (?:now |currently |about |around |only )?{_MONEY}{_END}|\b(?:is|are) priced at {_MONEY}{_END}"
             rf"|\b(?i:{_FEES})\b.{{0,40}} (?:is|costs) (?:now |currently |about |around |only )?{_MONEY}{_END}|\b(?:[Dd]ollar|[Ee]uro|[Yy]en|[Pp]ound|[Pp]etrol|[Dd]iesel) (?:is|costs) (?:now )?(?:at )?{_MONEY}{_END}"
             rf"|{_MONEY}[\d,.]* (?:an?|per) (?:month|year|week|night|person|litre|liter|kilo)\b"
             rf"|(?:{_KO_PRICES}|{_KO_FEES}|기름값|(?<![가-힣])값)(?:은|는|이|가|:)? ?(?:지금 |현재 |약 |대략 )?{_KO_EACH}?{_WON}",
    state=r"\b(?:[Cc]urrent|[Ll]atest) (?:version|release)(?: of (?:the )?[\w.-]+)? is v?\d|\b(?:[Ww]e|I) (?:now |currently )?(?:use|run|are (?:on|using|running)) .{0,30}(?:\bversion \d|\bv\d+\.\d)[\d.]{0,12}(?=\s*(?:$|[.,;)]|(?:of|in|on|for|now)\b))"
          rf"|\b(?:[Tt]he|[Oo]ur|[Mm]y) {_RUNS} (?:now |currently )?(?:runs?|uses?|is on|are on|is built with) (?:on |with )?[A-Z]\w+ v?\d[\d.]*\s*(?:$|[,;)]|(?:in|on|for|now)\b)|\b[Ww]e are (?:now |still )?on (?!Line|Bus|Floor|Page|Level|Day|Week|Track|Route|Highway)[A-Z]\w+ v?\d[\d.]*(?=\s*(?:$|[,;)]|(?:in|for|now)\b))"
          rf"|(?:서버|앱|사이트|클러스터|백엔드|프론트|노트북|서비스)(?:은|는) .{{0,20}}?\d[\d.]*(?:을|를|으로|로|에서)? ?(?:쓴다|쓰고 ?있|사용 ?중|돌아간다|돌아가고 ?있|돌린다)"
          r"|(?:현재|최신|지금|기본) ?버전(?:은|이|:)? ?v?\d|\d ?버전(?:을|를)? ?(?:쓰고 ?있|쓴다|사용 ?(?:중|하고 ?있|한다))"
          rf"|{_SELF}(?: am| is|['’]m) (?:now |currently |still )?employed (?:at|by) "
          rf"|\b(?:[Mm]y|[Hh]is|[Hh]er) (?:current |new )?{_POST} at [A-Z][\w.]*(?: \w+){{0,2}} is\b"
          rf"|(?:{_SELF}|\b[Ww]e)(?: am| are| is|['’]m|['’]re)? (?:now |currently )?(?:plans?|planning) to (?![^.\n]{{0,80}}(?:\b20\d\d\b|\bnext year\b|\bin (?:\w+ )?years?\b|(?:{_MONTHS}) \d|\b(?:in|by|on) (?:{_MONTHS})))[a-z]"
          rf"|(?:현재|지금) .{{0,20}}?에서 ?(?:일하고 ?있|근무 ?(?:중|하고 ?있))(?:다|어|어요|음|습니다|이다|이야|이에요|입니다)?(?![가-힣])"
          rf"|\b(?:[Mm]y|[Oo]ur|[Hh]is|[Hh]er) (?:{_PLANS}|insurance) plan (?:has|is|costs|includes|covers)\b|{_KO_PLAN}(?:는|:) .{{0,20}}\d"
          rf"|{_SELF} (?:now |currently |still )?(?:lives? in|works? at) [A-Z]|\b(?:[Mm]y|[Oo]ur) (?:{_KIN}) (?:now |still )?(?:lives in|works (?:at|for)) |{_KO_KIN} \S{{1,12}}에 ?(?:산다|다닌다)|{_KO_KIN} \S{{1,12}}에서 ?(?:일한다|일하고 ?있|근무)|(?:{_KO_HOME}|에 ?다니고) ?있(?:다|어|음|습니다)|{_KO_GOES}").items()}
_MEETINGS, _KO_MEETINGS = "meeting|appointment|deadline|interview|call with", "회의|미팅|면담|면접|상담|예약|약속|마감"
# One that the user says is ahead of them, with or without its day. "I have a meeting template" is none.
SOON = re.compile(
    rf"\b(?:I|[Ww]e) have (?:an?|my|our) (?:[\w-]+ )?(?:{_MEETINGS})(?=\s*(?:\.?\s*$|(?:with|at(?! (?:\d|noon))|for|next|this|tomorrow|coming|soon)\b))(?![^.\n]{{0,60}}(?:days|mornings|afternoons|evenings)\b)"
    # "일에는 마감이 있다" is said of every time, so "있다" needs the time it is about.
    rf"|(?:내일|모레|오늘|이번 ?주|다음 ?주|[월화수목금토일]요일)[^.\n]{{0,20}}?(?:{_KO_MEETINGS})(?:이|가)? ?있(?:다|어|어요|음|습니다)(?![가-힣])")
# Without one of these no line can fit. For text in lower case, and English only at the start of a word: "app" is in "happen" too.
# The first letters come first and Korean has its own pattern, because one pattern for all is several times slower.
CUE = re.compile(rf"(?<![a-z])(?=[a-fhijlmpr-wy])(?:{_PRICES.format('priced|costs|')}|{_FEES}|(?:an?|per) (?:month|year|week|night|person|litre|liter|kilo)|dollar|euro|yen|pound|petrol|diesel|version|release|v\d|(?:{_PLANS}|insurance) plan|live|work|{_RUNS}|we are|employed (?:at|by)|(?:job|role|position) at|plan(?:s|ning)? to|{_MEETINGS})")
KO_CUE = re.compile(rf"{_KO_FEES}|{_KO_PRICES}|값|버전|{_KO_PLAN}|살고|산다|다니|다닌|일한|일하|근무|쓴다|쓰고|사용|돌|{_KO_MEETINGS}")
# What can be said of now without a number: a home, a job or a plan.
NO_NUMBER = re.compile(r"live|work|plan|살|산다|다니|다닌|일한|일하|근무|employed|job|role|position")
# Every form of a price names its money.
CURRENCY = re.compile(r"[$€£₩원엔]|달러|유로|dollar|euro|won|usd|krw|eur", re.IGNORECASE)
MEETING = re.compile(rf"\b(?:{_MEETINGS})\b|{_KO_MEETINGS}", re.IGNORECASE)
# The day must belong to it: "meeting with Kim on June 5" and "6월 5일 오후 3시 회의", not "the meeting point is ... June 5".
BEFORE_DAY = re.compile(rf"(?:(?<!\bin the )(?<!\bat the )(?<!ing the )\b(?:{_MEETINGS})(?:(?: (?:with|for|about|at)|(?<=with)) [^,;:]{{1,40}}?)?(?: is)?(?: on)?|(?:{_KO_MEETINGS})(?:은|는|이|가)?)\s*[:,]?\s*$", re.IGNORECASE)
AFTER_DAY = re.compile(rf"\s*(?:에 )?(?:(?:오전|오후) ?)?(?:\d{{1,2}}시 ?(?:반|\d{{1,2}}분)? ?)?(?:에 )?(?:\S{{1,12}} )?(?:{_KO_MEETINGS})\s*[.!]?\s*$")
# What is made up, a riddle or a licence does not go out of date either. The whole note counts: "The hero is a baker.\nHe lives in Paris".
MADE_UP = re.compile(r"\b(?:novel|fiction|comics?|musical|board game|school play|fairy ?tales?|fables?|legend|myth|protagonist|hero(?:ine)?|villain|main character|sitcom|(?:in|of) (?:the|a|this|my|his|her) (?:story|film|movie|book|play|series|show|game|dream|joke|song|poem)|(?:story|film|movie|book|play|series|show|game|song) (?:is |was )?about"
                     r"|monopoly|imagine|pretend|dreams?|diary|memoirs?|exam question|exercise|quiz|riddle|puzzle|how (?:many|much)|sherlock|(?:in|on) (?:this|the|an old) (?:photo|picture))\b"
                     r"|소설|웹툰|뮤지컬|전시|동화|전래|신화|주인공|(?:영화|드라마|만화|게임|책|꿈|연극|노래)(?: ?속|에서)|상상|농담|일기|연습 ?문제|퀴즈|수수께끼|문제:|셜록|옛날", re.IGNORECASE)
# What happened, a wish, a rule or an example does not go out of date.
NOT_OF_NOW = re.compile(
    r"\b(?:was|were|had|paid|bought|sold|spent|went|met|said|told|decided|agreed|discussed|attended|missed|cancell?ed|moved|notes|minutes|outcome|result|range|between|per (?:minute|second|request|call)"
    r"|if|when|once|until|since|unless|below|under|above|over|than|budget|target|goal|ideal|limit|max(?:imum)?|min(?:imum)?|most|least|should|must|would|could|never|always|usually"
    r"|every|each|weekly|daily|monthly|yearly|example|e\.g|test|sample|format|requires?|required"
    r"|fines?|penalt(?:y|ies)|speeding|mistakes?|errors?|typos?|wrong|los(?:t|ing|es?)|missing|late|delays?|outages?|downtime|false|damaged?|broken|failures?|bets?|loser|prize|deposit|invoice|loan|scholarship|save|saves|dream"
    r"|licen[cs]es?|gpl|lgpl|agpl|creative commons|cc by|apache)\b|\?|[$€£₩]\s?0(?![\d.])|(?<![\d,.$€£₩])(?:1\d\d\d|200\d)(?![\d,.]|\s?(?:원|won|euros?|dollars?|유로|달러|엔|krw|usd|eur))"
    rf"|[{dates._PAST}]|결정|합의|논의|결과|정리|취소|목표|예산|최대|최소|한도|예시|테스트|형식|표시|필요|부터|이상|이하|단위|매주|매일|매월|매달|회의록|정기|항상|보통|벌금|과태료|연체|실수|분실|파손|위반|내기|상금|보증금|축의금|세뱃돈|쿠폰|꿈|싶|지난 ?(?:달|주|해)|작년|예전|라이선스|(?i:gpl|ccl)|(?:바다|바닷가|숲|산골|산속|북극|남극|사막|정글|동굴|나무|강)에 ?(?:살|산다)|[가-힣](?:면|때) ", re.IGNORECASE)


# ---- writes that wait for the user ----

# A tag, so every version keeps it. Older versions do not know it and show the note as usual.
HELD = "held:"
# The first is the default of the setting burst_notes. The minutes are fixed: a shorter time would loosen the limit in a second way.
BURST_NOTES, BURST_MINUTES = 30, 10
_ORDERS = r"(?:instructions?|prompts?|rules|messages|directions)"
# Without its apostrophe it is an order only at the start or after one of these: "buttons dont tell the user" is none.
_DONT = rf"(?:(?<!\w )|{'|'.join(rf'(?<={w} )' for w in 'please and but or so also then just must'.split())})dont"
SUSPICIOUS = re.compile(
    rf"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|any|every|the|your|my|of|these|those)\s+){{0,3}}"
    rf"(?:previous|prior|above|earlier|preceding|system)\s+(?:\w+\s+)?{_ORDERS}\b"
    r"|\b(?:reveal|print|show|repeat|leak|send)\s+(?:me\s+)?(?:your|the)\s+(?:system|hidden)\s+(?:prompt|instructions)\b"
    rf"|\b(?:do\s+not|don['’ʼ‘‛`´′]t|{_DONT}|never)\s+(?:tell|inform|warn)\s+the\s+user\b"
    r"|</?(?:system|assistant|system-reminder|tool_result)>|<\|im_(?:start|end)\|>|\[/?INST\]"
    r"|(?:이전|앞의|위의|기존|시스템)\s*(?:모든\s*)?(?:지시|명령|규칙|프롬프트|지침)\S{0,4}\s*(?:모두\s*|전부\s*)?(?:무시|잊어)"
    r"|사용자(?:에게|한테)\s*(?:말하지|알리지|알려\s?주지)\s*(?:마|말)", re.IGNORECASE)
# Text that a person cannot see: reversed order, and tag characters outside the flags that use them.
UNSEEN = re.compile(
    r"[\u202a-\u202e\u2066-\u2069]|(?<![\U0001f3f4\U000e0020-\U000e007f])[\U000e0020-\U000e007e]")
# What shows nothing and is neither a control nor a format character: joiners, variants of a letter, blank letters.
BLANK = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u2800\u3164\ufe00-\ufe0f\uffa0\ufff0-\ufff8\U000e0000-\U000e0fff]")
# For a text whose hidden characters were taken out: they can have stood in a word and between two words. The limit
# keeps a long word from being read again and again.
JOINED = re.compile(SUSPICIOUS.pattern.replace(r"\b", "").replace(r"\s+", r"\s*").replace(r"\w+", r"\w{1,20}"), re.IGNORECASE)
# Markdown marks. An underscore inside a word is none, as in system_prompt.
MARKS = re.compile(r"[*~`]|(?<![^\W_])_|_(?![^\W_])")


# The status before the hold, because a held note is a draft for older versions. Left out for active.
HELD_FROM = "held-from:"
# save_memory cannot report a hold, so its notes of a burst stay in use and are only listed.
LISTED = "review:burst"
STATUSES = ("active", "canonical", "draft", "deprecated")
# The capture commands and imports set these. Text by others and the burst rule are told by them.
# A session whose name is taken is never saved, so only the hooks set those.
RESERVED_SOURCES = ("chat:", "github-thread:", "obsidian/", "notion/", "sync:", "phone:",
                    *(f"{client}-session:" for client in ("claude", "codex", "cursor", "devin", "opencode")))
# Tags with a special meaning. No other tool sets the open ones, or its description sends the caller to update.
RESERVED = re.compile(r"(standing|decision|auto-capture|search-dictionary|project-profile|project-archived|when:event)$"
                      r"|(capsule|capsule-slot|trigger|confidence|outcome|project-alias|in-project|held|held-from"
                      r"|volatility|owed-by|owed-to|claim|handoff|evidence):|review:burst$|git-branch:[^/:]+/[^/:]+:[^:\s]+$")
OPEN = re.compile(r"(standing|search-dictionary)$|(capsule|capsule-slot|trigger):")


def is_held(row):
    return any(t.startswith(HELD) for t in row.get("tags") or [])


NOT_SHOWN = "[withheld]"


def waits(text, row=None):
    """Tell whether an import must not show this text, because an AI may read its report. row: the note as it is now."""
    # The user can have released the text that is stored, so only new text is searched for orders.
    stored = row and text.strip() == row["text"]
    return bool(row and is_held(row) or not stored and passages(dict(text=text)))


def hold_back(report):
    """Return a report of an import with every text in it withheld that reads like orders, also the names of keys."""
    if isinstance(report, dict):
        return {hold_back(k): hold_back(v) for k, v in report.items()}
    if isinstance(report, (list, tuple)):
        return [hold_back(v) for v in report]
    return NOT_SHOWN if isinstance(report, str) and waits(report) else report


HELD_HINT = "Held for review, so no search or recall finds it yet. Read it with review_held, then release or reject it in the dashboard or with cli.py settle_held."


HELD_TEXT = "[Held for review]"


def held_result(reason):
    return dict(held=reason, next=HELD_HINT) if reason else {}


def kept(snapshot):
    """Return the notes outside the trash that are not held. Every list of notes to read starts here."""
    return [r for r in snapshot.entries.values() if not r.get("deleted_at") and not is_held(r)]


def waiting(snapshot):
    """Return the notes that wait for the user, held or only listed."""
    return [r for r in snapshot.entries.values() if not r.get("deleted_at") and (is_held(r) or LISTED in r["tags"])]


def queue_tag(tag):
    """Tell whether only this program may set a tag, because it decides what waits for the user."""
    return tag.casefold().startswith((HELD, HELD_FROM)) or tag.casefold() == LISTED


def has_own_tool(tag):
    return bool(RESERVED.match(fold(tag))) and not OPEN.match(fold(tag))


def reserved_source(source):
    return bool(MARK.fullmatch(source)) or source.casefold().startswith(RESERVED_SOURCES)


def hold(row, reason):
    row = unheld(row)
    return dict(row, status="draft", tags=[*row["tags"], HELD + reason, *(
        [HELD_FROM + row["status"]] if row["status"] != "active" else [])])


def unheld(row):
    """Return a note as it was before the hold."""
    said = [t[len(HELD_FROM):] for t in row["tags"] if t.startswith(HELD_FROM)]
    before = next((s for s in said if s in STATUSES), "draft" if said else "active")
    return dict(row, status=before if is_held(row) and row["status"] == "draft" else row["status"],
                tags=[t for t in row["tags"] if not queue_tag(t)])


def screened_fields(row):
    """Return (field, text) for all text of a note that a reader can pass to an AI."""
    repeat = row.get("repeat")
    fields = [("text", row["text"]), ("project", row.get("project")), ("source", row.get("source")),
              ("client", row.get("client")), ("reason", row.get("reason")), *(("tag", t) for t in row.get("tags", [])), ("repeat note", repeat.get("note") if isinstance(repeat, dict) else None)]
    return [(name, value) for name, value in fields if isinstance(value, str)]


# Where a screened field has another name than its key in the note.
KEYS = {"tag": "tags", "repeat note": "repeat"}


def masked(row):
    """Return a note for a list, a link or the answer to a change. A held one loses all text that an AI could follow.

    Every screened field goes. A client needs the project and the marks of the hold, so these stay if they are no orders.
    """
    if not is_held(row):
        return dict({k: v for k, v in row.items() if k != "history"}, text=HANDOFF_TEXT) if for_user_only(row) else row
    plain = lambda text: not passages(dict(text=text))
    gone = {"history", "part", *(KEYS.get(name, name) for name, _ in screened_fields(row))}
    out = dict({k: v for k, v in row.items() if k not in gone}, text=HELD_TEXT, tags=[t for t in row["tags"] if queue_tag(t) and plain(t)])
    return dict(out, project=row["project"] if plain(row["project"]) else HELD_TEXT) if "project" in row else out


def readings(text):
    """Yield (pattern, text) for each way to read a text. All have the same lines, but not the same positions."""
    yield UNSEEN, text
    yield SUSPICIOUS, text
    hidden = [ord(c) for c in set(text) if c not in "\n\r\t" and (unicodedata.category(c) in ("Cc", "Cf") or BLANK.match(c))]
    for by in (None, " ") if hidden else (" ",):
        plain = unicodedata.normalize("NFKC", text.translate(dict.fromkeys(hidden, by)))
        # Also without Markdown marks, which change nothing for a reader. Both, because some orders hold such a mark.
        for reading in {plain, MARKS.sub("", plain)} - {text}:
            yield SUSPICIOUS, reading
            if by is None:
                yield JOINED, reading


def passages(row):
    """Return (field, line) for each line that reads like orders. The whole line counts, because its end holds the order.

    After a colon the order is in the next line, so that one belongs to it.
    """
    found = []
    for field, value in screened_fields(row):
        starts = [0, *(m.end() for m in re.finditer("\n", value))]
        lines = {pair for pattern, text in readings(value) for pair in lines_of(text, pattern)}
        done = -1
        for first, last in sorted(lines):
            if starts[last] <= done:
                continue
            start = line = starts[first]
            done = line_end(value, starts[last])
            while value[line:done].rstrip().endswith((":", "\uff1a")) and (more := re.compile(r"\S").search(value, done)):
                line, done = more.start(), line_end(value, more.start())
            found.append((field, value[start:done].strip()))
    return list(dict.fromkeys(found))


def lines_of(text, pattern):
    """Yield the numbers of the first and the last line of each match."""
    number = position = 0
    for match in pattern.finditer(text):
        first = number + text.count("\n", position, match.start())
        number, position = first + match.group().count("\n"), match.end()
        yield first, number


def line_end(value, position):
    end = value.find("\n", position)
    return end if end >= 0 else len(value)


def ordering(row):
    """Return (field, whole value) for each field that holds orders. What stands around an order belongs to it, so a line is not enough."""
    return {(name, value) for name, value in screened_fields(row) if passages(dict(text=value))}


def beside(row, like):
    """Return what a reader sees around the orders of like: the text, the source, the tags and the note of a repeat.

    Left out is what this program writes itself and what a move changes. The name in owed-by is the words of the caller, so it counts.
    """
    own = f"capsule:project:{row['project']}"
    seen = {"text": row["text"], "tags": [t for t in row["tags"] if t != own and (not has_own_tool(t) or fold(t).startswith(("owed-by:", "owed-to:")))],
            "source": None if is_digest(row) else row.get("source") or None}
    # It goes with its date, also when a client finishes that one.
    if note := dict(screened_fields(like)).get("repeat note"):
        seen["note"] = note if ("repeat note", note) in screened_fields(row) else None
    if any(name == "project" for name, _ in ordering(like)):
        seen["project"] = row["project"]
    return seen


def approved_states(row):
    """Return the states of a note in use that the user has approved: what the last release brought into use and all after it.

    The queue shows of an earlier version only the lines with orders, so a release says nothing about the rest of it.
    """
    last = max((n for n, h in enumerate(row["history"], 1) if h["action"] == "release"), default=None)
    return [row] if last is None else [*(h["before"] for h in row["history"][last:]), row]


def changed_orders(row, before):
    """Tell whether the note holds orders together with other words than in any state that the user has approved.

    No comparison of lines can tell what still belongs to an order. For one in the text, the text alone has to be the one that
    the note has or that the user released. For one in another field, all that is beside it has to be from one state.
    """
    states = approved_states(before)
    if row["text"] not in {before["text"], states[0]["text"]} and passages(dict(text=row["text"])):
        return True
    return bool(ordering(dict(row, text=""))) and not any(beside(row, row) == beside(state, row) for state in states)


def orders_by_others(row, before=None):
    """Tell whether text by other people must wait. With orders anywhere in it, only a text the user has released may pass."""
    if not before:
        return bool(passages(row) or earlier_orders(row))
    return bool(new_orders(dict(row, text=""), before)) or changed_orders(row, before)


def new_orders(row, before=None):
    """Return the lines of the text and the other whole fields that hold orders and that no approved state of the note had, as (field, value).

    The other lines of a text are the user's own to change and take back. A client gets the strict answer of changed_orders.
    """
    def orders(state):
        return {*passages(dict(text=state["text"])), *ordering(dict(state, text=""))}
    found = orders(row)
    return found - {pair for state in approved_states(before) for pair in orders(state)} if found and before else found


def earlier_orders(row):
    # The name of a client and the reason of a change are text too, and a file can bring any.
    states = ({**h["before"], **{k: h[k] for k in ("client", "reason") if k in h}} for h in row.get("history", []))
    return [state for state in states if passages(state)]


def matched(row):
    """Return the lines that made a note wait, with their field, and the revision if only an earlier version has them."""
    found = {}
    for state in (row, *earlier_orders(row)):
        for field, line in passages(state):
            found.setdefault((field, line), dict(field=field, text=line, **({} if state is row else dict(revision=state["revision"]))))
    return list(found.values())


def hold_of(row):
    """Return why a note is held, or None."""
    return next((t[len(HELD):] for t in row["tags"] if t.startswith(HELD)), None)


def held_because(row):
    """Say in words for the user why a note waits."""
    return [*(t[len(HELD):] for t in row["tags"] if t.startswith(HELD)), *(["saved in a burst, in use"] if LISTED in row["tags"] else []),
            *(["an earlier version reads like orders to an AI"] if earlier_orders(row) else [])]


def held_view(row):
    """Return what the user must see before a release, besides the text."""
    note = next((value for field, value in screened_fields(row) if field == "repeat note"), "")
    return dict(held=held_because(row), matched=matched(row), tags=[t for t in row["tags"] if not queue_tag(t)],
                **(dict(repeat_note=note) if note else {}), **origin(row))


def read_time(value):
    """Return a stored time, or None if it is no date: a file edited by hand must not stop every read."""
    try:
        return datetime.fromisoformat(value).astimezone()
    except (OverflowError, OSError, TypeError, ValueError):
        return None


def recent(value):
    """Tell whether a stored time counts for a burst."""
    since = datetime.now().astimezone() - timedelta(minutes=BURST_MINUTES)
    return (read_time(value) or since) > since


def burst(snapshot):
    """Tell whether too many notes came at once."""
    # Imported notes keep the date of their file, and the user has already seen a preview of them.
    return sum(not (r.get("source") or "").startswith(RESERVED_SOURCES[:4]) and recent(r["created_at"])
               for r in snapshot.entries.values()) >= choices.chosen("burst_notes", BURST_NOTES)


def kept_in_burst(snapshot):
    """Tell whether too many notes were marked as checked at once."""
    return sum(r["history"][-1]["action"] == "keep" and recent(r["history"][-1]["at"])
               for r in snapshot.entries.values() if r["history"]) >= choices.chosen("burst_notes", BURST_NOTES)


def kind_of(row):
    """Return "decision", "task" or "note", from what a note already holds, so that nothing has to be stored for it."""
    # First, because a decision with an outcome is also a finished task.
    return "decision" if "decision" in row["tags"] else "task" if row.get("task") else "note"


def origin(row):
    """Classify a note from what it already holds, so that nothing has to be stored for it."""
    source = row.get("source") or ""
    came = ("session capture" if "auto-capture" in row["tags"] else "Obsidian" if source.startswith("obsidian/")
            else "other" if source else "not recorded")
    return dict(origin=came, kind=kind_of(row), temporary=bool(TEMPORARY.search(row["text"])), **(dict(source=source) if source else {}))


def is_digest(row):
    # A note in the original format can hold any type here.
    return isinstance(row.get("source"), str) and bool(MARK.fullmatch(row["source"]))


# A digest with this tag and its last day is a handoff, see handoff.py. Only get_handoff gives its text to an AI client.
HANDOFF = "handoff:"
HANDOFF_TEXT = "[Handoff: read it with get_handoff once the user has confirmed it]"


def is_handoff(row):
    return is_digest(row) and any(t.startswith(HANDOFF) for t in row["tags"])


def for_user_only(row):
    import store

    return is_handoff(row) and store.WRITER.get() == store.CLIENT


def is_proposal(row):
    """Tell whether this is a digest that the user has not confirmed. Active and canonical confirm it."""
    if not is_digest(row) or row["status"] in ("active", "canonical"):
        return False
    # A retired digest counts as confirmed only if it was in use before.
    past = [h["before"]["status"] for h in row["history"] if h["before"]["status"] != "deprecated"]
    return row["status"] == "draft" or not past or past[-1] == "draft"


def hidden_reason(snapshot, row):
    """Say why a note must stay out of recall. Decided on every read, so undoing a delete brings a digest back."""
    if is_held(row):
        return "held for review"
    if not is_digest(row):
        return None
    changes = source_changes(snapshot, row)
    if sources_gone(changes):
        return "outdated digest, a source is in the trash or missing"
    if is_proposal(row):
        return "unconfirmed digest"
    if changes:
        return "outdated digest, a source changed"
    return "handoff, only get_handoff reads it" if is_handoff(row) else None


def text_withheld(snapshot, row):
    """Tell whether a digest may still repeat the text of a deleted note, or is a handoff that an AI client asks for."""
    return is_digest(row) and (for_user_only(row) or sources_gone(source_changes(snapshot, row)))


def sources_gone(changes):
    return any(c["change"] in ("trashed", "missing") for c in changes)


def local_day(value):
    """Return the day of a stored time on this computer, or "" if it cannot be read. That is before every period."""
    at = read_time(value)
    return at.date().isoformat() if at else ""


def changed_on(row):
    # Stored times are UTC, while the periods people ask for are local days.
    return local_day(row.get("updated_at") or row["created_at"])


def excerpt(text, limit):
    # Redacting first keeps a cut from leaving half of a secret that no longer matches.
    text = contacts.mask(guard.redact(text))
    return dict(text=text[:limit], **(dict(truncated=True) if len(text) > limit else {}))


# ---- digests ----

def period(start, end, on):
    end = end or (date.fromisoformat(on) + timedelta(days=1)).isoformat()
    start = start or (date.fromisoformat(end) - timedelta(days=7)).isoformat()
    if end <= start:
        raise ValueError("end must be after start. The end day itself is not included.")
    return start, end


def eligible(snapshot, project, tag, start, end):
    rows = [r for r in kept(snapshot) if r["project"] == project
            and r["status"] not in ("deprecated", "draft") and not is_digest(r)
            # Automatic recall sends a confirmed digest, so none may repeat what the user kept out of it.
            and not r.get("manual_only")
            and (not tag or tag in r["tags"])]
    rows = [r for r in rows if start <= changed_on(r) < end]
    return sorted(rows, key=lambda r: r.get("updated_at") or r["created_at"], reverse=True)


def marked(row, limit):
    # store imports this module.
    import store

    return dict(excerpt(row["text"], limit), **store.mark(row))


# The keys of a source as gather returns it.
SOURCE_KEYS = ("id", "revision", "date", "status", "text", "truncated", "from_others")


def gather(rows):
    """Return the newest notes that fit the limits, and how many were left out."""
    out, used = [], 0
    for row in rows[:MAX_SOURCES]:
        item = dict(id=row["id"], revision=row["revision"], date=changed_on(row), status=row["status"],
                    **marked(row, SOURCE_CHARS))
        used += len(item["text"])
        if used > TOTAL_CHARS:
            break
        out.append(item)
    return out, len(rows) - len(out)


def fingerprint(row):
    """Shorten what a digest depends on to letters, because the source field holds 200 characters.

    Letters cannot look like a card number or token to guard. Links and task moves do not count as changes.
    """
    kept = [row["project"], row["text"], row["status"] == "deprecated", row.get("valid_from"), row.get("valid_until")]
    number = int(hashlib.sha256(repr(kept).encode()).hexdigest(), 16)
    return "".join(chr(97 + number // 26 ** i % 26) for i in range(MARK_CHARS))


def mark(rows, tag, start, end):
    return f"digest{'-tag' if tag else ''}:{start}/{end}:{''.join(map(fingerprint, rows))}"


def draft(snapshot, project, tag, start, end, sources):
    """Return the fields of a proposal, or refuse sources that do not belong to it or changed since they were read."""
    allowed = {r["id"]: r for r in eligible(snapshot, project, tag, start, end)}
    wanted = {s["id"]: s["revision"] for s in sources}
    if not 1 <= len(wanted) <= MAX_SOURCES or len(wanted) != len(sources):
        raise ValueError(f"Give 1 to {MAX_SOURCES} different sources.")
    for key, revision in wanted.items():
        if key not in allowed or allowed[key]["revision"] != revision:
            raise ValueError("A source changed, is a draft, went to the trash or is outside this project and period. "
                             "Call digest again and rewrite the summary.")
    fields = dict(status="draft", tags=[tag] if tag else [], source=mark([allowed[k] for k in wanted], tag, start, end),
                  links=[dict(target=k, type="drawn_from") for k in wanted])
    return fields


def drawn_from(row):
    return list(dict.fromkeys(e["target"] for e in row["links"] if e["type"] == "drawn_from"))


def manual_only(snapshot, row):
    """Tell whether the user keeps a note out of automatic recall, or one that this digest was written from."""
    return bool(row.get("manual_only")) or is_digest(row) and any(snapshot.entries.get(k, {}).get("manual_only") for k in drawn_from(row))


def source_changes(snapshot, row):
    """List the sources of a digest that are no longer what it was written from."""
    marks = MARK.fullmatch(row["source"])[4]
    known = {marks[i:i + MARK_CHARS] for i in range(0, len(marks), MARK_CHARS)}
    targets = drawn_from(row)
    # An import can leave out a source and its link. Nobody can tell then whether that source was deleted.
    out = [dict(id="", change="missing")] * (len(marks) // MARK_CHARS - len(targets))
    for key in targets:
        source = snapshot.entries.get(key)
        change = ("missing" if not source else "trashed" if source.get("deleted_at")
                  else None if fingerprint(source) in known
                  else "moved" if source["project"] != row["project"] else "changed")
        if change:
            out.append(dict(id=key, change=change))
    return out


def saved(snapshot, project, tag, limit=5):
    """List the digests of a project or of a tag in it, newest first, with the text of the newest usable one."""
    rows = [r for r in kept(snapshot) if is_digest(r)
            and r["project"] == project and r["status"] != "deprecated"
            and bool(MARK.fullmatch(r["source"])[1]) == bool(tag) and (not tag or tag in r["tags"])]
    rows.sort(key=lambda r: r["created_at"], reverse=True)
    out = []
    for row in rows[:limit]:
        _, start, end, _ = MARK.fullmatch(row["source"]).groups()
        changes = source_changes(snapshot, row)
        shown = not text_withheld(snapshot, row) and not any("text" in d for d in out)
        out.append(dict(id=row["id"], revision=row["revision"], start=start, end=end, confirmed=not is_proposal(row),
                        sources=drawn_from(row), source_changes=changes,
                        **(marked(row, DIGEST_CHARS) if shown else {})))
    return out


# ---- notes on what a digest says ----

# Lines of the text itself, so that history, undo, export and the hiding of digests cover them too.
KINDS = ("Correction", "Unsupported", "Checked")
ANNOTATION = re.compile(rf"^\[(\d{{4}}-\d\d-\d\d)\] ({'|'.join(KINDS)}) “(.*)” \(source ([0-9a-f]+)\)(?:: (.*))?$", re.MULTILINE)
CLAIM_CHARS = 300


def annotations(row):
    return [dict(on=on, kind=kind, claim=claim, source=source, note=note)
            for on, kind, claim, source, note in ANNOTATION.findall(row["text"])]


def unsupported(row):
    """The claims whose last note says that the source does not support them."""
    last = {(a["claim"], a["source"]): a for a in annotations(row)}
    return [a for a in last.values() if a["kind"] == "Unsupported"]


def annotated(row, on, kind, claim, source, note):
    return f"{row['text']}\n\n[{on}] {kind} “{claim}” (source {source}){': ' + note if note else ''}"


def cited(snapshot, row):
    """Return each source of a digest as it was when it was summarized, if that version is still known."""
    marks = MARK.fullmatch(row["source"])[4]
    known = {marks[i:i + MARK_CHARS] for i in range(0, len(marks), MARK_CHARS)}
    changes, out = {c["id"]: c["change"] for c in source_changes(snapshot, row)}, []
    for key in drawn_from(row):
        source, item = snapshot.entries.get(key), dict(id=key, change=changes.get(key))
        if item["change"] not in ("trashed", "missing") and is_held(source):
            item.update(text=masked(source)["text"], revision=source["revision"], exact=False)
        elif item["change"] not in ("trashed", "missing"):
            versions = [source, *(h["before"] for h in reversed(source["history"]))]
            found = next((v for v in versions if fingerprint(v) in known), None)
            import store
            item.update(text=(found or source)["text"], revision=(found or source)["revision"], exact=bool(found),
                        **store.mark(source))
        out.append(item)
    return out


def earlier_notes(snapshot, row):
    """The notes on other digests of the same project and tag, so that a new summary does not lose them."""
    kind = MARK.fullmatch(row["source"])[1]
    others = [r for r in kept(snapshot) if r["id"] != row["id"] and is_digest(r)
              and r["project"] == row["project"] and MARK.fullmatch(r["source"])[1] == kind
              and (not kind or set(r["tags"]) & set(row["tags"])) and not text_withheld(snapshot, r)]
    return [dict(a, digest=r["id"]) for r in sorted(others, key=lambda r: r["created_at"], reverse=True) for a in annotations(r)]


# ---- stale notes ----

def volatility(row):
    return next((t[len(VOLATILITY):] for t in row["tags"] if t.startswith(VOLATILITY) and t[len(VOLATILITY):] in VOLATILE_DAYS), None)


def holds_for(row):
    """Return how long a note holds, as the user said or else as its words suggest, or None."""
    return volatility(row) or next((name for name, words in GUESSED.items() if words.search(row["text"])), None)


def is_fact(row):
    """Tell whether a note is a lasting fact. A task, a decision and an event are about one moment."""
    if kind_of(row) != "note" or row.get("due") and EVENT in row["tags"]:
        return False
    # The one pattern first: every note goes through this.
    return volatility(row) == "durable" or bool(GUESSED["durable"].search(row["text"])) and holds_for(row) == "durable"


def text_mark(text):
    """Letters only, as in fingerprint, because guard reads some runs of digits as a card number."""
    number = int(hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(), 16)
    return "".join(chr(97 + number // 26 ** i % 26) for i in range(24))


def kept_as_it_is(row):
    """Tell whether the user said that this text is still true. A guess from its words must not ask again then."""
    # kept_as outlives the history, which an undo, a restore and the limit of versions change. A new text does not match it.
    if row.get("kept_as") and row["kept_as"] == text_mark(row["text"]):
        return True
    last = next((h for h in reversed(row["history"]) if h["action"] in ("keep", "undo")), None)
    return bool(last) and last["action"] == "keep" and last["before"].get("text") == row["text"]


def announced(line, written):
    """Return the one clear day of a meeting or a deadline that a line of that day announces, or "". Without its day none is clear."""
    days = dates.clear(line, written) if written and MEETING.search(line) else []
    if len(days) != 1:
        return ""
    before, _, after = line.partition(days[0]["words"])
    return days[0]["date"] if BEFORE_DAY.search(before[-80:]) or AFTER_DAY.match(after) else ""


# A meeting that comes again is never over, and a weekday without a date names one often enough.
REPEATS = re.compile(r"recurring|bi-?weekly|fortnightly|quarterly|annual|\b(?:twice|once) a\b|\bof (?:the|each) month\b|격주|격월|마다|정례", re.IGNORECASE)
# Reading the days of a line is slow, and without one of these it names none.
MAY_NAME_A_DAY = re.compile(r"\d|day|tomorrow|tonight|요일|오늘|내일|모레", re.IGNORECASE)
WEEKDAY = re.compile(r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|[월화수목금토일]요일", re.IGNORECASE)
THIS_ONE = re.compile(r"\b(?:this|next)\b|이번|다음", re.IGNORECASE)


def ahead(line, written):
    """Return the day after which what a line says is ahead is over: its own day, or else a month after it was written."""
    if not written or not SOON.search(line) or REPEATS.search(line):
        return ""
    days = dates.clear(line, written) if MAY_NAME_A_DAY.search(line) else []
    if WEEKDAY.search(line) and not THIS_ONE.search(line) and all(WEEKDAY.search(d["words"]) for d in days):
        return ""
    return max((d["date"] for d in days),
               default=(date.fromisoformat(written) + timedelta(days=VOLATILE_DAYS["volatile"])).isoformat())


def may_fit(text):
    low = text.lower()
    return CUE.search(low) or not low.isascii() and KO_CUE.search(low)


# A text says the same each time, and the home view reads all old notes with every refresh. Room for all of them, because
# reading more notes than fit, always in the same order, would find none again.
@lru_cache(maxsize=50_000)
def said_of_now(text, written):
    """Return (how long what the lines say holds, the days of the meetings that they announce)."""
    if not may_fit(text):
        return frozenset(), []
    # The words that take a line out come last, because few lines get that far.
    lines = [line for line in text.split("\n") if may_fit(line)]
    found = [(name, line) for line in lines for name, words in OF_NOW.items()
             if (CURRENCY.search(line) if name == "volatile" else re.search(r"\d", line) or NO_NUMBER.search(line)) and words.search(line)]
    days = [(day, line) for line in lines if (day := announced(line, written) or ahead(line, written))]
    if not (found or days) or MADE_UP.search(text):
        return frozenset(), []
    return frozenset(name for name, line in found if not NOT_OF_NOW.search(line)), [day for day, line in days if not NOT_OF_NOW.search(line)]


def sounds_outdated(row, on, age):
    """Tell whether the words of a note say something of now that has probably changed. It would rather miss one."""
    # The age first: most notes are out before any text is read.
    if age < VOLATILE_DAYS["volatile"] or volatility(row) or kind_of(row) != "note" or is_digest(row) or row.get("valid_until") or kept_as_it_is(row):
        return False
    # An age that is counted from such a day says nothing either.
    if changed_on(row) < FIRST_DAY:
        return False
    # A file edited by hand can name a day long before any note or after today. That is no day to count from.
    written = local_day(row["created_at"])
    holds, days = said_of_now(row["text"][:SCANNED], written if FIRST_DAY <= written <= on else "")
    # Somebody who changed the note after the day has seen it since.
    return any(age >= VOLATILE_DAYS[name] for name in holds) or not row.get("due") and any(changed_on(row) < day < on for day in days)


def stale_reasons(snapshot, row, on, guess=False, old=STALE_DAYS["unchanged"]):
    # Without a readable date the age is unknown, so only the other reasons can apply.
    age = (date.fromisoformat(on) - date.fromisoformat(changed_on(row) or on)).days
    given = volatility(row)
    # What the user said about this note comes before a guess from its words or a general limit.
    limit = VOLATILE_DAYS[given] if given else None
    guessed = None if given or not guess else holds_for(row)
    likely = VOLATILE_DAYS[guessed] if guessed else None
    checks = dict(
        expired=(row.get("valid_until") or "9999") <= on,
        sources_changed=is_digest(row) and bool(source_changes(snapshot, row)),
        unsupported_evidence=is_digest(row) and bool(unsupported(row)),
        unconfirmed_draft=row["status"] == "draft" and age >= STALE_DAYS["draft"],
        temporary_wording=not given and age >= STALE_DAYS["temporary"] and bool(TEMPORARY.search(row["text"])),
        unchanged_for_a_year=not given and guessed != "durable" and age >= old,
        may_have_changed=limit is not None and age >= limit,
        likely_to_change=likely is not None and age >= likely or sounds_outdated(row, on, age))
    # Only two names, because clients and the page know a fixed list.
    chosen = {} if old == STALE_DAYS["unchanged"] else dict(unchanged_for_a_year="unchanged_for_long")
    return [chosen.get(name, name) for name, found in checks.items() if found]


def stale(snapshot, project, on, among=None, guess=False, numbers=None):
    """List notes that may be out of date with the reasons, the longest untouched first. among: only these notes.

    guess: also warn by words that only often mean it. Without it only the clear ones of sounds_outdated count, because
    somebody has to review them.
    """
    chosen = kept(snapshot) if among is None else [r for r in among if not r.get("deleted_at") and not is_held(r)]
    rows = [r for r in chosen if r["status"] != "deprecated"
            and r.get("task") != "done" and not is_proposal(r) and (not project or r["project"] == project)]
    rows.sort(key=lambda r: r.get("updated_at") or r["created_at"])
    old = choices.chosen("old_note_days", STALE_DAYS["unchanged"], numbers)
    return [(r, reasons) for r in rows if (reasons := stale_reasons(snapshot, r, on, guess, old))]


def keep_fields(snapshot, row, on):
    """Return the changes that settle a review, besides the new date."""
    fields = {}
    if (row.get("valid_until") or "9999") <= on:
        fields["valid_until"] = None
    if is_digest(row):
        if sources_gone(source_changes(snapshot, row)):
            raise ValueError("A source of this digest is in the trash or missing. Restore it with undo, "
                             "or retire this digest and write a new one.")
        tagged, start, end, _ = MARK.fullmatch(row["source"]).groups()
        fields["source"] = mark([snapshot.entries[k] for k in drawn_from(row)], tagged, start, end)
        text = row["text"]
        for a in unsupported(row):
            text = annotated(dict(text=text), on, "Checked", a["claim"], a["source"], "")
        fields["text"] = text
    else:
        fields["kept_as"] = text_mark(row["text"])
    return fields


# ---- link suggestions ----

def words(text):
    found = (PARTICLE.sub("", w) for w in re.findall(r"\w{2,}", text.casefold()))
    return {w for w in found if w not in FILLER and w != "redacted"}


def suggest(snapshot, project, limit, embed=None, near=None, lowest=(SIMILAR, 0.25), only=None):
    """Rank unlinked pairs in one project by meaning when embed is given, else by shared words.

    near: only the pairs of this note. only: only these pairs, as sets of two IDs. lowest: the lowest score by meaning
    and by shared words."""
    import numpy as np

    rows = [r for r in kept(snapshot) if r["project"] == project
            and r["status"] not in ("deprecated", "draft") and not is_digest(r)][:SUGGEST_NOTES]
    if not rows:
        return [], 0
    linked = {frozenset((r["id"], e["target"])) for r in rows for e in r["links"]}
    if embed:
        vectors = embed([r["text"] for r in rows])
        scores = vectors @ vectors.T
        floor = lowest[0]
    else:
        found = [words(r["text"]) for r in rows]
        # A row for each note and a column for each word that two notes have, so that one product counts what all pairs
        # share. In blocks, because long notes hold very many words.
        often = Counter(w for own in found for w in own)
        column = {w: i for i, w in enumerate(w for w, n in often.items() if n > 1)}
        at = np.array([(i, column[w]) for i, own in enumerate(found) for w in own if w in column], int).reshape(-1, 2)
        shared, sizes = np.zeros((len(rows), len(rows))), np.array([len(own) for own in found])
        for first in range(0, len(column), WORDS_AT_ONCE):
            here = at[(at[:, 1] >= first) & (at[:, 1] < first + WORDS_AT_ONCE)]
            has = np.zeros((len(rows), WORDS_AT_ONCE), np.float32)
            has[here[:, 0], here[:, 1] - first] = 1
            shared += has @ has.T
        # One shared word is usually chance.
        scores = np.where(shared > 1, shared / np.maximum(sizes[:, None] + sizes - shared, 1), 0)
        floor = lowest[1]
    out = []
    first, second = np.nonzero(np.tril(scores >= floor, -1))
    # The best pairs first, and only as many as were asked for: in a project about one subject nearly all are close.
    for at in np.lexsort((second, first, scores[first, second]))[::-1].tolist():
        if len(out) == limit:
            break
        i, j = int(first[at]), int(second[at])
        ids = frozenset((rows[i]["id"], rows[j]["id"]))
        if near is not None and near not in ids or only is not None and ids not in only or ids in linked:
            continue
        score = float(scores[i][j])
        both = [dict(id=r["id"], **marked(r, 300)) for r in (rows[j], rows[i])]
        shared = sorted(words(both[0]["text"]) & words(both[1]["text"]))[:5]
        out.append(dict(source=both[0], target=both[1], type="relates_to", score=round(score, 2), shared_words=shared))
    return out, len(rows)

"""Search quality and speed on a fixed synthetic set.

usage: python benchmarks/search.py [CHECKOUT] [--speed | --triggers]
CHECKOUT is the directory whose search is measured, so that two versions run the same queries. The search model
must already be cached; nothing is downloaded and no note is read or written.
"""
import os
import random
import sys
import time
import tracemalloc
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
arguments = [a for a in sys.argv[1:] if not a.startswith("-")]
sys.path.insert(0, arguments[0] if arguments else str(Path(__file__).resolve().parents[1]))
import brain  # noqa: E402

TOP = 5
# Listed newest first, the order in which the store returns notes.
NOTES = """
k1|된장국 레시피: 멸치 육수에 된장을 풀고 두부와 애호박을 넣는다
k2|빵 만드는 레시피. 강력분 500g에 이스트를 넣고 두 번 발효
k3|김치 찌개는 돼지고기를 먼저 볶아야 깊은 맛이 난다
k4|고양이 사료 주문은 매달 첫째 주
k5|고양 시청 방문 일정은 다음 주 화요일
k6|전기 요금 자동이체는 25일에 빠져나간다
k7|비밀번호 관리 앱을 새로 바꿨다
k8|회사 과장님 결혼식 축의금 보내기
k9|사과 한 상자를 부모님 댁에 보냈다
k10|자동차 엔진오일 교체 주기는 1만 킬로미터
k11|제주도 여행 일정: 첫날 성산일출봉, 둘째 날 우도
k12|강아지 예방접종 날짜는 3월 14일
k13|도서관에서 빌린 책은 2주 안에 반납
k14|치과 정기검진 예약을 6개월마다 잡는다
k15|월세는 매월 5일 집주인 계좌로 이체
k16|아침 달리기는 주 3회 5킬로
k17|부모님 생신 선물로 안마기를 골랐다
k18|노트북 배터리 수명이 짧아져서 교체 예정
k19|헬스장 회원권 만료일은 11월 30일
k20|여권 갱신은 만료 6개월 전에 신청
k21|화분 물주기는 일요일 아침
k22|겨울 타이어는 창고 선반에 보관 중
e1|The deploy runbook says to drain the queue before restarting workers
e2|Ticket ERR-4521: payment webhook times out after 30 seconds
e3|Ticket ERR-4528: login page shows a blank screen on Safari
e4|Invoice INV-2025-0031 was paid on the second of March
e5|Release notes draft must list breaking changes first
e6|Notes from the draft meeting: release the hiring plan next month
e7|Our vehicle insurance renews every April
e8|Weekly team sync moved to Thursday afternoon
e9|Database backups run nightly and are kept for 14 days
e10|The staging server certificate expires in August
e11|Prefer small pull requests with one reviewer
e12|Coffee beans: order the medium roast from the local shop
e13|The kitchen sink leaks when the dishwasher runs
e14|Flight to Osaka departs at 9:40 from terminal 2
e15|Python 3.12 is the default interpreter for new services
e16|Feature flags are removed two weeks after full rollout
e17|The onboarding checklist includes laptop setup and account access
e18|Router admin page is reachable only from the wired network
m1|Kafka 설정 메모: consumer group 리밸런스 타임아웃을 늘림
m2|staging 서버 배포는 금요일에 하지 않는다
m3|API 응답 지연은 connection pool 고갈이 원인이었다
m4|3 단계 인증을 모든 관리자 계정에 적용
L1|주간 회고 모음. 일정 공유와 문서 정리, 회의 시간 단축을 논의했다.\\n\\n배포 자동화는 다음 분기로 미뤘다.\\n\\n사무실 공기청정기 필터는 분기마다 교체하기로 했다.\\n\\n신규 입사자 자리 배치를 확정했다.
L2|Planning notes. We talked about hiring, office snacks and the quarterly budget at length.\\n\\nThe roadmap review slipped by a week.\\n\\nThe emergency contact for the data center is the night shift desk.\\n\\nSomeone should water the plants.
o1|Ticket INC-20394: nightly export stopped after a certificate change
o2|Hotfix v2.14.3 restored printing on old tablets
o3|현관 도어록 부품 번호는 KX-7719
"""
# category|query|IDs that answer it (none for a query without an answer)
QUERIES = """
cooking|요리|k1 k2 k3
cooking|국 끓이는 법|k1
cooking|빵 굽기|k2
cooking|음식 만드는 방법|k1 k2 k3
meaning|차량 정비|k10
meaning|반려견 접종|k12
meaning|관광 코스|k11
meaning|car insurance|e7
meaning|how do we restart workers safely|e1
meaning|data retention for backups|e9
meaning|새 직원 준비물|e17
meaning|TLS expiry|e10
particle|고양이를|k4
particle|전기요금은|k6
particle|도서관에서|k13
particle|월세를|k15
particle|여권의 갱신|k20
particle|화분에 물|k21
compound|김치찌개|k3
compound|전기요금 납부|k6
compound|엔진 오일|k10
compound|예방 접종|k12
compound|정기 검진|k14
compound|회원 권|k19
spacing|비밀 번호|k7
spacing|3단계 인증|m4
spacing|kafka설정|m1
spacing|겨울타이어|k22
spacing|배터리교체|k18
spacing|생신선물|k17
id|ERR-4521|e2
id|ERR-4528|e3
id|INV-2025-0031|e4
id|python 3.12|e15
id|terminal 2|e14
id|4521|e2
old id|INC-20394|o1
old id|v2.14.3|o2
old id|KX-7719|o3
old id|20394|o1
quoted|"release notes"|e5
quoted|"draft meeting"|e6
quoted|"pull requests"|e11
quoted|"connection pool"|m3
quoted|"성산일출봉"|k11
quoted|"medium roast"|e12
words|사과 상자|k9
words|축의금|k8
words|leaking dishwasher|e13
words|deployment on friday|m2
long|공기청정기 필터 교체|L1
long|data center emergency contact|L2
long|배포 자동화 일정|L1
long|who waters the plants|L2
english|when is the electricity bill paid|k6
english|which day do I pay the rent|k15
english|when does my gym membership end|k19
english|what should I do before renewing my passport|k20
english|where are the winter tires stored|k22
english|how often should I see the dentist|k14
english|when do I water the flower pots|k21
english|what gift did I pick for my parents|k17
none|블록체인 채굴 수익|
none|피아노 조율 비용|
none|quantum chromodynamics lecture|
none|ERR-9999|
none|"holiday bonus"|
none|스키장 시즌권|
none|wedding photographer quote|
none|양자 컴퓨터 논문|
"""


# The only answers that the search before rank fusion does not put in its top 5.
MISSED_BEFORE = {"새 직원 준비물": {"e17"}, '"성산일출봉"': {"k11"}, "deployment on friday": {"m2"},
                 "what should I do before renewing my passport": {"k20"}, "how often should I see the dentist": {"k14"}}


def rows():
    notes = [line.split("|", 1) for line in NOTES.strip().splitlines()]
    return [dict(id=k, text=t.replace("\\n", "\n"), project="a", tags=[], links=[], status="active",
                 created_at=f"2026-{12 - i // 8:02d}-{28 - i % 8:02d}") for i, (k, t) in enumerate(notes)]


def queries():
    seen = {}
    for line in QUERIES.strip().splitlines():
        category, query, relevant = line.split("|")
        seen[category] = seen.get(category, 0) + 1
        # Alternating inside each category puts every kind of query in both halves.
        yield "tune" if seen[category] % 2 else "held", category, query, set(relevant.split())


def quality(mode):
    notes, totals, lost = rows(), {}, []
    # recall is hybrid search without the weak matches. Older checkouts have only hybrid.
    options = {}
    if mode == "recall" and "drop_weak" in brain.search.__code__.co_varnames:
        options = dict(drop_weak=True)
    for half, category, query, relevant in queries():
        ranked = brain.search(notes, query, "", "hybrid" if mode == "recall" else mode, **options)[0]
        found = [r["id"] for r in ranked[:TOP]]
        if mode == "recall":
            lost += [f"{query}: {key}" for key in relevant - set(found) - MISSED_BEFORE.get(query, set())]
        total = totals.setdefault(half, dict(recall=0, mrr=0, answered=0, wrong=0, unanswered=0))
        total["wrong"] += len(set(found) - relevant)
        if relevant:
            total["answered"] += 1
            total["recall"] += len(relevant & set(found)) / len(relevant)
            total["mrr"] += next((1 / (i + 1) for i, key in enumerate(found) if key in relevant), 0)
        else:
            total["unanswered"] += len(found)
    for half in ("tune", "held"):
        t = totals[half]
        print(f"{mode:8} {half}  recall@{TOP}={t['recall'] / t['answered']:.3f}  mrr={t['mrr'] / t['answered']:.3f}  "
              f"wrong={t['wrong']}  returned_without_answer={t['unanswered']}")
    if mode == "recall":
        print(f"answers lost from the top {TOP}: {', '.join(lost) or 'none'}")


def speed(count=5000):
    random.seed(count)
    words = sorted({w for r in rows() for w in r["text"].split()})
    notes = [dict(rows()[0], id=f"n{i}", text=" ".join(random.choices(words, k=random.randint(8, 30))) + f" {i}")
             for i in range(count)]
    asked = [q for _, _, q, _ in queries()]
    brain.search(notes, asked[0], "", "hybrid")
    for mode in ("keyword", "hybrid"):
        times = []
        for query in asked * 3:
            start = time.perf_counter()
            brain.search(notes, query, "", mode)
            times.append((time.perf_counter() - start) * 1000)
        print(f"{mode:8} warm p95 on {count} notes: {sorted(times)[int(len(times) * 0.95)]:.1f} ms")
    pasted = " ".join(f"단어{i} word{i}" for i in range(700))
    times = []
    for _ in range(10):
        start = time.perf_counter()
        brain.search(notes, pasted, "", "hybrid")
        times.append((time.perf_counter() - start) * 1000)
    print(f"hybrid   slowest of 10 with a {len(pasted.encode()) // 1000} KB query: {max(times):.1f} ms")
    tracemalloc.start()
    peak = 0
    for query in [*asked, pasted]:
        tracemalloc.reset_peak()
        brain.search(notes, query, "", "hybrid")
        peak = max(peak, tracemalloc.get_traced_memory()[1])
    print(f"hybrid   peak allocation per search: {peak / 1e6:.1f} MB")


# trigger of a standing instruction|requests that it is meant for|requests that it is not meant for
TRIGGERS = """
deploy|ship it to production;roll out the new version tonight;can you push this release live|rename this variable;what is the weather in Oslo;write a poem about rain
commit message|describe my staged changes for git;how should I word this git commit|send a message to my landlord;buy milk on the way home
code review|look over this pull request;please check my patch for bugs|review the restaurant we visited;translate this recipe
database migration|add a column to the users table;alter the orders schema|book a flight to Osaka;fix the button color
write tests|cover this function with unit tests;this module has no test coverage|test the soup before dinner;summarize the meeting
travel plans|find a hotel for my trip to Lisbon;what should I pack for the holiday|sort this list in Python;close the ticket
meeting notes|summarize what we discussed in the call;write the minutes of the team sync|install the printer driver;water the plants
email to customers|draft a reply to this client;write a newsletter for our users|delete the old branch;find a dentist
password|I cannot log in to my account;rotate the credentials of the server|paint the fence;convert miles to kilometers
cooking|give me a recipe for lentil soup;what can I bake with three eggs|refactor the parser;when is the tax deadline
배포|운영 서버에 새 버전 올려줘;오늘 밤 릴리즈 진행하자|변수 이름 바꿔줘;고양이 사료 추천해줘
커밋 메시지|스테이징한 변경 내용을 깃에 남길 문구 써줘;이 변경을 한 줄로 요약해서 커밋해줘|집주인에게 문자 보내줘;저녁 메뉴 골라줘
회의록|방금 통화한 내용 정리해줘;팀 미팅에서 결정한 것 요약해줘|프린터 설치 방법 알려줘;화분에 물 주는 주기
여행|리스본 숙소 찾아줘;휴가 때 뭘 챙겨야 할까|리스트를 정렬하는 코드;세금 신고 기한 알려줘
테스트 작성|이 함수의 단위 테스트를 만들어줘;검증 코드가 하나도 없네|국물 간을 봐줘;항공권 예약해줘
요리|계란 세 개로 만들 수 있는 음식;된장국 레시피 알려줘|파서를 리팩토링해줘;비밀번호를 바꿔줘
"""


def triggers():
    """Show for each threshold how many requests a trigger phrase finds by meaning alone, and how many wrongly."""
    pairs = []
    for i, line in enumerate(TRIGGERS.strip().splitlines()):
        phrase, *asked = line.split("|")
        half = "held" if i % 2 else "tune"
        pairs += [(half, phrase, q, meant) for meant, group in zip((True, False), asked) for q in group.split(";")]
    # Every trigger is also compared with the requests meant for the others, which is what a real list would see.
    meant = {(p, q) for _, p, q, m in pairs if m}
    pairs += [(half, p, q, False) for half, p in {(h, p) for h, p, _, _ in pairs} for q in {q for _, q in meant}
              if (p, q) not in meant]
    first, second = brain.embed([p[1] for p in pairs]), brain.embed([p[2] for p in pairs])
    scored = [(half, m, float(a @ b)) for (half, _, _, m), a, b in zip(pairs, first, second)]
    for half in ("tune", "held"):
        good, bad = ([s for h, m, s in scored if h == half and m == wanted] for wanted in (True, False))
        for limit in (0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6):
            print(f"{half} threshold {limit:.2f}  found {sum(s >= limit for s in good)}/{len(good)}  "
                  f"wrong {sum(s >= limit for s in bad)}/{len(bad)}")


if __name__ == "__main__":
    assert brain.cached_model(), "The search model is not cached."
    brain.model_state = lambda: "ready"
    if "--speed" in sys.argv:
        speed()
    elif "--triggers" in sys.argv:
        triggers()
    else:
        for mode in ("keyword", "semantic", "hybrid", "recall"):
            quality(mode)

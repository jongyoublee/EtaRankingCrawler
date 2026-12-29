"""에타 랭킹 닉네임 추적기 (표준 라이브러리만 사용, Python 3.10+)

  python tracker.py update        새 데이터를 받고 명단 현황을 갱신
  python tracker.py report        받아 둔 데이터로 현황만 다시 계산
  python tracker.py find 닉네임    아무 닉네임이나 이전/이후 이름 후보 조회
  python tracker.py auto          예약 실행용. 오늘 랭킹이 들어왔을 때 한 번만 갱신
  python tracker.py update --show 넥슨 직접 수집 창을 띄우고, 보안 검사를 사람이 통과할 때까지 기다림
  python tracker.py page          공유용 페이지 데이터(page/data.json) 만들기
  python tracker.py check         판정 규칙이 우연히 맞을 확률 점검

랭킹에는 고유 ID가 없다. 그래서 "한 이름이 사라진 직후 같은 서버, 같은 캐릭터에서 레벨과
경험의 정수가 이어지는 새 이름이 나타났는지"로 닉변을 추정한다. 확정이 아니라 추정이다.
"""
from __future__ import annotations

import csv, gzip, hashlib, json, os, shutil, statistics, subprocess, sys, urllib.error, urllib.request
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import hidden

ROOT = Path(__file__).resolve().parent
DATA, OUT = ROOT / "data", ROOT / "out"
WATCH, NOTICE, SURE_FILE = ROOT / "watchlist.csv", ROOT / "notice_150704.csv", ROOT / "confirmed.csv"
CRAWL_PY, CRAWL_TRIES = ROOT / ".venv" / "Scripts" / "python.exe", 3      # crawl.py를 돌리는 파이썬
SITE, PUSHED = ROOT / "site", OUT / "pushed.txt"      # 공개 페이지 저장소의 사본 (없으면 올리지 않음)
FIRST_DAY = date(2026, 4, 14)
ARCHIVES = [
    "https://raw.githubusercontent.com/jongyoublee/TalesWeaver_Eta_Archive/main/archives/{}.json",
    "https://raw.githubusercontent.com/Bad-Factory/TalesWeaver_Eta_Archive/main/archives/{}.json",
]
LIVE = "https://raw.githubusercontent.com/TWHome-Git/TWHomeDB/main/eta_ranking.json"
LIVE_META = "https://raw.githubusercontent.com/TWHome-Git/TWHomeDB/main/eta_meta.json"   # 날짜만 든 작은 파일

CHARS = ["루시안", "보리스", "막시민", "시벨린", "조슈아", "란지에", "이자크", "밀라", "티치엘", "이스핀", "나야트레이",
         "아나이스", "클로에", "벤야", "이솔렛", "로아미니", "녹턴", "리체", "예프넨"]
SANCTION_DAY = date(2026, 12, 24)   # 공지 150704: 이날 랭킹부터 레벨 차감이 반영됨
GLITCH_DAYS = 7     # 이 기간 안에 같은 이름이 돌아오면 랭킹 누락으로 본다
MAX_GAIN = 350      # 하루에 늘 수 있는 경험의 정수 상한 (실측 99.9% = 308)
BIG_SPEND = 1000    # 레벨업과 함께 정수를 이만큼 한 번에 쓰는 경우가 드물게 있다
HIGH, MID, LOW = "높음", "중간", "낮음"
SURE = "확정"                     # confirmed.csv: 넥슨 캐릭터명 변경 조회로 직접 확인한 것
BY_NOTICE = "공지 대조"           # 수치만으로는 약하지만 새 이름이 공식 제재 공지에 있는 경우
P_HIGH, P_MID = 0.01, 0.02       # check 명령의 대조 실험으로 정한 값


# ---------------------------------------------------------------- 데이터 받기
def fetch(url: str) -> bytes | None:
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def servers_of(doc: dict) -> dict[str, list[dict]]:
    return doc.get("Servers") or {"하이아칸": doc["Rankings"]}   # 구 형식에는 하이아칸만 있다


def rank_day(doc: dict) -> str:
    return (doc.get("LastUpdate") or doc["CollectDate"])[:10]


def save(raw: bytes, expect: str | None = None) -> str | None:
    """검증 후 data/에 저장한다. 비었거나 일부만 수집된 파일은 받지 않는다."""
    doc = json.loads(raw.decode("utf-8-sig"))
    day = rank_day(doc)
    if expect and day != expect:
        return None
    path = DATA / f"{day}.json.gz"
    if path.exists():
        return None
    counts = {s: len(v) for s, v in servers_of(doc).items()}
    if day >= "2026-08-12":
        before = [p for p in sorted(DATA.glob("*.json.gz")) if p.name < path.name][-1:]
        base = {s: len(v) for s, v in servers_of(json.loads(gzip.decompress(before[0].read_bytes()))).items()} if before else {}
        for s in ("하이아칸", "네냐플"):
            if counts.get(s, 0) < max(500, base.get(s, 0) * 0.8):
                print(f"[건너뜀] {day}: {s} {counts.get(s, 0)}명뿐이라 불완전한 데이터로 봄")
                return None
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode(), 6))
    tmp.replace(path)
    return day


def crawler_output() -> Path | None:
    """이 PC에서 크롤러가 직접 긁은 결과가 있으면 그것도 쓴다."""
    try:
        cfg = json.loads((Path(os.environ["LOCALAPPDATA"]) / "EtaRankingCrawler" / "settings.json").read_text("utf-8"))
        p = Path(cfg["OutputBaseDir"]) / "Cache" / "remote" / "EtaRankingService.json"
        return p if p.exists() else None
    except (OSError, KeyError, ValueError):
        return None


def from_github() -> list[str]:
    """다른 사람이 수집해 올린 랭킹. 있으면 넥슨에 접속할 필요가 없다."""
    added = []
    have = {p.name[:10] for p in DATA.glob("*.json.gz")}
    want = [str(FIRST_DAY + timedelta(i)) for i in range((date.today() - FIRST_DAY).days + 1)]
    missing = [d for d in want if d not in have]

    def get(day: str):
        for url in ARCHIVES:
            raw = fetch(url.format(day))
            if raw:
                return day, raw
        return day, None

    with ThreadPoolExecutor(8) as pool:
        for day, raw in pool.map(get, missing):
            if raw and save(raw, day):
                added.append(day)
    meta = fetch(LIVE_META)
    if not meta or not (DATA / f"{rank_day(json.loads(meta.decode('utf-8-sig')))}.json.gz").exists():
        raw = fetch(LIVE)
        if raw and (d := save(raw)):
            added.append(d)
    return added


def notify(text: str) -> None:
    """화면 구석에 알림을 띄운다. 놓친 날의 랭킹은 나중에 다시 받을 수 없어서 사람이 알아야 한다."""
    ps = ("$n=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime];"
          "$x=$n::GetTemplateContent(1);$e=$x.GetElementsByTagName('text');[void]$e.Item(0).AppendChild($x.CreateTextNode('에타 추적'));"
          "[void]$e.Item(1).AppendChild($x.CreateTextNode($env:ETA_TEXT));$id='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
          "$n::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification,Windows.UI.Notifications,ContentType=WindowsRuntime]::new($x))")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], env={**os.environ, "ETA_TEXT": text}, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[알림 실패] {e}")


def crawl_today(show: bool = False) -> str | None:
    """GitHub에 오늘 랭킹이 없을 때 넥슨 홈페이지에서 직접 받는다. 하루 3번까지만 시도하고, 막히면 3시간 쉰다."""
    today, now, state = str(date.today()), datetime.now(), OUT / "crawl.json"
    if not CRAWL_PY.exists() or (now.hour, now.minute) < (8, 20):
        return None
    try:
        s = json.loads(state.read_text("utf-8"))
    except (OSError, ValueError):
        s = {}
    if s.get("day") != today:
        s = {"day": today, "tries": 0, "wait": ""}
    if not show and (s["tries"] >= CRAWL_TRIES or now.isoformat() < s["wait"]):
        print(f"넥슨 직접 수집은 쉬는 중 (오늘 {s['tries']}번 실패)")
        return None
    OUT.mkdir(exist_ok=True)
    raw = OUT / "crawl_raw.json"
    raw.unlink(missing_ok=True)
    cmd = [str(CRAWL_PY), str(ROOT / "crawl.py"), str(raw), today]
    try:
        code = subprocess.run([*cmd, "--show"], timeout=480).returncode if show else hidden.run(cmd, 480)
    except (OSError, subprocess.TimeoutExpired) as e:
        code = 1
        print(f"[직접 수집 실패] {e}")
    log = raw.with_suffix(".log")
    print("넥슨 직접 수집:", *(log.read_text("utf-8").splitlines()[-3:] if log.exists() else []), sep="\n  ")
    if code in (2, 4):                                  # 아직 어제 랭킹이거나 인터넷이 끊김. 실패로 세지 않는다
        return None
    day = save(raw.read_bytes(), today) if code == 0 else None
    raw.unlink(missing_ok=True)
    if not day:
        s["tries"] += 1
        s["wait"] = (now + timedelta(hours=3)).isoformat() if code == 3 else ""
        if code == 3 or s["tries"] == CRAWL_TRIES:
            notify("오늘 랭킹을 자동으로 받지 못했습니다. 오늘 안에 tracker 폴더의 직접긁기.bat을 실행해 주세요. 지나면 다시 받을 수 없습니다.")
    state.write_text(json.dumps(s), "utf-8")
    return day


def update(show: bool = False) -> list[str]:
    DATA.mkdir(exist_ok=True)
    added = []
    try:
        added += from_github()
    except (OSError, ValueError) as e:
        print(f"[GitHub 다운로드 오류] {e}")
    if (p := crawler_output()) and (d := save(p.read_bytes())):
        added.append(d)
    if not (DATA / f"{date.today()}.json.gz").exists() and (d := crawl_today(show)):
        added.append(d)
    last = max((p.name[:10] for p in DATA.glob("*.json.gz")), default="없음")
    print(f"새로 받은 날짜 {len(added)}개, 최신 데이터 {last}")
    return added


# ---------------------------------------------------------------- 이력 만들기
class Run:
    """한 이름이 랭킹에 연속으로 있던 구간."""
    __slots__ = ("key", "i0", "s0", "i1", "s1")

    def __init__(self, key, i, stat):
        self.key, self.i0, self.s0, self.i1, self.s1 = key, i, stat, i, stat


class History:
    def __init__(self):
        files = sorted(DATA.glob("*.json.gz"))
        if not files:
            sys.exit("데이터가 없습니다. 먼저 'python tracker.py update'를 실행하세요.")
        self.days = [date.fromisoformat(f.name[:10]) for f in files]
        self.runs: dict[tuple, list[Run]] = defaultdict(list)
        self.first: dict[str, int] = {}
        for i, f in enumerate(files):
            for server, rows in servers_of(json.loads(gzip.decompress(f.read_bytes()))).items():
                self.first.setdefault(server, i)
                for r in rows:
                    key, stat = (server, r["CharacterCode"], r["UserId"]), (r["Level"], r["Essence"])
                    runs = self.runs[key]
                    if runs and (runs[-1].i1 == i - 1 or (self.days[i] - self.days[runs[-1].i1]).days <= GLITCH_DAYS):
                        runs[-1].i1, runs[-1].s1 = i, stat
                    else:
                        runs.append(Run(key, i, stat))
        self.last = len(files) - 1
        self.notice = load_notice()
        self.sure = load_confirmed()
        self.sure_back = {b: a for a, b in self.sure.items()}
        self.names = defaultdict(list)
        self.arrive, self.leave = defaultdict(list), defaultdict(list)     # (서버, 캐릭터) -> 구간
        per_day = defaultdict(lambda: defaultdict(int))
        for key, runs in self.runs.items():
            self.names[key[2]].append(key)
            for r in runs:
                if r.i0 > self.first[key[0]]:
                    self.arrive[key[:2]].append(r)
                    per_day[key[0]][r.i0] += 1
                if r.i1 < self.last:
                    self.leave[key[:2]].append(r)
        self.arrive_on, self.leave_on = defaultdict(list), defaultdict(list)
        for k, v in self.arrive.items():
            for r in v:
                self.arrive_on[k, r.i0].append(r)
        for k, v in self.leave.items():
            for r in v:
                self.leave_on[k, r.i1].append(r)
        # 랭킹 범위가 넓어진 날처럼 새 이름이 몰린 날은 우연히 맞을 확률도 그만큼 높다
        self.crowd = {}
        for server, c in per_day.items():
            med = statistics.median(c.values())
            self.crowd[server] = {i: max(1.0, n / med) for i, n in c.items()}

    # ------------------------------------------------------------ 판정 규칙
    # 실측: 진짜 닉변은 바로 다음 스냅샷에만 나타난다. 2일 뒤부터는 우연 수준이라 보지 않는다.
    def continues(self, a: Run, b: Run, gap: int, sanction: bool = False) -> float | None:
        """a의 마지막 수치가 b의 첫 수치로 이어질 수 있으면 점수(작을수록 자연스러움)를 돌려준다."""
        (l0, e0), (l1, e1) = a.s1, b.s0
        room = MAX_GAIN * gap
        if sanction:
            hit = self.notice.get(a.key[2])
            return e1 / room if hit and l1 == hit[1] and e1 <= room else None
        if l1 < l0:
            return None
        gain = e1 - e0 + sum(map(level_cost, range(l0, l1)))
        if l1 == l0:
            return gain / room if 0 <= gain <= room else None
        if -20 <= gain <= room:
            return 1 + max(gain, 0) / room
        if e0 >= BIG_SPEND * 0.9 and -20 <= gain + BIG_SPEND <= room:
            return 2 + max(gain + BIG_SPEND, 0) / room
        return None

    def judge(self, a: Run, b: Run) -> float | None:
        gap = (self.days[b.i0] - self.days[a.i1]).days
        if self.days[a.i1] < SANCTION_DAY <= self.days[b.i0] and a.key[2] in self.notice:
            return self.continues(a, b, gap, True)
        return self.continues(a, b, gap)

    def chance(self, a: Run, score: float, day: int) -> float:
        """이만큼 이상 잘 맞는 '아무 상관 없는' 새 이름이 하루에 나타날 기대 수. 다른 날의 새 이름들로 잰다."""
        server = a.key[0]
        crowd = self.crowd.get(server, {})
        hits = sum(1 / crowd.get(b.i0, 1) for b in self.arrive[a.key[:2]]
                   if abs(b.i0 - a.i1) > 3 and abs(b.i0 - day) > 3 and (s := self.continues(a, b, 1)) is not None and s <= score)
        return max(hits, 0.5) / max(1, self.last - self.first[server] - 7) * crowd.get(day, 1)

    def after(self, a: Run, shift: int = 0):
        """a가 사라진 바로 다음 스냅샷에 나타난 이름 중 수치가 이어지는 것. shift는 check()의 대조 실험용."""
        c = [(s, b) for b in self.arrive_on[a.key[:2], a.i1 + 1 + shift] if b.key != a.key
             and (s := self.continues(a, b, 1) if shift else self.judge(a, b)) is not None]
        return sorted(c, key=lambda x: x[0])

    def before(self, b: Run, shift: int = 0):
        c = [(s, a) for a in self.leave_on[b.key[:2], b.i0 - 1 - shift] if b.key != a.key
             and (s := self.continues(a, b, 1) if shift else self.judge(a, b)) is not None]
        return sorted(c, key=lambda x: x[0])

    def link(self, a: Run, b: Run, shift: int = 0) -> tuple[str, float]:
        """a -> b 닉변 추정의 신뢰도와 우연 기대 수."""
        nxt, prv = self.after(a, shift), self.before(b, shift)
        p = self.chance(a, next(s for s, x in nxt if x is b), b.i0)
        best = nxt[0][1] is b and prv[0][1] is a
        alone = len(nxt) == 1 and len(prv) == 1
        if alone and p <= P_HIGH:
            return HIGH, p
        if best and p <= P_MID:
            return MID, p
        return LOW, p

    def next_name(self, a: Run, shift: int = 0):
        c = self.after(a, shift)
        return (c[0][1], *self.link(a, c[0][1], shift), len(c)) if c else None

    def prev_name(self, b: Run):
        if b.i0 <= self.first[b.key[0]]:
            return None
        c = self.before(b)
        return (c[0][1], *self.link(c[0][1], b), len(c)) if c else None

    def confirmed(self, run: Run, forward: bool = True):
        """직접 확인한 닉변이면 추정하지 않고 그 이름으로 잇는다."""
        name = (self.sure if forward else self.sure_back).get(run.key[2])
        runs = self.runs.get((*run.key[:2], name), []) if name else []
        c = [r for r in runs if (r.i0 > run.i1 if forward else r.i1 < run.i0)]
        return (c[0] if forward else c[-1], SURE, 0.0, 1) if c else None

    def chain(self, run: Run, by_notice: bool = False):
        """run을 기준으로 앞뒤 이름을 잇는다. 신뢰도 '낮음'은 후보로만 남기고 이어 붙이지 않는다."""
        fwd, back, maybe, cur, seen = [], [], None, run, {id(run)}
        while cur.i1 < self.last:
            n = self.confirmed(cur) or self.next_name(cur)
            if n and n[1] == LOW and by_notice and self.days[cur.i1] < SANCTION_DAY and n[0].key[2] in self.notice:
                n = (n[0], BY_NOTICE, *n[2:])
            if not n or n[1] == LOW or id(n[0]) in seen:
                later = [r for r in self.runs[cur.key] if r.i0 > cur.i1
                         and (r.s0[0] >= cur.s1[0] or cur.key[2] in self.notice)]   # 레벨이 낮아졌으면 새로 만든 캐릭터
                if later:                       # 같은 이름으로 다시 나타남
                    cur = later[0]
                    continue
                maybe = n
                break
            fwd.append((self.days[n[0].i0], cur.key[2], n[0].key[2], n[1], n[2]))
            cur = n[0]
            seen.add(id(cur))
        first = run
        while (p := self.confirmed(first, False) or self.prev_name(first)) and p[1] != LOW and id(p[0]) not in seen:
            back.insert(0, (self.days[first.i0], p[0].key[2], first.key[2], p[1], p[2]))
            first = p[0]
            seen.add(id(first))
        return cur, fwd, back, maybe

    def run_at(self, name: str, day: date):
        i = max(0, bisect_right(self.days, day) - 1)
        c = [r for k in self.names.get(name, []) for r in self.runs[k]]
        c.sort(key=lambda r: (not r.i0 <= i <= r.i1, min(abs(r.i0 - i), abs(r.i1 - i))))
        return c[0] if c else None


def level_cost(lv: int) -> int:
    """lv에서 다음 레벨로 올리는 데 드는 경험의 정수 (1 → 100 합계 23,000개)."""
    return 100 if lv <= 20 else 125 if lv <= 40 else 175 if lv <= 60 else 250 if lv <= 70 else 300 if lv <= 80 else 500


# ---------------------------------------------------------------- 현황
def load_notice() -> dict[str, tuple[int, int]]:
    if not NOTICE.exists():
        return {}
    with NOTICE.open(encoding="utf-8-sig", newline="") as f:
        return {r["이름"]: (int(r["이전레벨"]), int(r["변경레벨"])) for r in csv.DictReader(f)}


def load_confirmed() -> dict[str, str]:
    if not SURE_FILE.exists():
        return {}
    with SURE_FILE.open(encoding="utf-8-sig", newline="") as f:
        return {r["이전이름"]: r["새이름"] for r in csv.DictReader(f)}


def steps(links) -> str:
    return " / ".join(f"{d} {a} → {b} ({c})" for d, a, b, c, _ in links)


def build(h: History) -> list[dict]:
    rows = []
    with WATCH.open(encoding="utf-8-sig", newline="") as f:
        watch = list(csv.DictReader(f))
    for w in watch:
        row = {"번호": w["번호"], "명단 이름": w["이름"], "현재 이름": "", "상태": "", "신뢰도": "", "닉변 이력(추정)": "",
               "이전 이름(추정)": "", "서버": "", "캐릭터": "", "레벨": "", "경험의 정수": "", "마지막 확인": "",
               "공식 공지": w["공지"], "출처": w["출처"], "메모": w["메모"]}
        run = h.run_at(w["추적이름"], date.fromisoformat(w["기준일"])) if w["추적이름"] else None
        if not run:
            row["상태"] = "랭킹에 없음"
            rows.append(row)
            continue
        cur, fwd, back, maybe = h.chain(run, by_notice=w["출처"].startswith("DC"))
        here = cur.i1 == h.last
        row["상태"] = (("닉변 확정" if all(x[3] == SURE for x in fwd) else "닉변 추정") if fwd else "이름 그대로") if here else ("닉변 후 사라짐" if fwd else "랭킹에서 사라짐")
        row["신뢰도"] = next((c for c in (BY_NOTICE, MID, HIGH, SURE) if any(x[3] == c for x in fwd)), "")
        if maybe:
            row["메모"] = f"{row['메모']} 불확실한 후보: {maybe[0].key[2]}".strip()
        if not here:
            note = []
            same = [r for k in h.names[cur.key[2]] if k[0] == cur.key[0] for r in h.runs[k] if r.i0 > cur.i1]
            for r in same:              # 삭제 후 재생성했거나 다른 사람이 그 닉을 가져간 경우
                now = h.chain(r)[0]
                note.append(f"같은 닉의 다른 캐릭터({CHARS[r.key[1]]} Lv{r.s0[0]})가 {h.days[r.i0]} 등장"
                            + (f", 현재 이름 {now.key[2]}(추정)" if now.key[2] != cur.key[2] else "") + ". 다른 사람일 수 있음")
            if any(r.i1 == h.last for r in same):
                row["상태"] = "같은 닉 재등장"
            gone_days = (h.days[h.last] - h.days[cur.i1]).days
            if gone_days > 3 and not any(b.i0 > cur.i1 and b.s0[0] >= cur.s1[0] for b in h.arrive[cur.key[:2]]):
                note.append(f"이후 Lv{cur.s1[0]} 이상으로 새로 나타난 {CHARS[cur.key[1]]}가 없어 캐릭터 삭제로 추정")
            row["메모"] = " / ".join(filter(None, [row["메모"], *note]))
        names = {x[1] for x in fwd} | {x[2] for x in fwd} | {run.key[2]}
        hit = next((h.notice[n] for n in names if n in h.notice), None)
        if hit:
            row["공식 공지"] = f"있음 ({hit[0]} → {hit[1]})" if hit[0] != hit[1] else f"있음 (레벨 {hit[0]} 유지)"
        row.update({"현재 이름": cur.key[2], "닉변 이력(추정)": steps(fwd), "이전 이름(추정)": steps(back), "서버": cur.key[0],
                    "캐릭터": CHARS[cur.key[1]], "레벨": cur.s1[0], "경험의 정수": cur.s1[1], "마지막 확인": str(h.days[cur.i1])})
        rows.append(row)
    return rows


def report(h: History) -> None:
    OUT.mkdir(exist_ok=True)
    rows = build(h)
    safe = lambda v: "'" + v if isinstance(v, str) and v[:1] in "=+-@" and v else v      # 엑셀 수식 방지
    target = OUT / "현황.csv"
    try:
        f = target.open("w", encoding="utf-8-sig", newline="")
    except PermissionError:                                                             # 엑셀로 열어 둔 경우
        target = OUT / f"현황_{datetime.now():%Y%m%d_%H%M%S}.csv"
        f = target.open("w", encoding="utf-8-sig", newline="")
    with f:
        wr = csv.DictWriter(f, rows[0].keys())
        wr.writeheader()
        wr.writerows({k: safe(v) for k, v in r.items()} for r in rows)

    state = OUT / "state.json"
    old = json.loads(state.read_text("utf-8")) if state.exists() else None
    new = {r["번호"]: [r["현재 이름"], r["상태"]] for r in rows}
    changes = []
    if old is not None:
        for r in rows:
            o = old.get(r["번호"])
            if o and o != new[r["번호"]]:
                changes.append(f"[{h.days[h.last]}] #{r['번호']} {r['명단 이름']}: {o[0] or '-'}({o[1]}) → "
                               f"{r['현재 이름'] or '-'}({r['상태']}{', 신뢰도 ' + r['신뢰도'] if r['신뢰도'] else ''})")
        if changes:
            with (OUT / "변경기록.txt").open("a", encoding="utf-8") as f:
                f.write("\n".join(changes) + "\n")
    state.write_text(json.dumps(new, ensure_ascii=False), "utf-8")

    count = defaultdict(int)
    for r in rows:
        count[r["상태"]] += 1
    print(f"기준일 {h.days[h.last]}, 추적 {len(rows)}명: " + ", ".join(f"{k} {v}" for k, v in count.items()))
    for r in rows:
        if r["닉변 이력(추정)"]:
            print(f"  #{r['번호']} {r['닉변 이력(추정)']}")
    print("지난 실행 이후 변경: " + ("\n  ".join(["", *changes]) if changes else "없음"))
    print(f"결과: {target}")


def page(h: History) -> None:
    """page/index.html이 읽는 데이터. 공유용이라 추정은 빼고, 직접 확인한 닉변만 이어 붙인다."""
    with WATCH.open(encoding="utf-8-sig", newline="") as f:
        watch = [w for w in csv.DictReader(f) if w["페이지"] != "제외"]
    people = []
    for no, w in enumerate(watch, 1):
        grp = int(w["페이지"] == "공지")                 # 0 = 기존 명단, 1 = 공지 명단
        rec = {"no": no, "grp": grp, "list": w["이름"], "name": w["이름"], "cc": None, "sv": None, "names": [], "start": None, "rows": {}}
        run = h.run_at(w["추적이름"], date.fromisoformat(w["기준일"])) if w["추적이름"] and w["페이지"] != "이름만" else None
        if run:
            keys = [run.key]
            while (p := h.sure_back.get(keys[0][2])) and (*keys[0][:2], p) in h.runs:
                keys.insert(0, (*keys[0][:2], p))
            while (n := h.sure.get(keys[-1][2])) and (*keys[-1][:2], n) in h.runs:
                keys.append((*keys[-1][:2], n))
            rec.update(name=keys[-1][2], cc=CHARS[run.key[1]], sv=run.key[0], keys=keys)
        people.append(rec)
    want = defaultdict(list)
    for r in people:
        for k in r.get("keys", []):
            want[k].append(r)
    rank = {}
    for i, d in enumerate(h.days):
        doc = json.loads(gzip.decompress((DATA / f"{d}.json.gz").read_bytes()))
        for server, rows in servers_of(doc).items():
            for r in rows:
                for rec in want.get((server, r["CharacterCode"], r["UserId"]), ()):
                    rec["rows"][i] = (r["Level"], r["Essence"])
                    if not rec["names"] or rec["names"][-1][1] != r["UserId"]:
                        rec["names"].append([i, r["UserId"]])
            if i == h.last:
                order = sorted(rows, key=lambda r: (-r["Level"], -r["Essence"]))
                rank.update({(server, r["CharacterCode"], r["UserId"]): n for n, r in enumerate(order, 1)})
    lines = [json.dumps({"days": [str(d) for d in h.days]}, separators=(",", ":"))]
    for r in people:
        rows, keys = r.pop("rows"), r.pop("keys", [])
        if rows:
            a, b = min(rows), max(rows)
            r["start"] = a
            r["lv"] = [rows[i][0] if i in rows else None for i in range(a, b + 1)]
            r["es"] = [rows[i][1] if i in rows else None for i in range(a, b + 1)]
            r["rank"] = rank.get(keys[-1])
        lines.append(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
    out = ROOT / "page" / "data.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text("[\n" + ",\n".join(lines) + "\n]\n", "utf-8", newline="\n")
    print(f"{out} ({out.stat().st_size // 1024}KB, {len(people)}명, 기준일 {h.days[h.last]})")


def find(h: History, name: str) -> None:
    keys = h.names.get(name)
    if not keys:
        return print(f"'{name}'은(는) {h.days[0]} 이후 랭킹에 나온 적이 없습니다.")
    for k in keys:
        r0, r1 = h.runs[k][0], h.runs[k][-1]
        print(f"[{k[0]}] {CHARS[k[1]]} {name}: {h.days[r0.i0]} Lv{r0.s0[0]} ~ {h.days[r1.i1]} Lv{r1.s1[0]} (정수 {r1.s1[1]})"
              + ("" if r1.i1 == h.last else "  *지금은 랭킹에 없음"))
        for title, side, n in (("이전 이름", r0, h.prev_name(r0)), ("다음 이름", r1, h.next_name(r1) if r1.i1 < h.last else None)):
            if s := h.confirmed(side, title == "다음 이름"):
                print(f"   {title}: {s[0].key[2]} (확정)")
            elif n:
                print(f"   {title} 후보: {n[0].key[2]} (신뢰도 {n[1]}, 우연히 맞을 기대값 {n[2]:.3f}, 후보 {n[3]}명)")


def check(h: History) -> None:
    """대조 실험: 실제 다음 날 대신 6~14일 어긋난 날의 새 이름과 맞춰 보면 전부 우연이다. 그 수와 실제 수를 비교한다."""
    shifts = [s for s in range(-15, 15) if abs(s) >= 6]
    real, luck, gone = defaultdict(int), defaultdict(float), 0
    for leaves in h.leave.values():
        for a in leaves:
            if h.runs[a.key][-1] is not a:
                continue
            gone += 1
            if n := h.next_name(a):
                real[n[1]] += 1
            use = [s for s in shifts if h.first[a.key[0]] < a.i1 + 1 + s <= h.last]
            for s in use:
                if n := h.next_name(a, s):
                    luck[n[1]] += 1 / len(use)
    print(f"사라진 이름 {gone}개 (대조 실험 {len(shifts)}회 평균)")
    for t in (HIGH, MID, LOW):
        if real[t]:
            print(f"  신뢰도 {t}: 찾은 수 {real[t]}, 그중 우연으로 볼 수 {luck[t]:.1f} → 실제 닉변일 비율 약 {max(0, 1 - luck[t] / real[t]):.0%}")


def page_hash() -> str:
    return hashlib.sha256(b"".join((ROOT / "page" / n).read_bytes() for n in ("index.html", "data.json"))).hexdigest()


def publish() -> None:
    """page/를 공개 저장소에 올린다. 실패하면 표시를 남기지 않아 다음 차례에 다시 시도한다."""
    if not (SITE / ".git").exists():
        return
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}     # 창을 띄우고 기다리지 않게

    def git(*args: str) -> str:
        r = subprocess.run(["git", "-C", str(SITE), *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=env,
                           encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode:
            raise RuntimeError(f"git {args[0]}: {r.stderr.strip()[-300:]}")
        return r.stdout.strip()

    try:
        git("fetch", "-q", "origin")
        git("reset", "-q", "--hard", "origin/main")
        for n in ("index.html", "data.json"):
            shutil.copyfile(ROOT / "page" / n, SITE / n)
        git("add", "index.html", "data.json")
        if git("status", "--porcelain"):
            git("commit", "-q", "-m", f"랭킹 {max(DATA.glob('*.json.gz')).name[:10]}")
            git("push", "-q", "origin", "HEAD:main")
            print("공개 페이지에 올림")
        else:
            print("공개 페이지는 이미 최신")
        OUT.mkdir(exist_ok=True)
        PUSHED.write_text(page_hash(), "utf-8")
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(f"[올리기 실패] {e} - 다음 차례에 다시 시도합니다.")


def done_today() -> bool:
    """오늘 랭킹을 이미 받아 페이지까지 올렸는지. 30분마다 도는 예약 실행이 여기서 바로 끝난다."""
    got, made = DATA / f"{date.today()}.json.gz", ROOT / "page" / "data.json"
    if not (got.exists() and made.exists() and made.stat().st_mtime >= got.stat().st_mtime):
        return False
    return not (SITE / ".git").exists() or (PUSHED.exists() and PUSHED.read_text("utf-8") == page_hash())


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "update"
    if cmd == "auto" and done_today():
        return
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    else:                                               # pythonw로 예약 실행될 때
        OUT.mkdir(exist_ok=True)
        sys.stdout = sys.stderr = (OUT / "마지막실행.log").open("w", encoding="utf-8", buffering=1)
    if cmd in ("update", "auto"):
        added = []
        try:
            added = update("--show" in sys.argv)
        except (OSError, ValueError) as e:
            print(f"[다운로드 오류] {e} - 받아 둔 데이터로 계산합니다.")
        if cmd == "auto" and not added and not (DATA / f"{date.today()}.json.gz").exists():
            print(f"{datetime.now():%H:%M} 오늘 랭킹이 아직 올라오지 않음. 다음 차례에 다시 확인합니다.")
            return
        h = History()
        report(h)
        page(h)
        publish()
    elif cmd == "report":
        report(History())
    elif cmd == "find" and len(sys.argv) > 2:
        find(History(), sys.argv[2])
    elif cmd == "page":
        page(History())
    elif cmd == "check":
        check(History())
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

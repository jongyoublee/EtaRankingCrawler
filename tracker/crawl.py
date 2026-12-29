"""넥슨 홈페이지의 에타 랭킹을 직접 읽어 온다. 로그인은 필요 없다.

  .venv\\Scripts\\python crawl.py 저장할파일.json 2026-12-29 [--show]

보통은 tracker.py가 GitHub에서 오늘 랭킹을 찾지 못했을 때 부른다. 하루치는 약 35페이지다.
헤드리스는 넥슨이 막아서(403) 일반 Chrome을 쓰고, tracker.py가 보이지 않는 데스크톱에서 실행한다(hidden.py).
진행 기록은 저장할파일.log에 남는다. 보안 검사가 뜨면 우회하지 않고 멈춘다. --show로 창을 띄우면 사람이 직접 통과할 때까지 기다린다.

끝낼 때의 코드: 0 저장함, 2 아직 오늘 랭킹으로 바뀌지 않음, 3 보안 검사나 접속 거부, 4 인터넷이 끊김, 1 그 밖의 실패
"""
import json, sys, time
from collections import defaultdict
from datetime import date
from pathlib import Path

from playwright.sync_api import Error, TimeoutError, sync_playwright

URL = "https://tales.nexon.com/Community/Ranking/EtaRank?sc={}&cc=99&pagesize={}&page={}"
SERVERS = {"하이아칸": 7, "네냐플": 16}
SIZE, MAX_PAGES, GAP = 255, 60, 1.5      # GAP: 페이지 사이에 쉬는 시간(초)
OFFLINE = ("ERR_INTERNET_DISCONNECTED", "ERR_NAME_NOT_RESOLVED", "ERR_NETWORK_CHANGED", "ERR_ADDRESS_UNREACHABLE")
READY = ".rank_wrap .rank_table.eta tbody tr"
READ = """() => ({
  update: document.querySelector('.rank_wrap dl.dl_update dd')?.textContent?.trim() ?? '',
  empty: !!document.querySelector('.rank_table.eta td.col_noresult'),
  rows: [...document.querySelectorAll('.rank_wrap .rank_table.eta tbody tr')].filter(r => !r.querySelector('td.col_noresult')).map(r => {
    const t = s => (r.querySelector(s)?.textContent ?? '').replace(/,/g, '').trim();
    return [r.querySelector('.col_char img')?.getAttribute('src')?.match(/char_t(\\d+)/)?.[1] ?? '', t('.col_char .nickname'), t('.col_level'), t('.col_point')];
  }),
})"""


class Blocked(Exception): ...
class NotYet(Exception): ...


def read(page, sc: int, no: int, show: bool) -> dict:
    r = page.goto(URL.format(sc, SIZE, no), wait_until="domcontentloaded", timeout=30_000)
    try:
        page.wait_for_selector(READY, state="attached", timeout=180_000 if show else 15_000)
    except TimeoutError:
        raise Blocked(f"랭킹 표가 나오지 않음 (응답 {r.status if r else '?'}, 제목 '{page.title()[:40]}')")
    return page.evaluate(READ)


def crawl(page, want: str, show: bool) -> dict:
    stamp, servers = None, {}
    for name, sc in SERVERS.items():
        got: dict[tuple[int, str], tuple[int, int]] = {}
        for no in range(1, MAX_PAGES + 1):
            if stamp:
                time.sleep(GAP)
            d = read(page, sc, no, show)
            if stamp is None:
                stamp = d["update"]
                print(f"홈페이지 갱신 시각 {stamp}")
                if stamp[:10] != want:
                    raise NotYet(stamp)
            if d["update"] != stamp:
                raise RuntimeError(f"읽는 도중 랭킹이 바뀜 ({stamp} → {d['update']})")
            for code, user, level, essence in d["rows"]:
                got.setdefault((int(code), user), (int(level), int(essence)))      # 숫자가 아니면 여기서 멈춘다
            print(f"{name} {no}쪽 {len(d['rows'])}명, 누적 {len(got)}명", flush=True)
            if len(d["rows"]) < SIZE:
                break
        else:
            raise RuntimeError(f"{name}: {MAX_PAGES}쪽을 넘김")
        by_char = defaultdict(list)
        for (code, user), (level, essence) in got.items():
            by_char[code].append({"CharacterCode": code, "Rank": len(by_char[code]) + 1, "UserId": user, "Level": level, "Essence": essence})
        servers[name] = [r for code in sorted(by_char) for r in by_char[code]]
    return {"CollectDate": str(date.today()), "LastUpdate": stamp, "Servers": servers}


def main() -> int:
    out, want, show = Path(sys.argv[1]), sys.argv[2], "--show" in sys.argv
    sys.stdout = sys.stderr = out.with_suffix(".log").open("w", encoding="utf-8", buffering=1)
    with sync_playwright() as p:
        ctx = None
        for channel in ("chrome", "msedge"):
            try:
                ctx = p.chromium.launch_persistent_context(
                    str(Path(__file__).resolve().parent / ".profile"), channel=channel, headless=False,
                    viewport={"width": 1100, "height": 800})
                break
            except Error as e:
                print(f"{channel} 실행 실패: {str(e).splitlines()[0]}")
        if not ctx:
            return 1
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
            doc = crawl(page, want, show)
        except NotYet:
            return 2
        except Blocked as e:
            print(f"[막힘] {e}")
            return 3
        except (Error, RuntimeError, ValueError) as e:
            print(f"[실패] {str(e).splitlines()[0]}")
            return 4 if any(x in str(e) for x in OFFLINE) else 1
        finally:
            ctx.close()
    out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print("저장", {k: len(v) for k, v in doc["Servers"].items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())

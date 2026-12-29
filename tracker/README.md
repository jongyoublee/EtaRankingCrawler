# 닉네임 추적기

에타 랭킹의 날짜별 기록을 비교해 `watchlist.csv`에 있는 캐릭터의 닉네임 변경을 추정하고, 레벨과 정수 변화를 [공유용 페이지](https://jongyoublee.github.io/eta-tracker/)에 올립니다.
평소에는 GitHub에 올라온 랭킹을 받고, 오늘 것이 없으면 넥슨 홈페이지에서 직접 읽습니다.
Python 3.10 이상이 필요합니다.

## 사용법

| 하고 싶은 것 | 방법 |
|---|---|
| 지금 갱신 | `run.bat` 더블클릭 (또는 `python tracker.py update`) |
| 매일 자동 갱신 | `powershell -ExecutionPolicy Bypass -File schedule.ps1` (해제는 뒤에 `-Remove`)<br>08:40부터 30분마다 확인하고, 오늘 랭킹을 받으면 그날은 더 받지 않음 |
| 아무 닉네임이나 조회 | `python tracker.py find 닉네임` |
| 판정 정확도 점검 | `python tracker.py check` |
| 대상 추가 | `watchlist.csv`에 한 줄 추가 |
| 직접 확인한 닉변 기록 | `confirmed.csv`에 한 줄 추가 (이후 "확정"으로 표시) |

결과는 `out/`에 생깁니다.
- `현황.csv`: 대상별 현재 이름, 상태, 신뢰도, 레벨
- `변경기록.txt`: 이름이나 상태가 바뀐 날의 기록
- `마지막실행.log`: 자동 실행의 마지막 기록

## 공유용 페이지

주소: https://jongyoublee.github.io/eta-tracker/ (저장소 `jongyoublee/eta-tracker`)

- 새 랭킹을 받을 때마다 `page/data.json`을 다시 만들어 `page/index.html`과 함께 자동으로 올립니다. 실패하면 다음 차례에 다시 시도합니다.
- `site/`는 그 저장소의 사본이며 올릴 때마다 덮어씁니다. 화면은 `page/index.html`에서 고칩니다. `site/`가 없으면 올리지 않습니다.
- 다른 PC에서는 `git clone https://github.com/jongyoublee/eta-tracker site`로 다시 연결합니다.
- 추정 닉변은 넣지 않고 `confirmed.csv`에 있는 것만 이전 기록과 잇습니다.
- 명단은 둘로 나뉩니다. `watchlist.csv`의 `페이지` 열이 `공지`면 '공지 명단', 비어 있으면 '기존 명단'입니다. `제외`면 싣지 않고, `이름만`이면 기록 없이 이름만 싣습니다.

## 데이터

[아카이브](https://github.com/jongyoublee/TalesWeaver_Eta_Archive)(2026-04-14부터), 원본 아카이브, TWHomeDB, 이 PC에서 크롤러가 긁은 결과를 합쳐 `data/`에 쌓습니다.
인원이 갑자기 줄어든 불완전한 데이터는 저장하지 않습니다.

### 넥슨에서 직접 읽기

- GitHub에 오늘 랭킹이 없으면 이 repo의 크롤러 앱을 `--run`으로 실행합니다. "작업 실행" 버튼을 누른 것과 같고, 끝나면 스스로 닫힙니다.
- 먼저 `dotnet build EtaRankingCrawler_Public.csproj -c Release`로 빌드해 두어야 합니다.
- 넥슨이 헤드리스 브라우저와 단순 요청을 막기 때문에(403) 일반 Chromium을 씁니다. 앱과 Chromium 창은 보이지 않는 데스크톱에서 열려 화면에 뜨지 않습니다(`hidden.py`).
- 하루 3번까지만 시도하고, 실패하면 3시간 쉽니다. 알림은 없으니 페이지 날짜가 멈추면 `%LOCALAPPDATA%\EtaRankingCrawler\last_run.log`를 확인하세요.
- 홈페이지에는 그날 랭킹만 있습니다. PC를 하루 종일 켜지 않은 날은 다른 곳에 올라온 데이터가 없으면 기록이 빕니다.

## 판정 방법과 한계

랭킹에는 고유 ID가 없으므로 **결과는 확정이 아니라 추정**입니다.
한 이름이 사라진 바로 다음 랭킹에, 같은 서버와 캐릭터에서 레벨과 경험의 정수가 이어지는 새 이름이 나타나면 닉변으로 봅니다.

| 신뢰도 | 뜻 | 대조 실험에서 실제 닉변일 비율 |
|---|---|---|
| 확정 | 넥슨 캐릭터명 변경 조회로 직접 확인해 `confirmed.csv`에 적은 것 | - |
| 높음 | 후보가 하나뿐이고 우연일 가능성이 매우 낮음 | 약 96% |
| 중간 | 가장 잘 맞는 후보지만 우연일 수 있음 | 약 69% |
| 공지 대조 | 수치만으로는 약하지만 새 이름이 공식 제재 공지에 있음 | 측정하지 않음 |

- 확정하려면 넥슨 홈페이지의 [캐릭터명 변경 조회](https://tales.nexon.com/Customer/CharacterNameHistory)에서 **현재 이름**으로 확인하세요(로그인 필요, 최근 1년).
- 랭킹에서 사라졌다고 해서 모두 닉변은 아닙니다. 캐릭터를 삭제했거나, 이름이 그대로인데 랭킹에만 안 나오기도 합니다.
- 사라진 닉이 랭킹에 다시 나타나면 상태가 `같은 닉 재등장`으로 바뀌고 `변경기록.txt`에 남습니다. 삭제 후 재생성인지 다른 사람이 그 닉을 가져간 것인지는 구분할 수 없습니다.
- `watchlist.csv`에 있다는 것은 추적 대상이라는 뜻일 뿐입니다. 공식 제재 여부는 `현황.csv`의 `공식 공지` 열로 구분하세요.
- `notice_150704.csv`는 [공지 150704](https://tales.nexon.com/News/Notice/150704)의 가려진 이름을 12/23, 12/24 랭킹의 레벨과 정수로 맞춰 본 것입니다.

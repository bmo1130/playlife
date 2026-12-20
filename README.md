# PlayLife v0.20

ChatGPT가 GM으로 진행하는 한국어 자유형 장기 시뮬레이션이다. 플레이어는 자연어로 말한다. GM은 인물과 사건을 만들고 Python이 수치와 소유권, 시간, 기억을 SQLite에 기록한다. Python 3.10 이상과 표준 라이브러리만 필요하다. 외부 API나 상주 서버는 쓰지 않는다.

## 채팅에서 시작하기

코드 실행과 파일 사용이 가능한 대화에 `playlife.py`, `core.py`, `worlds.py`, `economy.py`, `memory.py`, `rules.json`, [GUIDE.md](GUIDE.md), [HANDOFF.md](HANDOFF.md), README.md를 함께 제공한다. 다음처럼 요청하면 된다.

> GUIDE.md를 따라 새 캠페인을 시작해 줘. 이상현의 지구 생활과 입장 후보부터 보여 줘. 기록과 계산은 네가 처리해 줘.

진행 중에는 원하는 행동을 그대로 말한다. 새 대화로 옮기거나 실행 환경이 초기화되기 전에 인계 ZIP을 요청해 보관한다. 채팅만으로 실행 환경의 파일이 영구 보관되지는 않는다.

## GM과 개발자용 실행

```sh
python -X utf8 playlife.py new
python -X utf8 playlife.py candidates
python -X utf8 playlife.py actions
python -X utf8 playlife.py status
python -X utf8 playlife.py verify
```

기본 경로는 코드 옆 `saves/main.db`다. 다른 경로는 `python playlife.py --db saves/second.db new`처럼 지정한다. 기존 파일은 덮어쓰지 않는다. v0.20은 독립 형식이다. 구버전 캠페인은 해당 버전 코드와 함께 보관하고 새 DB로 시작한다.

Python 호출 예시는 [진행 지침](GUIDE.md)에 있다. CLI는 `apply 요청.json` 또는 `조회명 인수.json`을 받는다. 요청 파일은 UTF-8이며 campaign, run, version, request_id, steps를 포함한다. GM 전용 조회에는 --gm을 붙인다.

[인계와 복구](HANDOFF.md) · [설계와 수치](DESIGN.md) · [검증](VERIFY.md) · [변경 이력](CHANGELOG.md)

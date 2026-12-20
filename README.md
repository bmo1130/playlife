# PlayLife

한국어 채팅으로 이상현의 평행세계 유희를 진행하는 개인용 서사 시뮬레이터다. Python이 재화·상태·저장을 검증하고 모델이 장면과 인물의 판단을 담당한다. 최신 수정 및 회귀 테스트 결과는 [검수 보고](AUDIT.md)에 있다.

## 최초 플레이

Codex에서 이 프로젝트를 열고 아래 문장을 입력한다.

> PlayLife 새 캠페인을 시작해줘. README와 GUIDE를 읽고 첫 지구 장면에서 다음 행동을 기다려줘.

진행자가 [GUIDE.md](GUIDE.md)를 읽고 실제 캠페인 파일을 생성한다. 첫 장면은 지구의 대피소다. 안전한 무료 과제로 P를 모으거나 후보 세계를 확인하고 입장할 수 있다. 일반 대화, 이동, 장면 판정은 한국어로 입력한다.

기존 캠페인 복원은 다음 문구를 사용한다.

> PlayLife GUIDE를 읽고 기존 캠페인을 검증해 마지막 확정 장면에서 복원해줘. 미처리 요청이 있으면 영수증을 확인해줘.

새 플레이 창이 프로젝트에 접근할 수 없는 경우 최신 ZIP을 전달한다. 진행자는 그 안의 DB와 호환 코드를 확인하고 새 경로에 복원한다. 창을 닫기 전 저장을 요청하면 미저장 약속과 관계 변화를 병합할 수 있다. 도구가 없는 창은 변경 보류 후 검증 가능한 환경에서 처리한다.

## 프로젝트 파일

|파일|역할|
|---|---|
|[GUIDE.md](GUIDE.md)|진행자가 매 플레이 창에서 읽는 최소 지침 및 요청 예시|
|[playlife.py](playlife.py)|Python 표준 라이브러리 실행 엔진|
|[rules.json](rules.json)|경제·성장·추첨·슬롯·인계 설정|
|[catalog.json](catalog.json)|지구와 독창적인 후보 세계 9개, 인물, 능력, 목표, 물품 정의|
|[DESIGN.md](DESIGN.md), [HANDOFF.md](HANDOFF.md)|1단계 설계와 근거|
|[PHASE1.md](PHASE1.md), [probe.py](probe.py)|1단계 실험 보고와 코드|
|[test_playlife.py](test_playlife.py), [VERIFY.md](VERIFY.md)|통합 테스트와 번호별 검증 범위|
|[PlayLife_Codex_Master.md](PlayLife_Codex_Master.md)|26개 확정 게임 디자인과 원문|

## 실행과 데이터 위치

Python 3.10 이상과 SQLite가 필요하다. 추가 패키지나 서버는 필요 없다. 이 PC의 기본 python 명령은 설치된 Python에 연결되지 않았으므로 Codex 내장 Python 3.12를 사용했다.

```powershell
$python="$HOME\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
& $python -X utf8 playlife.py --help
& $python -X utf8 playlife.py actions
```

다른 PC에서는 위 명령의 `& $python`을 `python`으로 대체하면 된다. 아래 표에서 playlife 명령은 `& $python -X utf8 playlife.py`를 뜻한다. 진행자가 실행하며 사용자는 채팅에서 행동을 입력한다.

|명령 인자|동작|
|---|---|
|`new`|기본 실제 캠페인 `saves/main.db` 최초 생성|
|`--db examples/demo.db example`|별도 예시 캠페인 생성|
|`verify`, `handoff`|무결성 확인 및 현재 장면|
|`handoff --page 1 --version 12`|버전 12의 다음 페이지|
|`candidates`, `goals`, `status`, `history`|후보·목표·본인 상태·슬롯|
|`recall R1:E3.1`|활성 회차의 공개 사건 조회|
|`visits --offset 0`, `memory R1:E3.1`|폐기 방문 목록과 이상현의 공개 경험 기억 조회|
|`timeline --limit 10`|최근 공개 사건, next_before와 next_id로 이전 페이지 조회|
|`person R1:N1 --offset 0`|현 회차 인물 공개 지식 및 관계|
|`entry_quote --file quote.json`|배경과 제약 사전 견적|
|`transfer_quote --file quote.json`|물품 반출 비용·휴면 효과 사전 견적|
|`discard_quote R1`|폐기 전 손실·보존 안내 및 확인값|
|`apply --file request.json`|구조화된 변경 요청 실행|
|`receipt r13`|변경 요청 영수증 조회|
|`latest`|마지막 커밋된 변경의 ID·종류·결과 확인|
|`backup exports/backup.db`|검증된 SQLite 사본|
|`export exports/playlife.zip`|ZIP 전달본과 SHA-256 목록 생성|
|`--db saves/restored.db import exports/playlife.zip`|새 경로로 ZIP 검증 복원|
|`--db saves/restored.db restore saves/main.db.backup0`|순환 백업을 새 경로로 복원|

테스트는 시스템 임시 폴더에서만 캠페인을 생성한다. 기본 실제 캠페인과 예시 캠페인의 저장 위치가 다르다. 이 단계에서는 실제 플레이 데이터가 생성되지 않았다.

## 장기 저장과 복구

캠페인 DB가 단일 원본이다. 현재 활성 회차 및 계정 데이터는 구조화된 JSON 행, 보상 키·사건·영수증·후보 이력·물품 이동·폐기 회차는 SQLite 테이블로 분리한다. 읽는 사람은 handoff를 재생성한다.

- 변경 전에 버전·캠페인·활성 회차를 확인한다. 동일 ID와 동일 본문은 최초 결과를 반환한다. 같은 ID의 다른 내용, 오래된 신규 요청, 중복 보상과 음수 잔액을 거절한다.
- 요청별 SQLite 트랜잭션은 잔액·물품·시간·추첨 결과·영수증을 함께 커밋한다. 요청 처리 전 3개 순환 백업 슬롯에 직전 검증 사본을 남긴다.
- 손상된 DB는 원본을 그대로 보존한다. 가장 최근 순환 백업 또는 ZIP을 사용해 별도 경로에서 복원하고 verify 결과의 버전·마지막 장면을 비교한다. 복원 사본에서 사라진 이후 사건은 사용자에게 알리고, 사용자가 확인한 데이터로 플레이 경로를 바꾼다.
- 내보낸 ZIP은 전체 DB, 공개 인계, 코드와 설정, 지침, 해시 목록을 포함한다. 공유 범위에 주의한다. import는 기존 DB 덮어쓰기를 거절하며 별도 사본으로 연다. 동일 캠페인의 두 복제본에서 동시에 플레이하지 않는다. 분기본은 자동 병합되지 않는다.

## 설정 변경

가격·보상·확률·제약 보너스 등은 rules.json에서 정의한다. 성장 공식은 코드가 지원하는 명세 문자열로 검증한다. 수식을 임의 Python 코드로 평가하지 않는다. 규칙 버전을 올리고 테스트를 재실행한 후 새 캠페인에 적용한다. 기존 DB에는 시작 시 설정 사본이 들어 있다.

catalog.json에서 위험도, 법칙, 초기 배경, 지식, 조건, 지불키를 확인할 수 있다. 기존 캠페인에서 새로운 세계는 extend, 새로운 사건은 register_objective, 현지 능력은 register_ability로 등록할 수 있다. 진행자는 등록 전에 독창성·실질적 새 사건 여부·원인·선행 조건·위험도를 검수한다. 숨겨진 원인은 결과 전에 등록하고 discover로 근거가 확인된 경우 공개한다. 기존 보상 키는 동일하게 유지한다.

## 테스트와 변경 이력

```powershell
& $python -X utf8 -m unittest -v test_playlife
& $python -X utf8 probe.py
```

- 1단계 · 확정 결정 추적, 밸런스·저장 설계와 임시 실행 실험 완료.
- 2단계 · SQLite 실행 엔진, 후보 및 세계 설정, 한국어 진행 지침, 15개 통합 테스트, ZIP 이관 및 로컬 재시작 검증 완료. 모델의 자연어 판단 영역과 환경별 검증 범위는 VERIFY.md를 참조한다.
- 3단계 · 독립 검수 및 후속 수정 완료. 회귀 테스트 17개를 추가해 전체 32개가 통과했다. 새 대화에서는 최신 GUIDE.md의 장면 근거, 약속, 소환 규칙을 사용한다.

기존 저장 형식 1의 공용 목표와 현지 기술은 등록 사건을 기준으로 읽을 때 회차별로 분리한다. 다음 정상 변경 시 직전 사본을 백업하고 분리된 내용을 저장한다. 정산 기록 또는 발급 번호가 일치하지 않으면 검증된 이전 사본을 사용한다. 과거에 이미 지급된 보상을 소급 차감하지 않는다.

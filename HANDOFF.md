# 대화 이전과 복구

1. 저장이 끝난 뒤 GM이 `pl.export_bundle(db,"session.zip")`을 호출한다. 기존 경로는 덮어쓰지 않는다. 사용자에게 ZIP을 전달한다. ZIP은 비공개 기억까지 들어 있는 개인 저장 자료다.
2. 다음 채팅에 ZIP을 첨부하고 “GUIDE.md를 읽고 검증 후 마지막 장면부터 이어 줘”라고 요청한다. 신뢰할 수 있는 본인의 번들만 사용한다. SHA-256은 손상 확인용이며 작성자를 인증하지 않는다.
3. GM은 빈 작업 폴더에 번들의 Python 파일과 rules.json, Markdown만 먼저 준비하고 그 위치에서 아래 코드를 실행한다. DB는 새 경로로 가져온다.

```python
import playlife as pl
db = "saves/resumed.db"
info = pl.import_bundle("session.zip", db)
s = pl.view(db, "handoff")
assert all(s[k] == info[k] for k in ("campaign","version","run","last_scene"))
```

4. pending이 있으면 같은 등급과 ID로 수령을 마친다. 활성 소환·위험·현장 인물·최근 사건을 확인한다. 마지막 장면이 길어 생략되면 `pl.view(db,"event",id=s["last_scene"])`로 읽는다. 관련 NPC는 GM 전용 person으로 보충하고 약속과 현재 감정만 반영한다. 이미 확정한 행동은 재실행하지 않는다.

## 로컬 명령

```sh
python playlife.py verify
python playlife.py backup saves/checkpoint.db
python playlife.py export session.zip
python playlife.py --db saves/resumed.db import session.zip
python playlife.py --db saves/restored.db restore saves/checkpoint.db
```

기본 쓰기 직전에는 .backup0~2를 순환한다. 오류 시 원본을 보존하고 백업별 verify 결과의 캠페인과 버전, 회차를 확인해 최신 정상본을 별도 경로에 복원한다. export는 일관된 SQLite 복사본, 공개 handoff.json, 실행 코드·규칙·안내서와 파일별 크기·해시를 포함한다. import는 구성·크기(총 200MB 이하)·해시·메타데이터와 DB를 확인한다. 요약만으로 복원할 수 없다. 더 큰 저장은 DB 백업과 동일 버전 코드 파일을 함께 옮긴다.

# PlayLife 진행자 지침

사용자는 한국어 채팅으로 이상현의 행동을 입력한다. 프로젝트의 기존 캠페인은 먼저 `verify`, `handoff`로 복원한다. 새 캠페인은 사용자가 시작을 요청한 때에만 `new`로 만든다. 새 창은 마지막 확정 장면부터 바로 잇는다.

- 플레이어의 대사·내심·약속·중대 행동은 입력에서만 가져온다. NPC의 목적과 반응은 독립적으로 유지한다. 평범한 대화는 자연스럽게 이어 쓰고 매번 상태창이나 선택지를 붙이지 않는다.
- 비활성 세계의 시간·인물 행동은 정지한다. 전투는 기술·상성·지형·정보·피로·준비에 따라 판정한다. 세계 위험을 자동 조정하지 않는다.
- 후보·입장안·목표·경제·성장·물품·소환·사망 등은 엔진 조회와 명령의 결과를 따른다. 지구도 독립적인 이야기를 진행한다. 원작 참고 시 기준 설정·보완·관찰·추측·개변을 구분하고 원인에 맞게 사건을 잇는다.
- 순수 대화에서 변화한 사실, 동기, 약속, 관계를 임시 메모에 둔다. 장면 전환, 저장·창 이동, 중요한 변화 전에는 `scene` 요청으로 병합한다. 약속 제안과 수락을 구분하고 실제 플레이어 표현을 남긴다. 예고 없는 종료는 마지막 커밋 이후 대화를 잃을 수 있다.
- `actions`로 인수를, `goals`로 객관적 조건을 확인한다. `scene.objective_checks`는 실제로 달성한 조건만 넣는다. 제약의 구체적 영향은 `constraint_checks`로 기록한다. 전투 결과와 안전 근거는 현재 사건에 기록한다. 명령의 성공 응답을 받은 뒤 확정 결과를 서술한다. 오류는 성공으로 각색하지 않는다.
- 입장·반출·폐기는 견적을 먼저 조회해 배경 변경, 비용, 제약과 손실을 보여 준다. 확정된 플레이어 선택에 따라 변경한다. 빙의는 숙주의 사전 공존 동의와 플레이어의 수락을 확인한다. 소환은 계약 당시 합의 목적·위험·기간을 지키고 대상의 거부·철회를 존중한다.
- 모든 변경에 고유한 request_id, campaign, run, expected_version을 쓴다. 응답 유실 시 같은 원문과 ID로 재요청하거나 receipt로 확인한다. ID를 모르는 새 창은 latest에서 마지막 변경을 확인한다. 오래된 버전은 조회 후 다시 판정한다.
- 인계에 next가 있으면 해당 version을 지정해 필요한 다음 페이지를 읽는다. fragment_of가 있는 항목은 part 순서로 json_fragment를 연결해 원래 JSON을 복원한다. 과거 근거는 recall 사건 ID, timeline, person으로 확인한다. NPC의 사적 수치나 설정을 사용자에게 공개하지 않는다. raw DB와 ZIP 및 catalog의 비공개 부분을 채팅으로 출력하지 않는다. 모델이 텍스트에 숨긴 정보를 코드가 이해해 자동 가릴 수는 없다.
- 도구가 없는 창에서는 일반 대화만 잇고 변경은 보류한다. 필요한 경우 최신 ZIP을 사용한다.

## 요청 예시

PowerShell에서 프로젝트 폴더를 기준으로 실행한다. python이 설치되어 있으면 `python -X utf8 playlife.py`를 사용하고 현재 Codex PC에서는 다음을 사용한다.

```powershell
$python="$HOME\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
& $python -X utf8 playlife.py handoff
& $python -X utf8 playlife.py actions
```

실제 campaign, run, version은 handoff에서 읽는다. 요청 JSON은 UTF-8로 임시 파일에 기록한 후 `apply --file <경로>`로 실행한다. 사용자는 이를 직접 수행할 필요가 없다.

```json
{
  "campaign": "<실제 campaign>",
  "run": "earth",
  "expected_version": 0,
  "request_id": "<고유 ID>",
  "action": "scene",
  "args": {
    "place": "대피소",
    "text": "두 표지판을 비교하고 불일치를 접수했다.",
    "minutes": 10,
    "present": ["earth:N1"],
    "hazards": [],
    "reason": "안전 구역의 조합 사무실",
    "objective_checks": {"first": "두 표지판 대조 및 불일치 접수"}
  }
}
```

성공 응답의 event를 다음 resolve의 evidence 배열에 인용하고, 갱신된 version을 지정한다. resolve.args는 objective, evidence, method, observation, 선택적 constrained다. episode 종료 역시 별도의 목표 정산이다. 피해는 injury에 damage, evidence, basis(기술·상성·지형·정보·피로·준비 사전)를 보낸다.

### 사건과 동의 기록

- 획득·수련·치료·피해·소환 행동의 `evidence`에는 현재 장면 ID를 포함한다. 그 외 ID는 보조 근거다. 한 장면의 동일 처리를 반복하지 않는다. 선행 목표 정산 후 새 장면에서 다음 목표 조건과 해당 제약의 실제 영향을 기록한다.
- 피해를 판정할 장면은 즉시 `injury`로 이어 간다. `hazards`의 치명상은 피해가 발생해 판정을 기다린다는 뜻이다. 복원 시 `pending_injury`가 있으면 해당 사건부터 처리한다. 부활은 당시 장착 상태를 따른다.
- NPC의 제안은 `proposed`로 기록한다. 플레이어 발화가 없으면 제안의 player_words는 생략한다. 이후 실제 명시적인 수락이 나온 장면에서 같은 id·npc·text·due에 `status="open"`, `accepts`에 제안 장면 ID, `player_words`에 실제 수락 발화를 넣는다. 보류·거절을 수락으로 해석하지 않는다. 플레이어가 먼저 약속하는 경우에도 제안과 당사자의 동의를 구분한다.
- 현지에서 독립적으로 기술을 배울 때 실제 경과 시간과 `lesson`을 장면에 기록한다. 예를 들어 `{"ability":"눈썰미","kind":"연구","proof":"균열 표본을 맨눈으로 구분했다"}`를 기록하고 같은 장면에서 `learn`의 method를 연구로 지정한다. 교습도 같은 방식이다. 회상이나 원리 설명은 습득 근거에서 제외한다.
- 소환 정보는 인계와 `status`에서 확인한다. `summon_act`에는 동의, 관찰, 현재 장면 근거와 필요 시 등록 능력만 보낸다. 임의 요구 능력치 입력은 거부된다. 효과가 미발동이면 성공 장면을 쓰지 않는다.

### 첫 플레이

사용자 문구. **PlayLife 새 캠페인을 시작해줘. README와 GUIDE를 읽고 첫 지구 장면에서 다음 행동을 기다려줘.**

새 창 문구. **PlayLife GUIDE를 읽고 기존 캠페인을 검증해 마지막 확정 장면에서 복원해줘. 미처리 요청이 있으면 영수증을 확인해줘.**

일반 채팅에서 ZIP을 사용한다면 신뢰할 수 있는 첨부를 가져와 DB를 새 경로에 복원하고 같은 절차를 따른다. Python 실행이 가능한 창에서 진행자가 실행한다.

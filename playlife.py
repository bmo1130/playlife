"""PlayLife 저장 및 상태 전이. Python 3.10+, 표준 라이브러리."""
import argparse
from copy import deepcopy
import hashlib
import inspect
import json
import math
import os
import random
import sqlite3
import sys
import tempfile
import uuid
import unicodedata
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCHEMA = 1
TIERS = ("기초", "희귀", "전설")
SAFETY = ("교전", "추격", "재난", "구속", "치명상")


class Rejected(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Rejected(message)


def integer(value, minimum=0, maximum=None):
    require(type(value) is int and value >= minimum and
            (maximum is None or value <= maximum), "정수 범위 오류")
    return value


def words(value, limit=1000):
    require(isinstance(value, str) and value.strip() and len(value) <= limit, "문자열 범위 오류")
    return value


def identity(value):
    text = unicodedata.normalize("NFKC", words(value)).casefold()
    key = "".join(ch for ch in text if not ch.isspace() and unicodedata.category(ch) != "Cf")
    require(key, "빈 식별자")
    return key


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def byte_size(value):
    return len(encode(value).encode("utf-8"))


def work_registry():
    def unique_fields(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "작품 ID 또는 필드 중복")
        return result

    works = json.loads((ROOT / "works.json").read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    require(isinstance(works, dict) and works, "작품 목록 오류")
    titles = set()
    for wid, work in works.items():
        require(isinstance(work, dict) and wid.isascii() and wid.isalnum() and wid != "earth", "작품 ID 오류")
        for field in ("title", "medium", "creator", "genre", "risk", "system", "canon",
                      "place", "role", "first", "ending", "cause", "clue"):
            words(work.get(field), 300)
        title = identity(work["title"])
        require(title not in titles, "작품 중복")
        titles.add(title)
        require(isinstance(work.get("laws"), list) and "물리" in work["laws"]
                and set(work["laws"]) <= {"물리","공간","마력"}, "작품 법칙 오류")
    return works


def work_world(wid, work, earth):
    """원작 공개 정보와 별개로 진행용 조연과 지역 사건을 구성한다."""
    source = {k: work[k] for k in ("title", "medium", "creator", "system", "canon")}
    backgrounds = deepcopy(earth["backgrounds"])
    for plan in backgrounds:
        if plan["type"] == "현지 편입":
            plan["job"] = work["role"]
    return {
        "version": 1, "lineage": wid, "source": source, "name": work["title"],
        "genre": work["genre"], "risk": work["risk"], "laws": work["laws"],
        "place": work["place"], "prep": work["first"], "entry": "안전한 지구, 빈 슬롯",
        "host_contract": earth["host_contract"], "backgrounds": backgrounds,
        "npc": {"name": work["role"], "role": "현지 협력자", "motive": work["first"],
                "known": work["place"] + "의 현장 사정을 안다.",
                "private_stats": {"체력": 6, "기민": 6, "집중": 7}, "hp": 34},
        "training": ["매듭술", "균형 감각"],
        "objectives": {
            "first": {"title": work["first"], "condition": work["first"], "points": "milestone",
                      "xp": 50, "prereq": [], "grant": ["균형 감각"]},
            "second": {"title": work["ending"], "condition": work["ending"], "points": "ending",
                       "xp": 100, "prereq": ["first"], "ending": True, "grant": []}},
        "hidden": {"cause": work["cause"], "clue": work["clue"], "trigger": "현장 조사"},
        "resources": ["물"], "forbidden_items": [], "threat": "원작 기준 고정"
    }


def load_settings():
    rules, catalog = read_json(ROOT / "rules.json"), read_json(ROOT / "catalog.json")
    validate_settings(rules, catalog)
    return rules, catalog


def validate_settings(r, c):
    require(r["growth"] == {"xp_next": "50 * level", "stat_choices_per_level": 1,
            "hp": "10 + 4 * 체력", "mastery_cap": 100,
            "slots": "min(5, 1 + (body_level - 1) // 5)"}, "미지원 성장 공식")
    integer(r["version"], 1)
    integer(c["version"], 1)
    integer(r["start"]["points"])
    integer(r["start"]["level"],1)
    for section in ("offer", "rewards", "inherit", "transfer", "summon", "shop"):
        for value in r[section].values():
            integer(value)
    for value in r["start"]["stats"].values():
        integer(value, 1)
    require(r["start"]["level"] >= 1 and not r["start"]["inventory"], "초기 설정 오류")
    require(r["offer"]["count"] > 0 and r["offer"]["refresh"] > 0
            and r["transfer"]["bulk_grams"] > 0 and r["summon"]["limit"] == 1,
            "설정 범위 오류")
    require(r["summon"]["minutes"] > 0 and r["summon"]["cooldown_minutes"] > 0
            and set(r["inherit"]) == set(TIERS), "설정 범위 오류")
    for key in ("dust","choice_cost"):
        require(len(r["duplicates"][key]) == len(TIERS), "중복 처리 등급 오류")
        for value in r["duplicates"][key]:
            integer(value,1)
    integer(r["handoff_bytes"], 1024, 100000)
    for pool in r["draw"].values():
        integer(pool["cost"], 1)
        require(len(pool["weights"]) == 3 and sum(pool["weights"]) == 100, "뽑기 확률 오류")
        for weight in pool["weights"]:
            integer(weight, 1)
    require(len(c["worlds"]) >= 1 + 5 + r["offer"]["count"] + 1, "후보 모집단 부족")
    require(len({w["lineage"] for w in c["worlds"].values()}) == len(c["worlds"]), "세계 계보 중복")
    for name in TIERS:
        require(r["tiers"][name], "빈 등급")
        for ability in r["tiers"][name]:
            require(c["abilities"][ability]["tier"] == name, "등급 불일치")
    for world in c["worlds"].values():
        integer(world["version"], 1)
        require("물리" in world["laws"] and world["backgrounds"], "세계 법칙 오류")
        for key, obj in world["objectives"].items():
            require(key not in obj["prereq"] and all(p in world["objectives"] for p in obj["prereq"]),
                    "목표 참조 오류")
            require(obj["points"] is None or obj["points"] in r["rewards"], "보상 오류")
            for ability in obj["grant"]:
                require(ability in c["abilities"], "능력 참조 오류")


def body(r):
    stats = dict(r["start"]["stats"])
    return {"level": r["start"]["level"], "xp": 0, "choices": 0, "stats": stats,
            "hp": 10 + 4 * stats["체력"], "abilities": {}}


def max_hp(b):
    return 10 + 4 * b["stats"]["체력"]


def xp(b, amount):
    b["xp"] += amount
    while b["xp"] >= 50 * b["level"]:
        b["xp"] -= 50 * b["level"]
        b["level"] += 1
        b["choices"] += 1


def slot_limit(b):
    return min(5, 1 + (b["level"] - 1) // 5)


def new_run(rules, world, wid, rid, background=None, constraints=None):
    npc = world["npc"]
    return {"id": rid, "world": wid, "clock": 960 if wid == "earth" else 480,
            "status": "live", "body": body(rules), "background": background,
            "constraints": constraints or [], "completed": [], "promises": {},
            "people": {rid + ":N1": {"name": npc["name"], "role": npc["role"],
                "motive": npc["motive"], "knowledge": [{"text": npc["known"], "source": "기준 설정"}],
                "relations": [], "stats": npc["private_stats"], "hp": npc["hp"],
                "abilities": ["매듭술"]}},
            "scene": {"place": world["place"],
                      "text": ("한별이 대피소 게시판 앞에서 두 장의 대피 안내도를 펼친다."
                               if wid == "earth" else npc["name"] + "이(가) 주변을 살피고 있다."),
                      "present": [rid + ":N1"], "event": None, "needed": []},
            "safety": {"hazards": [], "reason": "초기 안전 장소", "event": None},
            "resources": list(world["resources"]), "cooldown": 0, "revival": None, "body_bonus": {}}


DDL = """
CREATE TABLE meta(id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL CHECK(version>=0),
                  data TEXT NOT NULL);
CREATE TABLE receipts(id TEXT PRIMARY KEY, request TEXT NOT NULL, result TEXT NOT NULL,
                      version INTEGER NOT NULL UNIQUE);
CREATE TABLE claims(key TEXT PRIMARY KEY, run TEXT NOT NULL, event TEXT NOT NULL,
                   points INTEGER NOT NULL CHECK(points>=0), FOREIGN KEY(event) REFERENCES events(id));
CREATE TABLE ledger(seq INTEGER PRIMARY KEY, version INTEGER NOT NULL, delta INTEGER NOT NULL,
                    reason TEXT NOT NULL);
CREATE TABLE events(id TEXT PRIMARY KEY, run TEXT NOT NULL, version INTEGER NOT NULL, time INTEGER NOT NULL,
                    public INTEGER NOT NULL CHECK(public IN (0,1)), data TEXT NOT NULL);
CREATE INDEX event_run ON events(run, version, public);
CREATE TABLE archive(run TEXT PRIMARY KEY, world TEXT NOT NULL, status TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE offer_history(id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE entries(run TEXT PRIMARY KEY, offer INTEGER NOT NULL, world TEXT NOT NULL, data TEXT NOT NULL,
                     FOREIGN KEY(offer) REFERENCES offer_history(id));
CREATE TABLE item_moves(seq INTEGER PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL);
"""


def connect(path, readonly=False):
    mode = "ro" if readonly else "rw"
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=" + mode, uri=True,
                           isolation_level=None, timeout=10)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def create(path, name, *, seed=None, example=False):
    rules, catalog = load_settings()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.exists(), "이미 존재하는 파일")
    # 배타적으로 예약. 기존 파일과 경합하여 덮어쓰지 않는다.
    with path.open("xb"):
        pass
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(DDL)
        db.execute("PRAGMA user_version=1")
        db.execute("BEGIN IMMEDIATE")
        state = {"campaign": uuid.uuid4().hex, "name": words(name, 80), "example": example,
                 "schema": SCHEMA, "rules": rules, "catalog": catalog,
                 "points": rules["start"]["points"], "dust": 0, "terminated": False,
                 "active": "earth", "runs": {"earth": new_run(rules, catalog["worlds"]["earth"], "earth", "earth")},
                 "items": {}, "contracts": {}, "summon": None,
                 "offer": None, "pending_refresh": 0, "next_run": 1, "next_item": 1}
        if example:
            state["runs"]["earth"]["scene"]["text"] = "예시 캠페인. 대피소에서 한별이 안내도를 펼친다."
        game = Game(db, state, 0, random.Random(seed) if seed is not None else random.SystemRandom())
        game.refresh(initial=True)
        db.execute("INSERT INTO meta VALUES(1,0,?)", (encode(state),))
        db.execute("INSERT INTO ledger(version,delta,reason) VALUES(0,?,?)", (state["points"], "초기 잔액"))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return view(path, "handoff")


def reconcile(db, state):
    """발급 이력과 정산 영수증을 현재 스냅샷 및 두 원장과 대조한다."""
    issued = 0
    balance = state["rules"]["start"]["points"]
    claims = {key: (event, run, amount) for key, run, event, amount in db.execute(
        "SELECT key,run,event,points FROM claims")}
    events = {}
    for version, eid, run, data in db.execute(
            "SELECT version,id,run,data FROM events WHERE json_extract(data,'$.type')='objective'"):
        require(version not in events, "한 거래에 정산 사건 중복")
        events[version] = (eid, run, json.loads(data)["objective"])
    completed = {rid: {} for rid in state["runs"]}
    worlds = dict(db.execute("SELECT run,world FROM entries"))
    worlds["earth"] = "earth"
    ledger = {}
    for version, delta, reason in db.execute("SELECT version,delta,reason FROM ledger WHERE version>0"):
        ledger.setdefault(version, []).append((delta, reason))
    rows = db.execute("""
        SELECT version,json_extract(request,'$.action'),json_extract(request,'$.run'),
               json_extract(request,'$.args.objective'),json_extract(result,'$.version'),
               json_extract(result,'$.campaign'), json_extract(result,'$.points'),
               json_extract(result,'$.result.item'),json_extract(result,'$.result.duplicate'),
               json_extract(result,'$.result.paid')
        FROM receipts WHERE json_extract(request,'$.expected_version')=version-1
            AND json_extract(request,'$.request_id')=id AND json_extract(request,'$.campaign')=?
        ORDER BY version
    """, (state["campaign"],))
    checked = 0
    for version, action, rid, objective, recorded, campaign, points, item, duplicate, paid in rows:
        checked += 1
        require(version == checked, "요청 영수증 순서 오류")
        entries = ledger.pop(version, [])
        balance += sum(amount for amount, _ in entries)
        require(recorded == version and campaign == state["campaign"] and points == balance,
                "거래 영수증 불일치")
        if action in ("acquire", "buy", "craft"):
            issued += 1
            require(item == f"I{issued}", "물품 발급 이력 오류")
        if action != "resolve":
            require(all(amount <= 0 for amount, _ in entries), "정산 없는 지급")
            continue
        event = events.pop(version, None)
        if event:
            require(event[1:] == (rid, objective), "정산 사건 불일치")
            if rid in completed:
                completed[rid][objective] = version
        world = state["catalog"]["worlds"][worlds[rid]]
        spec = world["objectives"].get(objective, {})
        key = world["lineage"] + "/" + ("ending" if spec.get("ending") else objective)
        if duplicate:
            require(not entries and paid == 0 and key in claims, "중복 정산 오류")
            continue
        require(event and claims.get(key) == (event[0], rid, paid) and entries == [(paid, key)],
                "정산 근거 또는 원장 누락")
        if spec.get("item"):
            issued += 1
    require(not events and not ledger and checked == db.execute("SELECT version FROM meta").fetchone()[0],
            "영수증 없는 거래")
    for rid, run in state["runs"].items():
        require(set(run["completed"]) == set(completed[rid]), "목표 완료 기록 불일치")
        run["completed_at"] = completed[rid]
    require(integer(state["next_item"], 1) == issued + 1 and
            all(i.startswith("I") and i[1:].isdigit() and 1 <= int(i[1:]) <= issued
                for i in state["items"]), "물품 발급 번호 오류")
    require(state["next_run"] == len(worlds) and set(worlds) == {"earth"} | {
        f"R{i}" for i in range(1, len(worlds))}, "회차 번호 오류")


def isolate_definitions(db, state):
    """구버전 공용 정의를 등록 당시 회차에 귀속한다. 저장은 다음 정상 커밋에서 한다."""
    if "objective_keys" in state:
        return
    keys = state["objective_keys"] = {}
    worlds = state["catalog"]["worlds"]
    for wid, world in worlds.items():
        for key, obj in list(world["objectives"].items()):
            if "cause" not in obj:
                continue
            owner = obj["cause"][0].split(":")[0]
            keys.setdefault(wid, {})[key] = [identity(obj["title"]), identity(obj["condition"])]
            del world["objectives"][key]
            if owner in state["runs"]:
                state["runs"][owner].setdefault("objectives", {})[key] = obj
    for rid, data in db.execute("SELECT run,data FROM events WHERE json_extract(data,'$.type')='registered_ability'"):
        name = json.loads(data)["ability"]
        for world in worlds.values():
            if name in world["training"]:
                world["training"].remove(name)
        spec = state["catalog"]["abilities"].pop(name, None)
        if spec:
            for owner, run in state["runs"].items():
                if owner == rid or name in run["body"]["abilities"]:
                    run.setdefault("skills", {})[name] = spec


def read_state(db, full=False):
    require(db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA, "지원하지 않는 저장 형식")
    check = "integrity_check" if full else "quick_check"
    require(db.execute("PRAGMA " + check).fetchall() == [("ok",)], "저장 무결성 오류")
    require(not db.execute("PRAGMA foreign_key_check").fetchone(), "저장 참조 오류")
    version, data = db.execute("SELECT version,data FROM meta WHERE id=1").fetchone()
    state = json.loads(data)
    require(state["schema"] == SCHEMA and state["active"] in state["runs"], "활성 회차 오류")
    require(state["points"] == db.execute("SELECT COALESCE(SUM(delta),0) FROM ledger").fetchone()[0]
            and state["points"] >= 0 and state["dust"] >= 0, "잔액 원장 불일치")
    require(db.execute("SELECT COALESCE(SUM(points),0) FROM claims").fetchone()[0] ==
            db.execute("SELECT COALESCE(SUM(delta),0) FROM ledger WHERE version>0 AND delta>0").fetchone()[0],
            "보상 원장 불일치")
    require("earth" in state["runs"] and len(state["runs"]) - 1 <= slot_limit(state["runs"]["earth"]["body"]),
            "슬롯 오류")
    require(len({run["world"] for run in state["runs"].values()}) == len(state["runs"]), "중복 세계")
    for rid, run in state["runs"].items():
        require(rid == run["id"] and run["world"] in state["catalog"]["worlds"]
                and run["clock"] >= 0 and 0 <= run["body"]["hp"] <= max_hp(run["body"]), "회차 오류")
    for iid, item in state["items"].items():
        require(item["location"] in state["runs"] or item["location"] == "vault", "물품 위치 오류")
        visited = {iid}
        parent = item["parent"]
        while parent is not None:
            require(parent not in visited and parent in state["items"]
                    and state["items"][parent]["location"] == item["location"], "물품 참조 오류")
            visited.add(parent)
            parent = state["items"][parent]["parent"]
    require(db.execute("SELECT COALESCE(MAX(version),0),COUNT(*) FROM receipts").fetchone() == (version,version),
            "영수증 버전 오류")
    validate_settings(state["rules"], state["catalog"])
    isolate_definitions(db, state)
    reconcile(db, state)
    return state, version


class Game:
    def __init__(self, db, state, version, rng=None):
        self.db, self.s, self.version = db, state, version
        self.r = state["rules"]
        self.c = state["catalog"]
        self.rng = rng or random.SystemRandom()

    @property
    def run(self):
        return self.s["runs"][self.s["active"]]

    @property
    def earth(self):
        return self.s["runs"]["earth"]

    @property
    def world(self):
        base = self.c["worlds"][self.run["world"]]
        return {**base, "objectives": {**base["objectives"], **self.run.get("objectives", {})},
                "training": base["training"] + list(self.run.get("skills", {}))}

    def skill(self, ability, run=None):
        run = run or self.run
        if ability in self.earth["body"]["abilities"] and ability in self.earth.get("skills", {}):
            return self.earth["skills"][ability]
        return run.get("skills", {}).get(ability) or self.c["abilities"].get(ability)

    def balance(self, amount, reason):
        require(self.s["points"] + amount >= 0, "포인트 부족")
        self.s["points"] += amount
        self.db.execute("INSERT INTO ledger(version,delta,reason) VALUES(?,?,?)",
                        (self.version, amount, reason))

    def safe(self, earth=False):
        require(not earth or self.run["id"] == "earth", "지구에서만 가능")
        require(not self.run["safety"]["hazards"] and self.run["body"]["hp"] > 0, "안전 확보 필요")

    def event(self, data, public=True, rid=None):
        rid = rid or self.run["id"]
        serial = self.db.execute("SELECT COUNT(*) FROM events WHERE run=? AND version=?",
                                 (rid, self.version)).fetchone()[0]
        eid = f"{rid}:E{self.version}.{serial + 1}"
        self.db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)",
                        (eid, rid, self.version, self.s["runs"][rid]["clock"], int(public), encode(data)))
        return eid

    def evidence(self, ids, *, current=True):
        require(isinstance(ids, list) and 0 < len(ids) <= 30 and len(set(ids)) == len(ids), "사건 근거 필요")
        result = []
        for eid in ids:
            row = self.db.execute("SELECT run,data,public FROM events WHERE id=?", (eid,)).fetchone()
            require(row and (not current or row[0] == self.run["id"]) and row[2], "조회 가능한 근거 없음")
            result.append(json.loads(row[1]))
        return result

    def source_pool(self):
        worlds = self.c["worlds"]
        works = work_registry()
        for wid, work in works.items():
            if wid in worlds:
                saved = worlds[wid].get("source")
                require(saved and all(saved[k] == work[k] for k in ("title","medium","creator")),
                        "기존 세계 ID 충돌. 작품에 새 고유 ID 필요")
                continue
            require(all(w["lineage"] != wid for w in worlds.values()), "기존 보상 계보 충돌")
            worlds[wid] = work_world(wid, work, worlds["earth"])
            self.c["version"] += 1
        return set(works)

    def refresh(self, initial=False, free=False):
        eligible = sorted(self.source_pool() - {r["world"] for r in self.s["runs"].values()})
        previous = self.s["offer"]
        count = min(self.r["offer"]["count"], len(eligible))
        require(count > 0, "후보 없음")
        old = set(previous["worlds"]) if previous else set()
        if previous and set(eligible) == old:
            if free:
                self.s["pending_refresh"] += 1
                return False
            raise Rejected("다른 후보 집합 없음")
        if not initial and not free:
            self.balance(-self.r["offer"]["refresh"], "후보 갱신")
        selected = self.rng.sample(eligible, count)
        while set(selected) == old:
            selected = self.rng.sample(eligible, count)
        offer = {"id": 1 if previous is None else previous["id"] + 1, "worlds": selected,
                 "plans": {wid: self.rng.choice(self.c["worlds"][wid]["backgrounds"]) for wid in selected}}
        self.s["offer"] = offer
        self.db.execute("INSERT INTO offer_history VALUES(?,?)", (offer["id"], encode(offer)))
        return True

    def do_refresh(self):
        self.safe(earth=True)
        require(self.refresh(), "갱신 대기")
        return {"offer": self.candidates()}

    def candidates(self):
        occupied = {r["world"] for r in self.s["runs"].values()}
        offer = self.s["offer"]
        return {"id": offer["id"], "cards": [
            {"id": wid, **{k: self.c["worlds"][wid][k] for k in
                ("name", "genre", "risk", "laws", "prep", "entry", "version", "host_contract")},
             **self.c["worlds"][wid].get("source", {}),
             "goal": self.c["worlds"][wid]["objectives"]["first"]["condition"],
             "plan": offer["plans"][wid], "backgrounds": self.c["worlds"][wid]["backgrounds"],
             "occupied": wid in occupied} for wid in offer["worlds"]]}

    def allowed(self, ability, run=None, constraints=True):
        run = run or self.run
        spec = self.skill(ability, run)
        if not spec:
            return False
        return (spec["law"] in self.c["worlds"][run["world"]]["laws"]
                and (not constraints or spec["law"] not in run["constraints"])
                and (not spec.get("resource") or spec["resource"] in run["resources"]))

    def mastery(self, ability, run=None):
        run = run or self.run
        return max(run["body"]["abilities"].get(ability, 0), self.earth["body"]["abilities"].get(ability, 0))

    def preview_entry(self, world, plan=None, constraints=None, host_consent=None, items=None):
        self.safe(earth=True)
        require(world in self.s["offer"]["worlds"], "후보에 없는 세계")
        require(world not in {r["world"] for r in self.s["runs"].values()}, "기존 회차를 재방문하세요")
        require(len(self.s["runs"]) - 1 < slot_limit(self.earth["body"]), "빈 슬롯 없음")
        spec = self.c["worlds"][world]
        base = self.s["offer"]["plans"][world]
        chosen = base if plan is None else plan
        require(chosen in spec["backgrounds"], "허용되지 않은 배경 조합")
        cost = sum(base[k] != chosen[k] for k in base) * self.r["offer"]["edit_per_field"]
        if chosen["type"] == "빙의":
            # 카탈로그상 사전 공존 계약, 실제 플레이어 동의는 명시해야 한다.
            require(host_consent is True, "공존 계약 동의 필요")
        constraints = [] if constraints is None else constraints
        require(isinstance(constraints, list) and len(set(constraints)) == len(constraints)
                and len(constraints) <= self.r["rewards"]["constraint_limit"], "제약 범위 오류")
        preview_run = new_run(self.r, spec, world, "_preview", chosen, constraints)
        meaningful = {self.skill(a)["law"] for a in self.earth["body"]["abilities"]
                      if self.allowed(a, preview_run, constraints=False)}
        require(set(constraints) <= meaningful, "실질적 제약 아님")
        self.s["runs"]["_preview"] = preview_run
        try:
            movement = self.movement_quote(items or [], "earth", "_preview")
        finally:
            del self.s["runs"]["_preview"]
        return {"world": world, "plan": chosen, "cost": cost, "constraints": constraints,
                "bonus_percent": len(constraints) * self.r["rewards"]["constraint_percent"],
                "eligible_constraints": sorted(meaningful),
                "movement": movement, "affordable": cost + movement["cost"] <= self.s["points"],
                "offer": self.s["offer"]["id"]}

    def do_enter(self, world, plan=None, constraints=None, host_consent=None, items=None):
        quote = self.preview_entry(world, plan, constraints, host_consent, items)
        self.balance(-quote["cost"], "입장 변경")
        rid = f"R{self.s['next_run']}"
        self.s["next_run"] += 1
        run = new_run(self.r, self.c["worlds"][world], world, rid, quote["plan"], quote["constraints"])
        for stat, value in self.earth["body"]["stats"].items():
            bonus = max(0, value - 5)
            run["body"]["stats"][stat] += bonus
            run["body_bonus"][stat] = bonus
        run["body"]["hp"] = max_hp(run["body"])
        talent = quote["plan"]["talent"]
        if talent != "없음":
            run["body"]["abilities"][talent] = 1
        self.s["runs"][rid] = run
        movement = self.move_items(items or [], "earth", rid)
        self.end_summon()
        self.s["active"] = rid
        self.db.execute("INSERT INTO entries VALUES(?,?,?,?)", (rid, quote["offer"], world, encode(quote)))
        return {"run": rid, "entry": quote, "movement": movement}

    def do_revisit(self, run, items=None):
        self.safe(earth=True)
        require(run != "earth" and run in self.s["runs"], "재방문 불가")
        avatar = self.s["runs"][run]
        for stat, value in self.earth["body"]["stats"].items():
            bonus = max(0, value - 5)
            avatar["body"]["stats"][stat] += bonus - avatar["body_bonus"].get(stat, 0)
            avatar["body_bonus"][stat] = bonus
        movement = self.move_items(items or [], "earth", run)
        self.end_summon()
        self.s["active"] = run
        return {"run": run, "movement": movement}

    def do_return(self, items=None):
        require(self.run["id"] != "earth", "이미 지구")
        self.safe()
        movement = self.move_items(items or [], self.run["id"], "earth")
        self.end_summon()
        self.s["active"] = "earth"
        return {"run": "earth", "movement": movement}

    def do_scene(self, place, text, minutes, present, hazards, reason, needed=None,
                 facts=None, promises=None, relationships=None, objective_checks=None, due_ack=None,
                 constraint_checks=None, lesson=None):
        words(place, 100); words(text, 1000); words(reason, 300)
        integer(minutes, 0, 100000)
        require(isinstance(present, list) and len(set(present)) == len(present) and
                set(present) <= set(self.run["people"]), "현장 인물 참조 오류")
        require(isinstance(hazards, list) and set(hazards) <= set(SAFETY), "안전 판정 오류")
        needed = needed or []
        require(isinstance(needed, list) and all(self.skill(a) for a in needed), "능력 참조 오류")
        due = {pid for pid, p in self.run["promises"].items() if p["status"] == "open"
               and p["due"] <= self.run["clock"] + minutes}
        require(due <= set(due_ack or []), "도래하는 약속의 결과 확인 필요")
        checks = objective_checks or {}
        require(isinstance(checks, dict) and set(checks) <= set(self.world["objectives"]), "목표 참조 오류")
        for key, condition in checks.items():
            require(condition == self.world["objectives"][key]["condition"], "등록 목표 조건과 불일치")
            require(set(self.world["objectives"][key]["prereq"]) <= set(self.run["completed"]),
                    "목표 개방 전 증거")
        if lesson is not None:
            require(isinstance(lesson, dict) and set(lesson) == {"ability", "kind", "proof"}
                    and lesson["kind"] in ("교습", "연구")
                    and lesson["ability"] in self.world["training"]
                    and self.allowed(lesson["ability"]) and minutes > 0, "습득 근거 오류")
            words(lesson["proof"], 300)
        constraint_checks = constraint_checks or {}
        require(isinstance(constraint_checks, dict) and set(constraint_checks) <= set(self.run["constraints"]),
                "제약 근거 오류")
        for explanation in constraint_checks.values():
            words(explanation, 300)
        self.run["clock"] += minutes
        eid = self.event({"type": "scene", "text": text, "place": place, "checks": checks,
                          "present": present, "hazards": hazards, "reason": reason,
                          "constraint_checks": constraint_checks, "lesson": lesson})
        if "치명상" in hazards:
            self.run["pending_injury"] = eid
        for fact in facts or []:
            self.record_fact(fact, eid)
        for change in relationships or []:
            require(set(change) == {"npc", "change", "reason"} and change["npc"] in present, "관계 근거 오류")
            self.run["people"][change["npc"]]["relations"].append(
                {"change": words(change["change"], 300), "reason": words(change["reason"], 300), "event": eid})
        for promise in promises or []:
            self.record_promise(promise, eid, present)
        for pid in due:
            p = self.run["promises"][pid]
            if p["status"] == "open" and p["due"] <= self.run["clock"]:
                p["status"] = "overdue"
        self.run["scene"] = {"place": place, "text": text, "present": present, "event": eid, "needed": needed}
        self.run["safety"] = {"hazards": hazards, "reason": reason, "event": eid}
        if self.s["summon"] and self.run["clock"] >= self.s["summon"]["until"]:
            self.end_summon()
        return {"event": eid, "clock": self.run["clock"]}

    def record_fact(self, fact, source):
        allowed = {"text", "kind", "confirmed", "known", "public", "causes", "supersedes"}
        require(set(fact) <= allowed and {"text", "kind", "confirmed", "known", "public"} <= set(fact), "사실 형식 오류")
        require(fact["kind"] in ("기준 설정", "보완 설정", "관찰", "전언", "추측", "개변")
                and type(fact["confirmed"]) is bool and type(fact["public"]) is bool, "사실 분류 오류")
        require(isinstance(fact["known"], list) and set(fact["known"]) <= set(self.run["people"]), "지식 참조 오류")
        for link in (fact.get("causes", []) + fact.get("supersedes", [])):
            row = self.db.execute("SELECT run FROM events WHERE id=?", (link,)).fetchone()
            require(row and row[0] == self.run["id"], "사실 원인 참조 오류")
        words(fact["text"])
        eid = self.event({"type": "fact", **fact, "source": source}, fact["public"])
        if fact["public"]:
            for npc in fact["known"]:
                self.run["people"][npc]["knowledge"].append(
                    {"text": fact["text"], "source": fact["kind"], "event": eid})

    def record_promise(self, promise, eid, present):
        required = {"id", "npc", "text", "due", "status"}
        require(required <= set(promise) <= required | {"accepts","player_words"}, "약속 형식 오류")
        pid = words(promise["id"], 64)
        require(promise["npc"] in present and promise["status"] in ("proposed", "open", "fulfilled", "cancelled"),
                "약속 당사자 또는 상태 오류")
        words(promise["text"], 300)
        if "player_words" in promise:
            words(promise["player_words"], 300)
        integer(promise["due"])
        existing = self.run["promises"].get(pid)
        transitions = {None: ("proposed",), "proposed": ("open", "cancelled"),
                       "open": ("fulfilled", "cancelled"), "overdue": ("fulfilled", "cancelled")}
        prior = existing["status"] if existing else None
        require(promise["status"] in transitions.get(prior, ()), "약속 전이 오류")
        if promise["status"] == "open":
            require(existing["event"] != eid and "player_words" in promise
                    and promise.get("accepts") == existing["event"]
                    and promise["player_words"] != existing.get("player_words"), "원 제안에 대한 별도 수락 필요")
        if existing:
            require(all(existing[k] == promise[k] for k in ("text","due","npc")), "약속 내용 변경은 새 제안 필요")
        self.event({"type":"promise", "promise":promise, "scene":eid})
        self.run["promises"][pid] = {**promise, "event": eid}

    def current_scene(self, evidence):
        records = self.evidence(evidence)
        eid = self.run["scene"]["event"]
        require(eid in evidence, "현재 장면의 사건 ID 필요")
        return eid, records[evidence.index(eid)]

    def do_introduce(self, name, role, public_motive, stats, abilities, evidence):
        self.evidence(evidence)
        words(name,80); words(role,100); words(public_motive,300)
        require(isinstance(stats,dict) and set(stats) == set(self.run["body"]["stats"]), "인물 능력치 오류")
        for value in stats.values():
            integer(value,1,100000)
        require(isinstance(abilities,list) and all(self.skill(a) and
                self.skill(a)["law"] in self.world["laws"] for a in abilities), "인물 능력 오류")
        npc = self.run["id"]+":N"+str(len(self.run["people"])+1)
        self.run["people"][npc] = {"name":name,"role":role,"motive":public_motive,"knowledge":[],
                                   "relations":[],"stats":stats,"hp":10+4*stats["체력"],"abilities":abilities}
        self.event({"type":"introduced","npc":npc,"name":name,"role":role,"evidence":evidence})
        return {"npc":npc,"name":name}

    def do_npc_injury(self,npc,damage,evidence,basis):
        require(npc in self.run["scene"]["present"], "현장 인물 없음")
        integer(damage,1,1000000)
        eid, _ = self.current_scene(evidence)
        require(isinstance(basis,dict) and set(basis)=={"기술","상성","지형","정보","피로","준비"},
                "전투 판정 근거 필요")
        for value in basis.values():
            words(value,300)
        key="npc-injury/"+npc+"/"+eid
        require(self.db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,0)",
                                (key,self.run["id"],eid)).rowcount, "같은 피해 근거")
        person=self.run["people"][npc]
        person["hp"]=max(0,person["hp"]-damage)
        self.event({"type":"npc-injury","npc":npc,"damage":damage,"basis":basis,"evidence":evidence},False)
        if person["hp"]==0:
            self.s["contracts"].pop(npc,None)
        return {"npc":npc,"defeated":person["hp"]==0}

    def do_resolve(self, objective, evidence, method, observation, constrained=None):
        words(method); words(observation)
        require(objective in self.world["objectives"], "등록 목표 없음")
        obj = self.world["objectives"][objective]
        require(set(obj["prereq"]) <= set(self.run["completed"]), "선행 목표 미완료")
        if objective in self.run["completed"]:
            return {"paid": 0, "duplicate": True}
        records = self.evidence(evidence)
        opened = max((self.run.get("completed_at", {}).get(k, 0) for k in obj["prereq"]), default=0)
        matching = [rec for eid, rec in zip(evidence, records)
                    if rec.get("checks", {}).get(objective) == obj["condition"]
                    and self.db.execute("SELECT version FROM events WHERE id=?", (eid,)).fetchone()[0] > opened]
        require(matching, "목표 조건 근거 부족")
        constrained = constrained or []
        require(isinstance(constrained, list) and len(set(constrained)) == len(constrained)
                and set(constrained) <= set(self.run["constraints"]), "제약 근거 오류")
        used = {law for record in matching for law in record.get("constraint_checks", {})}
        require(set(constrained) <= used, "제약의 실제 영향 근거 필요")
        require(not obj.get("ending") or self.run["status"] != "ending", "이미 엔딩 확정")
        key = self.world["lineage"] + "/" + ("ending" if obj.get("ending") else objective)
        event = self.event({"type": "objective", "objective": objective, "method": method,
                            "observation": observation, "evidence": evidence, "constrained": constrained})
        base = self.r["rewards"][obj["points"]] if obj["points"] else 0
        amount = base + base * len(constrained) * self.r["rewards"]["constraint_percent"] // 100
        first = self.db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,?)",
                                (key, self.run["id"], event, amount)).rowcount == 1
        self.run["completed"].append(objective)
        self.run.setdefault("completed_at", {})[objective] = self.version
        for ability in obj["grant"]:
            if self.allowed(ability):
                self.run["body"]["abilities"].setdefault(ability, 1)
        if first:
            self.balance(amount, key)
            xp(self.earth["body"], obj["xp"])
            if self.run["id"] != "earth":
                xp(self.run["body"], obj["xp"])
            if obj.get("item"):
                self.add_item(obj["item"], self.run["id"])
        if obj.get("ending"):
            self.run["status"] = "ending"
            if first:
                self.refresh(free=True)
        return {"paid": amount if first else 0, "duplicate": not first, "ending": self.run["status"] == "ending"}

    def do_train(self, ability, evidence):
        eid, _ = self.current_scene(evidence)
        require(self.allowed(ability), "수련 불가")
        require(self.mastery(ability) > 0, "습득하지 않은 능력")
        key = "train/" + eid
        require(not self.db.execute("SELECT 1 FROM claims WHERE key=?", (key,)).fetchone(), "같은 수련 장면")
        self.db.execute("INSERT INTO claims VALUES(?,?,?,0)", (key, self.run["id"], eid))
        local = self.run["body"]["abilities"]
        local[ability] = min(self.r["growth"]["mastery_cap"], self.mastery(ability) + 1)
        return {"ability": ability, "mastery": local[ability], "paid": 0}

    def do_learn(self, ability, evidence, method):
        _, record = self.current_scene(evidence)
        lesson = record.get("lesson")
        require(lesson and lesson["ability"] == ability and lesson["kind"] == method, "교습·연구 장면 필요")
        require(ability in self.world["training"] and self.allowed(ability)
                and self.mastery(ability) == 0, "습득 불가")
        self.run["body"]["abilities"][ability] = 1
        self.event({"type": "learn", "ability": ability, "method": method, "evidence": evidence})
        return {"ability": ability, "mastery": 1, "paid": 0}

    def do_allocate(self, stat, target="active"):
        require(target in ("active", "body"), "성장 대상 오류")
        b = self.run["body"] if target == "active" else self.earth["body"]
        require(stat in b["stats"] and b["choices"] > 0, "능력치 배정 불가")
        b["stats"][stat] += 1
        b["choices"] -= 1
        return {"stat": stat, "value": b["stats"][stat]}

    def do_inherit(self, run, ability):
        self.safe(earth=True)
        require(run != "earth" and run in self.s["runs"], "계승 회차 없음")
        source = self.s["runs"][run]["body"]["abilities"]
        owned = self.earth["body"]["abilities"]
        require(ability in source and ability not in owned, "계승 불가")
        origin = self.s["runs"][run]
        definition = self.skill(ability, origin)
        price = self.r["inherit"][definition["tier"]]
        if ability in origin.get("skills", {}):
            require(ability not in self.earth.get("skills", {}), "본체 기술 이름 충돌")
            self.earth.setdefault("skills", {})[ability] = definition
        self.balance(-price, "계승")
        owned[ability] = source[ability]
        return {"ability": ability, "mastery": owned[ability], "cost": price}

    def do_use(self, ability, evidence):
        self.evidence(evidence)
        require(self.mastery(ability) > 0 and self.allowed(ability), "능력 사용 불가")
        return {"ability": ability, "mastery": self.mastery(ability)}

    def do_draw(self, pool):
        self.safe(earth=True)
        require(pool in self.r["draw"], "뽑기 종류 오류")
        spec = self.r["draw"][pool]
        self.balance(-spec["cost"], "뽑기 " + pool)
        index = self.rng.choices(range(3), weights=spec["weights"])[0]
        tier = TIERS[index]
        ability = self.rng.choice(self.r["tiers"][tier])
        owned = self.earth["body"]["abilities"]
        duplicate = ability in owned
        dust = self.r["duplicates"]["dust"][index] if duplicate else 0
        if duplicate:
            self.s["dust"] += dust
        else:
            owned[ability] = 1
        return {"ability": ability, "tier": tier, "duplicate": duplicate, "dust": dust}

    def do_exchange(self, ability):
        self.safe(earth=True)
        require(ability in self.c["abilities"] and ability not in self.earth["body"]["abilities"], "교환 불가")
        index = TIERS.index(self.c["abilities"][ability]["tier"])
        require(ability in self.r["tiers"][TIERS[index]], "교환 목록 없음")
        cost = self.r["duplicates"]["choice_cost"][index]
        require(self.s["dust"] >= cost, "가루 부족")
        self.s["dust"] -= cost
        self.earth["body"]["abilities"][ability] = 1
        return {"ability": ability, "dust_cost": cost}


    def add_item(self, name, location, grams=0):
        spec = self.c["items"][name]
        if spec["kind"] == "bulk":
            integer(grams, 1, 10000000)
        else:
            require(grams == 0, "중량 지정 불가")
        iid = f"I{self.s['next_item']}"
        require(iid not in self.s["items"], "기존 물품 번호 충돌")
        self.s["next_item"] += 1
        self.s["items"][iid] = {"name": name, "location": location, "parent": None,
                                "grams": grams, "prepaid": False, "materials": {}}
        return iid

    def do_buy(self, item):
        self.safe(earth=True)
        require(item in self.r["shop"], "상점 상품 없음")
        cost = self.r["shop"][item]
        self.balance(-cost, "상점 " + item)
        return {"item": self.add_item(item, "earth"), "cost": cost}

    def do_acquire(self, item, evidence, grams=0):
        eid, _ = self.current_scene(evidence)
        spec = self.c["items"].get(item)
        require(spec and not spec.get("unique") and
                (spec["kind"] == "ordinary" or spec.get("origin") == self.run["world"]), "현지 획득 불가")
        key = "acquire/" + eid + "/" + item
        require(self.db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,0)",
                                (key, self.run["id"], eid)).rowcount, "같은 획득 근거")
        return {"item": self.add_item(item, self.run["id"], grams)}

    def subtree(self, roots, source):
        require(isinstance(roots, list) and len(set(roots)) == len(roots), "물품 중복")
        items = self.s["items"]
        visited = set()
        pending = list(roots)
        for iid in roots:
            require(iid in items and items[iid]["parent"] is None, "최상위 물품을 지정하세요")
        while pending:
            iid = pending.pop()
            require(iid not in visited and iid in items and items[iid]["location"] == source, "물품 소유권 오류")
            visited.add(iid)
            pending.extend(k for k, value in items.items() if value["parent"] == iid)
        return visited

    def do_pack(self, item, container=None):
        items = self.s["items"]
        require(item in items and items[item]["location"] == self.run["id"], "물품 없음")
        require(item != self.run["revival"], "장착 물품 해제 필요")
        if container is not None:
            require(container in items and items[container]["location"] == self.run["id"]
                    and self.c["items"][items[container]["name"]].get("container"), "상자 없음")
            cursor = container
            while cursor is not None:
                require(cursor != item, "순환 포장 불가")
                cursor = items[cursor]["parent"]
        items[item]["parent"] = container
        return {"item": item, "container": container}

    def item_cost(self, items):
        units = 0
        bulk = {}
        unit_grams = self.r["transfer"]["bulk_grams"]
        for item in items:
            spec = self.c["items"][item["name"]]
            material_units = 0
            for name, amount in item["materials"].items():
                material_units += math.ceil(amount / unit_grams) if self.c["items"][name]["kind"] == "bulk" else amount
            if spec["kind"] == "bulk":
                bulk[item["name"]] = bulk.get(item["name"], 0) + item["grams"]
                units += material_units
            else:
                units += max(int(spec["kind"] == "special"), material_units)
        units += sum(math.ceil(g / unit_grams) for g in bulk.values())
        return units * self.r["transfer"]["per_special_unit"]

    def do_craft(self, inputs, product, evidence):
        self.evidence(evidence)
        require(product in self.c["items"] and self.c["items"][product]["kind"] == "ordinary",
                "등록된 일반 가공품만 제작 가능")
        require(inputs and len(inputs) <= 20, "재료 필요")
        selected = self.subtree(inputs, self.run["id"])
        require(len(selected) == len(inputs), "내용물을 먼저 꺼내세요")
        mats = {}
        for iid in selected:
            item = self.s["items"][iid]
            require(self.run["revival"] != iid, "장착 물품 제외")
            spec = self.c["items"][item["name"]]
            require(not spec.get("unique"), "고유 장비 가공 불가")
            for name, amount in item["materials"].items():
                mats[name] = mats.get(name, 0) + amount
            if spec["kind"] != "ordinary":
                mats[item["name"]] = mats.get(item["name"], 0) + (item["grams"] if spec["kind"] == "bulk" else 1)
        for iid in selected:
            del self.s["items"][iid]
        iid = self.add_item(product, self.run["id"])
        self.s["items"][iid]["materials"] = mats
        return {"item": iid}

    def movement_quote(self, roots, source, target):
        ids = self.subtree(roots, source)
        items = self.s["items"]
        world = self.c["worlds"][self.s["runs"][target]["world"]] if target != "vault" else None
        dormant = []
        for iid in ids:
            item = items[iid]
            require(source == "vault" or self.s["runs"][source]["revival"] != iid, "장착 물품 해제 필요")
            if world:
                dependencies = {item["name"], *item["materials"]}
                require(not dependencies.intersection(world["forbidden_items"]), "반입 금지 물품")
                laws = {self.c["items"][name]["law"] for name in dependencies}
                if not laws <= set(world["laws"]) or laws.intersection(self.s["runs"][target]["constraints"]):
                    dormant.append(iid)
        charge = self.item_cost([items[iid] for iid in ids if not (source == "vault" and items[iid]["prepaid"])])
        return {"cost": charge, "dormant": sorted(dormant), "items": sorted(ids)}

    def transfer_quote(self, items, target, withdraw=False):
        self.safe()
        require(target in self.s["runs"] or target == "vault", "목적지 없음")
        source = "vault" if withdraw else self.run["id"]
        require(source != target and (target == "vault" or source == "vault"
                or source == "earth" or target == "earth"), "이동 경로 오류")
        quote = self.movement_quote(items, source, target)
        return {**quote, "affordable": quote["cost"] <= self.s["points"]}

    def move_items(self, roots, source, target):
        quote = self.movement_quote(roots, source, target)
        ids, charge = quote["items"], quote["cost"]
        items = self.s["items"]
        self.balance(-charge, "물품 이동")
        for iid in ids:
            items[iid]["location"] = target
            items[iid]["prepaid"] = target == "vault"
        if ids:
            self.db.execute("INSERT INTO item_moves(version,data) VALUES(?,?)",
                            (self.version, encode({"items": sorted(ids), "from": source, "to": target, "cost": charge})))
        return quote

    def do_vault(self, items, withdraw=False):
        self.safe()
        require(type(withdraw) is bool, "이동 방향 오류")
        source, target = ("vault", self.run["id"]) if withdraw else (self.run["id"], "vault")
        return self.move_items(items, source, target)

    def item_usable(self, iid):
        item = self.s["items"].get(iid)
        require(item and item["location"] == self.run["id"], "물품 없음")
        laws = {self.c["items"][name]["law"] for name in {item["name"], *item["materials"]}}
        require(laws <= set(self.world["laws"]) and not laws.intersection(self.run["constraints"]),
                "물품 효과 비활성")
        return item

    def do_use_item(self, item, evidence):
        self.evidence(evidence)
        data = self.item_usable(item)
        require(data["name"] not in ("귀명석", "관측 렌즈"), "전용 요청 필요")
        if data["name"] == "붕대":
            require(data["parent"] is None, "물품을 꺼내세요")
            del self.s["items"][item]
        return {"name": data["name"]}

    def do_observe(self, npc, item):
        require(npc in self.run["scene"]["present"], "관측 대상 없음")
        data = self.item_usable(item)
        require(data["name"] == "관측 렌즈" and data["parent"] is None, "관측 수단 필요")
        person = self.run["people"][npc]
        maximum = 10 + 4 * person["stats"]["체력"]
        pct = 100 * person["hp"] // maximum
        del self.s["items"][item]
        return {"npc": npc, "hp_band": "높음" if pct > 66 else "중간" if pct > 33 else "낮음",
                "time": self.run["clock"]}

    def do_equip_revival(self, item=None):
        if item is not None:
            data = self.item_usable(item)
            require(data["name"] == "귀명석" and data["parent"] is None, "부활 수단 아님")
        self.run["revival"] = item
        return {"equipped": item is not None}

    def do_injury(self, damage, evidence, basis):
        integer(damage, 1, 1000000)
        eid, _ = self.current_scene(evidence)
        require(self.db.execute("SELECT version FROM events WHERE id=?", (eid,)).fetchone()[0] == self.version-1,
                "피해 장면 직후 판정 필요")
        self.run.pop("pending_injury", None)
        require(isinstance(basis, dict) and set(basis) == {"기술","상성","지형","정보","피로","준비"},
                "전투 판정 근거 필요")
        for value in basis.values():
            words(value, 300)
        key = "injury/" + eid
        require(self.db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,0)",
                                (key, self.run["id"], eid)).rowcount, "같은 피해 근거")
        self.event({"type": "injury", "basis": basis, "evidence": evidence, "damage": damage})
        self.run["body"]["hp"] = max(0, self.run["body"]["hp"] - damage)
        if self.run["body"]["hp"]:
            return {"hp": self.run["body"]["hp"]}
        rid = self.run["id"]
        relic = self.run["revival"]
        if relic:
            try:
                self.item_usable(relic)
            except Rejected:
                pass
            else:
                del self.s["items"][relic]
                self.run["revival"] = None
                self.run["body"]["hp"] = 1
                return {"revived": True, "hp": 1}
        self.end_summon()
        if rid == "earth":
            self.s["terminated"] = True
            self.run["status"] = "dead"
            return {"terminated": True}
        self.archive_run(rid, "dead")
        self.s["active"] = "earth"
        return {"avatar_dead": True, "run": "earth"}

    def do_heal(self, amount, evidence):
        integer(amount, 1)
        eid, _ = self.current_scene(evidence)
        key = "heal/" + eid
        require(self.db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,0)",
                                (key, self.run["id"], eid)).rowcount, "같은 치료 근거")
        self.run["body"]["hp"] = min(max_hp(self.run["body"]), self.run["body"]["hp"] + amount)
        return {"hp": self.run["body"]["hp"]}

    def discard_quote(self, rid):
        self.safe(earth=True)
        require(rid != "earth" and rid in self.s["runs"], "폐기 회차 없음")
        run = self.s["runs"][rid]
        quote = {"run": rid, "version": self.version, "world": self.c["worlds"][run["world"]]["name"],
                 "loss": {"body": run["body"], "items": sorted(i for i, d in self.s["items"].items() if d["location"] == rid),
                          "promises": [p["text"] for p in run["promises"].values() if p["status"] in ("open", "overdue")],
                          "contracts": sum(c["run"] == rid for c in self.s["contracts"].values()), "revisit": True},
                 "keep": "계승·반출품·잔액·경험 기억·정산 기록"}
        quote["confirm"] = hashlib.sha256(encode(quote).encode()).hexdigest()
        return quote

    def do_discard(self, run, confirm):
        quote = self.discard_quote(run)
        # request 실행 시 version은 다음 번호, 견적은 직전 번호
        quote.pop("confirm")
        quote["version"] -= 1
        require(confirm == hashlib.sha256(encode(quote).encode()).hexdigest(), "최신 폐기 견적 확인 필요")
        self.archive_run(run, "discarded")
        return {"discarded": run}

    def archive_run(self, rid, status):
        if self.s["summon"] and self.s["contracts"][self.s["summon"]["contract"]]["run"] == rid:
            self.end_summon()
        run = self.s["runs"].pop(rid)
        run["status"] = status
        lost = {iid: item for iid, item in self.s["items"].items() if item["location"] == rid}
        for iid in lost:
            del self.s["items"][iid]
        self.db.execute("INSERT INTO archive VALUES(?,?,?,?)",
                        (rid, run["world"], status, encode({"run": run, "items": lost})))
        for cid in list(self.s["contracts"]):
            if self.s["contracts"][cid]["run"] == rid:
                del self.s["contracts"][cid]
        if self.s["pending_refresh"]:
            self.s["pending_refresh"] -= 1
            self.refresh(free=True)

    def do_contract(self, npc, purpose, risk, evidence, consent):
        require(consent is True and self.run["id"] != "earth" and npc in self.run["scene"]["present"],
                "계약 당사자의 명시적 합의 필요")
        require(self.run["people"][npc]["hp"] > 0, "계약 당사자 생존 필요")
        self.evidence(evidence)
        words(purpose, 300); words(risk, 300)
        self.s["contracts"][npc] = {"run": self.run["id"], "npc": npc, "purpose": purpose, "risk": risk,
                                     "evidence": evidence, "duration": self.r["summon"]["minutes"]}
        return {"contract": npc}

    def do_summon(self, contract, purpose, risk, consent):
        require(consent is True and not self.s["summon"], "소환 동의 또는 슬롯 필요")
        c = self.s["contracts"].get(contract)
        require(c and c["run"] != self.run["id"] and c["purpose"] == purpose and c["risk"] == risk,
                "유효한 계약 범위 없음")
        require(self.run["clock"] >= self.run["cooldown"], "재소환 대기")
        person = self.s["runs"][c["run"]]["people"][c["npc"]]
        require(person["hp"] > 0, "소환 대상 없음")
        effective = self.effective_stats()
        capped = {k: min(v, effective[k]) for k, v in person["stats"].items()}
        self.s["summon"] = {"contract": contract, "target": self.run["id"],
                            "until": self.run["clock"] + c["duration"], "experience": [], "stats": capped}
        return {"name": person["name"], "until": self.s["summon"]["until"]}

    def do_summon_act(self, consent, observation, evidence, ability=None):
        require(self.s["summon"], "소환 없음")
        eid, _ = self.current_scene(evidence)
        if consent is False:
            self.end_summon()
            return {"returned": True}
        require(consent is True, "소환자 동의 오류")
        key = "summon/" + eid
        require(self.db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,0)",
                                (key,self.run["id"],eid)).rowcount, "이미 처리한 소환 행동")
        if ability is not None:
            # 초기 계약자의 고유 능력은 등록된 것만 허용
            contract = self.s["contracts"][self.s["summon"]["contract"]]
            source = self.s["runs"][contract["run"]]
            spec = self.skill(ability, source)
            require(ability in source["people"][contract["npc"]].get("abilities", [])
                    and spec and spec["law"] in self.world["laws"]
                    and spec["law"] not in self.run["constraints"]
                    and (not spec.get("resource") or spec["resource"] in self.run["resources"]), "소환 효과 불가")
            stat = "기민" if spec["law"] == "물리" else "집중"
            minimum = {"기초": 1, "희귀": 3, "전설": 5}[spec["tier"]]
            if self.s["summon"]["stats"][stat] < minimum:
                return {"recorded": False, "outcome": "효과 미발동"}
        self.s["summon"]["experience"].append(words(observation))
        return {"recorded": True}

    def end_summon(self):
        active = self.s["summon"]
        if not active:
            return
        c = self.s["contracts"][active["contract"]]
        person = self.s["runs"][c["run"]]["people"][c["npc"]]
        for observation in active["experience"]:
            person["knowledge"].append({"text": observation, "source": "소환 중 직접 경험"})
        self.run["cooldown"] = min(self.run["clock"], active["until"]) + self.r["summon"]["cooldown_minutes"]
        self.s["summon"] = None

    def do_dismiss(self):
        require(self.s["summon"], "소환 없음")
        self.end_summon()
        return {"returned": True}

    def do_summon_injury(self, lethal, evidence):
        require(self.s["summon"] and type(lethal) is bool, "소환 상태 오류")
        self.evidence(evidence)
        if lethal:
            self.end_summon()
        return {"returned": lethal}

    def do_revoke(self, npc):
        require(npc in self.run["people"] and npc in self.s["contracts"], "계약 없음")
        del self.s["contracts"][npc]
        return {"revoked": True}

    def effective_stats(self):
        return self.run["body"]["stats"]

    def public_summon(self):
        active = self.s["summon"]
        if not active:
            return None
        contract = self.s["contracts"][active["contract"]]
        person = self.s["runs"][contract["run"]]["people"][contract["npc"]]
        return {"name": person["name"], "purpose": contract["purpose"], "risk": contract["risk"],
                "until": active["until"], "remaining": active["until"] - self.run["clock"],
                "ready_if_expired": active["until"] + self.r["summon"]["cooldown_minutes"]}

    def status(self):
        b = self.run["body"]
        owned = set(b["abilities"]) | set(self.earth["body"]["abilities"])
        return {"campaign": self.s["campaign"], "version": self.version, "run": self.run["id"],
                "world": self.world["name"], "clock": self.run["clock"], "points": self.s["points"],
                "dust": self.s["dust"], "terminated": self.s["terminated"],
                "summon": self.public_summon(), "cooldown_until": self.run["cooldown"],
                "contracts": self.s["contracts"], "pending_injury": self.run.get("pending_injury"),
                "body": {k: b[k] for k in ("level", "xp", "choices", "stats", "hp")},
                "max_hp": max_hp(b), "body_level": self.earth["body"]["level"],
                "slots": {"used": len(self.s["runs"]) - 1, "limit": slot_limit(self.earth["body"])},
                "abilities": {a: {"mastery": self.mastery(a), "usable": self.allowed(a)} for a in sorted(owned)},
                "inventory": {iid: {"name": d["name"], "parent": d["parent"], "grams": d["grams"]}
                              for iid, d in self.s["items"].items() if d["location"] == self.run["id"]},
                "vault": {iid: d["name"] for iid, d in self.s["items"].items() if d["location"] == "vault"}}

    def goals(self):
        return [{"id": k, "title": o["title"], "condition": o["condition"], "done": k in self.run["completed"]}
                for k, o in self.world["objectives"].items() if set(o["prereq"]) <= set(self.run["completed"])]

    def handoff(self, page=0):
        integer(page)
        run = self.run
        scene = run["scene"]
        header = {"campaign": self.s["campaign"], "version": self.version, "run": run["id"],
                  "world": self.world["name"], "clock": run["clock"], "points": self.s["points"],
                  "terminated": self.s["terminated"], "phase": run["status"],
                  "rule": "플레이어 의사 존중·타 세계 정지·안전 이탈·중요 변경 검증",
                  "page": page}
        records = [{"scene": scene}, {"safety": run["safety"]},
                   {"avatar": {"background": run["background"], "hp": run["body"]["hp"],
                               "max_hp": max_hp(run["body"]), "level": run["body"]["level"]}},
                   {"goals": [goal for goal in self.goals() if not goal["done"]]}]
        if "source" in self.world:
            records.insert(1, {"source": self.world["source"], "laws": self.world["laws"],
                               "risk": self.world["risk"], "constraints": run["constraints"]})
        if self.s["summon"]:
            records.insert(1, {"summon": self.public_summon()})
        if run["cooldown"] > run["clock"]:
            records.insert(1, {"cooldown_until": run["cooldown"]})
        if run.get("pending_injury"):
            records.insert(0, {"pending_injury": run["pending_injury"]})
        for npc in scene["present"]:
            person = run["people"][npc]
            records.append({"npc": npc, "name": person["name"], "role": person["role"], "motive": person["motive"]})
        for p in sorted(run["promises"].values(), key=lambda p: p["due"]):
            if p["status"] in ("open", "proposed", "overdue"):
                records.append({"promise": p})
        for npc in scene["present"]:
            person = run["people"][npc]
            older_knowledge = max(0, len(person["knowledge"]) - 5)
            older_relations = max(0, len(person["relations"]) - 3)
            if older_knowledge or older_relations:
                records.append({"npc": npc, "older_knowledge": older_knowledge, "older_relations": older_relations,
                                "lookup": "person"})
            for knowledge in person["knowledge"][-5:]:
                records.append({"npc": npc, "knows": knowledge})
            for relation in person["relations"][-3:]:
                records.append({"npc": npc, "relation": relation})
        for ability in scene["needed"]:
            if self.mastery(ability):
                records.append({"ability": ability, "mastery": self.mastery(ability), "usable": self.allowed(ability)})
        pages = [[]]
        budget = self.r["handoff_bytes"]
        expanded = []
        for index, record in enumerate(records):
            item = {**header, "next": 999999, "omitted": 999999, "records": [record]}
            if byte_size(item) <= budget:
                expanded.append(record)
            else:
                raw = encode(record)
                step = max(1, (budget-byte_size(header)-300)//6)
                chunks = [raw[i:i+step] for i in range(0,len(raw),step)]
                expanded.extend({"fragment_of": index, "part": i+1, "parts": len(chunks), "json_fragment": text}
                                for i,text in enumerate(chunks))
        for record in expanded:
            candidate = {**header, "page": len(pages)-1, "next": 999999, "omitted": len(expanded), "records": pages[-1]+[record]}
            if byte_size(candidate) > budget and pages[-1]:
                pages.append([])
            require(byte_size({**header, "next": 999999, "omitted": len(expanded), "records": [record]}) <= budget,
                    "개별 인계 항목 초과. 장면 및 사실을 분할하여 기록하세요")
            pages[-1].append(record)
        require(page < len(pages), "인계 페이지 없음")
        omitted = sum(len(p) for p in pages[page+1:])
        return {**header, "records": pages[page], "omitted": omitted,
                "next": page+1 if omitted else None}

    def recall(self, event):
        row = self.db.execute("SELECT run,data,public FROM events WHERE id=?", (event,)).fetchone()
        require(row and row[0] == self.run["id"] and row[2], "조회 가능한 사건 없음")
        return {"event": event, "data": json.loads(row[1])}

    def memory(self, event):
        row = self.db.execute("SELECT run,data,public FROM events WHERE id=?", (event,)).fetchone()
        require(row and row[2], "조회 가능한 경험 기억 없음")
        return {"event": event, "run": row[0], "owner": "이상현의 경험 기억",
                "data": json.loads(row[1])}

    def visits(self, offset=0):
        integer(offset)
        rows = self.db.execute("SELECT run,world,status FROM archive ORDER BY rowid DESC LIMIT 20 OFFSET ?",
                               (offset,)).fetchall()
        return {"archived": [{"run": rid, "world": self.c["worlds"][wid]["name"], "status": status}
                             for rid,wid,status in rows], "next_offset": offset+20 if len(rows)==20 else None}

    def person(self, npc, offset=0):
        integer(offset)
        require(npc in self.run["people"], "조회 가능한 인물 없음")
        data = self.run["people"][npc]
        records = [{"knowledge": k} for k in data["knowledge"]] + [{"relationship": r} for r in data["relations"]]
        return {"npc": npc, "name": data["name"], "records": records[offset:offset+5],
                "next_offset": offset+5 if offset+5 < len(records) else None}

    def history(self):
        return {"active": [{"run": rid, "world": self.c["worlds"][r["world"]]["name"], "status": r["status"]}
                           for rid,r in self.s["runs"].items()],
                "archived_count": self.db.execute("SELECT COUNT(*) FROM archive").fetchone()[0]}

    def timeline(self, before=None, limit=10, before_id=""):
        integer(limit, 1, 20)
        if before is None:
            before = self.version + 1
        integer(before, 1)
        rows = self.db.execute(
            "SELECT id,version,data FROM events WHERE run=? AND public=1 AND (version<? OR (version=? AND id<?)) "
            "ORDER BY version DESC,id DESC LIMIT ?", (self.run["id"], before, before, before_id, limit)).fetchall()
        return {"events": [{"id": eid, "version": ver, "data": json.loads(data)} for eid,ver,data in rows],
                "next_before": rows[-1][1] if rows else None,
                "next_id": rows[-1][0] if rows else None}

    def do_extend(self, world_id, spec=None):
        # 새 세계를 추가할 때 기존 정의와 보상 키는 고정한다.
        self.safe(earth=True)
        words(world_id, 64)
        require(world_id not in self.c["worlds"] and world_id.isascii() and world_id.isalnum(), "새 세계 ID 필요")
        work = work_registry().get(world_id)
        require(work, "작품 목록에 등록된 세계 필요")
        definition = work_world(world_id, work, self.c["worlds"]["earth"])
        require(spec is None or spec == definition, "등록 작품 정의 불일치")
        self.c["worlds"][world_id] = definition
        self.c["version"] += 1
        validate_settings(self.r, self.c)
        return {"registered": world_id, "catalog_version": self.c["version"]}

    def do_register_objective(self, objective, title, condition, prereq, cause):
        # 장기 플레이 중 새 사건을 등록한다. 이전 사건의 재명명은 인정하지 않는다.
        words(objective, 64); words(title, 100); words(condition, 300)
        self.evidence(cause)
        objectives = self.world["objectives"]
        fingerprint = [identity(title), identity(condition)]
        registry = self.s["objective_keys"].setdefault(self.run["world"], {})
        require(objective not in registry or registry[objective] == fingerprint, "기존 목표 계보와 불일치")
        known = list(registry.items()) + [(key, [identity(o["title"]), identity(o["condition"])])
                                          for key, o in objectives.items()]
        require(all(key == objective or (pair[0] != fingerprint[0] and pair[1] != fingerprint[1])
                    for key, pair in known), "이미 등록된 사건")
        require(objective.isascii() and objective.isalnum() and objective != "ending"
                and objective not in objectives
                and condition not in {obj["condition"] for obj in objectives.values()}
                and title not in {obj["title"] for obj in objectives.values()}, "새 목표 ID와 조건 필요")
        require(isinstance(prereq, list) and set(prereq) <= set(objectives), "선행 목표 오류")
        registry[objective] = fingerprint
        self.run.setdefault("objectives", {})[objective] = {"title": title, "condition": condition, "points": "milestone",
                                 "xp": 50, "prereq": prereq, "grant": [], "cause": cause}
        self.c["version"] += 1
        self.event({"type": "new_objective", "objective": objective, "cause": cause})
        return {"registered": objective}

    def do_register_ability(self, name, tier, law, kind, evidence, resource=None):
        words(name, 80)
        self.evidence(evidence)
        names = set(self.c["abilities"]) | set(self.earth["body"]["abilities"])
        for active in self.s["runs"].values():
            names.update(active.get("skills", {}))
        require(identity(name) not in {identity(n) for n in names} and tier in TIERS and law in self.world["laws"]
                and kind in ("기술", "특성"), "능력 정의 오류")
        require(resource is None or resource in self.world["resources"], "필요 자원 오류")
        definition = {"tier": tier, "law": law, "type": kind}
        if resource is not None:
            definition["resource"] = resource
        self.run.setdefault("skills", {})[name] = definition
        self.c["version"] += 1
        self.event({"type": "registered_ability", "ability": name, "evidence": evidence})
        return {"registered": name}

    def do_discover(self, observation, evidence):
        words(observation, 300)
        records = self.evidence(evidence)
        hidden = self.world["hidden"]
        require(observation == hidden["clue"] and any(observation in record.get("text","") for record in records),
                "발견 조건 미충족")
        key = "discover/" + self.run["id"]
        require(self.db.execute("INSERT OR IGNORE INTO claims VALUES(?,?,?,0)",
                                (key,self.run["id"],evidence[-1])).rowcount, "이미 확인한 원인")
        event = self.event({"type":"discovery","text":hidden["cause"],"evidence":evidence})
        return {"discovered": hidden["cause"], "event":event}



ACTIONS = {name[3:] for name in dir(Game) if name.startswith("do_")}


def execute(path, request, *, seed=None, backup=True):
    require(isinstance(request, dict) and set(request) == {"campaign", "run", "expected_version", "request_id", "action", "args"},
            "요청 형식 오류")
    words(request["request_id"], 128)
    integer(request["expected_version"])
    require(request["action"] in ACTIONS and isinstance(request["args"], dict), "등록 명령 없음")
    payload = encode(request)
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        state, version = read_state(db)
        require(request["campaign"] == state["campaign"], "캠페인 불일치")
        existing = db.execute("SELECT request,result FROM receipts WHERE id=?", (request["request_id"],)).fetchone()
        if existing:
            require(existing[0] == payload, "요청 ID 충돌")
            db.rollback()
            return json.loads(existing[1])
        require(version == request["expected_version"], "오래된 상태 버전")
        require(not state["terminated"], "종료된 캠페인")
        require(request["run"] == state["active"], "활성 회차 불일치")
        require(not state["runs"][state["active"]].get("pending_injury") or request["action"] == "injury",
                "치명상 피해 판정 필요")
        if backup:
            # 예약 쓰기 잠금 동안 별도 읽기 연결로 커밋된 직전 버전을 복제한다.
            backup_file(path, Path(str(path) + f".backup{version % 3}"), replace=True)
        game = Game(db, state, version+1, random.Random(seed) if seed is not None else None)
        method = getattr(game, "do_" + request["action"])
        try:
            inspect.signature(method).bind(**request["args"])
        except TypeError:
            raise Rejected("명령 인수 불일치") from None
        result = method(**request["args"])
        response = {"ok": True, "version": version+1, "campaign": state["campaign"], "run": state["active"],
                    "points": state["points"], "result": result}
        db.execute("UPDATE meta SET data=?, version=? WHERE id=1", (encode(state), version+1))
        db.execute("INSERT INTO receipts VALUES(?,?,?,?)", (request["request_id"], payload, encode(response), version+1))
        read_state(db)
        db.commit()
        return response
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def view(path, kind, **kwargs):
    db = connect(path, True)
    try:
        db.execute("BEGIN")
        state, version = read_state(db, full=kind == "verify")
        game = Game(db, state, version)
        if kind == "verify":
            return {"ok": True, "campaign": state["campaign"], "version": version, "schema": SCHEMA,
                    "last_scene": game.run["scene"]["event"], "run": game.run["id"]}
        if kind == "receipt":
            row = db.execute("SELECT result FROM receipts WHERE id=?", (kwargs["request_id"],)).fetchone()
            require(row, "영수증 없음")
            return json.loads(row[0])
        if kind == "latest":
            row = db.execute("SELECT id,request,result FROM receipts ORDER BY version DESC LIMIT 1").fetchone()
            if row is None:
                return {"version":0,"receipt":None}
            return {"request_id":row[0],"action":json.loads(row[1])["action"],"receipt":json.loads(row[2])}
        methods = {"handoff": game.handoff, "status": game.status, "candidates": game.candidates,
                   "history": game.history, "recall": game.recall, "discard_quote": game.discard_quote,
                   "entry_quote": game.preview_entry, "goals": game.goals, "timeline": game.timeline,
                   "person": game.person, "transfer_quote": game.transfer_quote,
                   "memory": game.memory, "visits": game.visits}
        require(kind in methods, "조회 종류 오류")
        return methods[kind](**kwargs)
    finally:
        db.close()


def backup_file(source, destination, replace=False):
    destination = Path(destination)
    require(replace or not destination.exists(), "백업 대상 존재")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        temp = Path(folder) / "copy.db"
        src = connect(source, True)
        dst = sqlite3.connect(temp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        info = view(temp, "verify")
        if replace:
            os.replace(temp, destination)
        else:
            with destination.open("xb") as file:
                file.write(temp.read_bytes())
        return info


BUNDLE_FILES = ("playlife.py", "rules.json", "catalog.json", "works.json", "GUIDE.md", "README.md")


def export_bundle(source, destination):
    destination = Path(destination)
    require(not destination.exists(), "내보내기 대상 존재")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / "campaign.db"
        info = backup_file(source, db)
        files = {"campaign.db": db.read_bytes(),
                 "handoff.json": encode(view(db, "handoff")).encode("utf-8")}
        for name in BUNDLE_FILES:
            files[name] = (ROOT / name).read_bytes()
        manifest = {**info, "files": {n: {"size": len(b), "sha256": hashlib.sha256(b).hexdigest()}
                                     for n,b in files.items()}}
        with destination.open("xb") as output, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
            for n,b in files.items():
                z.writestr(n,b)
            z.writestr("manifest.json", encode(manifest))
        return info


def import_bundle(source, destination):
    destination = Path(destination)
    require(not destination.exists(), "기존 저장 파일은 덮어쓸 수 없음")
    with zipfile.ZipFile(source) as z:
        names = z.namelist()
        expected = {"manifest.json", "campaign.db", "handoff.json", *BUNDLE_FILES}
        require(len(names) == len(set(names)) and set(names) in (expected, expected - {"works.json"}),
                "백업 구성 오류")
        require(sum(i.file_size for i in z.infolist()) <= 200_000_000, "백업 크기 초과")
        manifest = json.loads(z.read("manifest.json"))
        require(set(manifest["files"]) == set(names)-{"manifest.json"}, "백업 목록 오류")
        for n,meta in manifest["files"].items():
            data = z.read(n)
            require(len(data) == meta["size"] and hashlib.sha256(data).hexdigest() == meta["sha256"], "백업 해시 오류")
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "campaign.db"
            db.write_bytes(z.read("campaign.db"))
            info = view(db, "verify")
            require(all(info[k] == manifest[k] for k in ("campaign", "version", "schema", "last_scene", "run")),
                    "백업 메타 불일치")
            return backup_file(db, destination)


def path_arg(value):
    return Path(value)


def main():
    parser = argparse.ArgumentParser(description="PlayLife 채팅 진행 엔진")
    parser.add_argument("--db", type=path_arg, default=ROOT / "saves" / "main.db")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new")
    new.add_argument("--name", default="이상현")
    example = sub.add_parser("example")
    example.add_argument("--name", default="예시")
    sub.add_parser("actions")
    for cmd in ("status", "candidates", "history", "verify", "goals", "latest"):
        sub.add_parser(cmd)
    handoff = sub.add_parser("handoff")
    handoff.add_argument("--page", type=int, default=0)
    handoff.add_argument("--version", type=int)
    recall = sub.add_parser("recall")
    recall.add_argument("event")
    memory = sub.add_parser("memory")
    memory.add_argument("event")
    visits = sub.add_parser("visits")
    visits.add_argument("--offset", type=int, default=0)
    receipt = sub.add_parser("receipt")
    receipt.add_argument("request_id")
    timeline = sub.add_parser("timeline")
    timeline.add_argument("--before", type=int)
    timeline.add_argument("--limit", type=int, default=10)
    timeline.add_argument("--before-id", default="")
    person = sub.add_parser("person")
    person.add_argument("npc")
    person.add_argument("--offset", type=int, default=0)
    discard = sub.add_parser("discard_quote")
    discard.add_argument("run")
    for cmd in ("apply", "entry_quote", "transfer_quote"):
        action = sub.add_parser(cmd)
        action.add_argument("--file", type=path_arg)
    for cmd in ("backup", "export", "import", "restore"):
        filecmd = sub.add_parser(cmd)
        filecmd.add_argument("file", type=path_arg)
    args = parser.parse_args()
    try:
        cmd = args.command
        if cmd == "new":
            require("examples" not in args.db.resolve().parts, "예시 경로 사용 불가")
            result = create(args.db, args.name)
        elif cmd == "example":
            require("examples" in args.db.resolve().parts, "examples 폴더에 별도 저장하세요")
            result = create(args.db, args.name, seed=42, example=True)
        elif cmd == "actions":
            result = {a: str(inspect.signature(getattr(Game,"do_"+a))) for a in sorted(ACTIONS)}
        elif cmd == "apply":
            req = read_json(args.file) if args.file else json.load(sys.stdin)
            result = execute(args.db, req)
        elif cmd in ("entry_quote", "transfer_quote"):
            req = read_json(args.file) if args.file else json.load(sys.stdin)
            result = view(args.db, cmd, **req)
        elif cmd == "handoff":
            result = view(args.db, cmd, page=args.page)
            require(args.page == 0 or args.version == result["version"], "인계 버전 확인 필요")
        elif cmd in ("recall", "memory"):
            result = view(args.db, cmd, event=args.event)
        elif cmd == "visits":
            result = view(args.db, cmd, offset=args.offset)
        elif cmd == "receipt":
            result = view(args.db, cmd, request_id=args.request_id)
        elif cmd == "timeline":
            result = view(args.db, cmd, before=args.before, limit=args.limit, before_id=args.before_id)
        elif cmd == "person":
            result = view(args.db, cmd, npc=args.npc, offset=args.offset)
        elif cmd == "discard_quote":
            result = view(args.db, cmd, rid=args.run)
        elif cmd == "backup":
            result = backup_file(args.db, args.file)
        elif cmd == "export":
            result = export_bundle(args.db, args.file)
        elif cmd == "import":
            result = import_bundle(args.file, args.db)
        elif cmd == "restore":
            result = backup_file(args.file, args.db)
        else:
            result = view(args.db, cmd)
        print(encode(result))
        return 0
    except Rejected as error:
        print(encode({"ok": False, "error": str(error)}))
        return 2
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        # 저장 원문 또는 예외의 내부 SQL·비공개 값은 출력하지 않는다.
        print(encode({"ok": False, "error": "저장 파일 또는 입력 형식 오류. 원본 보존 및 검증 필요"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())



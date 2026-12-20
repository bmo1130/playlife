import json
import uuid
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCHEMA = 20
TIERS = ("기초", "희귀", "전설")


class Rejected(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Rejected(message)


def integer(value, minimum=0, maximum=None):
    require(
        type(value) is int
        and value >= minimum
        and (maximum is None or value <= maximum),
        "정수 범위 오류",
    )
    return value


def words(value, limit=1000):
    require(
        isinstance(value, str) and value.strip() and len(value) <= limit,
        "문자열 범위 오류",
    )
    return value


def identity(value):
    text = unicodedata.normalize("NFKC", words(value)).casefold()
    key = "".join(
        ch for ch in text if not ch.isspace() and unicodedata.category(ch) != "Cf"
    )
    require(key, "빈 식별자")
    return key


def encode(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def byte_size(value):
    return len(encode(value).encode("utf-8"))


DDL = """
CREATE TABLE state(data TEXT NOT NULL, digest TEXT NOT NULL);
CREATE TABLE receipts(id TEXT PRIMARY KEY, request TEXT, response TEXT);
CREATE TABLE ledger(seq INTEGER PRIMARY KEY, delta INTEGER, reason TEXT);
CREATE TABLE claims(work TEXT, event TEXT, points INTEGER, PRIMARY KEY(work,event));
CREATE TABLE milestones(run TEXT, event TEXT, basis TEXT, minute INTEGER, points INTEGER,
 PRIMARY KEY(run,event));
CREATE TABLE archive(id TEXT PRIMARY KEY, status TEXT, data TEXT);
CREATE TABLE people(run TEXT, id TEXT, data TEXT, PRIMARY KEY(run,id));
CREATE TABLE events(seq INTEGER PRIMARY KEY, run TEXT, id TEXT, minute INTEGER,
 text TEXT, public INTEGER, importance INTEGER, source TEXT, summary TEXT, UNIQUE(run,id));
CREATE INDEX recent ON events(run,public,seq);
CREATE INDEX important ON events(run,public,importance,seq);
CREATE TABLE knowledge(run TEXT, npc TEXT, seq INTEGER, PRIMARY KEY(run,npc,seq));
CREATE TABLE lessons(run TEXT, event TEXT, PRIMARY KEY(run,event));
CREATE TABLE acquisitions(run TEXT, event TEXT, item TEXT, PRIMARY KEY(run,event,item));
"""


def new_body(rules, profile):
    stats = {**rules["start"]["stats"], **profile.get("stats", {})}
    for k, v in stats.items():
        words(k)
        integer(v)
    maximum = 10 + 4 * stats["체력"]
    return dict(
        stats=stats,
        hp=integer(profile.get("hp", maximum), 1, maximum),
        level=1,
        xp=0,
        choices=0,
    )


def world(rules, work, profile):
    return dict(
        work=work,
        profile=profile,
        body=new_body(rules, profile),
        time=0,
        safe=True,
        scene=None,
        present=[],
        laws={},
        resources={},
        compatibility={},
        abilities={},
        quests={},
        constraints=[],
        ending=None,
        revival=None,
    )


def initial(name):
    rules = read_json(ROOT / "rules.json")
    require(rules["version"] == SCHEMA, "규칙 버전 오류")
    for pool in rules["draw"].values():
        require(
            len(pool["weights"]) == len(TIERS)
            and sum(integer(w) for w in pool["weights"]) == 100,
            "확률 오류",
        )
    earth = world(rules, "earth", {"name": words(name), "setting": "현대 헌터 지구"})
    return dict(
        schema=SCHEMA,
        campaign=uuid.uuid4().hex,
        version=0,
        rules=rules,
        points=0,
        dust=0,
        active="earth",
        runs={"earth": earth},
        offers=[],
        plans={},
        refresh="initial",
        shop=None,
        pending=None,
        items={},
        contracts={},
        summon=None,
        cooldown=0,
        terminated=False,
    )


class Base:
    def __init__(self, db, state):
        self.db, self.s, self.rules = db, state, state["rules"]

    @property
    def rid(self):
        return self.s["active"]

    @property
    def run(self):
        return self.s["runs"][self.rid]

    @property
    def earth(self):
        return self.s["runs"]["earth"]

    def safe(self, home=False):
        require(
            self.run["safe"] and (not home or self.rid == "earth"), "안전한 위치 필요"
        )

    def pay(self, cost, reason):
        require(type(cost) is int and self.s["points"] >= cost, "잔액 부족")
        if cost:
            self.s["points"] -= cost
            self.db.execute(
                "INSERT INTO ledger(delta,reason) VALUES(?,?)", (-cost, reason)
            )
        return cost

    def slots(self):
        return min(5, 1 + (self.earth["body"]["level"] - 1) // 5)

    def stats(self):
        stats = self.run["body"]["stats"].copy()
        if self.rid != "earth":
            home = self.earth["body"]["stats"]
            for k in stats:
                base = self.rules["start"]["stats"].get(k, 0)
                stats[k] += max(0, home.get(k, base) - base)
                stats[k] = min(
                    stats[k], self.run["profile"].get("caps", {}).get(k, stats[k])
                )
        return stats

    def do_allocate(self, stat):
        b = self.run["body"]
        require(b["choices"] and stat in b["stats"], "분배 불가")
        b["choices"] -= 1
        b["stats"][stat] += 1
        return self.stats()

    def advance(self, minutes):
        self.run["time"] += integer(minutes)
        summon = self.s["summon"]
        if summon and minutes >= summon["left"]:
            minutes -= summon["left"]
            self.do_dismiss()
        elif summon:
            summon["left"] -= minutes
        self.s["cooldown"] = max(0, self.s["cooldown"] - minutes)

    def info(self):
        return dict(
            campaign=self.s["campaign"],
            schema=SCHEMA,
            version=self.s["version"],
            run=self.rid,
            last_scene=self.run["scene"],
        )

    def q_status(self):
        return dict(
            **self.info(),
            points=self.s["points"],
            dust=self.s["dust"],
            slots=self.slots(),
            time=self.run["time"],
            safe=self.run["safe"],
            body=self.run["body"],
            effective=self.stats(),
            max_hp=10 + 4 * self.stats()["체력"],
            pending=self.s["pending"],
            hazards=self.run.get("hazards", []),
            terminated=self.s["terminated"],
            refresh=self.s["refresh"],
            summon=self.s["summon"],
            cooldown=self.s["cooldown"],
        )

    def verify(self):
        require(
            self.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "DB 손상"
        )
        require(
            self.db.execute("SELECT coalesce(sum(delta),0) FROM ledger").fetchone()[0]
            == integer(self.s["points"]),
            "원장 불일치",
        )
        require(
            self.db.execute("SELECT count(*) FROM receipts").fetchone()[0]
            == self.s["version"],
            "버전 불일치",
        )
        require(len(self.s["runs"]) - 1 <= self.slots(), "슬롯 오류")
        require(
            self.db.execute("SELECT coalesce(sum(points),0) FROM claims").fetchone()[0]
            == self.db.execute(
                "SELECT coalesce(sum(delta),0) FROM ledger WHERE delta>0"
            ).fetchone()[0],
            "정산 기록 불일치",
        )
        require(
            not self.db.execute("""SELECT 1 FROM knowledge k LEFT JOIN events e
                 ON e.seq=k.seq AND e.run=k.run LEFT JOIN people p ON p.run=k.run AND p.id=k.npc
                 WHERE p.id IS NULL OR e.seq IS NULL LIMIT 1""").fetchone(),
            "기억 참조 오류",
        )
        for rid, r in self.s["runs"].items():
            if r["scene"]:
                require(
                    self.db.execute(
                        "SELECT 1 FROM events WHERE run=? AND id=?", (rid, r["scene"])
                    ).fetchone(),
                    "장면 유실",
                )
            integer(r["body"]["hp"], 0 if self.s["terminated"] else 1)
        for i, item in self.s["items"].items():
            require(item["owner"] in {*self.s["runs"], "vault"}, "소유권 오류")
            seen = set()
            while item["parent"] is not None:
                parent = item["parent"]
                container = self.s["items"].get(parent)
                require(
                    parent not in seen
                    and container
                    and container.get("container")
                    and container["owner"] == item["owner"],
                    "물품 연결 오류",
                )
                seen.add(parent)
                item = container
        return self.info()

"""1단계 전용. 부모가 임시 DB를 만들고 자식은 기존 DB만 연다."""
import json
import random
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve()
R = json.loads(HERE.with_name("rules.json").read_text(encoding="utf8"))
WORLDS = ["유리항", "소금숲", "돌비늘 섬", "별우물"]
EVENT = "유리항/북문"


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def reward(db):
    with db:
        if db.execute("INSERT OR IGNORE INTO claims VALUES (?)", (EVENT,)).rowcount:
            db.execute("UPDATE game SET points=points+?", (R["rewards"]["milestone"],))
            return True
        return False


def resume(path):
    with closing(sqlite3.connect(Path(path).as_uri() + "?mode=rw", uri=True)) as db:
        offers, active, before = db.execute("SELECT * FROM game").fetchone()
        assert active == "유리항" and active in json.loads(offers)
        paid = reward(db)
        after = db.execute("SELECT points FROM game").fetchone()[0]
        assert not paid and before == after == R["start"]["points"] + R["rewards"]["milestone"]
        print("복원", active, before, "중복 지급", paid, "잔액", after)


def handoff(data):
    scene = data["scene"]
    npc = data["people"][scene["with"]]
    return encode({
        "규칙": "본인 결정 존중, 타 세계 정지, 안전 시 이탈, 수치 변경은 검증 후 확정",
        "회차": "A1", "버전": 3, "아바타": "이상현·수문 견습·체력 30/30",
        "장면": scene, "인물": npc, "목표": "만조 전 남문 점검",
        "미결": data["events"][npc["약속"]], "능력": "매듭술 12/100"
    }).encode("utf8")


def sizes():
    data = {"scene": {"시각": "3일 16:10", "위치": "북문", "with": "다온",
                      "직전": "빗장이 걸렸다. 다온이 밧줄을 내밀었다."},
            "people": {"다온": {"역할": "수문지기", "동기": "막내의 첫 야간 근무를 돕고 싶다",
                              "아는 일": "상현이 북문을 고치는 것을 봤다", "약속": "A1:E1"}},
            "events": {"A1:E1": "상현이 오늘 17시 다온과 교대하기로 했다."},
            "archive": {}}
    base = handoff(data)
    assert len(base) <= R["handoff_bytes"]
    for key in ("archive", "events"):
        for n in (1, 10, 100):
            while len(data[key]) < n:
                i = len(data[key]) + 1
                data[key][f"{key}:{i}"] = "완결된 별개 사건" * 30
            body = handoff(data)
            assert body == base
            print(key, n, "원본 B", len(encode(data).encode()), "인계 B", len(body),
                  "글자", len(body.decode()), "동일", body == base)
        if key == "archive":
            data[key].clear()
    data["events"]["A1:E1"] = "교대 취소"
    assert handoff(data) != base


def check_rules():
    for name, pool in R["draw"].items():
        w = pool["weights"]
        assert len(w) == len(R["tiers"]) == 3 and all(type(x) is int and x > 0 for x in w)
        assert sum(w) == 100
        print(name, sum(w), "% 등급별 첫 성공 기대 P",
              [str(Fraction(pool["cost"] * 100, x)) for x in w])
    r = R["rewards"]
    p = R["start"]["points"]
    early = p + r["milestone"] - R["inherit"]["기초"]
    failures = p + r["earth_first"] - R["offer"]["refresh"]
    total = r["milestone"] + r["ending"]
    long = p + 10 * (total + total * r["constraint_percent"] // 100
                     - R["inherit"]["희귀"] - R["draw"]["고급"]["cost"])
    print("성공/실패/장기 P", early, failures, long)


def main():
    offers = random.Random(42).sample(WORLDS, R["offer"]["count"])
    active = "유리항"
    assert active in offers
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "probe.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE game(offers TEXT, active TEXT, points INTEGER)")
            db.execute("CREATE TABLE claims(id TEXT PRIMARY KEY)")
            db.execute("INSERT INTO game VALUES (?, ?, ?)", (encode(offers), active, R["start"]["points"]))
            paid = reward(db)
            assert paid
            print("후보", offers, "입장", active, "P", R["start"]["points"], "→",
                  db.execute("SELECT points FROM game").fetchone()[0], flush=True)
        subprocess.run([sys.executable, "-X", "utf8", str(HERE), str(path)], check=True)
    sizes()
    check_rules()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("검증에는 최적화 옵션을 끄세요.")
    if len(sys.argv) == 1:
        main()
    else:
        resume(sys.argv[1])

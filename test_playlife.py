"""모든 콘텐츠는 테스트 요청으로만 공급한다."""

from pathlib import Path
import tempfile
import unittest
import time
import sqlite3
import subprocess
import json
import sys
import uuid
from unittest.mock import patch
import playlife as p


def works(*names):
    return [dict(title=n, medium="소설", genre="모험", risk="높음") for n in names]


cards = works("해저 이만 리", "보물섬", "로빈슨 크루소")
work = "해저이만리"
hero = dict(
    mode="빙의",
    name="네모 선장",
    when="출항 전",
    description="잠수함 지휘",
    race="인간",
    job="선장",
    stats={"체력": 8},
    abilities=[dict(id="sea:nav", name="항법")],
    items=[dict(name="항해일지")],
)
local = dict(
    mode="편입",
    name="해진",
    when="출항 전",
    description="양식장 견습",
    race="해류인",
    job="조류 감식사",
    value={"job": 3},
)
outsider = dict(mode="외부인", name="이상현", when="출항 전", description="부두 진입")
skill = dict(id="sea:echo", name="울림", cost={"공명": 2})


def scene(id="dock", **kw):
    return ("scene", dict(id=id, text="항구에 도착했다", safe="정박 확인", **kw))


def award(id):
    return [scene(id), ("achievement", dict(event=id, basis="인명 구조"))]


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "a.db"
        self.state = p.create(self.db)

    def q(self, kind="status", **kw):
        return p.view(self.db, kind, **kw)

    def act(self, *steps):
        self.state = p.apply(
            self.db, self.state, uuid.uuid4().hex, *steps, backup=False
        )
        return self.state["result"][-1]

    def fail(self, *steps):
        before = self.q()
        with self.assertRaises(p.Rejected):
            self.act(*steps)
        self.assertEqual(before, self.q())

    def start(self, profile=hero, **kw):
        self.act(("offers", dict(works=cards)))
        self.act(("plans", dict(work=work, options=[profile])))
        self.act(("enter", dict(work=work, **kw)))
        return self.state["run"]

    def test_journey(self):
        self.assertEqual(self.q("candidates")["offers"], [])
        rid = self.start()
        self.assertEqual(self.q()["effective"]["체력"], 8)
        self.assertIn("sea:nav", self.q("abilities"))
        self.act(
            ("law", dict(id="압력파", description="심해 진동으로 소통")),
            ("resource", dict(id="공명", delta=4, maximum=5)),
            scene(),
            (
                "train",
                dict(
                    event="dock",
                    ability=skill,
                    minutes=525600,
                    gain=50,
                    development="반사파 판독",
                ),
            ),
        )
        self.assertEqual(self.q()["points"], 0)
        self.assertEqual(self.q("goals"), {})
        self.fail(("train", dict(event="dock", ability="sea:echo", minutes=30)))
        self.fail(("achievement", dict(event="dock", basis="반복")))
        self.fail(("train", dict(event="dock", ability="sea:echo", minutes=0)))
        self.act(
            ("use", dict(id="sea:echo", basis="수중")),
            ("scene", dict(id="fight", text="기습을 격퇴", hazards=["추격"], damage=6)),
        )
        self.fail(("return", {}))
        self.assertEqual(self.q("world")["resources"]["공명"]["amount"], 2)
        item = self.act(
            (
                "acquire",
                dict(
                    item=dict(name="해구 유리", special=True, grams=1200), event="fight"
                ),
            )
        )
        self.fail(("acquire", dict(item=dict(name="해구 유리"), event="fight")))
        self.fail(
            ("achievement", dict(event="fight", basis="격퇴")),
            ("use", dict(id="missing", basis="오류")),
        )
        self.act(("achievement", dict(event="fight", basis="격퇴")), scene("port"))
        self.fail(("achievement", dict(event=" FIGHT ", basis="다시")))
        self.fail(("return", dict(items=[item, item])))
        self.act(("return", dict(items=[item])))
        self.assertEqual(self.q()["time"], 0)
        self.assertEqual(self.q()["points"], 24)
        self.act(("inherit", dict(run=rid, id="sea:echo")))
        self.fail(("use", dict(id="sea:echo", basis="미판정")))
        self.act(("revisit", dict(run=rid)))
        self.assertEqual(self.q()["time"], 525600)
        self.assertEqual(self.q()["body"]["hp"], 36)
        self.act(
            ("quest", dict(id="q", title="수리", condition="보강")),
            ("abandon", dict(id="q")),
            ("note", dict(id="change", text="대신 항로를 공개했다", importance=5)),
        )
        self.assertIsNone(self.q("world")["ending"])
        ending = ("ending", dict(event="change", record="새 항로의 시대", agreed=True))
        self.act(ending)
        self.fail(ending)
        self.assertEqual(self.q()["refresh"], "free")
        self.act(("return", {}))
        self.act(("offers", dict(works=works("보물섬", "로빈슨 크루소", "모비 딕"))))
        self.act(("revisit", dict(run=rid)))
        self.act(
            scene("later"),
            ("train", dict(event="later", minutes=60, ability="sea:echo")),
            ("return", {}),
        )
        self.act(("inherit", dict(run=rid, id="sea:echo")))
        self.fail(("inherit", dict(run=rid, id="sea:echo")))
        self.fail(("discard", dict(run=rid, confirm=False)))
        self.act(("discard", dict(run=rid, confirm=self.q("loss", run=rid)["confirm"])))
        self.assertEqual(self.q("abilities")["sea:echo"]["mastery"], 51)
        self.assertIn(item, self.q("inventory"))
        self.q("verify")

    def test_plans_refresh(self):
        self.fail(("offers", dict(works=works("A", " a ", "b"))))
        self.act(("offers", dict(works=cards)))
        self.fail(("offers", dict(works=works("다른 작품", "보물섬", "모비 딕"))))
        plan = ("plans", dict(work=work, options=[local, hero, outsider]))
        with patch("worlds.random.randrange", return_value=1):
            self.act(plan)
        self.fail(plan)
        self.assertGreater(self.q("entry", work=work, choice=0)["cost"], 5)
        self.fail(("enter", dict(work=work, choice=0)))
        self.act(*award("earth"))
        self.act(("offers", dict(works=works("모비 딕", "보물섬", "로빈슨 크루소"))))
        self.assertEqual(self.q()["points"], 5)

    def test_two_worlds(self):
        for n in range(15):
            self.act(*award(str(n)))
        self.assertEqual(self.q()["slots"], 2)
        rid = self.start(local)
        self.assertEqual(self.q("world")["profile"]["race"], "해류인")
        self.act(
            scene(minutes=100),
            ("learn", dict(event="dock", ability=skill)),
            ("return", {}),
        )
        self.act(("plans", dict(work="보물섬", options=[outsider])))
        self.act(("enter", dict(work="보물섬")))
        self.act(
            scene(minutes=50),
            ("learn", dict(event="dock", ability=dict(id="b", name="울림"))),
        )
        self.assertEqual(self.q("runs")[rid]["time"], 100)
        self.assertNotIn("sea:echo", self.q("abilities"))
        self.assertEqual(self.q()["time"], 50)

    def test_draw(self):
        draw = ("draw", dict(pool="일반"))
        self.fail(draw)
        self.act(*award("a"))
        with patch("economy.random.choices", return_value=["기초"]):
            pending = self.act(draw)
            self.fail(draw)
            self.assertEqual(self.q("handoff")["pending"], pending)
            spec = dict(id="b", name="청음", tier="기초")
            claim = ("claim", dict(id=pending["id"], kind="ability", spec=spec))
            self.fail(
                (
                    "claim",
                    dict(
                        id=pending["id"], kind="ability", spec=dict(spec, tier="전설")
                    ),
                )
            )
            self.act(claim)
            self.fail(claim)
            self.act(
                ("claim", dict(id=self.act(draw)["id"], kind="ability", spec=spec))
            )
            self.assertEqual(self.q()["dust"], 1)

    def test_shop_and_inventory(self):
        self.act(*award("a"))
        stock = (
            "stock",
            dict(
                products={
                    "x": dict(
                        kind="item",
                        price=5,
                        stock=1,
                        spec=dict(name="통", container=True),
                    )
                }
            ),
        )
        self.act(stock)
        self.fail(stock)
        box = self.act(("buy", dict(id="x")))
        self.fail(("buy", dict(id="x")))
        ore = self.act(
            ("acquire", dict(item=dict(name="광석", special=True, qty=2), event="a"))
        )
        self.act(("pack", dict(item=ore, container=box)))
        self.fail(("vault", dict(items=[ore])))
        self.assertEqual(self.act(("vault", dict(items=[box]))), 6)
        self.act(("vault", dict(items=[box], withdraw=True)))
        self.assertEqual(self.q()["points"], 9)

    def test_death(self):
        rid = self.start()
        lethal = ("scene", dict(id="end", text="치명상", damage=99))
        self.act(lethal)
        self.assertNotIn(rid, self.q("runs"))
        stone = self.act(
            scene(),
            (
                "acquire",
                dict(event="dock", item=dict(name="기적", special=True, revival=True)),
            ),
        )
        self.act(("equip", dict(item=stone)), lethal)
        self.assertEqual(self.q()["body"]["hp"], 1)
        self.act(("scene", dict(id="die", text="추락", damage=1)))
        self.assertTrue(self.q()["terminated"])
        self.fail(scene("again"))

    def test_contract_and_privacy(self):
        rid = self.start()
        c = self.act(
            ("npc", dict(id="n", name="갑", stats={"체력": 99}, secret="기밀")),
            scene(present=["n"]),
            ("note", dict(id="lie", text="기밀", known=["n"], public=False)),
            ("contract", dict(npc="n", purpose="구조", risk="침수", consent=True)),
        )
        self.assertNotIn("기밀", str(self.q("handoff")))
        self.assertEqual(self.q("person", id="n"), "갑")
        self.fail(("note", dict(id="lie", text="중복")))
        self.act(("return", {}))
        self.act(
            ("summon", dict(contract=c, purpose="구조", risk="침수", consent=True))
        )
        self.assertEqual(self.q("summon", gm=True)["체력"], 5)
        self.act(
            ("summon_act", dict(consent=True, experience="구조 완료")),
            scene(minutes=31),
        )
        self.assertEqual(self.q()["cooldown"], 179)
        self.act(("revisit", dict(run=rid)))
        self.assertIn("기밀", str(self.q("person", gm=True, id="n")["memory"]))

    def test_recovery(self):
        old = self.state
        s = p.apply(self.db, old, "req", scene())
        self.assertEqual(s, p.apply(self.db, old, "req", scene()))
        with self.assertRaises(p.Rejected):
            p.apply(self.db, old, "stale", scene("new"))
        self.assertEqual(p.view(str(self.db) + ".backup0")["version"], 0)
        z = self.db.with_suffix(".zip")
        b = self.db.with_name("b.db")
        p.export_bundle(self.db, z)
        p.import_bundle(z, b)
        output = subprocess.check_output(
            [sys.executable, "-X", "utf8", "playlife.py", "--db", str(b), "handoff"],
            cwd=p.ROOT,
        )
        self.assertEqual(json.loads(output), self.q("handoff"))
        db = sqlite3.connect(b)
        db.execute("DELETE FROM receipts")
        db.commit()
        db.close()
        with self.assertRaises(p.Rejected):
            p.view(b, "verify")

    def test_scale(self):
        steps = []
        for i in range(3000):
            steps.extend(
                [
                    ("npc", dict(id=str(i), name=str(i))),
                    (
                        "note",
                        dict(
                            id=str(i),
                            text="긴 사건 기록" * 10,
                            known=[str(i)],
                            importance=i % 5,
                        ),
                    ),
                ]
            )
        self.act(*steps)
        self.act(("summarize", dict(id="2999", summary="요약")))
        start = time.perf_counter()
        for _ in range(20):
            self.assertLessEqual(len(p.encode(self.q("handoff")).encode()), 4096)
            self.assertIn("요약", str(self.q("person", gm=True, id="2999")))
        elapsed = time.perf_counter() - start
        print("20 handoff + person:", round(elapsed, 3), "s")
        self.assertLess(elapsed, 5)
        self.assertEqual(self.q("event", id="2999")["text"], "긴 사건 기록" * 10)

    def test_constraints_and_lineage(self):
        self.act(scene(), ("learn", dict(event="dock", ability=skill)))
        rid = self.start(
            local, compatibility={"sea:echo": True}, constraints=["sea:echo"]
        )
        self.fail(("use", dict(id="sea:echo", basis="금지")))
        self.act(
            ("quest", dict(id="save", title="구조", condition="이송 완료")),
            scene("save"),
        )
        claim = (
            "achievement",
            dict(event="save", basis="음파 없이 구조", constrained=["sea:echo"]),
        )
        self.assertEqual(self.act(("achievement", dict(claim[1], quest="save"))), 36)
        self.assertEqual(self.q("achievements")[0][-1], 36)
        self.assertIsNone(self.q("world")["ending"])
        self.act(("scene", dict(id="dead", text="사망", damage=99)))
        self.act(("enter", dict(work=work)))
        self.assertNotEqual(rid, self.state["run"])
        self.act(scene("save"))
        self.fail(("achievement", dict(event="save", basis="다시")))
        self.assertEqual(self.q()["points"], 36)
        self.q("verify")

    def test_craft_ban_and_balance(self):
        self.start(local)
        ore = self.act(
            scene(),
            (
                "acquire",
                dict(event="dock", item=dict(name="결정", grams=1200, special=True)),
            ),
        )
        result = self.act(
            ("craft", dict(event="dock", inputs=[ore], product=dict(name="장식")))
        )
        self.assertEqual(self.q("transfer", items=[result]), 6)
        self.fail(("return", dict(items=[result])))
        self.act(
            *award("rescue"),
            ("import_rule", dict(item=result, allowed=False, basis="격리")),
            ("return", dict(items=[result])),
        )
        self.fail(
            (
                "revisit",
                dict(
                    run=next(r for r in self.q("runs") if r != "earth"), items=[result]
                ),
            )
        )
        self.assertIn(result, self.q("inventory"))

    def test_upgrade_and_resources(self):
        self.act(scene(), ("train", dict(event="dock", stat="집중", minutes=60)))
        self.assertEqual(self.q()["effective"]["집중"], 6)
        self.act(
            ("resource", dict(id="공명", delta=2, maximum=2)),
            ("learn", dict(event="dock", ability=skill)),
        )
        self.fail(
            ("use", dict(id="sea:echo", basis="파동")),
            ("use", dict(id="sea:echo", basis="고갈")),
        )
        self.assertEqual(self.q("world")["resources"]["공명"]["amount"], 2)
        self.act(*award("a"), ("allocate", dict(stat="체력")))
        self.assertEqual(self.q()["max_hp"], 34)
        self.assertEqual(self.q()["body"]["hp"], 30)

    def test_pending_bundle(self):
        self.act(*award("a"), *award("b"))
        result = self.act(("draw", dict(pool="고급")))
        z = self.db.with_suffix(".zip")
        p.export_bundle(self.db, z)
        self.db = self.db.with_name("next.db")
        p.import_bundle(z, self.db)
        self.assertEqual(result, self.q()["pending"])
        key = self.act(
            (
                "claim",
                dict(
                    id=result["id"],
                    kind="item",
                    spec=dict(name="지도", tier=result["tier"]),
                ),
            )
        )
        self.assertEqual(self.q("inventory")[key]["name"], "지도")
        self.assertEqual(self.q()["points"], 10)

    def test_observe(self):
        self.act(
            ("npc", dict(id="n", name="행인", hp_band="피로", stats={"체력": 8})),
            scene(present=["n"]),
        )
        item = self.act(
            (
                "acquire",
                dict(
                    event="dock", item=dict(name="안경", consumable=True, observe=True)
                ),
            )
        )
        self.assertEqual(self.act(("observe", dict(id="n", item=item))), "피로")
        self.fail(("observe", dict(id="n", item=item)))
        self.assertNotIn("피로", str(self.q("handoff")))

    def test_independent_runtime(self):
        self.assertFalse((p.ROOT / "catalog.json").exists())
        self.assertFalse((p.ROOT / "works.json").exists())
        self.assertNotIn(
            "tiers", json.loads((p.ROOT / "rules.json").read_text(encoding="utf8"))
        )
        self.assertEqual(self.q("abilities"), {})
        self.assertFalse(self.q("shop"))
        self.assertEqual(self.q("inventory"), {})
        self.assertEqual(self.q("goals"), {})
        self.assertEqual(self.q("timeline"), [])

    def test_paid_edits_and_reentry(self):
        self.act(*award("fund"))
        self.act(("offers", dict(works=cards)))
        self.act(("plans", dict(work=work, options=[hero])))
        changes = dict(job="함대 사령관", value={"job": 3})
        self.assertEqual(self.q("entry", work=work, edits=changes)["cost"], 15)
        self.act(("enter", dict(work=work, edits=changes)))
        rid = self.state["run"]
        self.assertEqual(self.q()["points"], 5)
        self.act(*award("salvage"), ("return", {}))
        self.act(("inherit", dict(run=rid, id="sea:nav")))
        self.act(("discard", dict(run=rid, confirm=self.q("loss", run=rid)["confirm"])))
        self.act(("enter", dict(work=work)))
        self.assertEqual(self.q("world")["profile"]["job"], "선장")
        self.assertIn("sea:nav", self.q("abilities"))

    def test_backup_state_corruption(self):
        self.act(*award("rescue"))
        db = sqlite3.connect(self.db)
        db.execute("DELETE FROM claims")
        db.commit()
        db.close()
        with self.assertRaises(p.Rejected):
            self.q("verify")
        with self.assertRaises(p.Rejected):
            p.apply(self.db, self.state, "next", scene("next"))

    def test_promise_and_secret(self):
        rid = self.start()
        self.act(
            ("npc", dict(id="a", name="청자")),
            scene(present=["a"]),
            ("promise", dict(id="tomorrow", npc="a", text="내일 다시 만난다")),
            ("note", dict(id="hidden", text="비밀", public=False)),
        )
        self.assertIn("비밀", str(self.q("timeline", gm=True)))
        self.assertNotIn("비밀", str(self.q("timeline")))
        self.act(("return", {}))
        self.assertIn("tomorrow", self.q("loss", run=rid)["promises"])
        self.act(("revisit", dict(run=rid)))
        self.act(
            scene("next", minutes=1440, present=["a"]),
            ("close_promise", dict(id="tomorrow", event="next")),
        )
        self.assertFalse(self.q("promises"))

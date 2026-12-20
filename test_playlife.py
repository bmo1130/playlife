import json
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import playlife as p


class CampaignTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "test.db"
        ids = sorted(set(p.load_settings()[1]["worlds"]) - {"earth"})
        seed = next(i for i in range(1000) if {"harbor","salt"} <= set(random.Random(i).sample(ids,3)))
        # 구버전 세이브를 재현한다. 최초 생성 이후 모든 갱신은 현행 추첨을 사용한다.
        with patch.object(p.Game, "source_pool", return_value=set(ids)):
            p.create(self.path, "검증", seed=seed)
        self.serial = 0

    def status(self):
        return p.view(self.path, "status")

    def request(self, action, **args):
        s = self.status()
        self.serial += 1
        return {"campaign":s["campaign"], "run":s["run"], "expected_version":s["version"],
                "request_id":f"q{self.serial}", "action":action, "args":args}

    def act(self, action, **args):
        return p.execute(self.path,self.request(action,**args),seed=7)

    def scene(self, check=None, **kwargs):
        s = self.status()
        args = {"place":"쉼터","text":"현장을 확인하고 결과를 기록했다.","minutes":1,
                "present":[s["run"]+":N1"],"hazards":[],"reason":"위험 없음"}
        if check:
            goals = p.view(self.path, "goals")
            args["objective_checks"] = {check:next(g["condition"] for g in goals if g["id"] == check)}
        args.update(kwargs)
        return self.act("scene",**args)["result"]["event"]

    def accept_promise(self, promises):
        proposal = [{**entry, "status":"proposed"} for entry in promises]
        for entry in proposal:
            entry.pop("player_words")
        ev = self.scene(minutes=0,promises=proposal)
        self.scene(minutes=0,promises=[{**entry,"accepts":ev} for entry in promises])

    def resolve(self, name):
        return self.act("resolve",objective=name,evidence=[self.scene(name)],method="현장 조치",
                        observation="등록 조건 달성")["result"]

    def enter(self, world):
        return self.act("enter",world=world,host_consent=True)["run"]

    def leave(self):
        self.act("return")

    def forget(self, run):
        quote = p.view(self.path,"discard_quote",rid=run)
        self.act("discard",run=run,confirm=quote["confirm"])

    def reject(self, action, **args):
        old = self.status()
        with self.assertRaises(p.Rejected):
            self.act(action, **args)
        self.assertEqual(self.status(), old)

    def test_audit_reward_identity(self):
        import unicodedata
        first = self.scene("first")
        self.act("resolve", objective="first", evidence=[first], method="조치", observation="접수")
        for condition in ["두 표지판 대조 및 불일치 접수 ", unicodedata.normalize("NFD", "두 표지판 대조 및 불일치 접수")]:
            self.reject("register_objective", objective="clone", title="복사본", condition=condition,
                        prereq=[], cause=[first])
        self.reject("register_objective", objective="clone", title="대피로  확인 ", condition="새 문장",
                    prereq=[], cause=[first])
        self.assertEqual(self.status()["points"], 20)

    def test_real_works_draw_and_paid_refresh(self):
        self.path = Path(self.tmp.name) / "new.db"
        p.create(self.path, "신규", seed=73)
        works = p.work_registry()
        self.assertTrue({"소설","웹소설","만화","웹툰","애니메이션","게임","영화"}
                        <= {w["medium"] for w in works.values()})
        old = p.view(self.path,"candidates")
        ids = [c["id"] for c in old["cards"]]
        self.assertEqual(ids,random.Random(73).sample(sorted(works),3))
        for card in old["cards"]:
            for field in ("title","medium","genre","risk","system","creator"):
                self.assertEqual(card[field],works[card["id"]][field])
            self.assertNotIn("hidden",card)
        self.reject("enter",world="harbor",host_consent=True)
        self.reject("refresh")
        self.assertEqual(p.view(self.path,"candidates"),old)
        self.resolve("first")
        request = self.request("refresh")
        receipt = p.execute(self.path,request)
        self.assertEqual(receipt,p.execute(self.path,request))
        self.assertEqual(self.status()["points"],5)
        self.assertNotEqual(set(ids),{c["id"] for c in p.view(self.path,"candidates")["cards"]})

    def test_real_work_ending_and_restore(self):
        self.path = Path(self.tmp.name) / "story.db"
        p.create(self.path, "작품", seed=10)
        card = p.view(self.path,"candidates")["cards"][0]
        run = self.enter(card["id"])
        self.assertIn(card["system"],p.encode(p.view(self.path,"handoff")))
        self.resolve("first")
        self.resolve("second")
        offer = p.view(self.path,"candidates")
        self.assertEqual(offer["id"],2)
        self.assertNotIn(card["id"],[c["id"] for c in offer["cards"]])
        self.assertEqual(self.status()["points"],90)
        self.leave()
        self.act("revisit",run=run)
        self.assertEqual(self.resolve("second")["paid"],0)
        self.assertEqual(offer,p.view(self.path,"candidates"))

    def test_legacy_offer_migrates_only_at_refresh(self):
        old = p.view(self.path,"candidates")
        run = self.enter("harbor")
        self.resolve("first")
        self.leave()
        old_zip = self.path.with_suffix(".zip")
        with patch.object(p,"BUNDLE_FILES",tuple(n for n in p.BUNDLE_FILES if n != "works.json")):
            p.export_bundle(self.path,old_zip)
        previous = p.view(self.path,"candidates")
        self.path = self.path.with_name("imported.db")
        p.import_bundle(old_zip,self.path)
        self.assertEqual(previous,p.view(self.path,"candidates"))
        self.assertEqual(old["id"],p.view(self.path,"candidates")["id"])
        self.assertEqual(old["cards"][0]["plan"],p.view(self.path,"candidates")["cards"][0]["plan"])
        self.act("refresh")
        self.assertEqual(self.status()["points"],15)
        self.assertTrue(all(c["id"] in p.work_registry() for c in p.view(self.path,"candidates")["cards"]))
        self.act("revisit",run=run)
        self.assertEqual(self.status()["world"],"유리항")
        self.assertTrue(next(g["done"] for g in p.view(self.path,"goals") if g["id"]=="first"))

    def test_registry_extension_and_rejection(self):
        works = p.work_registry()
        added = works.pop("mars")
        with patch.object(p, "work_registry", return_value=works):
            self.path = Path(self.tmp.name)/"expand.db"
            p.create(self.path,"확장",seed=5)
        before = p.view(self.path,"candidates")
        self.reject("extend",world_id="improv",spec=p.load_settings()[1]["worlds"]["salt"])
        self.resolve("first")
        self.assertEqual(before,p.view(self.path,"candidates"))
        seed = next(n for n in range(100) if "mars" in random.Random(n).sample(sorted(p.work_registry()),3))
        p.execute(self.path,self.request("refresh"),seed=seed)
        self.assertIn(added["title"],[c["title"] for c in p.view(self.path,"candidates")["cards"]])

    def test_registry_guard_and_all_work_profiles(self):
        registry = p.work_registry()
        earth = p.load_settings()[1]["worlds"]["earth"]
        for wid, work in registry.items():
            world = p.work_world(wid,work,earth)
            self.assertEqual(world["source"]["title"],work["title"])
            self.assertTrue(world["objectives"]["second"]["ending"])
            self.assertTrue(world["backgrounds"])
        old = p.view(self.path,"candidates")
        self.act("extend",world_id="volley")
        self.assertEqual(old,p.view(self.path,"candidates"))
        self.resolve("first")
        with patch.object(Path,"read_text",return_value=p.encode({"a":registry["go"],"b":registry["go"]})):
            self.reject("refresh")
        self.assertEqual(old,p.view(self.path,"candidates"))

    def test_legacy_local_definition_migration_and_inheritance(self):
        run = self.enter("harbor")
        ev = self.scene()
        self.act("register_objective", objective="letter", title="다온의 편지",
                 condition="편지 전달", prereq=[], cause=[ev])
        self.act("register_ability", name="항로 파악", tier="기초", law="물리", kind="기술", evidence=[ev])
        self.resolve("first")
        # 1번 형식의 구버전에서 사용한 공용 목표와 기술 목록을 재현한다.
        db = sqlite3.connect(self.path)
        with db:
            state = json.loads(db.execute("SELECT data FROM meta").fetchone()[0])
            state.pop("objective_keys")
            avatar = state["runs"][run]
            avatar.pop("completed_at", None)
            catalog = state["catalog"]
            world = catalog["worlds"]["harbor"]
            world["objectives"].update(avatar.pop("objectives"))
            world["training"].append("항로 파악")
            catalog["abilities"].update(avatar.pop("skills"))
            db.execute("UPDATE meta SET data=?", (p.encode(state),))
        db.close()
        self.assertIn("다온의 편지",p.encode(p.view(self.path,"goals")))
        lesson = self.scene(lesson={"ability":"항로 파악","kind":"교습","proof":"항로 실습"})
        self.act("learn", ability="항로 파악", method="교습", evidence=[lesson])
        self.leave()
        self.act("inherit",run=run,ability="항로 파악")
        self.forget(run)
        self.assertEqual(self.status()["points"],10)
        self.enter("harbor")
        self.assertNotIn("다온의 편지",p.encode(p.view(self.path,"handoff")))
        self.act("use", ability="항로 파악", evidence=[self.scene()])
        self.assertEqual(self.resolve("first")["paid"],0)

    def test_dynamic_reward_replay_across_runs(self):
        for expected in (30,0):
            run = self.enter("harbor")
            args = dict(objective="rescue", title="고립자 구조", condition="한 명 구조",
                        prereq=[], cause=[self.scene()])
            if not expected:
                self.reject("register_objective", **{**args,"objective":"rescue2"})
            self.act("register_objective", **args)
            ev = self.scene(objective_checks={"rescue":"한 명 구조"})
            result = self.act("resolve",objective="rescue",method="견인",observation="구조",evidence=[ev])
            self.assertEqual(result["result"]["paid"],expected)
            self.leave()
            self.forget(run)

    def test_repeated_healing_training_and_combat(self):
        a = self.scene()
        b = self.scene()
        basis = dict.fromkeys(("기술","상성","지형","정보","피로","준비"), "근거")
        self.act("injury", damage=10, evidence=[a,b], basis=basis)
        self.reject("injury", damage=10, evidence=[b,a], basis=basis)
        self.act("heal", amount=2, evidence=[a,b])
        self.reject("heal", amount=2, evidence=[b,a])
        self.assertEqual(self.status()["body"]["hp"],22)
        self.act("npc_injury", npc="earth:N1", damage=1, evidence=[a,b], basis=basis)
        self.reject("npc_injury", npc="earth:N1", damage=1, evidence=[b,a], basis=basis)
        self.enter("harbor")
        self.resolve("first")
        a, b = self.scene(), self.scene()
        self.act("train",ability="매듭술",evidence=[a,b])
        self.reject("train",ability="매듭술",evidence=[b,a])

    def test_audit_evidence_order(self):
        a, b, c = self.scene(), self.scene(), self.scene()
        self.act("acquire", item="감자", evidence=[a,c])
        self.reject("acquire", item="감자", evidence=[c,a])
        self.reject("acquire", item="감자", evidence=[a,c,b])
        self.act("acquire", item="감자", evidence=[self.scene()])
        self.assertEqual(len(self.status()["inventory"]), 2)

    def test_audit_early_ending(self):
        self.enter("harbor")
        self.reject("scene", place="수문", text="만조", minutes=1, present=[], hazards=[], reason="안전",
                    objective_checks={"second":"만조까지 세 수문 유지"})
        self.resolve("first")
        self.assertTrue(self.resolve("second")["ending"])

    def test_audit_late_revival(self):
        self.resolve("second")
        self.resolve("relic")
        relic = next(iter(self.status()["inventory"]))
        ev = self.scene(hazards=["치명상"])
        self.reject("equip_revival", item=relic)
        self.reject("scene", place="집", text="회피", minutes=1, present=[], hazards=[], reason="안전")
        basis = dict.fromkeys(("기술","상성","지형","정보","피로","준비"), "근거")
        self.act("injury", damage=30, evidence=[ev], basis=basis)
        self.assertTrue(self.status()["terminated"])

    def test_audit_stale_damage(self):
        self.resolve("second")
        self.resolve("relic")
        ev = self.scene()
        self.act("equip_revival", item=next(iter(self.status()["inventory"])))
        basis = dict.fromkeys(("기술","상성","지형","정보","피로","준비"), "근거")
        self.reject("injury", damage=30, evidence=[ev], basis=basis)

    def test_audit_local_definitions(self):
        run = self.enter("harbor")
        ev = self.scene()
        args = dict(objective="secret", title="개인 부탁", condition="비밀 편지 전달", prereq=[])
        self.act("register_objective", **args, cause=[ev])
        self.act("register_ability", name="항해술", tier="기초", law="물리", kind="기술", evidence=[ev])
        self.leave()
        self.act("revisit", run=run)
        self.assertIn("개인 부탁", p.encode(p.view(self.path,"goals")))
        self.leave()
        self.forget(run)
        self.enter("harbor")
        self.assertNotIn("개인 부탁", p.encode(p.view(self.path,"handoff")))
        self.reject("learn", ability="항해술", method="교습", evidence=[self.scene()])
        self.act("register_ability", name="항해술", tier="기초", law="물리", kind="기술", evidence=[self.scene()])

    def test_audit_no_free_learning(self):
        self.enter("harbor")
        self.resolve("first")
        self.leave()
        ev = self.scene(text="원리 회상")
        for skill in ("수막","단층 도약"):
            self.reject("learn", ability=skill, evidence=[ev], method="회상")
        self.assertEqual(self.status()["points"],30)

    def test_audit_constraint_and_lesson(self):
        self.act("register_ability", name="눈썰미", tier="기초", law="물리", kind="특성", evidence=[self.scene()])
        ev = self.scene(lesson={"ability":"눈썰미","kind":"연구","proof":"미세 균열 식별 실증"})
        self.act("learn", ability="눈썰미", method="연구", evidence=[ev])
        quote = p.view(self.path,"entry_quote",world="harbor",host_consent=True)
        self.assertIn("물리",quote["eligible_constraints"])
        self.act("enter",world="harbor",host_consent=True,constraints=["물리"])
        self.assertFalse(self.status()["abilities"]["눈썰미"]["usable"])

    def test_audit_summon_privacy_restore(self):
        npc = self.enter("harbor")+":N1"
        args = dict(purpose="현장 조사",risk="낮음",consent=True)
        self.act("contract",npc=npc,evidence=[self.scene()],**args)
        self.leave()
        self.act("summon",contract=npc,**args)
        ev = self.scene(minutes=0)
        for amount in (2,3):
            self.reject("summon_act",consent=True,observation="시도",effort={"체력":amount},evidence=[ev])
        for doc in (self.status(),p.view(self.path,"handoff")):
            self.assertIn("현장 조사",p.encode(doc))
        self.assertEqual(self.status()["summon"]["remaining"],30)
        self.assertNotIn("stats",self.status()["summon"])
        self.act("summon_act",consent=True,observation="현장 확인",evidence=[ev])
        self.reject("summon_act",consent=True,observation="재시도",evidence=[ev])
        self.act("dismiss")
        self.assertEqual(self.status()["cooldown_until"],self.status()["clock"]+180)

    def test_audit_promise_consent(self):
        proposal = dict(id="join",npc="earth:N1",text="가입",due=1200,status="open",player_words="생각해볼게")
        args = dict(place="회관",text="제안",minutes=1,present=["earth:N1"],hazards=[],reason="안전")
        self.reject("scene",**args,promises=[proposal])
        ev = self.scene(promises=[{**proposal,"status":"proposed"}])
        accepted = {**proposal,"player_words":"가입할게","accepts":ev}
        self.reject("scene",**args,promises=[{**proposal,"status":"fulfilled"}])
        self.reject("scene",**args,promises=[{**accepted,"accepts":"earth:E0.1"}])
        self.reject("scene",**args,promises=[{**accepted,"text":"대신 돈을 내겠다"}])
        self.scene(promises=[accepted])
        self.assertIn('"status":"open"',p.encode(p.view(self.path,"handoff")))

    def test_audit_item_counter(self):
        self.act("acquire", item="감자",evidence=[self.scene()])
        req = self.request("refresh")
        db = sqlite3.connect(self.path)
        with db:
            db.execute("UPDATE meta SET data=json_set(data,'$.next_item',1)")
        db.close()
        with self.assertRaises(p.Rejected):
            p.view(self.path,"verify")
        with self.assertRaises(p.Rejected):
            p.execute(self.path,req)
        self.assertFalse(Path(str(self.path)+".backup2").exists())

    def test_audit_ledger_loss(self):
        self.resolve("first")
        db = sqlite3.connect(self.path)
        with db:
            db.execute("DELETE FROM claims")
            db.execute("DELETE FROM ledger WHERE delta>0")
            db.execute("UPDATE meta SET data=json_set(data,'$.points',0)")
        db.close()
        with self.assertRaises(p.Rejected):
            p.view(self.path,"verify")

    def test_zero_reward_claim_integrity(self):
        self.resolve("second")
        self.resolve("relic")
        db = sqlite3.connect(self.path)
        with db:
            db.execute("DELETE FROM claims WHERE key='earth/relic'")
        db.close()
        with self.assertRaises(p.Rejected):
            p.view(self.path,"verify")

    def test_pending_damage_round_trip(self):
        self.resolve("second")
        self.resolve("relic")
        self.act("equip_revival",item=next(iter(self.status()["inventory"])))
        ev = self.scene(hazards=["치명상"])
        self.reject("resolve",objective="first",evidence=[ev],method="신고",observation="접수")
        archive = Path(self.tmp.name)/"pending.zip"
        p.export_bundle(self.path,archive)
        self.path = Path(self.tmp.name)/"restored.db"
        p.import_bundle(archive,self.path)
        self.assertEqual(self.status()["pending_injury"],ev)
        basis = dict.fromkeys(("기술","상성","지형","정보","피로","준비"), "근거")
        result = self.act("injury",damage=100,evidence=[ev],basis=basis)
        self.assertTrue(result["result"]["revived"])
        self.assertIsNone(self.status()["pending_injury"])
        self.assertEqual(self.status()["inventory"],{})

    def test_01_02_04_05_07_08_09_12_20_23_time_memory_law(self):
        self.assertEqual(self.resolve("first")["paid"],20)
        clock = self.status()["clock"]
        self.accept_promise(promises=[{"id":"earth-meet","npc":"earth:N1","text":"저녁 약속",
            "due":clock+60,"status":"open","player_words":"한 시간 뒤 만나자"}])
        self.reject("enter",world="fake")
        run = self.enter("harbor")
        self.assertEqual(self.resolve("first")["paid"],30)
        old = self.status()["points"]
        self.accept_promise(promises=[{"id":"shift","npc":run+":N1","text":"교대",
            "due":self.status()["clock"]+16000,"status":"open","player_words":"교대할게"}])
        self.act("train",ability="매듭술",evidence=[self.scene(minutes=14400)])
        self.assertEqual(self.status()["points"],old)
        self.scene(hazards=["교전"],reason="교전 지속")
        self.reject("return")
        self.scene(reason="추격 종료 및 엄폐")
        self.leave()
        self.assertEqual(self.status()["clock"],clock)
        self.act("inherit",run=run,ability="매듭술")
        self.assertEqual(self.status()["abilities"]["매듭술"]["mastery"],2)
        self.act("allocate",stat="체력")
        self.assertEqual(self.status()["body"]["stats"]["체력"],6)
        self.forget(run)
        run2 = self.enter("harbor")
        self.assertNotEqual(run,run2)
        self.assertNotIn("교대",p.encode(p.view(self.path,"handoff")))
        self.assertEqual(self.resolve("first")["paid"],0)
        self.leave()
        self.forget(run2)
        self.enter("salt")
        self.reject("use",ability="수막",evidence=[self.scene()])
        self.assertEqual(self.status()["points"],30)

    def test_03_06_10_11_21_22_ending_and_constraints(self):
        self.resolve("first")
        self.resolve("second")
        run = self.enter("harbor")
        self.resolve("first")
        self.leave()
        self.act("inherit",run=run,ability="수막")
        self.act("inherit",run=run,ability="매듭술")
        self.forget(run)
        self.reject("enter",world="salt",constraints=["마력"],host_consent=True)
        run = self.act("enter",world="harbor",constraints=["마력"],host_consent=True)["run"]
        self.assertEqual(self.resolve("first")["paid"],0)
        self.reject("use",ability="수막",evidence=[self.scene()])
        eid = self.scene("second",constraint_checks={"마력":"수막 없이 수문 세 곳을 유지했다"})
        offer_before = p.view(self.path,"candidates")["id"]
        ended=self.act("resolve",objective="second",evidence=[eid],method="수문 유지",
                       observation="만조 통과",constrained=["마력"])["result"]
        self.assertTrue(ended["ending"])
        self.assertEqual(ended["paid"],72)
        self.assertEqual(p.view(self.path,"candidates")["id"],offer_before+1)
        self.leave()
        self.assertEqual(self.status()["slots"]["used"],1)
        self.act("revisit",run=run)
        self.assertEqual(self.resolve("second")["paid"],0)
        self.leave()
        self.forget(run)
        self.assertEqual(self.status()["slots"]["used"],0)

    def test_13_idempotency_concurrency_and_stale(self):
        self.resolve("first")
        req = self.request("draw",pool="일반")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _:p.execute(self.path,req,seed=19),range(2)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.status()["points"],10)
        self.assertEqual(p.view(self.path,"receipt",request_id=req["request_id"]),results[0])
        self.assertEqual(p.view(self.path,"latest")["receipt"],results[0])
        with self.assertRaises(p.Rejected):
            p.execute(self.path,{**req,"args":{"pool":"고급"}})
        with self.assertRaises(p.Rejected):
            p.execute(self.path,{**req,"request_id":"stale"})
        self.assertEqual(self.status()["points"],10)

    def test_26_mixed_transfer_rollback_and_vault(self):
        run=self.enter("harbor")
        ids={}
        for name,grams in [("상자",0),("감자",0),("조수결정",1200)]:
            ids[name]=self.act("acquire",item=name,grams=grams,evidence=[self.scene()])["result"]["item"]
        self.act("pack",item=ids["감자"],container=ids["상자"])
        self.act("pack",item=ids["조수결정"],container=ids["상자"])
        before=self.status()
        self.reject("return",items=[ids["상자"]])
        self.assertEqual(self.status(),before)
        self.resolve("first")
        self.act("vault",items=[ids["상자"]])
        self.assertEqual(self.status()["points"],24)
        self.leave()
        self.act("vault",items=[ids["상자"]],withdraw=True)
        self.assertEqual(self.status()["points"],24)
        self.assertEqual(len(self.status()["inventory"]),3)
        self.act("revisit",run=run,items=[ids["상자"]])
        self.assertEqual(self.status()["points"],18)

    def test_24_death_and_revival(self):
        run=self.enter("harbor")
        basis={k:"현장 근거" for k in ("기술","상성","지형","정보","피로","준비")}
        offer = p.view(self.path,"candidates")
        self.act("injury",damage=999,evidence=[self.scene()],basis=basis)
        self.assertEqual(self.status()["run"],"earth")
        after=p.view(self.path,"candidates")
        self.assertEqual(after["id"],offer["id"])
        self.assertEqual([(c["id"],c["plan"]) for c in after["cards"]],
                         [(c["id"],c["plan"]) for c in offer["cards"]])
        self.assertNotEqual(self.enter("harbor"),run)
        self.leave()
        self.resolve("first")
        self.resolve("second")
        self.resolve("relic")
        relic=next(i for i,d in self.status()["inventory"].items() if d["name"]=="귀명석")
        self.act("equip_revival",item=relic)
        self.assertTrue(self.act("injury",damage=999,evidence=[self.scene()],basis=basis)["result"]["revived"])
        self.assertEqual(self.status()["body"]["hp"],1)
        self.act("injury",damage=999,evidence=[self.scene()],basis=basis)
        self.assertTrue(self.status()["terminated"])
        self.reject("refresh")

    def test_14_25_summon_observation_privacy(self):
        self.resolve("first")
        run=self.enter("harbor")
        ev=self.scene(facts=[{"text":"PRIVATE-PLAN","kind":"보완 설정","confirmed":True,
                              "known":[run+":N1"],"public":False}])
        self.act("contract",npc=run+":N1",purpose="매듭 지원",risk="안전 실습",evidence=[ev],consent=True)
        self.leave()
        self.act("summon",contract=run+":N1",purpose="매듭 지원",risk="안전 실습",consent=True)
        self.reject("summon_act",consent=True,observation="한계 초과",evidence=[self.scene()],
                    ability="매듭술",effort={"체력":999})
        self.act("summon_act",consent=True,observation="지구에서 로프를 보았다.",evidence=[self.scene()],ability="매듭술")
        self.scene(minutes=30)
        self.reject("summon",contract=run+":N1",purpose="매듭 지원",risk="안전 실습",consent=True)
        self.reject("observe",npc="earth:N1",item="no-item")
        self.assertNotIn("private_stats",p.encode(p.view(self.path,"handoff")))
        lens=self.act("buy",item="관측 렌즈")["result"]["item"]
        result=self.act("observe",npc="earth:N1",item=lens)["result"]
        self.assertIn(result["hp_band"],["높음","중간","낮음"])
        self.act("revisit",run=run)
        self.assertNotIn("PRIVATE-PLAN",p.encode(p.view(self.path,"handoff")))
        self.assertIn("로프",p.encode(p.view(self.path,"handoff")))

    def test_backup_export_subprocess_and_corruption(self):
        self.resolve("first")
        archive=Path(self.tmp.name)/"backup.zip"
        p.export_bundle(self.path,archive)
        restored=Path(self.tmp.name)/"restored.db"
        p.import_bundle(archive,restored)
        output=subprocess.check_output([sys.executable,"-X","utf8",str(p.ROOT/"playlife.py"),
                                          "--db",str(restored),"handoff"])
        self.assertEqual(json.loads(output),p.view(self.path,"handoff"))
        with self.assertRaises(p.Rejected):
            p.import_bundle(archive,restored)
        broken=Path(self.tmp.name)/"broken.db"
        broken.write_bytes(b"damaged")
        with self.assertRaises((sqlite3.Error,p.Rejected)):
            p.view(broken,"verify")
        with self.assertRaises(p.Rejected):
            p.create(broken,"bad")
        self.assertEqual(broken.read_bytes(),b"damaged")

    def test_rollback_failure_injected(self):
        from unittest.mock import patch
        self.resolve("first")
        req=self.request("draw",pool="일반")
        old=self.status()
        original=p.Game.do_draw
        def failed_after_draw(game, pool):
            original(game,pool)
            raise RuntimeError("injected after debit and draw")
        with patch.object(p.Game,"do_draw",failed_after_draw):
            with self.assertRaises(RuntimeError):
                p.execute(self.path,req)
        self.assertEqual(self.status(),old)

    def test_settings_and_pagination(self):
        for i in range(12):
            self.scene(facts=[{"text":"관련 공개 기록 "+str(i),"kind":"관찰","confirmed":True,
                               "known":["earth:N1"],"public":True}])
        self.assertLessEqual(p.byte_size(p.view(self.path,"handoff")),4096)
        self.assertEqual(p.slot_limit({"level":5}),1)
        self.assertEqual(p.slot_limit({"level":6}),2)
        self.assertEqual(p.slot_limit({"level":1000}),5)

    def test_two_worlds_and_revisit_with_owned_dormant_magic(self):
        self.resolve("first")
        self.resolve("second")
        for n in range(13):
            key = "earthtask" + str(n)
            condition = "독립된 구조 사건 조건 " + str(n)
            self.act("register_objective",objective=key,title="구조 사건 "+str(n),condition=condition,
                     prereq=[],cause=[self.scene()])
            ev=self.scene(objective_checks={key:condition})
            self.act("resolve",objective=key,evidence=[ev],method="구조",observation="조건 충족")
        self.assertEqual(self.status()["slots"]["limit"],2)
        run=self.enter("harbor")
        self.resolve("first")
        self.accept_promise(promises=[{"id":"shift","npc":run+":N1","text":"내일 교대",
            "due":self.status()["clock"]+1440,"status":"open","player_words":"내일 교대할게"}])
        self.leave()
        self.act("inherit",run=run,ability="수막")
        other=self.enter("salt")
        self.assertFalse(self.status()["abilities"]["수막"]["usable"])
        self.reject("use",ability="수막",evidence=[self.scene()])
        self.leave()
        self.act("revisit",run=run)
        self.assertTrue(self.status()["abilities"]["수막"]["usable"])
        self.assertIn("내일 교대",p.encode(p.view(self.path,"handoff")))
        self.assertNotEqual(run,other)

    def test_background_quote_refresh_and_craft(self):
        self.resolve("first")
        old=p.view(self.path,"candidates")
        self.act("refresh")
        new=p.view(self.path,"candidates")
        self.assertNotEqual({c["id"] for c in old["cards"]}, {c["id"] for c in new["cards"]})
        self.assertEqual(self.status()["points"],5)
        # 동일 목록과 배경 재조회 시 고정
        self.assertEqual(new,p.view(self.path,"candidates"))
        self.resolve("second")
        card=new["cards"][0]
        base=card["plan"]
        plan=next(x for x in card["backgrounds"] if x!=base)
        q=p.view(self.path,"entry_quote",world=card["id"],plan=plan,host_consent=True)
        self.assertEqual(q["cost"],5*sum(base[k]!=plan[k] for k in base))
        before=self.status()["points"]
        self.act("enter",world=card["id"],plan=plan,host_consent=True)
        self.assertEqual(self.status()["points"],before-q["cost"])
        item=self.act("acquire",item="감자",evidence=[self.scene()])["result"]["item"]
        crafted=self.act("craft",inputs=[item],product="상자",evidence=[self.scene()])["result"]["item"]
        self.assertNotIn(item,self.status()["inventory"])
        self.assertIn(crafted,self.status()["inventory"])

    def test_handoff_unrelated_timeline_sizes(self):
        sizes=[]
        for count in (1,10,100):
            path=Path(self.tmp.name)/("timeline"+str(count)+".db")
            p.create(path,"검증",seed=42)
            state=p.view(path,"status")
            req={"campaign":state["campaign"],"run":"earth","expected_version":0,"request_id":"scene",
                 "action":"scene","args":{"place":"대피소","text":"한별이 기다린다.","minutes":0,
                  "present":["earth:N1"],"hazards":[],"reason":"안전",
                  "facts":[{"text":"무관한 기록 "+str(i),"kind":"관찰","confirmed":True,
                            "known":[],"public":True} for i in range(count)]}}
            p.execute(path,req,backup=False)
            handoff=p.view(path,"handoff")
            sizes.append(p.byte_size(handoff))
            self.assertNotIn("무관한 기록",p.encode(handoff))
        self.assertEqual(sizes,[sizes[0]]*3)
        print("엔진 인계 UTF-8 바이트, 연표 1/10/100:",sizes)

    def test_handoff_archives_and_budget(self):
        sizes=[]
        bodies=[]
        for n in range(1,101):
            for action,args in [("enter",{"world":"harbor","host_consent":True}),("return",{})]:
                result=p.execute(self.path,self.request(action,**args),backup=False)
                if action=="enter":
                    rid=result["run"]
            quote=p.view(self.path,"discard_quote",rid=rid)
            p.execute(self.path,self.request("discard",run=rid,confirm=quote["confirm"]),backup=False)
            if n in (1,10,100):
                doc=p.view(self.path,"handoff")
                sizes.append(p.byte_size(doc))
                doc.pop("version")
                bodies.append(p.encode(doc))
                self.assertEqual(p.view(self.path,"history")["archived_count"],n)
        self.assertEqual(bodies,[bodies[0]]*3)
        print("엔진 인계 UTF-8 바이트, 폐기 회차 1/10/100:",sizes)
        self.scene(text="🌊"*1000)
        page=0
        all_records=[]
        while page is not None:
            doc=p.view(self.path,"handoff",page=page)
            self.assertLessEqual(p.byte_size(doc),4096)
            all_records.extend(doc["records"])
            page=doc["next"]
        chunks=[r for r in all_records if r.get("fragment_of")==0]
        self.assertEqual(json.loads("".join(r["json_fragment"] for r in chunks))["scene"]["text"],"🌊"*1000)

    def test_hidden_discovery_npc_and_contract_discard(self):
        run=self.enter("harbor")
        self.reject("discover",observation="마모와 기록 누락",evidence=[self.scene()])
        ev=self.scene(text="현장 조사 중 마모와 기록 누락을 확인했다.")
        self.assertIn("discovered",self.act("discover",observation="마모와 기록 누락",evidence=[ev])["result"])
        npc=self.act("introduce",name="연수",role="연구자",public_motive="원인 조사",
                     stats={"체력":9,"기민":7,"집중":8},abilities=["매듭술"],evidence=[ev])["result"]["npc"]
        scene=self.scene(present=[npc])
        self.act("contract",npc=npc,purpose="연구",risk="낮음",evidence=[scene],consent=True)
        self.leave()
        self.act("summon",contract=npc,purpose="연구",risk="낮음",consent=True)
        self.forget(run)
        self.reject("summon",contract=npc,purpose="연구",risk="낮음",consent=True)

    def test_draw_duplicate_high_pool_and_cli(self):
        self.resolve("first")
        self.resolve("second")
        first=self.act("draw",pool="일반")["result"]
        second=self.act("draw",pool="일반")["result"]
        self.assertEqual(first["ability"],second["ability"])
        self.assertTrue(second["duplicate"])
        self.assertGreater(second["dust"],0)
        run=self.enter("harbor")
        self.resolve("first")
        self.leave()
        self.assertEqual(self.status()["points"],60)
        result=self.act("draw",pool="고급")["result"]
        self.assertIn(result["tier"],p.TIERS)
        self.assertEqual(self.status()["points"],20)
        exe=[sys.executable,"-X","utf8",str(p.ROOT/"playlife.py")]
        example_dir=Path(self.tmp.name)/"examples"
        example=example_dir/"demo.db"
        output=subprocess.check_output([*exe,"--db",str(example),"example"])
        self.assertEqual(json.loads(output)["run"],"earth")
        output=subprocess.check_output([*exe,"--db",str(example),"verify"])
        self.assertTrue(json.loads(output)["ok"])
        no_file=Path(self.tmp.name)/"no-save.db"
        result=subprocess.run([*exe,"--db",str(no_file),"handoff"],capture_output=True)
        self.assertEqual(result.returncode,2)
        self.assertFalse(no_file.exists())


if __name__=="__main__":
    unittest.main()

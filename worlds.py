"""후보 확정, 입장, 성장과 회차 경계."""

import random
import uuid
from copy import deepcopy
from core import TIERS, identity, integer, words, require, world, encode


class Worlds:
    def q_candidates(self):
        return dict(
            request=self.s["refresh"],
            count=self.rules["offer"]["count"],
            offers=self.s["offers"],
            occupied=[r["work"] for r in self.s["runs"].values()],
        )

    def do_offers(self, works):
        mode = self.s["refresh"]
        if not mode:
            self.safe(True)
        require(
            isinstance(works, list) and len(works) == self.rules["offer"]["count"],
            "후보 수 오류",
        )
        keys = set()
        for w in works:
            fields = {"title", "medium", "genre", "risk"}
            require(fields <= w.keys() <= fields | {"edition"}, "후보 형식 오류")
            for value in w.values():
                words(value, 160)
            key = identity(w["title"])
            require(
                key not in keys and key not in self.q_candidates()["occupied"],
                "작품 중복",
            )
            keys.add(key)
        require(keys != {w["id"] for w in self.s["offers"]}, "동일 목록")
        if not mode:
            self.pay(self.rules["offer"]["refresh"], "refresh")
        if mode == "free":
            self.s["free_due"] -= 1
        self.s.update(
            offers=[dict(w, id=identity(w["title"])) for w in works],
            refresh="free" if self.s.get("free_due") else None,
            plans={},
        )
        return self.q_candidates()

    def do_plans(self, work, options):
        self.safe(True)
        require(
            not self.s["refresh"]
            and work in [w["id"] for w in self.s["offers"]]
            and work not in self.s["plans"]
            and work not in self.q_candidates()["occupied"]
            and isinstance(options, list)
            and options,
            "입장안 등록 불가",
        )
        self.validate_options(work, options)
        plan = dict(default=random.randrange(len(options)), options=options)
        self.s["plans"][work] = plan
        return plan

    def validate_options(self, work, options):
        for o in options:
            require(
                not {"ending", "quests", "npcs", "laws", "resources"}.intersection(o),
                "입장 설정만 등록",
            )
            require(o["mode"] in ("빙의", "편입", "외부인"), "방식 오류")
            words(o["name"])
            words(o["when"])
            words(o["description"])
            if o["mode"] == "외부인":
                require(
                    o["name"] == self.earth["profile"]["name"]
                    and not set(o).intersection(
                        {"stats", "hp", "abilities", "items", "caps"}
                    ),
                    "외부인 설정 오류",
                )
            for v in o.get("caps", {}).values():
                integer(v)
            world(self.rules, work, o)
            ids = set()
            for a in o.get("abilities", []):
                self.ability(a)
                require(a["id"] not in ids, "중복 입장 능력")
                ids.add(a["id"])
            for item in o.get("items", []):
                self.item_spec(item)
            for score in o.get("value", {}).values():
                integer(score)

    def q_plans(self, work):
        return self.s["plans"][work]

    def q_entry(self, work, choice=None, edits=None):
        plan = self.q_plans(work)
        base = plan["options"][plan["default"]]
        option = base if choice is None else plan["options"][integer(choice)]
        if edits:
            option = {**option, **edits}
            self.validate_options(work, [option])
        changes = [
            k
            for k in set(base) | set(option)
            if k not in ("description", "value") and base.get(k) != option.get(k)
        ]
        units = sum(
            max(1, option.get("value", {}).get(k, 1) - base.get("value", {}).get(k, 0))
            for k in changes
        )
        return dict(
            profile=option,
            changes=sorted(changes),
            cost=units * self.rules["offer"]["edit_per_field"],
        )

    def do_enter(
        self,
        work,
        choice=None,
        constraints=(),
        compatibility=None,
        items=(),
        bans=(),
        edits=None,
    ):
        self.safe(True)
        require(
            not self.s["refresh"]
            and len(self.s["runs"]) <= self.slots()
            and work not in self.q_candidates()["occupied"],
            "입장 불가",
        )
        quote = self.q_entry(work, choice, edits)
        self.pay(quote["cost"], "entry")
        p = quote["profile"]
        r = world(self.rules, work, p)
        r["origin"] = next(w for w in self.s["offers"] if w["id"] == work)
        self.check_compatibility(r, compatibility or {})
        require(
            len(set(constraints))
            == len(constraints)
            <= self.rules["rewards"]["constraint_limit"],
            "제약 오류",
        )
        for k in constraints:
            require(
                k in self.earth["abilities"] and r["compatibility"].get(k) is True,
                "사용 가능한 능력만 제약 가능",
            )
        r["constraints"] = list(constraints)
        rid = uuid.uuid4().hex
        self.s["runs"][rid] = r
        self.switch(rid, items, bans)
        if p["mode"] == "외부인":
            r["body"]["hp"] = self.earth["body"]["hp"]
        r["body"]["hp"] = min(r["body"]["hp"], 10 + 4 * self.stats()["체력"])
        for a in p.get("abilities", []):
            owned = self.earth["abilities"].get(a["id"])
            if owned:
                require(
                    owned["name"] == a["name"]
                    and owned["tier"] == a.get("tier", TIERS[0]),
                    "입장 능력 충돌",
                )
                r["abilities"][a["id"]] = dict(
                    a, source=rid, mastery=a.get("mastery", 1), tier=owned["tier"]
                )
            else:
                self.register(a)
        for item in p.get("items", []):
            self.acquire(item)
        return self.q_status()

    def switch(self, target, items, bans):
        if self.s["summon"]:
            self.do_dismiss()
        self.move(items, self.rid, target, bans)
        self.s["active"] = target

    def do_revisit(self, run, items=(), bans=()):
        self.safe(True)
        require(run in self.s["runs"] and run != "earth", "회차 오류")
        self.switch(run, items, bans)
        return self.q_status()

    def do_return(self, items=(), bans=()):
        self.safe()
        require(self.rid != "earth", "이미 지구")
        self.switch("earth", items, bans)
        return self.q_status()

    def q_runs(self):
        return {
            k: dict(work=r["work"], time=r["time"], ending=r["ending"])
            for k, r in self.s["runs"].items()
        }

    def q_loss(self, run):
        self.safe(True)
        require(run != "earth", "폐기 불가")
        r = self.s["runs"][run]
        return dict(
            confirm=[run, self.s["version"]],
            profile=r["profile"],
            abilities=list(r["abilities"]),
            items=self.q_inventory(run),
            quests=r["quests"],
            promises=r.get("promises", {}),
            contracts=[k for k, c in self.s["contracts"].items() if c["run"] == run],
            loss="현지 몸·약속·계약·재방문권",
            kept="계승·반출품·잔액·기억·정산",
        )

    def do_discard(self, run, confirm):
        # execute increments the version after the batch
        require(confirm == self.q_loss(run)["confirm"], "손실 확인 필요")
        self.archive(run, "discard")

    def archive(self, rid, status):
        if self.s["summon"] and (
            self.rid == rid
            or self.s["contracts"][self.s["summon"]["contract"]]["run"] == rid
        ):
            self.do_dismiss()
        r = self.s["runs"].pop(rid)
        r["items"] = {
            i: self.s["items"].pop(i)
            for i in list(self.s["items"])
            if self.s["items"][i]["owner"] == rid
        }
        for key, c in list(self.s["contracts"].items()):
            if c["run"] == rid:
                del self.s["contracts"][key]
        self.db.execute("INSERT INTO archive VALUES(?,?,?)", (rid, status, encode(r)))
        self.s["active"] = "earth"

    def do_law(self, id, description):
        require(words(id) not in self.run["laws"], "법칙 중복")
        self.run["laws"][id] = words(description)

    def do_resource(self, id, delta, maximum=None):
        pool = self.run["resources"]
        require(type(delta) is int, "자원량 오류")
        if words(id) not in pool:
            pool[id] = dict(
                amount=0, maximum=None if maximum is None else integer(maximum)
            )
        r = pool[id]
        r["amount"] = integer(r["amount"] + delta, 0, r["maximum"])
        return r

    def check_compatibility(self, r, decisions):
        for key, allowed in decisions.items():
            require(words(key) and type(allowed) is bool, "호환 판정 오류")
            r["compatibility"][key] = allowed

    def do_compatibility(self, decisions, basis):
        words(basis)
        self.check_compatibility(self.run, decisions)
        self.run.setdefault("reasons", {}).update(dict.fromkeys(decisions, basis))

    def do_import_rule(self, item, allowed, basis):
        require(type(allowed) is bool, "반입 판정 오류")
        self.run.setdefault("imports", {})[words(item)] = dict(
            allowed=allowed, basis=words(basis)
        )

    def q_world(self):
        return {
            k: self.run[k]
            for k in (
                "profile",
                "laws",
                "resources",
                "compatibility",
                "constraints",
                "ending",
            )
        }

    def ability(self, spec):
        words(spec["id"])
        words(spec["name"])
        require(
            spec.get("tier", TIERS[0]) in TIERS
            and type(spec.get("inheritable", True)) is bool,
            "능력 형식 오류",
        )
        integer(spec.get("mastery", 1), 0, self.rules["growth"]["mastery_cap"])
        for resource, cost in spec.get("cost", {}).items():
            words(resource)
            integer(cost, 1)
        return deepcopy(spec)

    def register(self, spec):
        a = self.ability(spec)
        key = a["id"]
        require(key not in self.q_abilities(), "능력 ID 중복")
        a.update(
            source=self.rid, mastery=a.get("mastery", 1), tier=a.get("tier", TIERS[0])
        )
        self.run["abilities"][key] = a
        return key

    def q_abilities(self):
        result = self.earth["abilities"].copy()
        for key, a in self.run["abilities"].items():
            if key in result:
                a = dict(a, mastery=max(a["mastery"], result[key]["mastery"]))
            result[key] = a
        return result

    def allowed(self, key, seen=()):
        a = self.q_abilities()[key]
        return (
            key not in seen
            and key not in self.run["constraints"]
            and self.run["compatibility"].get(key, a["source"] == self.rid)
            and all(self.allowed(k, seen + (key,)) for k in a.get("requires", []))
        )

    def do_use(self, id, basis):
        words(basis)
        require(self.allowed(id), "사용 불가")
        a = self.q_abilities()[id]
        if a.get("equipment"):
            require(self.usable(a["equipment"]), "장비 필요")
        return {k: self.do_resource(k, -cost) for k, cost in a.get("cost", {}).items()}

    def do_learn(self, ability, event):
        self.event(event)
        return self.register(ability)

    def do_train(
        self, event, minutes, ability=None, stat=None, gain=1, development=None
    ):
        self.event(event)
        require(
            not self.db.execute(
                "SELECT 1 FROM claims WHERE work=? AND event=?",
                (self.run["work"], identity(event)),
            ).fetchone(),
            "이미 정산한 사건",
        )
        require((ability is None) != (stat is None), "수련 대상 오류")
        self.db.execute("INSERT INTO lessons VALUES(?,?)", (self.rid, identity(event)))
        self.advance(integer(minutes, 1))
        integer(gain, 1, minutes)
        if stat is not None:
            stats = self.run["body"]["stats"]
            stats[stat] += gain
            return stats[stat]
        if isinstance(ability, dict):
            ability = self.register(dict(ability, mastery=0))
        a = self.run["abilities"][ability] = deepcopy(self.q_abilities()[ability])
        require(self.allowed(ability), "수련 불가")
        a["mastery"] = min(self.rules["growth"]["mastery_cap"], a["mastery"] + gain)
        if development:
            a.setdefault("growth", []).append(words(development))
        return a

    def do_inherit(self, run, id):
        self.safe(True)
        a = deepcopy(self.s["runs"][run]["abilities"][id])
        require(run != "earth" and a.get("inheritable", True), "계승 불가")
        owned = self.earth["abilities"]
        if id in owned:
            old = owned[id]
            require(
                old["source"] == a["source"]
                and (
                    old["mastery"] < a["mastery"]
                    or set(a.get("growth", [])) - set(old.get("growth", []))
                ),
                "중복 계승",
            )
            a["mastery"] = max(old["mastery"], a["mastery"])
            a["growth"] = list(
                dict.fromkeys(old.get("growth", []) + a.get("growth", []))
            )
        self.pay(self.rules["inherit"][a["tier"]], "inherit")
        owned[id] = a
        return a

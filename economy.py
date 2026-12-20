"""정산·상품·추첨·소유권."""

import random
import uuid
from copy import deepcopy
from core import TIERS, require, words, integer, identity


class Economy:
    def do_quest(self, id, title, condition):
        quests = self.run["quests"]
        require(words(id) not in quests, "중복 목표")
        seq = self.db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]
        quests[id] = dict(
            title=words(title), condition=words(condition), status="active", after=seq
        )

    def do_abandon(self, id):
        q = self.run["quests"][id]
        require(q["status"] == "active", "진행 중 아님")
        q["status"] = "abandoned"

    def q_goals(self):
        return {k: q for k, q in self.run["quests"].items() if q["status"] == "active"}

    def do_achievement(self, event, basis, quest=None, constrained=()):
        if quest is not None:
            require(
                self.event(event)[0] > self.q_goals()[quest]["after"],
                "목표 등록 이후 증거 필요",
            )
            self.q_goals()[quest]["status"] = "done"
        return self.reward(event, basis, False, constrained)

    def q_achievements(self, before=2**63 - 1, limit=10):
        return list(
            map(
                list,
                self.db.execute(
                    """SELECT rowid,event,basis,minute,points
           FROM milestones WHERE run=? AND rowid<? ORDER BY rowid DESC LIMIT ?""",
                    (self.rid, before, integer(limit, 1, 100)),
                ),
            )
        )

    def do_ending(self, event, record, agreed, constrained=()):
        require(
            self.rid != "earth" and agreed is True and not self.run["ending"],
            "엔딩 불가",
        )
        self.event(event)
        self.run["ending"] = dict(
            event=event, time=self.run["time"], record=words(record)
        )
        if self.db.execute(
            "SELECT 1 FROM claims WHERE work=? AND event='!ending'", (self.run["work"],)
        ).fetchone():
            return 0
        self.s["free_due"] = self.s.get("free_due", 0) + 1
        self.s["refresh"] = "free"
        return self.reward(event, record, True, constrained)

    def reward(self, event, basis, ending, constrained):
        self.event(event)
        require(
            not self.db.execute(
                "SELECT 1 FROM lessons WHERE run=? AND event=?",
                (self.rid, identity(event)),
            ).fetchone(),
            "수련 보상 불가",
        )
        words(basis)
        require(
            set(constrained) <= set(self.run["constraints"])
            and len(set(constrained)) == len(constrained),
            "제약 증거 오류",
        )
        work = self.run["work"]
        first = (
            work == "earth"
            and not self.db.execute(
                "SELECT 1 FROM claims WHERE work='earth'"
            ).fetchone()
        )
        rule = self.rules["rewards"]
        base = rule["ending" if ending else "earth_first" if first else "milestone"]
        amount = base * (100 + len(constrained) * rule["constraint_percent"]) // 100
        self.db.execute(
            "INSERT INTO claims VALUES(?,?,?)", (work, identity(event), amount)
        )
        self.db.execute(
            "INSERT INTO milestones VALUES(?,?,?,?,?)",
            (self.rid, identity(event), basis, self.run["time"], amount),
        )
        if ending:
            self.db.execute("INSERT INTO claims VALUES(?,?,0)", (work, "!ending"))
        self.pay(-amount, basis)
        for rid in {self.rid, "earth"}:
            b = self.s["runs"][rid]["body"]
            b["xp"] += 100 if ending else 50
            while b["xp"] >= 50 * b["level"]:
                b["xp"] -= 50 * b["level"]
                b["choices"] += 1
                b["level"] += 1
        return amount

    def item_spec(self, item):
        words(item["name"])
        integer(item.get("qty", 1), 1)
        integer(item.get("grams", 0))
        for k in ("special", "revival", "observe", "container", "consumable"):
            require(type(item.get(k, False)) is bool, "물품 속성 오류")
        require(
            not item.get("revival")
            or (item.get("special") and item.get("qty", 1) == 1),
            "부활품은 특수 단품",
        )
        require(not item.get("container") or item.get("qty", 1) == 1, "개별 용기 필요")

    def acquire(self, spec):
        self.item_spec(spec)
        key = uuid.uuid4().hex
        self.s["items"][key] = dict(
            deepcopy(spec),
            owner=self.rid,
            parent=None,
            qty=spec.get("qty", 1),
            origin=self.rid,
            materials={},
        )
        return key

    def do_acquire(self, item, event):
        self.event(event)
        self.db.execute(
            "INSERT INTO acquisitions VALUES(?,?,?)",
            (self.rid, identity(event), identity(item.get("id", item["name"]))),
        )
        return self.acquire(item)

    def q_inventory(self, run=None):
        return {
            k: v for k, v in self.s["items"].items() if v["owner"] == (run or self.rid)
        }

    def tree(self, roots, owner, nested=False):
        found = {}
        items = self.q_inventory(owner)
        todo = list(roots)
        require(
            nested or all(items[i]["parent"] is None for i in todo), "먼저 분리 필요"
        )
        while todo:
            i = todo.pop()
            require(i not in found, "중복·순환 물품")
            found[i] = items[i]
            todo.extend(k for k, v in items.items() if v["parent"] == i)
        return found

    def do_pack(self, item, container=None):
        inv = self.q_inventory()
        if container is not None:
            require(
                inv[container].get("container")
                and container not in self.tree([item], self.rid, True),
                "용기 오류",
            )
        inv[item]["parent"] = container
        if self.run["revival"] == item:
            self.run["revival"] = None

    def materials(self, items):
        result = {}
        unit = self.rules["transfer"]["bulk_grams"]
        for v in items.values():
            parts = v["materials"].copy()
            if v.get("special"):
                weight = (v.get("grams") or unit) * v["qty"]
                if weight > sum(parts.values()):
                    key = identity(v["name"])
                    parts[key] = parts.get(key, 0) + weight - sum(parts.values())
            for k, n in parts.items():
                result[k] = result.get(k, 0) + n
        return result

    def do_craft(self, inputs, product, event):
        require(inputs and not product.get("revival"), "제작 불가")
        parts = self.tree(inputs, self.rid)
        key = self.do_acquire(product, event)
        self.s["items"][key]["materials"] = self.materials(parts)
        for i in parts:
            self.remove(i)
        return key

    def remove(self, i):
        if i == self.run["revival"]:
            self.run["revival"] = None
        del self.s["items"][i]

    def q_transfer(self, items):
        rule = self.rules["transfer"]
        unit = rule["bulk_grams"]
        parts = self.materials(self.tree(items, self.rid))
        return (
            sum((n + unit - 1) // unit for n in parts.values())
            * rule["per_special_unit"]
        )

    def move(self, items, source, target, bans):
        moved = self.tree(items, source)
        rules = self.s["runs"].get(target, {}).get("imports", {})
        require(
            all(rules.get(i, {}).get("allowed", True) for i in moved),
            "도착지 반입 금지",
        )
        require(not set(moved).intersection(bans), "반입 금지")
        cost = 0 if source == "vault" else self.q_transfer(items)
        self.pay(cost, "transfer")
        for i, v in moved.items():
            v["owner"] = target
            if i == self.run["revival"]:
                self.run["revival"] = None
        return cost

    def do_vault(self, items, withdraw=False, bans=()):
        self.safe()
        if withdraw:
            return self.move(items, "vault", self.rid, bans)
        return self.move(items, self.rid, "vault", ())

    def usable(self, i):
        v = self.q_inventory()[i]
        return (
            v["parent"] is None
            and all(self.allowed(k) for k in v.get("requires", []))
            and self.run["compatibility"].get(
                i, v["origin"] == self.rid or not (v.get("special") or v["materials"])
            )
        )

    def do_consume(self, item, qty=1):
        v = self.q_inventory()[item]
        require(
            self.usable(item)
            and v.get("consumable")
            and not v.get("container")
            and not v["materials"],
            "소모 불가",
        )
        v["qty"] -= integer(qty, 1, v["qty"])
        if not v["qty"]:
            self.remove(item)
        return v["qty"]

    def validate_product(self, kind, spec):
        require(
            kind in ("item", "ability", "trait") and not spec.get("revival"),
            "상품 오류",
        )
        if kind == "item":
            self.item_spec(spec)
        else:
            self.ability(spec)

    def grant(self, kind, spec):
        self.validate_product(kind, spec)
        if kind == "item":
            return self.acquire(spec)
        return self.register(dict(spec, kind=kind))

    def do_stock(self, products):
        self.safe(True)
        require(products and not self.q_shop(), "기존 재고 소진 필요")
        for key, p in products.items():
            words(key)
            integer(p["price"], 1)
            integer(p["stock"], 1)
            self.validate_product(p["kind"], p["spec"])
            require(p["kind"] == "item" or p["stock"] == 1, "단일 능력 상품")
        self.s["shop"] = products

    def q_shop(self):
        if self.s["shop"] is None:
            return None
        return {
            k: v
            for k, v in self.s["shop"].items()
            if v["kind"] == "item" or v["spec"]["id"] not in self.earth["abilities"]
        }

    def do_buy(self, id):
        self.safe(True)
        p = self.s["shop"][id]
        self.pay(p["price"], "shop")
        p["stock"] -= 1
        if not p["stock"]:
            del self.s["shop"][id]
        return self.grant(p["kind"], p["spec"])

    def do_draw(self, pool):
        self.safe(True)
        require(not self.s["pending"], "기존 추첨 처리 필요")
        rule = self.rules["draw"][pool]
        self.pay(rule["cost"], "draw")
        tier = random.choices(TIERS, weights=rule["weights"])[0]
        self.s["pending"] = dict(id=uuid.uuid4().hex, tier=tier, pool=pool)
        return self.s["pending"]

    def do_claim(self, id, kind, spec):
        p = self.s["pending"]
        require(p and p["id"] == id and p["tier"] == spec["tier"], "추첨 불일치")
        self.validate_product(kind, spec)
        self.s["pending"] = None
        if kind != "item" and spec["id"] in self.q_abilities():
            old = self.q_abilities()[spec["id"]]
            require(old["name"] == spec["name"] and old["tier"] == p["tier"], "ID 충돌")
            self.s["dust"] += self.rules["duplicates"]["dust"][TIERS.index(p["tier"])]
            return dict(dust=self.s["dust"])
        return self.grant(kind, spec)

    def do_exchange(self, spec):
        self.safe(True)
        cost = self.rules["duplicates"]["choice_cost"][TIERS.index(spec["tier"])]
        require(self.s["dust"] >= cost, "가루 부족")
        self.s["dust"] -= cost
        return self.grant("ability", spec)

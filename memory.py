"""장면과 인물 기록. 공개 경로는 허용 필드만 반환한다."""

import uuid
import json
from core import require, words, integer, identity, encode, byte_size


class Memory:
    def do_npc(self, id, name, **details):
        for value in details.get("stats", {}).values():
            integer(value)
        self.db.execute(
            "INSERT INTO people VALUES(?,?,?)",
            (self.rid, words(id), encode(dict(details, name=words(name)))),
        )
        return id

    def person(self, id, run=None):
        row = self.db.execute(
            "SELECT data FROM people WHERE run=? AND id=?", (run or self.rid, id)
        ).fetchone()
        require(row, "인물 없음")
        return json.loads(row[0])

    def do_update(self, id, **changes):
        data = self.person(id)
        for value in changes.get("stats", {}).values():
            integer(value)
        data.update(changes)
        words(data["name"])
        self.db.execute(
            "UPDATE people SET data=? WHERE run=? AND id=?",
            (encode(data), self.rid, id),
        )

    def q_person(self, id):
        return self.person(id)["name"]

    def gm_person(self, id, before=2**63 - 1, limit=8):
        rows = self.db.execute(
            """SELECT e.seq,e.id,coalesce(e.summary,e.text) FROM knowledge k
            JOIN events e ON e.seq=k.seq WHERE k.run=? AND k.npc=? AND k.seq<?
            ORDER BY k.seq DESC LIMIT ?""",
            (self.rid, id, before, integer(limit, 1, 100)),
        )
        return dict(profile=self.person(id), memory=list(map(list, rows)))

    def event(self, id):
        row = self.db.execute(
            "SELECT * FROM events WHERE run=? AND id=?", (self.rid, identity(id))
        ).fetchone()
        require(row, "사건 없음")
        return row

    def do_note(self, id, text, source="변화", public=True, known=(), importance=1):
        require(
            source in ("원작", "보완", "변화") and type(public) is bool,
            "기록 분류 오류",
        )
        key = identity(id)
        require(not key.startswith("!"), "예약 ID")
        cur = self.db.execute(
            "INSERT INTO events(run,id,minute,text,public,importance,source) VALUES(?,?,?,?,?,?,?)",
            (
                self.rid,
                key,
                self.run["time"],
                words(text, 20000),
                public,
                integer(importance),
                source,
            ),
        )
        for npc in known:
            self.person(npc)
            self.db.execute(
                "INSERT INTO knowledge VALUES(?,?,?)", (self.rid, npc, cur.lastrowid)
            )
        return key

    def do_summarize(self, id, summary):
        row = self.event(id)
        require(
            row[2] != self.run["scene"] and len(words(summary)) < len(row[4]),
            "요약 오류",
        )
        self.db.execute("UPDATE events SET summary=? WHERE seq=?", (summary, row[0]))

    def q_event(self, id):
        row = self.event(id)
        require(row[5], "공개 기록 없음")
        return dict(text=row[4], source=row[7], time=row[3])

    def gm_event(self, id):
        return list(self.event(id))

    def gm_timeline(self, before=2**63 - 1, limit=8):
        rows = self.db.execute(
            """SELECT seq,id,minute,source,public,coalesce(summary,text)
            FROM events WHERE run=? AND seq<? ORDER BY seq DESC LIMIT ?""",
            (self.rid, before, integer(limit, 1, 100)),
        )
        return list(map(list, rows))

    def do_promise(self, id, npc, text):
        require(npc in self.run["present"], "현장 인물 필요")
        key = self.do_note(id, text, known=[npc], importance=3)
        self.run.setdefault("promises", {})[key] = dict(npc=npc, text=text)
        return key

    def do_close_promise(self, id, event):
        require(self.event(event)[0] > self.event(id)[0], "약속 이후 사건 필요")
        del self.run["promises"][identity(id)]

    def q_promises(self):
        return self.run.get("promises", {})

    def q_timeline(self, before=2**63 - 1, limit=6, important=False):
        order = "importance DESC,seq DESC" if important else "seq DESC"
        return list(
            map(
                list,
                self.db.execute(
                    f"""SELECT seq,id,minute,source,coalesce(summary,text)
            FROM events WHERE run=? AND public=1 AND seq<? ORDER BY {order} LIMIT ?""",
                    (self.rid, before, integer(limit, 1, 100)),
                ),
            )
        )

    def q_handoff(self):
        result = self.q_status()
        result.update(present=[], recent=[], important=[])
        for field, values in (
            ("present", self.run["present"]),
            ("recent", self.q_timeline()),
            ("important", self.q_timeline(important=True)),
        ):
            for v in values:
                if field == "important" and v in result["recent"]:
                    continue
                result[field].append(v)
                if byte_size(result) > self.rules["handoff_bytes"]:
                    result[field].pop()
        if byte_size(result) > self.rules["handoff_bytes"]:
            return self.info()
        return result

    def do_scene(
        self, id, text, minutes=0, present=(), safe=None, hazards=(), damage=0, heal=0
    ):
        require(not (safe and hazards) and not (damage and heal), "장면 모순")
        self.advance(minutes)
        key = self.do_note(id, text, known=present)
        self.run.update(
            scene=key,
            present=list(present),
            safe=bool(safe and words(safe)),
            reason=safe,
            hazards=list(hazards),
        )
        body = self.run["body"]
        body["hp"] = min(
            10 + 4 * self.stats()["체력"], body["hp"] + integer(heal)
        ) - integer(damage)
        if body["hp"] <= 0:
            body["hp"] = 0
            item = self.run["revival"]
            if item and self.usable(item):
                self.remove(item)
                body["hp"] = 1
            elif self.rid == "earth":
                self.s["terminated"] = True
                if self.s["summon"]:
                    self.do_dismiss()
            else:
                self.archive(self.rid, "dead")
                return dict(dead=True)
        return dict(time=self.run["time"], hp=body["hp"], safe=self.run["safe"])

    def do_equip(self, item):
        require(
            self.usable(item) and self.q_inventory()[item].get("revival"), "장착 불가"
        )
        self.run["revival"] = item

    def do_observe(self, id, item):
        require(
            id in self.run["present"] and self.q_inventory()[item].get("observe"),
            "관측 불가",
        )
        self.do_consume(item)
        return words(self.person(id)["hp_band"])

    def do_contract(self, npc, purpose, risk, consent):
        require(npc in self.run["present"] and consent is True, "계약 동의 필요")
        key = uuid.uuid4().hex
        self.s["contracts"][key] = dict(
            run=self.rid, npc=npc, purpose=words(purpose), risk=words(risk)
        )
        return key

    def q_contracts(self):
        return self.s["contracts"]

    def do_summon(self, contract, purpose, risk, consent):
        c = self.s["contracts"][contract]
        require(
            not self.s["summon"]
            and not self.s["cooldown"]
            and c["run"] != self.rid
            and c["purpose"] == purpose
            and c["risk"] == risk
            and consent is True,
            "소환 불가",
        )
        self.s["summon"] = dict(contract=contract, left=self.rules["summon"]["minutes"])
        return self.s["summon"]

    def gm_summon(self):
        c = self.s["contracts"][self.s["summon"]["contract"]]
        stats = self.person(c["npc"], c["run"]).get("stats", {})
        return {k: min(v, stats.get(k, 0)) for k, v in self.stats().items()}

    def do_summon_act(self, consent, experience, ability=None):
        require(consent is True, "행동 거부")
        c = self.s["contracts"][self.s["summon"]["contract"]]
        if ability:
            require(
                ability in self.person(c["npc"], c["run"]).get("abilities", [])
                and ability not in self.run["constraints"]
                and self.run["compatibility"].get(ability),
                "소환 기술 제한",
            )
        saved = self.rid
        self.s["active"] = c["run"]
        self.do_note(uuid.uuid4().hex, experience, public=False, known=[c["npc"]])
        self.s["active"] = saved

    def do_dismiss(self):
        require(self.s["summon"], "소환 없음")
        self.s.update(summon=None, cooldown=self.rules["summon"]["cooldown_minutes"])

    def do_revoke(self, contract):
        if self.s["summon"] and self.s["summon"]["contract"] == contract:
            self.do_dismiss()
        del self.s["contracts"][contract]

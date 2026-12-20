"""PlayLife v0.20 · Python 3.10+ 표준 라이브러리."""

import argparse
from contextlib import closing
import hashlib
import inspect
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile

from core import (
    Base,
    DDL,
    ROOT,
    SCHEMA,
    Rejected,
    encode,
    initial,
    integer,
    require,
    words,
)
from economy import Economy
from memory import Memory
from worlds import Worlds


class Game(Worlds, Economy, Memory, Base):
    pass


def connect(path, readonly=False):
    mode = "ro" if readonly else "rw"
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=" + mode, uri=True)


def snapshot(state):
    data = encode(state)
    return data, hashlib.sha256(data.encode()).hexdigest()


def create(path, name="이상현"):
    state = initial(name)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=False)
    with closing(connect(path)) as db, db:
        db.executescript(DDL)
        db.execute("INSERT INTO state VALUES(?,?)", snapshot(state))
        return Game(db, state).q_status()


def load(db):
    require(
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='state'"
        ).fetchone(),
        "v0.20 세이브 필요",
    )
    data, digest = db.execute("SELECT * FROM state").fetchone()
    require(hashlib.sha256(data.encode()).hexdigest() == digest, "상태 손상")
    state = json.loads(data)
    require(state["schema"] == SCHEMA, "스키마 불일치")
    return Game(db, state)


def execute(path, request, *, backup=True):
    """steps = [[동작명, 키워드 인수], ...]. 요청 전체가 한 커밋."""
    payload = encode(request)
    req = json.loads(payload)
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        game = load(db)
        s = game.s
        key = words(req["request_id"], 128)
        require(req["campaign"] == s["campaign"], "캠페인 불일치")
        old = db.execute(
            "SELECT request,response FROM receipts WHERE id=?", (key,)
        ).fetchone()
        if old:
            require(old[0] == payload, "요청 충돌")
            return json.loads(old[1])
        require(
            integer(req["version"]) == s["version"] and req["run"] == game.rid,
            "오래된 상태",
        )
        steps = req["steps"]
        require(isinstance(steps, list) and steps, "빈 요청")
        if backup:
            backup_file(
                path, Path(str(path) + f".backup{s['version'] % 3}"), replace=True
            )
        results = []
        original_run = game.rid
        for step in steps:
            require(isinstance(step, list) and len(step) == 2, "동작 형식 오류")
            action, args = step
            require(game.rid == original_run, "회차 전환은 마지막에 실행")
            require(not s["terminated"], "영구 종료")
            require(not s["pending"] or action == "claim", "미수령 추첨 처리 필요")
            require(
                action not in ("draw", "discard", "plans") or len(steps) == 1,
                "단독 실행 필요",
            )
            method = getattr(game, "do_" + words(action), None)
            require(method and isinstance(args, dict), "명령 오류")
            try:
                results.append(json.loads(encode(method(**args))))
            except (
                TypeError,
                KeyError,
                IndexError,
                ValueError,
                AttributeError,
                sqlite3.IntegrityError,
            ):
                raise Rejected("중복 또는 인수 오류") from None
        s["version"] += 1
        response = dict(**game.info(), points=s["points"], result=results)
        db.execute("UPDATE state SET data=?,digest=?", snapshot(s))
        db.execute(
            "INSERT INTO receipts VALUES(?,?,?)", (key, payload, encode(response))
        )
        return response


def apply(path, state, request_id, *steps, backup=True):
    return execute(
        path,
        dict(
            request_id=request_id,
            steps=steps,
            **{k: state[k] for k in ("campaign", "version", "run")},
        ),
        backup=backup,
    )


def view(path, kind="status", *, gm=False, **args):
    with closing(connect(path, True)) as db:
        db.execute("BEGIN")
        game = load(db)
        if kind == "verify":
            return game.verify()
        method = getattr(game, ("gm_" if gm else "q_") + words(kind), None)
        require(method, "조회 오류")
        return method(**args)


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


BUNDLE_FILES = (
    "playlife.py",
    "rules.json",
    "core.py",
    "worlds.py",
    "economy.py",
    "memory.py",
    "HANDOFF.md",
    "GUIDE.md",
    "README.md",
)


def export_bundle(source, destination):
    destination = Path(destination)
    require(not destination.exists(), "내보내기 대상 존재")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / "campaign.db"
        info = backup_file(source, db)
        files = {
            "campaign.db": db.read_bytes(),
            "handoff.json": encode(view(db, "handoff")).encode("utf-8"),
        }
        for name in BUNDLE_FILES:
            files[name] = (ROOT / name).read_bytes()
        manifest = {
            **info,
            "files": {
                n: {"size": len(b), "sha256": hashlib.sha256(b).hexdigest()}
                for n, b in files.items()
            },
        }
        with (
            destination.open("xb") as output,
            zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z,
        ):
            for n, b in files.items():
                z.writestr(n, b)
            z.writestr("manifest.json", encode(manifest))
        return info


def import_bundle(source, destination):
    destination = Path(destination)
    require(not destination.exists(), "기존 저장 파일은 덮어쓸 수 없음")
    with zipfile.ZipFile(source) as z:
        names = z.namelist()
        expected = {"manifest.json", "campaign.db", "handoff.json", *BUNDLE_FILES}
        require(
            len(names) == len(set(names)) and set(names) == expected, "백업 구성 오류"
        )
        require(sum(i.file_size for i in z.infolist()) <= 200_000_000, "백업 크기 초과")
        manifest = json.loads(z.read("manifest.json"))
        require(
            set(manifest["files"]) == set(names) - {"manifest.json"}, "백업 목록 오류"
        )
        for n, meta in manifest["files"].items():
            data = z.read(n)
            require(
                len(data) == meta["size"]
                and hashlib.sha256(data).hexdigest() == meta["sha256"],
                "백업 해시 오류",
            )
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "campaign.db"
            db.write_bytes(z.read("campaign.db"))
            info = view(db, "verify")
            require(
                all(
                    info[k] == manifest[k]
                    for k in ("campaign", "version", "schema", "last_scene", "run")
                ),
                "백업 메타 불일치",
            )
            return backup_file(db, destination)


def main():
    parser = argparse.ArgumentParser(description="PlayLife v0.20")
    parser.add_argument("--db", type=Path, default=ROOT / "saves" / "main.db")
    parser.add_argument("command")
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--gm", action="store_true")
    args = parser.parse_args()
    cmd, path = args.command, args.db
    if cmd == "new":
        return create(path)
    if cmd == "actions":
        return {
            k: str(inspect.signature(getattr(Game, k)))
            for k in dir(Game)
            if k.startswith(("do_", "q_", "gm_"))
        }
    if cmd in ("backup", "export", "import", "restore"):
        require(args.file, "파일 경로 필요")
        if cmd == "import":
            return import_bundle(args.file, path)
        if cmd == "restore":
            return backup_file(args.file, path)
        return (backup_file if cmd == "backup" else export_bundle)(path, args.file)
    data = json.loads(args.file.read_text(encoding="utf-8-sig")) if args.file else {}
    if cmd == "apply":
        return execute(path, data)
    return view(path, cmd, gm=args.gm, **data)


if __name__ == "__main__":
    try:
        print(encode(main()))
    except Rejected as exc:
        print(encode(dict(error=str(exc))))
        raise SystemExit(2)
    except (
        sqlite3.Error,
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        zipfile.BadZipFile,
    ):
        print(encode(dict(error="저장 파일 또는 입력 오류")))
        raise SystemExit(2)

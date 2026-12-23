"""
Bulk JSON import logic for The God Factory University.
Extracted from database.py for modularity (DEVELOPMENT.md Rule 5).
"""
from __future__ import annotations

import json
import time
from pathlib import Path


_SCHEMA_CACHE: dict | None = None
_ASSIGNMENT_SCHEMA_CACHE: dict | None = None


def _load_schema() -> dict | None:
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is not None:
        return _SCHEMA_CACHE
    schema_path = Path(__file__).resolve().parent.parent / "schemas" / "course_validation_schema.json"
    if not schema_path.exists():
        return None
    try:
        _SCHEMA_CACHE = json.loads(schema_path.read_text(encoding="utf-8"))
        return _SCHEMA_CACHE
    except Exception:
        return None


def _load_assignment_schema() -> dict | None:
    global _ASSIGNMENT_SCHEMA_CACHE
    if _ASSIGNMENT_SCHEMA_CACHE is not None:
        return _ASSIGNMENT_SCHEMA_CACHE
    schema_path = Path(__file__).resolve().parent.parent / "schemas" / "assignment_schema.json"
    if not schema_path.exists():
        return None
    try:
        _ASSIGNMENT_SCHEMA_CACHE = json.loads(schema_path.read_text(encoding="utf-8"))
        return _ASSIGNMENT_SCHEMA_CACHE
    except Exception:
        return None


def validate_course_json(obj: dict) -> list[str]:
    try:
        import jsonschema
    except ImportError:
        return []
    schema = _load_schema()
    if schema is None:
        return []
    errors = []
    if "modules" not in obj:
        return []
    v = jsonschema.Draft7Validator(schema)
    for error in v.iter_errors(obj):
        path = " -> ".join(str(p) for p in error.absolute_path) if error.absolute_path else "(root)"
        errors.append(f"Schema: {path}: {error.message}")
    return errors


def validate_assignment_batch(obj: dict) -> list[str]:
    try:
        import jsonschema
    except ImportError:
        return []
    schema = _load_assignment_schema()
    if schema is None:
        return []
    errors = []
    v = jsonschema.Draft7Validator(schema)
    for error in v.iter_errors(obj):
        path = " -> ".join(str(p) for p in error.absolute_path) if error.absolute_path else "(root)"
        errors.append(f"AssignmentSchema: {path}: {error.message}")
    return errors


def _is_assignment_batch(obj: dict) -> bool:
    return "assignments" in obj and isinstance(obj.get("assignments"), list) and "modules" not in obj


def documents(raw: str) -> tuple[list, str]:
    """Every JSON document in a text, whatever stands around it: a chatbot's answers come with sentences and code
    fences, and several of them are pasted one after another. Returns (documents, what is wrong)."""
    decoder, out, at, wrong = json.JSONDecoder(strict=False), [], 0, ""
    end = len(raw.rstrip().rstrip("`").rstrip())
    while True:
        at = min((i for i in (raw.find("{", at), raw.find("[", at)) if i >= 0), default=-1)
        if at < 0:
            return out, wrong or ("" if out else "There is no JSON in it.")
        try:
            doc, at = decoder.raw_decode(raw, at)
        except json.JSONDecodeError as err:
            if raw[at] == "{" and not wrong:
                wrong = f"The JSON is broken at line {raw.count(chr(10), 0, err.pos) + 1}: {err.msg}." + (" It seems to be cut off at the end." if err.pos >= end - 1 else "")
            after = raw.find("```", at)  # a broken document is not searched for its innards
            at = after if after >= 0 else raw.find("\n", at) if raw.find("\n", at) >= 0 else len(raw)
            continue
        out += [x for x in (doc if isinstance(doc, list) else [doc]) if isinstance(x, dict) and x]


def _screens(lec: dict) -> dict:
    """"scenes": [{narration, on_screen}] is how a scene is written for the import; the video reads video_recipe."""
    if not isinstance(lec.get("scenes"), list):
        return lec
    lec = dict(lec)
    part, scenes = int(lec.pop("part", 1) or 1), lec.pop("scenes")
    lec["video_recipe"] = {"scene_blocks": [{**{k: v for k, v in s.items() if k != "narration"}, "block_id": str(s.get("block_id") or f"P{part}S{i}"), "narration_prompt": str(s.get("narration") or s.get("narration_prompt") or "")}
                                            for i, s in enumerate(scenes, 1) if isinstance(s, dict)]}
    if part > 1:
        lec["_more_scenes"] = True
    return lec


def _old(table: str, row_id: str, tx_func) -> dict:
    """What the campus holds of a lecture or module already."""
    with tx_func() as con:
        r = con.execute(f"SELECT * FROM {table} WHERE id=?", (row_id,)).fetchone()  # noqa: S608  table is a word of this file
    if not r:
        return {}
    try:
        data = json.loads(r["data"] or "{}")
    except ValueError:
        data = {}
    return {**dict(r), "data": data if isinstance(data, dict) else {}}


def _add_to(old: dict, new: dict) -> dict:
    """A later piece of a lecture is put to what is there; what the piece does not speak of stays."""
    out = {**old, **{k: v for k, v in new.items() if v not in (None, "", [], {}) and k != "_more_scenes"}}
    if new.get("_more_scenes"):
        ids = {s["block_id"] for s in new["video_recipe"]["scene_blocks"]}
        have = [s for s in ((old.get("video_recipe") or {}).get("scene_blocks") or []) if s.get("block_id") not in ids]
        out["video_recipe"] = {"scene_blocks": have + new["video_recipe"]["scene_blocks"]}
    return out


def _measure_again(course_id: str, tx_func) -> None:
    """A course that grew piece by piece is worth what it holds now."""
    from academics import load
    from core import course_desk
    doc = course_desk._campus(course_id)
    if doc:
        with tx_func() as con:
            con.execute("UPDATE courses SET credits=? WHERE id=?", (load.measure(doc)["credits"], course_id))


def bulk_import_json(raw, *, tx_func, upsert_course, upsert_module, upsert_lecture,
                     unlock_achievement, add_xp, validate_only: bool = False,
                     save_assignment_fn=None) -> tuple[int, list[str]]:
    """Import courses, modules, lectures or assignment batches. `raw` is JSON text (one document, a list, or one
    object per line) or already-parsed data (a dict or a list of dicts). Returns (objects imported, errors)."""
    objects = []
    if isinstance(raw, (dict, list)):  # several pages pass parsed JSON straight from the Professor
        objects = raw if isinstance(raw, list) else [raw]
        raw = ""
    raw = (raw or "").strip()
    imported, errors, grown = 0, [], set()
    if raw:
        try:
            parsed = json.loads(raw)
            objects = parsed if isinstance(parsed, list) else [parsed]
        except json.JSONDecodeError:
            objects, wrong = documents(raw)
            if wrong:
                errors.append(wrong)
    for i, obj in enumerate(objects):
        if not isinstance(obj, dict):
            errors.append(f"Object {i + 1}: expected a JSON object, got {type(obj).__name__}")
            continue
        obj = _screens(obj)
        for m in obj["modules"] if isinstance(obj.get("modules"), list) else []:
            if isinstance(m, dict) and isinstance(m.get("lectures"), list):
                m["lectures"] = [_screens(x) if isinstance(x, dict) else x for x in m["lectures"]]
        if _is_assignment_batch(obj):
            schema_errors = validate_assignment_batch(obj)
            if schema_errors:
                prefix = f"Object {i + 1}" if len(objects) > 1 else "Input"
                errors.extend(f"{prefix}: {e}" for e in schema_errors)
                continue
            if validate_only:
                imported += 1
                continue
            if save_assignment_fn is None:
                errors.append(f"Object {i + 1}: assignment batch detected but no assignment handler available")
                continue
            try:
                _import_assignment_batch(obj, tx_func=tx_func, save_assignment_fn=save_assignment_fn)
                imported += 1
                grown.add(str(obj["course_id"]))
            except Exception as e:
                errors.append(f"Object {i + 1}: {e}")
            continue
        schema_errors = validate_course_json(obj)
        if schema_errors:
            prefix = f"Object {i + 1}" if len(objects) > 1 else "Input"
            errors.extend(f"{prefix}: {e}" for e in schema_errors)
            continue
        if validate_only:
            imported += 1
            continue
        # The upserts each run their own transaction, so a SAVEPOINT on another connection could not roll them back;
        # the object was validated against the schema above, which is what keeps half-written imports rare.
        try:
            if "modules" in obj and "course_spec_version" not in obj:
                obj = _scoped_ids(obj)
            course_id = _import_one_object(obj, upsert_course=upsert_course, tx_func=tx_func,
                                           upsert_module=upsert_module, upsert_lecture=upsert_lecture)
            imported += 1
            grown.add(str(obj.get("course_id") or ""))
            if course_id and save_assignment_fn is not None:
                embedded = _embedded_assignments(obj)
                if embedded:  # assignments written inside a course become real, gradable University assignments
                    _import_assignment_batch({"course_id": course_id, "assignments": embedded},
                                             tx_func=tx_func, save_assignment_fn=save_assignment_fn)
        except Exception as e:
            errors.append(f"Object {i + 1}: {e}")

    for cid in grown - {""}:
        _measure_again(cid, tx_func)
    if imported > 0 and not validate_only:
        unlock_achievement("bulk_import")
        add_xp(imported * 25, f"Bulk imported {imported} objects", "import")
        from core.logger import log_import
        log_import("bulk_json", "completed", items=imported)

    if errors:
        from core.logger import log_import
        log_import("bulk_json", "errors", items=len(errors))

    return imported, errors


def _scoped_ids(obj: dict) -> dict:
    """Module and lecture ids are global in the database: an LLM's "M01"/"M01L01" in a second course used to take over
    the first course's rows. Ids that do not already start with the course id get it as a prefix; lecture references
    of assignments (due_after_lecture) follow."""
    obj = json.loads(json.dumps(obj))  # a copy: the caller's document is not changed
    cid = str(obj.get("course_id") or obj.get("id") or f"course_{int(time.time())}")
    obj["course_id"] = cid
    renamed: dict[str, str] = {}

    def scoped(x: str) -> str:
        return x if x.startswith(cid) else f"{cid}-{x}"
    for i, module in enumerate(obj.get("modules") or []):
        mid = str(module.get("module_id") or module.get("id") or f"M{i + 1}")
        new_mid = scoped(mid)
        module["module_id"] = new_mid
        module.pop("id", None)
        for j, lecture in enumerate(module.get("lectures") or []):
            lid = str(lecture.get("lecture_id") or lecture.get("id") or f"{mid}-L{j + 1}")
            new_lid = scoped(lid)
            renamed[lid] = new_lid
            lecture["lecture_id"] = new_lid
            lecture.pop("id", None)
            for a in lecture.get("assignments") or []:
                if isinstance(a, dict) and a.get("due_after_lecture") in renamed:
                    a["due_after_lecture"] = renamed[a["due_after_lecture"]]
    for a in obj.get("assignments") or []:
        if isinstance(a, dict) and a.get("due_after_lecture") in renamed:
            a["due_after_lecture"] = renamed[a["due_after_lecture"]]
        if isinstance(a, dict) and a.get("assignment_id") and not str(a["assignment_id"]).startswith(cid):
            a["assignment_id"] = f"{cid}-{a['assignment_id']}"
    return obj


def _embedded_assignments(obj: dict) -> list:
    """Assignments written inside a course document: course-level ones and those under each lecture."""
    out = [a for a in (obj.get("assignments") or []) if isinstance(a, dict) and a.get("title")]
    for i, module in enumerate(obj.get("modules") or []):
        mid = module.get("module_id") or module.get("id") or f"M{i}"
        for j, lecture in enumerate(module.get("lectures") or []):
            lid = lecture.get("lecture_id") or lecture.get("id") or f"{mid}_L{j}"
            for k, a in enumerate(lecture.get("assignments") or []):
                if isinstance(a, dict) and a.get("title"):
                    out.append({**a, "assignment_id": a.get("assignment_id") or f"{lid}-A{k:02d}",
                                "due_after_lecture": a.get("due_after_lecture") or lid})
    return out


def _import_one_object(obj: dict, *, upsert_course, upsert_module, upsert_lecture, tx_func):
    """Import one object; returns the course id when it was a whole course."""
    if "modules" in obj:
        return _import_course(obj, upsert_course=upsert_course, upsert_module=upsert_module,
                              upsert_lecture=upsert_lecture, tx_func=tx_func)
    elif "lectures" in obj and "course_id" in obj:
        _import_module(obj, upsert_module=upsert_module, upsert_lecture=upsert_lecture)
    elif "lecture_id" in obj or ("title" in obj and "video_recipe" in obj):
        _import_lecture_flat(obj, upsert_lecture=upsert_lecture, tx_func=tx_func)
    elif "course_spec_version" in obj:
        for module in obj.get("modules", []):
            for lecture in module.get("lectures", []):
                course_id = obj.get("course_id", "imported_course")
                upsert_course(course_id, obj.get("title", "Imported Course"),
                              obj.get("audience", ""), obj.get("total_lectures", 3), obj)
                upsert_module(module["module_id"], course_id, module["title"],
                              int(module["module_id"].replace("M", "") if module.get("module_id", "").startswith("M") else 0), module)
                upsert_lecture(lecture["lecture_id"], module["module_id"], course_id,
                               lecture["title"], _minutes(lecture), 0, lecture)
    else:
        raise ValueError(f"Cannot detect object type: keys={list(obj.keys())[:6]}")


def _minutes(lecture: dict) -> float:
    """How long a lecture is: measured from its words; what it says about itself only when there is nothing to measure."""
    from academics import load
    return round(load.measure_lecture(lecture)["video_min"]) or lecture.get("duration_min") or 0


def _import_course(obj: dict, *, upsert_course, upsert_module, upsert_lecture, tx_func) -> str:
    """Credit is what the content is worth (one credit = 45 hours of study), never what the document claims: a model
    that writes one lesson and calls it a 3-credit course does not make it one. The claim is kept for the audit."""
    from academics import load
    course_id = obj.get("course_id") or obj.get("id") or f"course_{int(time.time())}"
    worth = load.measure(obj)["credits"]
    if obj.get("credits") is not None:
        obj = {**obj, "claimed_credits": obj.get("claimed_credits", obj["credits"])}
    upsert_course(course_id, obj.get("title", "Imported"), obj.get("description", ""),
                  worth, obj, parent_course_id=obj.get("parent_course_id"),
                  depth_level=obj.get("depth_level", 0),
                  depth_target=obj.get("depth_target", 0),
                  pacing=obj.get("pacing", "standard"),
                  is_jargon_course=1 if obj.get("is_jargon_course") else 0,
                  jargon=json.dumps(obj["jargon"]) if obj.get("jargon") else None)
    for i, module in enumerate(obj.get("modules", [])):
        mid = module.get("module_id") or module.get("id") or f"{course_id}_M{i}"
        upsert_module(mid, course_id, module.get("title", f"Module {i}"), i, module)
        for j, lecture in enumerate(module.get("lectures", [])):
            lid = lecture.get("lecture_id") or lecture.get("id") or f"{mid}_L{j}"
            if not load.reading(lecture) and not load.scenes_of(lecture):  # an outline sent again does not wipe what was written
                lecture = _add_to((_old("lectures", lid, tx_func) or {}).get("data") or {}, lecture)
            upsert_lecture(lid, mid, course_id, lecture.get("title", f"Lecture {j}"),
                           _minutes(lecture), j, lecture)
    return course_id


def _import_module(obj: dict, *, upsert_module, upsert_lecture) -> None:
    course_id = obj.get("course_id", "unknown")
    mid = obj.get("module_id") or obj.get("id") or f"module_{int(time.time())}"
    upsert_module(mid, course_id, obj.get("title", "Module"), 0, obj)
    for j, lecture in enumerate(obj.get("lectures", [])):
        lid = lecture.get("lecture_id") or f"{mid}_L{j}"
        upsert_lecture(lid, mid, course_id, lecture.get("title", f"Lecture {j}"),
                       _minutes(lecture), j, lecture)


def _import_lecture_flat(obj: dict, *, upsert_lecture, tx_func) -> None:
    """One lecture, or one more piece of a lecture (its text, its scenes, its exercises)."""
    lid, cid = str(obj.get("lecture_id") or obj.get("id") or ""), str(obj.get("course_id") or "")
    old = _old("lectures", lid, tx_func) or _old("lectures", f"{cid}-{lid}", tx_func)
    if old and (not cid or old["course_id"] == cid):
        data = _add_to(old["data"], {k: v for k, v in obj.items() if k not in ("lecture_id", "module_id", "course_id")})
        obj["course_id"] = old["course_id"]
        upsert_lecture(old["id"], old["module_id"], old["course_id"], data.get("title") or old["title"], _minutes(data), old["order_index"], data)
        return
    mid = str(obj.get("module_id") or "")
    module = _old("modules", mid, tx_func) or _old("modules", f"{cid}-{mid}", tx_func)
    if not module:
        raise ValueError(f"the lecture {lid or obj.get('title')} belongs to no course that is here. Import the outline of the course first (with its course_id), then its lectures.")
    home = module["course_id"]
    with tx_func() as con:
        n = con.execute("SELECT COUNT(*) AS n FROM lectures WHERE module_id=?", (module["id"],)).fetchone()["n"]
    data = _add_to({}, obj)
    lid = lid or f"{module['id']}-L{n + 1}"
    obj["course_id"] = home
    upsert_lecture(lid if lid.startswith(home) else f"{home}-{lid}", module["id"], home, obj.get("title") or "Lecture", _minutes(data), n, data)


def _import_assignment_batch(obj: dict, *, tx_func, save_assignment_fn) -> None:
    course_id = obj["course_id"]
    for i, asn in enumerate(obj["assignments"]):
        asn_id = str(asn.get("assignment_id") or f"{course_id}-A{i:02d}")
        asn_id = asn_id if asn_id.startswith(str(course_id)) else f"{course_id}-{asn_id}"
        due = asn.get("due_after_lecture")
        if due and not _old("lectures", due, tx_func) and _old("lectures", f"{course_id}-{due}", tx_func):
            due = f"{course_id}-{due}"
        save_assignment_fn({
            "id": asn_id,
            "course_id": course_id,
            "lecture_id": due,
            "title": asn["title"],
            "description": asn.get("description", ""),
            "type": asn.get("type", "quiz"),
            "max_score": asn.get("max_score", 100),
            "weight": asn.get("weight", 1.0),
            "data": {
                "rubric": asn.get("rubric", []),
                "questions": asn.get("questions", []),
                "difficulty_level": asn.get("difficulty_level"),
                "time_limit_minutes": asn.get("time_limit_minutes"),
                "resources": asn.get("resources", []),
            },
        }, tx_func)

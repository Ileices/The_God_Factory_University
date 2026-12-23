"""Agent tools for the scenes and the videos of a lecture."""
from __future__ import annotations

import json

from academics import load
from academics.schemas import LAYOUTS
from llm.tool_registry import register

LECTURE = {"type": "string", "description": "ID of the lecture"}
BLOCK = {"type": "string", "description": "block_id of the scene, from list_scenes"}
SAY = {"type": "string", "description": "The exact words the student hears, 60 to 130 of them"}
SCREEN = {"type": "object", "description": f"The slide that shows what is said. layout is one of {', '.join(LAYOUTS)}; heading; and the layout's own fields, for example points (a list of short phrases), or columns and rows, or code"}


def _p(required: list[str], **props: dict) -> dict:
    return {"type": "object", "properties": props, "required": required}


def _open(lecture_id: str) -> tuple[dict, dict, list[dict]]:
    """The lecture's row, its data and its scenes. The caller changes the scenes and calls _save."""
    from core.database import get_lecture
    row = get_lecture(lecture_id)
    if not row:
        raise ValueError(f"There is no lecture {lecture_id}. course_status and get_course_manifest show the IDs.")
    data = json.loads(row.get("data") or "{}")
    return row, data, load.scenes_of(data)


def _at(scenes: list[dict], block_id: str) -> int:
    i = next((i for i, s in enumerate(scenes) if str(s.get("block_id")) == str(block_id)), -1)
    if i < 0:
        raise ValueError(f"There is no scene {block_id}. The scenes are: {', '.join(str(s.get('block_id')) for s in scenes)}")
    return i


def _save(lecture_id: str, data: dict, scenes: list[dict]) -> dict:
    from core.database import update_lecture_data
    update_lecture_data(lecture_id, {**data, "video_recipe": {**(data.get("video_recipe") or {}), "scene_blocks": scenes}})
    return {"status": "ok", "scenes": len(scenes), "minutes": load.measure_lecture({"video_recipe": {"scene_blocks": scenes}})["video_min"]}


@register(name="list_scenes", category="video", description="The scenes of a lecture's video: what is said and what the slide shows.", parameters=_p(["lecture_id"], lecture_id=LECTURE))
def list_scenes(lecture_id: str) -> dict:
    _, _, scenes = _open(lecture_id)
    return {"lecture_id": lecture_id, "scenes": [{"block_id": s.get("block_id"), "says": str(s.get("narration_prompt") or "")[:160], "words": load.words(s.get("narration_prompt")),
                                                  "layout": (s.get("on_screen") or {}).get("layout"), "heading": (s.get("on_screen") or {}).get("heading")} for s in scenes]}


@register(name="edit_scene", category="video", description="Change what is said in a scene or what its slide shows. Fields you leave out stay.", parameters=_p(["lecture_id", "block_id"], lecture_id=LECTURE, block_id=BLOCK, narration_prompt=SAY, on_screen=SCREEN))
def edit_scene(lecture_id: str, block_id: str, narration_prompt: str = "", on_screen: dict | None = None) -> dict:
    _, data, scenes = _open(lecture_id)
    s = scenes[_at(scenes, block_id)]
    if narration_prompt:
        s["narration_prompt"] = narration_prompt
    if on_screen:
        s["on_screen"] = {**(s.get("on_screen") or {}), **on_screen}
    return _save(lecture_id, data, scenes)


@register(name="add_scene", category="video", description="Add a scene to a lecture's video.", parameters=_p(["lecture_id", "narration_prompt", "on_screen"], lecture_id=LECTURE, narration_prompt=SAY, on_screen=SCREEN,
          insert_after={"type": "string", "description": "block_id of the scene before it; empty = at the end"}))
def add_scene(lecture_id: str, narration_prompt: str, on_screen: dict, insert_after: str = "") -> dict:
    _, data, scenes = _open(lecture_id)
    used = {str(s.get("block_id")) for s in scenes}
    new = {"block_id": next(b for b in (f"N{i}" for i in range(1, 9999)) if b not in used), "narration_prompt": narration_prompt, "on_screen": on_screen}
    scenes.insert(_at(scenes, insert_after) + 1 if insert_after else len(scenes), new)
    return {**_save(lecture_id, data, scenes), "block_id": new["block_id"]}


@register(name="remove_scene", category="video", description="Take a scene out of a lecture's video.", parameters=_p(["lecture_id", "block_id"], lecture_id=LECTURE, block_id=BLOCK), requires_review=True)
def remove_scene(lecture_id: str, block_id: str) -> dict:
    _, data, scenes = _open(lecture_id)
    if len(scenes) < 2:
        raise ValueError("The last scene cannot be removed.")
    scenes.pop(_at(scenes, block_id))
    return _save(lecture_id, data, scenes)


@register(name="reorder_scenes", category="video", description="Put the scenes of a lecture in another order. Scenes that are not named keep their order after the named ones.",
          parameters=_p(["lecture_id", "scene_order"], lecture_id=LECTURE, scene_order={"type": "array", "items": {"type": "string"}, "description": "block_ids in the new order"}))
def reorder_scenes(lecture_id: str, scene_order: list[str]) -> dict:
    _, data, scenes = _open(lecture_id)
    first = [scenes[_at(scenes, b)] for b in dict.fromkeys(map(str, scene_order))]
    return _save(lecture_id, data, first + [s for s in scenes if not any(s is f for f in first)])


@register(name="enhance_narration", category="video", description="Have the words of one scene written again in another way; the slide stays.",
          parameters=_p(["lecture_id", "block_id"], lecture_id=LECTURE, block_id=BLOCK, style={"type": "string", "description": "How it should be different, for example: simpler words, with a second example"}))
def enhance_narration(lecture_id: str, block_id: str, style: str = "clearer") -> dict:
    from llm.providers import cfg_from_settings, complete_text
    row, data, scenes = _open(lecture_id)
    s = scenes[_at(scenes, block_id)]
    said = complete_text(cfg_from_settings(), "You write what a teacher says in a lecture video. You keep every fact, number and name, and answer with the spoken words only.",
                         f"LECTURE: {row['title']}\nTHE SLIDE SHOWS: {json.dumps(s.get('on_screen') or {}, ensure_ascii=False)}\nTHE WORDS NOW:\n{s.get('narration_prompt', '')}\n\nWrite them again: {style}.", 700, 0.5).strip()
    if load.words(said) < 15:
        raise ValueError("The model gave no usable text; the scene was not changed.")
    s["narration_prompt"] = said
    return {**_save(lecture_id, data, scenes), "new_words": said}


@register(name="render_lecture", category="video", description="Make the video of a lecture. It is put in the queue and made in the background.", requires_review=True,
          parameters=_p(["lecture_id"], lecture_id=LECTURE, quality={"type": "string", "enum": ["storyboard", "draft", "final"], "description": "storyboard = all slides on one picture, draft = small and quick, final = the finished video"}))
def render_lecture_tool(lecture_id: str, quality: str = "final") -> dict:
    from core import course_desk as desk
    row, _, _ = _open(lecture_id)
    s = desk.ask(row["course_id"], "render", lecture_id, quality="" if quality == "final" else quality)
    return {"status": "queued", "ask": s["ask"], "message": "video_queue tells when it is finished."}


@register(name="video_queue", category="video", description="Which videos are being made, which wait, and where the finished ones are.", parameters=_p([]))
def video_queue() -> dict:
    from core import course_desk as desk
    q = desk.renders()
    return {**q, "waiting": len(q["waiting"]), "last": q["last"][:8]}

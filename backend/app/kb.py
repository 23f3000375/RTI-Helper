import json
from functools import lru_cache
from pathlib import Path
from .schemas import Authority

KB = Path(__file__).parent / "kb"


def _load(name):
    return json.loads((KB / name).read_text(encoding="utf-8"))


@lru_cache
def authorities() -> dict[str, Authority]:
    return {a["id"]: Authority(**a) for a in _load("authorities.json")}


@lru_cache
def playbooks() -> dict[str, dict]:
    return {p["id"]: p for p in _load("playbooks.json")}


@lru_cache
def states() -> dict[str, dict]:
    return _load("states.json")


@lru_cache
def act() -> list[dict]:
    return _load("rti_act.json")


def fee_info(authority: Authority | None) -> dict:
    s = states()
    if authority is None:
        return s["default"]
    if authority.level == "central":
        return s["central"]
    return s.get(authority.state or "", s["default"])


def allowed_authorities(state_key: str) -> list[Authority]:
    out = []
    for a in authorities().values():
        if a.level == "central" or (state_key != "other" and a.state == state_key):
            out.append(a)
    return out

"""SillyTavern lore keeps its meaning through the REAL room imports.

The two shapes below are what SillyTavern 1.20.1 writes: a standalone world-info file
(`disable`, `order`, camelCase, `characterFilter`) and a card's embedded book
(`convertWorldInfoToCharacterBook`: trigger settings under each entry's `extensions`).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent.context import AgentCtx
from agent.kp_tools_charcard import CharcardTools
from agent.kp_tools_worldbook import WorldbookTools
from agent.services import build_services
from core.worldbook import LoreEntry
from infra.config import Settings
from infra.embeddings import FakeEmbeddings
from infra.llm import FakeLLM

ROOM = "room-st"


class _Fs:
    def get_file(self, path: str) -> str:
        return path


@pytest.fixture
def services(tmp_path):
    return build_services(Settings(data_dir=str(tmp_path / "data")), llm=FakeLLM(), embeddings=FakeEmbeddings(8))


def _ctx() -> AgentCtx:
    return AgentCtx(chat_key=ROOM, user_id="keeper", platform="tui", fs=_Fs())


def _native(uid: int, title: str, **fields) -> dict:
    return {
        "uid": uid, "key": ["harbor"], "keysecondary": [], "comment": title, "content": f"{title} text.",
        "constant": False, "selective": True, "selectiveLogic": 0, "order": 100, "position": 0,
        "disable": False, "probability": 100, "useProbability": True, "group": "", "groupWeight": 100,
        "scanDepth": None, "caseSensitive": None, "matchWholeWords": None,
        "sticky": None, "cooldown": None, "delay": None, "characterFilter": [], **fields,
    }  # fmt: skip


def _embedded(title: str, *, extensions: dict | None = None, **fields) -> dict:
    return {
        "id": 0, "keys": ["harbor"], "secondary_keys": [], "comment": title, "content": f"{title} text.",
        "constant": False, "selective": True, "insertion_order": 100, "enabled": True,
        "position": "after_char", "use_regex": True,
        "extensions": {
            "position": 1, "probability": 100, "useProbability": True, "selectiveLogic": 0, "group": "",
            "group_weight": 100, "scan_depth": None, "match_whole_words": None, "case_sensitive": None,
            "sticky": None, "cooldown": None, "delay": None, **(extensions or {}),
        },
        **fields,
    }  # fmt: skip


def _filter(kind: str, name: str, state: str = "oneOf") -> dict:
    return {"type": kind, "name": name, "state": state}


async def _entries(services) -> dict[str, LoreEntry]:
    return {entry.title: entry for entry in await services.worldbook.list(ROOM)}


async def _import_book(services, tmp_path: Path, *entries: dict) -> str:
    path = tmp_path / "book.json"
    path.write_text(json.dumps({"entries": {str(i): e for i, e in enumerate(entries)}}), encoding="utf-8")
    return await WorldbookTools(services).import_lorebook(_ctx(), file_path=str(path), _keeper=True)


async def _import_card(services, tmp_path: Path, *entries: dict) -> str:
    card = {"spec": "chara_card_v2", "spec_version": "2.0",
            "data": {"name": "Seraphina", "description": "d", "character_book": {"entries": list(entries)}}}
    path = tmp_path / "card.json"
    path.write_text(json.dumps(card), encoding="utf-8")
    return await CharcardTools(services).import_world_card(_ctx(), file_path=str(path))


async def test_standalone_book_keeps_disable_and_order(services, tmp_path):
    await _import_book(
        services, tmp_path, _native(0, "Off", disable=True), _native(1, "Low", order=5), _native(2, "High", order=250)
    )

    entries = await _entries(services)
    assert entries["Off"].enabled is False
    assert (entries["Low"].priority, entries["High"].priority) == (5, 250)
    chosen = await services.worldbook.match(ROOM, "the harbor", role="keeper", limit=2)
    assert [entry.title for entry in chosen] == ["High", "Low"]


async def test_standalone_book_ignores_the_stale_extensions_copy(services, tmp_path):
    """`convertCharacterBook` keeps the source card's `extensions` on each native entry; ST
    edits only the top-level fields afterwards, and a null there means "global default"."""
    stale = {"probability": 20, "scan_depth": 7, "sticky": 4, "position": 0}
    await _import_book(services, tmp_path, _native(0, "Edited", probability=80, position=1, extensions=stale))

    entry = (await _entries(services))["Edited"]
    assert (entry.probability, entry.scan_depth, entry.sticky, entry.position) == (80, 0, 0, "after")


async def test_embedded_book_reads_trigger_settings_from_extensions(services, tmp_path):
    await _import_card(
        services,
        tmp_path,
        _embedded(
            "Rich",
            secondary_keys=["fog", "bell"],
            extensions={
                "probability": 20, "selectiveLogic": 3, "sticky": 2, "cooldown": 3, "delay": 5, "group": "rumors",
                "group_weight": 60, "scan_depth": 4, "case_sensitive": True, "match_whole_words": True,
            },
        ),
        _embedded("Always rolls", extensions={"probability": 20, "useProbability": False}),
        _embedded("At depth", extensions={"position": 4}),
        _embedded("Null order of things", extensions={"probability": None, "group_weight": None}),
    )  # fmt: skip

    entries = await _entries(services)
    rich = entries["Rich"]
    assert (rich.probability, rich.selective_logic) == (20, "and_all")
    assert (rich.sticky, rich.cooldown, rich.delay, rich.scan_depth) == (2, 3, 5, 4)
    assert (rich.group, rich.group_weight) == ("rumors", 60)
    assert rich.case_sensitive is True and rich.match_whole_words is True
    assert rich.position == "after" and rich.priority == 100
    assert entries["Always rolls"].probability == 100
    assert entries["At depth"].position == ""  # `after_char` is only ST's lossy V2 spelling of depth
    assert (entries["Null order of things"].probability, entries["Null order of things"].group_weight) == (100, 100)


async def test_character_filter_array_is_judged_against_the_imported_card(services, tmp_path):
    me, other = "Seraphina", "Someone Else"
    cases = {
        "none": ([], True),
        "one of, me": ([_filter("character", other), _filter("character", me)], True),
        "one of, other": ([_filter("character", other)], False),
        "excluded me": ([_filter("character", me, "excluded")], False),
        "excluded other": ([_filter("character", other, "excluded")], True),
        "required tag": ([_filter("character", me), _filter("tag", "1700000000000", "required")], False),
        "one of, persona": ([_filter("persona", "user-default.png")], False),
        "excluded persona": ([_filter("persona", "user-default.png", "excluded")], True),
        "either persona or me": ([_filter("persona", "user-default.png"), _filter("character", me)], True),
        "pre-release exclude flag": ([{"type": "character", "name": me, "exclude": True}], False),
    }
    reply = await _import_card(
        services, tmp_path, *(_embedded(title, characterFilter=items) for title, (items, _) in cases.items())
    )

    entries = await _entries(services)
    assert {title: entries[title].enabled for title in cases} == {title: on for title, (_, on) in cases.items()}
    assert "5 entr" in reply and ".lore enable" in reply


async def test_character_filter_legacy_object_keeps_its_meaning(services, tmp_path):
    def legacy(names=(), tags=(), exclude=False):
        return {"isExclude": exclude, "names": list(names), "tags": list(tags)}

    cases = {
        "empty": (legacy(), True),
        "mine": (legacy(["Seraphina"]), True),
        "not mine": (legacy(["Someone Else"]), False),
        "mine and tagged": (legacy(["Seraphina"], ["17"]), False),
        "all but me": (legacy(["Seraphina"], exclude=True), False),
        "all but another": (legacy(["Someone Else"], ["17"], exclude=True), True),
    }
    await _import_card(services, tmp_path, *(_embedded(t, characterFilter=f) for t, (f, _) in cases.items()))

    entries = await _entries(services)
    assert {title: entries[title].enabled for title in cases} == {title: on for title, (_, on) in cases.items()}


async def test_a_filtered_entry_in_a_standalone_book_is_kept_off_and_counted(services, tmp_path):
    reply = await _import_book(
        services,
        tmp_path,
        _native(0, "Hers", characterFilter=[_filter("character", "Seraphina")]),
        _native(1, "Everyone's"),
    )

    entries = await _entries(services)
    assert entries["Hers"].enabled is False and entries["Everyone's"].enabled is True
    chosen = await services.worldbook.match(ROOM, "the harbor", role="keeper")
    assert [entry.title for entry in chosen] == ["Everyone's"]
    assert "1 entr" in reply and ".lore enable" in reply
    assert "Hers" not in reply  # a count: titles can be spoilers

"""Worldbook lore entries and retrieval.

This module is intentionally self-contained for the M11 leaf pass: it owns the
entry model, persistence/indexing, keyword/vector matching, import
normalization, and the prompt section renderer.

Conditional injection (the EJS-compat pass): an entry may carry a `condition` —
a safe `core.condexpr` expression over the room's deterministic variables
(`core.varspace` unifies modvars + the imported MVU tree). At match time a
conditioned entry only fires when its expression is true; FAIL-CLOSED both ways
(a broken condition, or no resolver supplied, means "don't inject"). At
injection time entry content is rendered through `core.ejs_lite` (the EJS
subset + `{{getvar::}}`/`{{var:}}` macros) with NO setter — prompt assembly is
read-only and idempotent by design, so template `setvar(...)` statements are
deliberate no-ops there. SillyTavern imports map `@@if` decorators onto
`condition`, consume `[InitVar]`/`@@initial_variables` entries into the MVU
variable tree instead of storing them as lore, and disable render-time-only
entries (`[RENDER:*]` / `@@render_*` / `@@iframe` — frontend status-bar UI that
must never reach a prompt).
"""

from __future__ import annotations

import json
import random
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from core.card_split import is_variable_declaration_entry
from core.condexpr import MAX_EXPR_LEN, CondExprError, compile_expression, evaluate_bool
from core.documents import DocumentStore
from core.ejs_lite import render as render_template
from core.ejs_lite import split_decorators, substitute_macros
from core.lore_overlay import Overlay, load_overlay
from core.lore_overlay import apply as apply_overlay
from core.mvu_compat import parse_initvar
from infra.room_facets import STORAGE_DOCUMENTS, STORAGE_ROOM_STATE, STORAGE_VECTORS, RoomStateFacet

WORLD_SCOPE = "world"
LORE_DOC_TYPE = "lore"
WORLDBOOK_COLLECTION = "worldbook"

# The KEEPER turn's injection budget, tuned for imported module cards: their rule/timeline
# entries are constant (a keeper world import preserves the flag) and a handful run 2-5KB
# each, so the browse-path default (8 entries / 4000 chars) starves the module. Oversized
# protocol/teaching blocks (10KB+) still stay out — `_cap_entries` skips anything that
# alone exceeds the budget, which also keeps ST JSONPatch tutors from steering the model
# off the engine's `_.set` wire.
#
# Named here rather than inline in `agent.prompt_builder` because two callers need the
# SAME numbers: the once-per-turn injection, and the `.lore enable|bind|show` receipt that
# tells an admin whether the entry they just switched on can actually fit (M26 §5.4 — a
# switch that silently changes nothing is how "chose = did nothing" comes back).
KEEPER_TURN_LIMIT = 12
KEEPER_TURN_BUDGET_CHARS = 12_000

_SELECTIVE_LOGICS = ("and_any", "and_all", "not_any", "not_all")
_POSITION_RANK = {"before": 0, "": 1, "after": 2}
# Probability rolls and inclusion-group picks on the injection path use real code randomness
# (iron rule #1). Tests inject a seeded random.Random via `match(rng=...)`.
_RNG = random.Random()


def _coerce_entry_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

# Untrusted imports (uploaded lorebooks / SillyTavern cards) are pinned to this scope so a file
# can never claim the cross-module "world" scope for itself; see `_normalize_import_entry`.
IMPORT_SCOPE = "session"

# Trust caps for a single import call, bounding prompt-injection surface and storage growth
# from an adversarial lorebook. Exceeding the ENTRY COUNT fails the whole import closed; an
# oversized single entry is skipped (and reported) instead — real module cards routinely mix
# ordinary lore with 10-13KB protocol/teaching blocks (the 2026-08-05 play-test card carried
# seven above the old 4000 cap, which used to fail the entire card). Injection-time prompt
# pressure is bounded separately by `match(budget_chars=...)`, so this cap is a storage bound:
# 200 × 16000 ≈ 3.2 MB worst case.
MAX_IMPORT_ENTRIES = 200
MAX_IMPORT_CONTENT_CHARS = 16000


@dataclass
class LoreEntry:
    id: str
    title: str
    content: str
    keys: list[str] = field(default_factory=list)
    category: str = "lore"
    scope: str = WORLD_SCOPE
    secret: bool = False
    constant: bool = False
    priority: int = 0
    enabled: bool = True
    condition: str = ""  # safe condexpr expression; empty = unconditional
    # --- SillyTavern trigger semantics (all optional; defaults reproduce pre-existing behavior)
    secondary_keys: list[str] = field(default_factory=list)
    selective_logic: str = "and_any"  # and_any | and_all | not_any | not_all (over secondary_keys)
    probability: int = 100  # % chance once triggered; rolled by real code (injection-path rng)
    case_sensitive: bool = False
    match_whole_words: bool = False  # ASCII-word keys only; CJK keys are unaffected
    scan_depth: int = 0  # 0 = whole provided context; N = last N non-empty lines
    position: str = ""  # ordering bucket within the lore section: "before" | "" | "after"
    sticky: int = 0  # stays active this many turns after firing
    cooldown: int = 0  # cannot re-fire this many turns after (sticky expires first)
    delay: int = 0  # not eligible until the room's turn counter reaches this
    group: str = ""  # inclusion group: at most ONE member of a group injects per turn
    group_weight: int = 100

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "content": self.content,
            "keys": list(self.keys),
            "category": self.category,
            "scope": self.scope,
            "secret": self.secret,
            "constant": self.constant,
            "priority": self.priority,
            "enabled": self.enabled,
            "condition": self.condition,
            "secondary_keys": list(self.secondary_keys),
            "selective_logic": self.selective_logic,
            "probability": self.probability,
            "case_sensitive": self.case_sensitive,
            "match_whole_words": self.match_whole_words,
            "scan_depth": self.scan_depth,
            "position": self.position,
            "sticky": self.sticky,
            "cooldown": self.cooldown,
            "delay": self.delay,
            "group": self.group,
            "group_weight": self.group_weight,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LoreEntry:
        keys = data.get("keys", [])
        if isinstance(keys, str):
            keys = [keys]
        secondary = data.get("secondary_keys", [])
        if isinstance(secondary, str):
            secondary = [secondary]
        logic = str(data.get("selective_logic") or "and_any")
        return cls(
            id=str(data.get("id") or _new_id()),
            title=str(data.get("title") or data.get("name") or data.get("comment") or "Untitled Lore"),
            content=str(data.get("content") or ""),
            keys=[str(key) for key in keys if str(key).strip()],
            category=str(data.get("category") or "lore"),
            scope=str(data.get("scope") or WORLD_SCOPE),
            secret=bool(data.get("secret", False)),
            constant=bool(data.get("constant", False)),
            priority=_coerce_entry_int(data.get("priority"), 0),
            enabled=bool(data.get("enabled", True)),
            condition=str(data.get("condition") or "")[:MAX_EXPR_LEN],
            secondary_keys=[str(key) for key in secondary if str(key).strip()],
            selective_logic=logic if logic in _SELECTIVE_LOGICS else "and_any",
            probability=min(100, max(0, _coerce_entry_int(data.get("probability"), 100))),
            case_sensitive=bool(data.get("case_sensitive", False)),
            match_whole_words=bool(data.get("match_whole_words", False)),
            scan_depth=min(200, max(0, _coerce_entry_int(data.get("scan_depth"), 0))),
            position=data.get("position") if data.get("position") in ("before", "after") else "",
            sticky=min(999, max(0, _coerce_entry_int(data.get("sticky"), 0))),
            cooldown=min(999, max(0, _coerce_entry_int(data.get("cooldown"), 0))),
            delay=min(9999, max(0, _coerce_entry_int(data.get("delay"), 0))),
            group=str(data.get("group") or ""),
            group_weight=max(1, _coerce_entry_int(data.get("group_weight"), 100)),
        )


class Worldbook:
    """Domain service over the room's `lore` documents + the vector index.

    M17: entry persistence is the documents table (one `lore` document per
    entry, insertion-ordered by `seq` — the old `worldbook.{ns}.{id}` rows and
    the separate index row are gone). The vector index and match/render logic
    stay here; the entry SECRECY contract lives in the `lore` document
    projection (`core.documents`)."""

    def __init__(self, store: Any, vector_db: Any = None, embeddings: Any = None) -> None:
        self.store = store
        self.documents = DocumentStore(store)
        self.vector_db = vector_db
        self.embeddings = embeddings

    async def add(self, chat_key: str, entry: LoreEntry, *, source: str = "") -> LoreEntry:
        entry = LoreEntry.from_dict(entry.to_dict())
        if not entry.id:
            entry.id = _new_id()
        if await self.documents.get(chat_key, LORE_DOC_TYPE, entry.id) is not None:
            entry.id = _new_id()
        await self.documents.put(chat_key, LORE_DOC_TYPE, entry.id, entry.to_dict(), source=source or None)
        await self._upsert_vector(chat_key, entry)
        return entry

    async def get(self, chat_key: str, id_or_title: str) -> LoreEntry | None:
        needle = str(id_or_title)
        for entry in await self.list(chat_key):
            if entry.id == needle or entry.title == needle:
                return entry
        return None

    async def list(self, chat_key: str, *, scope: str | None = None) -> list[LoreEntry]:
        entries: list[LoreEntry] = []
        for doc in await self.documents.list(chat_key, LORE_DOC_TYPE):
            # A single corrupt document must never break every lore lookup for
            # the whole book — skip it.
            try:
                entries.append(LoreEntry.from_dict(dict(doc.data, id=doc.id)))
            except (TypeError, ValueError):
                continue
        if scope in {"module", "session"}:
            return [entry for entry in entries if entry.scope == scope]
        return entries

    async def overlay(self, chat_key: str) -> Overlay:
        """This room's keeper-side lore overlay (M26); EMPTY when it has none."""
        return await load_overlay(self.documents, chat_key)

    async def effective_list(
        self, chat_key: str, *, scope: str | None = None, overlay: Overlay | None = None
    ) -> list[LoreEntry]:
        """Every entry with the room's overlay applied — the state activation reads.

        `overlay=None` loads it; a caller that already holds one (a single turn's
        injection) passes it so the document is read once. The entries themselves are
        never rewritten: `core.lore_overlay.apply` returns copies.
        """
        if overlay is None:
            overlay = await self.overlay(chat_key)
        return [apply_overlay(entry, overlay) for entry in await self.list(chat_key, scope=scope)]

    async def effective_get(
        self, chat_key: str, id_or_title: str, *, overlay: Overlay | None = None
    ) -> LoreEntry | None:
        """`get` with the overlay applied (the `activewi` extra pass's entrance)."""
        entry = await self.get(chat_key, id_or_title)
        if entry is None:
            return None
        if overlay is None:
            overlay = await self.overlay(chat_key)
        return apply_overlay(entry, overlay)

    async def update(self, chat_key: str, id_or_title: str, **fields: Any) -> LoreEntry | None:
        current = await self.get(chat_key, id_or_title)
        if current is None:
            return None
        data = current.to_dict()
        for key, value in fields.items():
            if key in data and key != "id":
                data[key] = value
        updated = LoreEntry.from_dict(data)
        await self.documents.put(chat_key, LORE_DOC_TYPE, updated.id, updated.to_dict())
        await self._upsert_vector(chat_key, updated)
        return updated

    async def remove(self, chat_key: str, id_or_title: str) -> bool:
        entry = await self.get(chat_key, id_or_title)
        if entry is None:
            return False
        await self.documents.delete(chat_key, LORE_DOC_TYPE, entry.id)
        if self.vector_db is not None:
            await self.vector_db.delete([_vector_id(_namespace(chat_key, entry.scope), entry.id)])
        return True

    async def remove_by_source(self, chat_key: str, source: str) -> int:
        """Delete every lore entry a given import source wrote (document provenance,
        ``meta.source``), vectors included. The primitive behind replace-on-reimport:
        `add` deliberately re-ids on collision rather than overwriting, so without a
        removal first a re-import always stacks. Entries imported before provenance
        was recorded carry no source and are never matched — a room upgraded across
        that boundary stacks once more, then replaces forever after."""
        if not source:
            return 0
        removed = 0
        for doc in await self.documents.list(chat_key, LORE_DOC_TYPE):
            if doc.source != source:
                continue
            try:
                scope = LoreEntry.from_dict(dict(doc.data, id=doc.id)).scope
            except (TypeError, ValueError):
                scope = WORLD_SCOPE
            await self.documents.delete(chat_key, LORE_DOC_TYPE, doc.id)
            if self.vector_db is not None:
                await self.vector_db.delete([_vector_id(_namespace(chat_key, scope), doc.id)])
            removed += 1
        return removed

    async def import_entries(
        self,
        chat_key: str,
        entries: list[dict[str, Any]] | dict[str, Any],
        *,
        source: str = "",
        is_keeper: bool = False,
        char_name: str = "",
        skipped_titles: list[str] | None = None,
        unreachable_titles: list[str] | None = None,
        filtered_titles: list[str] | None = None,
    ) -> int:
        """Import lorebook entries into this room.

        Uploaded lorebooks / character cards are UNTRUSTED by default: every entry is forced to
        the room-local import scope, and a non-keeper upload additionally gets ``constant``
        forced off and secret-flagged entries dropped, so a crafted file cannot inject always-on
        or keeper-only text. Callers that have verified the importer is the room's keeper pass
        ``is_keeper=True`` to retain both flags (module cards ship their rules as constant
        entries); scope is still forced regardless of trust.

        An entry whose content exceeds ``MAX_IMPORT_CONTENT_CHARS`` is SKIPPED (never a
        whole-import failure — real module cards mix ordinary lore with a few oversized
        protocol/teaching blocks); its title is appended to the caller-supplied
        ``skipped_titles`` accumulator so command surfaces can itemize what was left out.

        ``unreachable_titles`` collects the entries that landed DISABLED with no keywords
        (M26 §5.6): nothing in the engine's activation model can ever fire one, because in
        SillyTavern the card's own frontend scripts toggle them. It is a COUNT and a hint
        in the import receipt and nothing else — no grouping, no inference, no suggested
        pick (`docs/notes/rejected/sole-active-card-mechanism.md`). Variable-declaration
        entries are consumed before this point, so they never appear here.

        ``filtered_titles`` collects the entries a SillyTavern character filter switched off
        (`_passes_character_filter`); those are never also counted as unreachable.
        """
        raw_entries: Any = entries.get("entries", []) if isinstance(entries, dict) else entries
        if isinstance(raw_entries, dict):
            # SillyTavern's own world-info export keys its entries by index
            # (`{"entries": {"0": {...}, "1": {...}}}`); a card's embedded book uses a
            # list. The pack build has always accepted both, so the import must too —
            # otherwise a lorebook that builds and installs cleanly imports nothing.
            raw_entries = list(raw_entries.values())
        if not isinstance(raw_entries, list):
            return 0
        if len(raw_entries) > MAX_IMPORT_ENTRIES:
            raise ValueError("worldbook import exceeds the maximum entry count")  # i18n-exempt: surfaced via localized import failure
        # Replace, don't stack (the serialized-module contract cards.md promises): a
        # KEEPER re-import first clears what this same source wrote last time. Keeper-only
        # by design, not oversight — a player import that could remove by source would let
        # a crafted card named after the module wipe the keeper's lore and substitute its
        # own. Player re-imports stay additive, exactly as before.
        if is_keeper and source:
            await self.remove_by_source(chat_key, source)
        count = 0
        for index, raw in enumerate(raw_entries, start=1):
            if not isinstance(raw, dict):
                continue
            # MVU/ST variable-declaration entries ([InitVar], @@initial_variables,
            # [InitialVariables]) are DATA, not lore: consume them into the room's MVU variable
            # tree (existing values win — a re-import never resets play progress) and store no
            # entry. Checked before the content-length cap: a large InitVar block is legitimate.
            # KEEPER-ONLY: the tree is shared room state, so only the keeper's world import may
            # seed it — a player upload's declaration entries are dropped without effect (the
            # card splitter already removed them upstream; this is the structural backstop).
            parsed_initvar = _consume_initvar(raw)
            if parsed_initvar is not None:
                if parsed_initvar and is_keeper:
                    from core.documents import DocumentStore
                    from core.mvu_compat import mvu_init_from_initvar

                    await mvu_init_from_initvar(DocumentStore(self.store), chat_key, parsed_initvar)
                continue
            entry = _normalize_import_entry(
                raw, source=source, index=index, is_keeper=is_keeper, char_name=char_name
            )
            if entry is None:
                continue
            if char_name:
                # A card's own lorebook writes {{char}} for its character's name — that binding
                # never changes for imported entries, so substitute it STATICALLY at import
                # ({{user}} stays dynamic and resolves at render time).
                entry = _bind_char_name(entry, char_name)
            if len(entry.content) > MAX_IMPORT_CONTENT_CHARS:
                if skipped_titles is not None:
                    skipped_titles.append(entry.title)
                continue
            if entry.content:
                # Provenance rides the document (`meta.source`): it is what lets a
                # re-import surface (the dev room's reload) find and replace exactly
                # the entries this file wrote last time, instead of stacking stale
                # twins beside them (`add` dedupes by id, so an edited entry would
                # otherwise keep its old text forever).
                await self.add(chat_key, entry, source=source)
                count += 1
                if not _passes_character_filter(raw, char_name):
                    if filtered_titles is not None:
                        filtered_titles.append(entry.title)
                elif unreachable_titles is not None and not entry.enabled and not entry.keys:
                    unreachable_titles.append(entry.title)
        return count

    async def match(
        self,
        chat_key: str,
        context_text: str,
        *,
        role: str,
        limit: int = 8,
        budget_chars: int = 4000,
        resolve: Any = None,
        engine: Any = None,
        ignore_conditions: bool = False,
        rng: random.Random | None = None,
        advance_timers: bool = False,
        include_constant: bool = True,
        overlay: Overlay | None = None,
    ) -> list[LoreEntry]:
        """Select the entries to inject for `context_text`.

        `include_constant=False` is the BROWSE posture (`query_lore`): an always-on entry is
        already in every keeper prompt, and on the browse path's small `limit`/`budget_chars`
        a handful of them crowds out the very hits the query asked for. A constant entry can
        still be selected there when its keywords match; it just no longer selects itself.

        `resolve` is a `core.condexpr` resolver over the room's variables; a conditioned entry
        fires only when its condition evaluates true, and FAILS CLOSED (broken expression, or no
        resolver supplied → not injected). `engine` is an optional `core.ejs_full.FullEjsEngine`:
        a condition the closed grammar cannot parse (arbitrary-JS `@@if`) is then evaluated by
        the sandbox before failing closed. `ignore_conditions=True` is the explicit-browse path
        (e.g. the keeper's `query_lore` search) where hiding entries would be misleading.

        ST trigger semantics ride on top of the base keyword/semantic selection: secondary-key
        logic and scan windows live in `_keyword_hit`; `probability` is rolled here with `rng`
        (real code randomness — pass a seeded `random.Random` in tests); inclusion groups pick
        ONE member per group by weight; `position` buckets order the final list. Timed effects
        (sticky/cooldown/delay) track against a per-room turn counter that ONLY advances when
        `advance_timers=True` — the once-per-turn injection path (the prompt builder) passes it;
        browse/search paths leave the counter and effect windows untouched.

        The room's M26 lore OVERLAY is applied before anything else, on BOTH selection halves
        (keyword and semantic), because effective "enabled" has exactly one definition —
        `core.lore_overlay.apply`. `overlay` is loaded here unless a caller already holds it.
        """
        context = context_text or ""
        rng = rng or _RNG
        if overlay is None:
            overlay = await self.overlay(chat_key)
        entries = [entry for entry in await self.effective_list(chat_key, overlay=overlay) if entry.enabled]
        timers = await self._load_timers(chat_key)
        turn = int(timers.get("turn", 0)) + (1 if advance_timers else 0)
        timer_entries = timers.get("entries", {})

        def _timer_state(entry: LoreEntry) -> dict[str, Any]:
            state = timer_entries.get(entry.id)
            return state if isinstance(state, dict) else {}

        def _sticky_active(entry: LoreEntry) -> bool:
            return entry.sticky > 0 and _coerce_entry_int(_timer_state(entry).get("sticky_until"), -1) >= turn

        def _timer_eligible(entry: LoreEntry) -> bool:
            if entry.delay and turn < entry.delay:
                return False
            return _coerce_entry_int(_timer_state(entry).get("cooldown_until"), -1) < turn

        selected: dict[str, LoreEntry] = {}
        sticky_ids: set[str] = set()
        for entry in entries:
            if _sticky_active(entry):
                selected[entry.id] = entry
                sticky_ids.add(entry.id)
                continue
            if not _timer_eligible(entry):
                continue
            if (entry.constant and include_constant) or _keyword_hit(entry, context):
                selected[entry.id] = entry

        for entry in await self._semantic_hits(chat_key, context, limit=limit, overlay=overlay):
            if entry.id in selected:
                continue
            if _sticky_active(entry) or _timer_eligible(entry):
                selected[entry.id] = entry

        # Probability gate (sticky-active entries already "paid" their roll when they fired).
        survivors = []
        for entry in selected.values():
            if entry.id in sticky_ids or entry.probability >= 100:
                survivors.append(entry)
            elif entry.probability > 0 and rng.randint(1, 100) <= entry.probability:
                survivors.append(entry)

        visible = [entry for entry in survivors if role == "keeper" or not entry.secret]
        if not ignore_conditions:
            visible = [entry for entry in visible if _condition_holds(entry.condition, resolve, engine)]
        visible = _resolve_inclusion_groups(visible, rng, sticky_ids)
        visible.sort(key=lambda entry: (_POSITION_RANK.get(entry.position, 1), -entry.priority))
        chosen = _cap_entries(visible[:limit], budget_chars)

        if advance_timers:
            live_ids = {entry.id for entry in entries}
            kept = {
                entry_id: state
                for entry_id, state in timer_entries.items()
                if entry_id in live_ids and isinstance(state, dict)
            }
            for entry in chosen:
                if entry.id in sticky_ids or (not entry.sticky and not entry.cooldown):
                    continue
                state = kept.setdefault(entry.id, {})
                if entry.sticky:
                    state["sticky_until"] = turn + entry.sticky
                if entry.cooldown:
                    # ST semantics: the cooldown window starts once any sticky window ends.
                    state["cooldown_until"] = turn + entry.sticky + entry.cooldown
            await self._save_timers(chat_key, {"turn": turn, "entries": kept})
        return chosen

    async def _load_timers(self, chat_key: str) -> dict[str, Any]:
        raw = await self.store.state_get(chat_key, _TIMERS_STATE_KEY)
        if not raw:
            return {"turn": 0, "entries": {}}
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {"turn": 0, "entries": {}}
        if not isinstance(data, dict) or not isinstance(data.get("entries"), dict):
            return {"turn": 0, "entries": {}}
        return {"turn": _coerce_entry_int(data.get("turn"), 0), "entries": data["entries"]}

    async def _save_timers(self, chat_key: str, timers: dict[str, Any]) -> None:
        await self.store.state_set(chat_key, _TIMERS_STATE_KEY, json.dumps(timers, ensure_ascii=False))

    async def _upsert_vector(self, chat_key: str, entry: LoreEntry) -> None:
        if self.vector_db is None or self.embeddings is None:
            return
        namespace = _namespace(chat_key, entry.scope)
        [vector] = await self.embeddings.embed([entry.content])
        await self.vector_db.upsert(
            [
                (
                    _vector_id(namespace, entry.id),
                    vector,
                    {
                        "collection": WORLDBOOK_COLLECTION,
                        "namespace": namespace,
                        "entry_id": entry.id,
                        "scope": entry.scope,
                    },
                )
            ]
        )

    async def _semantic_hits(
        self, chat_key: str, context: str, *, limit: int, overlay: Overlay | None = None
    ) -> list[LoreEntry]:
        """Vector recall, through the SAME effective-state function keyword matching uses.

        The overlay is not an optimisation here, it is the fix for the shape that killed the
        2026-08-06 sole-active mechanism: a filter honored by keyword selection and bypassed
        by semantic recall re-admits exactly the entry the admin switched off."""
        if self.vector_db is None or self.embeddings is None or not context.strip():
            return []
        [vector] = await self.embeddings.embed([context])
        hits = []
        for namespace in (_namespace(chat_key, WORLD_SCOPE), _namespace(chat_key, "session")):
            hits.extend(
                await self.vector_db.search(
                    vector,
                    limit=limit,
                    filter={"collection": WORLDBOOK_COLLECTION, "namespace": namespace},
                )
            )
        hits.sort(key=lambda hit: hit.score, reverse=True)
        entries: list[LoreEntry] = []
        for hit in hits[:limit]:
            if hit.score <= 0:
                continue
            entry = await self.effective_get(chat_key, str(hit.payload.get("entry_id") or ""), overlay=overlay)
            if entry is not None and entry.enabled:
                entries.append(entry)
        return entries


@dataclass(frozen=True)
class BudgetProbe:
    """What a dry run of this turn's selection says about ONE entry (M26 §5.4).

    The receipt behind `.lore enable|bind|show`. Without it, an admin who switches an
    entry on has no way to learn that it never injects — which is how "I chose and nothing
    happened" survived the deletion of the sole-active mechanism in a new form.
    """

    #: The entry was found at all.
    found: bool = False
    #: `len(content)`.
    size: int = 0
    #: Bigger than the WHOLE turn budget, so `_cap_entries` can never fit it — ever.
    oversize: bool = False
    #: It made this turn's cut on an empty context.
    fits: bool = False
    #: It would be selected with an unlimited budget but not with the real one.
    crowded_out: bool = False
    #: Titles that took slots/characters ahead of it (only when `crowded_out`).
    ranked_above: tuple[str, ...] = ()
    #: No full-EJS engine was available, so an arbitrary-JS `@@if` condition could not be
    #: evaluated and the verdict is incomplete. The receipt must SAY this rather than
    #: report "nothing selects it" for an entry the real turn injects.
    js_unevaluated: bool = False


async def probe_turn_budget(
    worldbook: Worldbook,
    chat_key: str,
    title: str,
    *,
    resolve: Any = None,
    engine: Any = None,
) -> BudgetProbe:
    """Dry-run the keeper turn's selection and report where `title` landed.

    Deliberately side-effect free: `advance_timers=False`, so sticky/cooldown/delay windows
    and the room's turn counter are exactly as they were (the injection path is the only
    writer of those). The empty context is the QUIET-turn posture — constants and
    conditioned entries select themselves, keyword entries do not — which is the honest
    worst case for "will the thing I just switched on be there".

    Two runs, because "did not make the cut" and "did not trigger at all" are different
    answers and only the first one is a budget problem. The comparison run is bounded by
    the ROOM's own entry count and total content, not by the import caps: a `limit` far
    above what exists changes nothing, and a `budget_chars` of 3.2 MB is a number that
    means "no cap" only by accident.

    `engine` is the same optional `core.ejs_full.FullEjsEngine` the real turn builds. Pass
    it or the probe cannot evaluate an arbitrary-JS `@@if` — which is a condition real
    imported cards carry — and would report "nothing selects it" for an entry that injects
    every turn. Without one the verdict is still returned, flagged `js_unevaluated` so the
    reader is told the receipt is partial instead of being told something false.
    """
    overlay = await worldbook.overlay(chat_key)
    effective = await worldbook.effective_list(chat_key, overlay=overlay)
    entry = next((item for item in effective if item.title == title), None)
    if entry is None:
        return BudgetProbe()
    # Only a condition the CLOSED grammar cannot parse needs the sandbox; everything else
    # is decided by the resolver either way, so a room without the `ejs` extra is not
    # warned about entries the probe judged perfectly well.
    js_unevaluated = engine is None and any(
        item.condition and not _parses_in_closed_grammar(item.condition) for item in effective
    )
    size = len(entry.content)
    if size > KEEPER_TURN_BUDGET_CHARS:
        return BudgetProbe(found=True, size=size, oversize=True, js_unevaluated=js_unevaluated)

    def _run(limit: int, budget: int) -> Any:
        # A fixed seed keeps a `probability` entry's verdict stable between the two runs
        # and between two readings of the same receipt; the real turn rolls its own.
        return worldbook.match(
            chat_key,
            "",
            role="keeper",
            limit=limit,
            budget_chars=budget,
            resolve=resolve,
            engine=engine,
            advance_timers=False,
            rng=random.Random(0),
            overlay=overlay,
        )

    chosen = await _run(KEEPER_TURN_LIMIT, KEEPER_TURN_BUDGET_CHARS)
    if any(item.title == title for item in chosen):
        return BudgetProbe(found=True, size=size, fits=True, js_unevaluated=js_unevaluated)
    room_entries = max(len(effective), 1)
    room_chars = max(sum(len(item.content) for item in effective), 1)
    unbounded = await _run(room_entries, room_chars)
    if not any(item.title == title for item in unbounded):
        return BudgetProbe(found=True, size=size, js_unevaluated=js_unevaluated)
    return BudgetProbe(
        found=True,
        size=size,
        crowded_out=True,
        ranked_above=tuple(item.title for item in chosen),
        js_unevaluated=js_unevaluated,
    )


def _parses_in_closed_grammar(condition: str) -> bool:
    """Whether `core.condexpr` can read this condition at all (vs. arbitrary JS)."""
    try:
        compile_expression(condition, probe="1")
    except CondExprError:
        return False
    except Exception:  # noqa: BLE001 — a probe-dependent evaluation quirk still parses
        return True
    return True


def _condition_holds(condition: str, resolve: Any, engine: Any) -> bool:
    """One entry's condition verdict: unconditional → True; else the closed grammar first,
    the JS sandbox (when provided) for expressions the grammar can't parse, and FAIL CLOSED
    on everything else (no resolver/engine, broken expression, hostile resolver)."""
    if not condition:
        return True
    if resolve is not None:
        try:
            return evaluate_bool(condition, resolve)
        except CondExprError:
            pass
        except Exception:
            return False
    if engine is not None:
        verdict = engine.eval_condition(condition)
        if verdict is not None:
            return verdict
    return False


async def inject_world_lore_prompt(
    ctx: Any,
    worldbook: Worldbook,
    i18n: Any,
    *,
    role: str,
    recent_context: str,
    resolve: Any = None,
    engine: Any = None,
    macros: Any = None,
    rng: random.Random | None = None,
    advance_timers: bool = False,
    limit: int = 8,
    budget_chars: int = 4000,
) -> str:
    # One overlay read per turn, shared by `match()` and the `activewi` pass below.
    overlay = await worldbook.overlay(ctx.chat_key)
    entries = await worldbook.match(
        ctx.chat_key,
        recent_context,
        role=role,
        limit=limit,
        budget_chars=budget_chars,
        resolve=resolve,
        engine=engine,
        rng=rng,
        advance_timers=advance_timers,
        overlay=overlay,
    )
    rendered = [render_entry_content(entry, resolve, engine, macros=macros) for entry in entries]

    # ST-Prompt-Template's activewi(): a template rendered above may force-activate further
    # entries by name. One additive pass (no recursion — an activation chain stops here),
    # honoring the same role/secrecy visibility as match().
    if engine is not None:
        seen = {entry.title for entry in entries} | {entry.id for entry in entries}
        for name in engine.activated:
            if name in seen:
                continue
            seen.add(name)
            extra = await worldbook.effective_get(ctx.chat_key, name, overlay=overlay)
            if extra is not None and extra.enabled and (role == "keeper" or not extra.secret):
                rendered.append(render_entry_content(extra, resolve, engine, macros=macros))

    rendered = [text for text in rendered if text]
    if not rendered:
        return ""
    lines = [i18n.t("worldbook.section.title"), i18n.t("worldbook.section.instruction")]
    lines.extend(rendered)
    return "\n".join(lines)


# ST frontend-template residue: status-bar macros a prompt must never carry
# ({{format_message_variable::…}} / {{get_message_variable::…}}) and the <status_*>-style
# wrapper tags they live in. They are FRONTEND render directives — in a prompt they are
# noise at best and a copyable leak surface at worst (one model quote puts raw template
# text into player-visible narration). Scrubbed at render time; wrapper pairs left empty
# by the scrub collapse away entirely, and an entry that is NOTHING BUT template residue
# imports disabled (same "kept, not silently vanished" stance as the render-only
# decorators above).
_FRONTEND_MACRO_RE = re.compile(r"\{\{(?:format|get)_message_variable::[^{}]*\}\}")
_EMPTY_WRAPPER_RE = re.compile(r"<([A-Za-z_][\w-]*)>\s*</\1>")


def scrub_frontend_templates(text: str) -> str:
    """Remove ST status-bar macros and any wrapper tags left empty by that removal."""
    cleaned = _FRONTEND_MACRO_RE.sub("", text)
    if cleaned == text and not _EMPTY_WRAPPER_RE.search(cleaned):
        return text
    previous = None
    while previous != cleaned:
        previous = cleaned
        cleaned = _EMPTY_WRAPPER_RE.sub("", cleaned)
    return cleaned.strip()


def _is_frontend_residue(content: str) -> bool:
    """Whether `content` carries NO prompt meaning once frontend templates are scrubbed:
    nothing left, or only separator rules (``---`` and friends) and blank lines. Round-3
    live finding: a template entry's leading ``---`` survived the scrub, so the entry
    kept re-occupying an injection slot to render one inert divider line."""
    remainder = scrub_frontend_templates(content)
    if not remainder:
        return True
    if remainder == content:
        return False  # nothing was scrubbed — a plain divider entry is the author's own
    return all(
        not line.strip() or re.fullmatch(r"[-=_*·—]{3,}", line.strip())
        for line in remainder.splitlines()
    )


def render_entry_content(entry: LoreEntry, resolve: Any = None, engine: Any = None, macros: Any = None) -> str:
    """Render one entry's content for prompt injection.

    With a `core.ejs_full.FullEjsEngine` the content runs as real EJS (template `setvar`
    writes land in the engine's buffer — the caller flushes them); on a template error, or
    without the engine, the `core.ejs_lite` subset renders instead (READ-ONLY — see module
    docstring). ST macros substitute after either path. Without a resolver the content passes
    through verbatim (legacy callers, plain entries)."""
    if "<%" not in entry.content and "{{" not in entry.content:
        return entry.content
    text = None
    if engine is not None and "<%" in entry.content:
        try:
            text = engine.render(entry.content).text
        except Exception:
            text = None  # template error → subset fallback below (never raw syntax out)
    if text is None:
        if resolve is None:
            return scrub_frontend_templates(entry.content)
        text = render_template(entry.content, resolve).text
    rendered = substitute_macros(text, resolve, macros=macros) if resolve is not None else text
    return scrub_frontend_templates(rendered)


def _new_id() -> str:
    return uuid.uuid4().hex


def _namespace(chat_key: str, scope: str) -> str:
    # Every scope — including "world" — is namespaced by the room's chat_key so lore never leaks
    # across rooms sharing one host. (Historically "world" scope returned the literal global
    # namespace "world", making worldbook.world.* shared by every room on the host.) Legacy
    # globally-namespaced worldbook.world.* rows are intentionally NOT read anymore; re-reading
    # them would re-open that cross-room leak. The `scope` argument is retained for call-site
    # clarity but no longer changes the physical namespace.
    return str(chat_key)


def _vector_id(namespace: str, entry_id: str) -> str:
    return f"{namespace}:{entry_id}"


_TIMERS_STATE_KEY = "worldbook_timers"


def _scan_window(context: str, scan_depth: int) -> str:
    """ST `scan_depth` approximation: our context is a text blob, not a message list, so depth N
    scans the last N non-empty LINES. 0 = the whole provided context (the historic behavior)."""
    if scan_depth <= 0:
        return context
    lines = [line for line in context.splitlines() if line.strip()]
    return "\n".join(lines[-scan_depth:])


def _key_match(key: str, haystack_raw: str, haystack_lower: str, case_sensitive: bool, whole_words: bool) -> bool:
    needle = key.strip()
    if not needle:
        return False
    haystack = haystack_raw if case_sensitive else haystack_lower
    if not case_sensitive:
        needle = needle.lower()
    if whole_words and re.fullmatch(r"\w+", needle, re.ASCII):
        return re.search(rf"\b{re.escape(needle)}\b", haystack) is not None
    return needle in haystack


def _keyword_hit(entry: LoreEntry, context: str) -> bool:
    scan = _scan_window(context, entry.scan_depth)
    lowered = scan.lower()
    if not any(_key_match(key, scan, lowered, entry.case_sensitive, entry.match_whole_words) for key in entry.keys):
        return False
    if not entry.secondary_keys:
        return True
    hits = [
        _key_match(key, scan, lowered, entry.case_sensitive, entry.match_whole_words)
        for key in entry.secondary_keys
    ]
    if entry.selective_logic == "and_all":
        return all(hits)
    if entry.selective_logic == "not_any":
        return not any(hits)
    if entry.selective_logic == "not_all":
        return not all(hits)
    return any(hits)  # and_any


def _resolve_inclusion_groups(
    entries: list[LoreEntry], rng: random.Random, sticky_ids: set[str]
) -> list[LoreEntry]:
    """ST inclusion groups: of the triggered members sharing a non-empty `group`, exactly ONE
    injects — a sticky-active member wins outright, else a `group_weight`-weighted pick."""
    chosen: list[LoreEntry] = []
    groups: dict[str, list[LoreEntry]] = {}
    for entry in entries:
        if not entry.group:
            chosen.append(entry)
        else:
            groups.setdefault(entry.group, []).append(entry)
    for members in groups.values():
        sticky_members = [entry for entry in members if entry.id in sticky_ids]
        if sticky_members:
            chosen.extend(sticky_members)
        elif len(members) == 1:
            chosen.append(members[0])
        else:
            weights = [max(1, entry.group_weight) for entry in members]
            chosen.append(rng.choices(members, weights=weights, k=1)[0])
    return chosen


def _cap_entries(entries: list[LoreEntry], budget_chars: int) -> list[LoreEntry]:
    if budget_chars <= 0:
        return []
    capped: list[LoreEntry] = []
    used = 0
    for entry in entries:
        size = len(entry.content)
        if used + size > budget_chars:
            continue
        capped.append(entry)
        used += size
    return capped


_CHAR_MACRO_RE = re.compile(r"\{\{\s*char\s*\}\}|<char>|<BOT>", re.IGNORECASE)

# ST world-info selectiveLogic integers → our named logics.
_SELECTIVE_LOGIC_INTS = {0: "and_any", 1: "not_all", 2: "not_any", 3: "and_all"}


def bind_char_macro(text: str, char_name: str) -> str:
    """Replace a card's ``{{char}}`` (and ST's older ``<char>`` / ``<BOT>``) with the
    character's name, STATICALLY. For imported card text that binding never changes, so
    it is resolved once at import; ``{{user}}`` is the one that stays dynamic. The name
    is inserted literally — a backslash or ``\1`` in it is data, never a group reference."""
    if not text or not char_name:
        return text
    return _CHAR_MACRO_RE.sub(lambda _match: char_name, text)


def _bind_char_name(entry: LoreEntry, char_name: str) -> LoreEntry:
    data = entry.to_dict()
    for field_name in ("title", "content"):
        data[field_name] = bind_char_macro(data[field_name], char_name)
    for field_name in ("keys", "secondary_keys"):
        data[field_name] = [bind_char_macro(key, char_name) for key in data[field_name]]
    return LoreEntry.from_dict(data)


_RENDER_ONLY_TITLE_RE = re.compile(r"^\s*\[RENDER:", re.IGNORECASE)
_GENERATE_TITLE_RE = re.compile(r"^\s*\[GENERATE:[^\]]*\]\s*", re.IGNORECASE)
_RENDER_ONLY_DECORATORS = {"render_before", "render_after", "iframe", "message_formatting"}


def _entry_title(raw: dict[str, Any]) -> str:
    return str(raw.get("title") or raw.get("comment") or raw.get("name") or "")


def _consume_initvar(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Return the parsed initial-variable dict when `raw` is a variable-declaration entry
    (MVU `[InitVar]` name, ST `[InitialVariables]` name, or an `@@initial_variables` decorator);
    `{}` when it is one but unparseable; `None` for an ordinary lore entry. Detection is
    `core.card_split.is_variable_declaration_entry` — the SAME predicate the card splitter
    uses, so the split and the import can never disagree about what counts as machinery."""
    if not is_variable_declaration_entry(raw):
        return None
    body = split_decorators(str(raw.get("content") or ""))[1]
    return parse_initvar(body) or {}


def _passes_character_filter(raw: dict[str, Any], char_name: str) -> bool:
    """Whether SillyTavern's per-entry character filter lets this entry through HERE.

    Mirrors ST 1.20's `migrateCharacterFilter` + `evaluateCharacterFilter`: an array of
    `{type, name, state}` items (`oneOf` | `required` | `excluded`), or the older
    `{isExclude, names, tags}` object. Judged once, at import, because the only side of it
    that exists here is static: the imported card's own name. ST tag and persona ids are
    local to the exporting install, so they never match — an entry limited to one stays
    off, an entry that merely excludes one stays on, exactly as in ST when it is not active.
    """
    raw_filter = raw.get("characterFilter", raw.get("character_filter"))
    items: list[tuple[Any, Any, str]] = []
    if isinstance(raw_filter, dict):
        names, tags = (
            value if isinstance(value, list) else [] for value in (raw_filter.get("names"), raw_filter.get("tags"))
        )
        exclude = bool(raw_filter.get("isExclude"))
        # The old include mode ANDed its two groups, hence `required` tags beside names.
        tag_state = "excluded" if exclude else "required" if names else "oneOf"
        items = [("character", name, "excluded" if exclude else "oneOf") for name in names]
        items += [("tag", tag, tag_state) for tag in tags]
    elif isinstance(raw_filter, list):
        for item in raw_filter:
            if not isinstance(item, dict):
                continue
            state = item.get("state")
            if state not in ("oneOf", "required", "excluded"):
                state = "excluded" if item.get("exclude") else "oneOf"
            items.append((item.get("type"), item.get("name"), state))

    matches: dict[str, list[bool]] = {"oneOf": [], "required": [], "excluded": []}
    for kind, name, state in items:
        matches[state].append(kind == "character" and bool(char_name) and name == char_name)
    return (
        not any(matches["excluded"])
        and all(matches["required"])
        and (not matches["oneOf"] or any(matches["oneOf"]))
    )


def _first_set(holders: tuple[dict[str, Any], ...], names: tuple[str, ...], default: Any) -> Any:
    """The first non-null value under any of `names`, earlier holders winning."""
    for holder in holders:
        for name in names:
            if holder.get(name) is not None:
                return holder[name]
    return default


def _normalize_import_entry(
    raw: dict[str, Any], *, source: str, index: int, is_keeper: bool, char_name: str = ""
) -> LoreEntry | None:
    extensions = raw.get("extensions") if isinstance(raw.get("extensions"), dict) else {}
    # Fail closed on secrecy BEFORE anything else: a secret-flagged entry on a NON-keeper
    # import is dropped outright (`None`), never imported. Honoring the flag would let an
    # untrusted card mint keeper-only lore; importing it as public (the pre-M14 behavior,
    # harmless while no importable format carried the flag) would launder keeper-only
    # content into player-visible room state now that native bundles ship real `secret`s.
    if bool(raw.get("secret", extensions.get("secret", False))) and not is_keeper:
        return None
    keys = raw.get("keys", raw.get("key", []))
    if isinstance(keys, str):
        keys = [keys]
    title = _entry_title(raw) or f"{source or 'Lore'} {index}"
    priority = _first_set((raw,), ("priority", "insertion_order", "order"), 0)
    # V2 books say `enabled`; ST's own world-info files say `disable`.
    enabled = bool(raw.get("enabled", True)) and not raw.get("disable")
    if not _passes_character_filter(raw, char_name):
        enabled = False

    # ST-Prompt-Template compatibility: leading @@decorators peel off the content. `@@if` becomes
    # the entry's condition; render-time-only decorators mark frontend status-bar UI that must
    # never reach a prompt, so those entries import disabled (kept, so nothing silently vanishes).
    content = str(raw.get("content") or "")
    decorators, content = split_decorators(content)
    condition = decorators.get("if") if isinstance(decorators.get("if"), str) else ""
    if "dont_activate" in decorators or _RENDER_ONLY_DECORATORS & decorators.keys():
        enabled = False
    if _RENDER_ONLY_TITLE_RE.match(title):
        enabled = False
    # Pure frontend-template entries (e.g. `<status_current_variables>{{format_message_
    # variable::stat_data}}</status_current_variables>`, possibly wrapped in `---`
    # separators) have no prompt meaning at all — import them disabled so they never
    # occupy an injection slot; mixed content stays enabled and gets scrubbed at render.
    if content and _is_frontend_residue(content):
        enabled = False
    title = _GENERATE_TITLE_RE.sub("", title) or f"{source or 'Lore'} {index}"

    # ST trigger semantics: accept both the V2 character_book field names and SillyTavern's
    # native world-info names. Secondary keys apply only when `selective` isn't explicitly off
    # (V2's gate flag); an int selectiveLogic maps through `_SELECTIVE_LOGIC_INTS`.
    #
    # A card's embedded book carries most of these under the entry's `extensions` — V2 has no
    # top-level slot for them. A native world-info entry (`key`, not `keys`) may ALSO hold an
    # `extensions` block, but there it is a stale copy of the card it came from: ST reads and
    # edits only the top level, where null means "use the global default". So it is ignored.
    native = "key" in raw and "keys" not in raw
    holders = (raw,) if native else (raw, extensions)

    def setting(*names: str, default: Any) -> Any:
        return _first_set(holders, names, default)

    raw_secondary = raw.get("secondary_keys", raw.get("keysecondary", []))
    if isinstance(raw_secondary, str):
        raw_secondary = [raw_secondary]
    secondary_keys = list(raw_secondary) if raw.get("selective", True) else []
    raw_logic = setting("selective_logic", "selectiveLogic", default="and_any")
    selective_logic = _SELECTIVE_LOGIC_INTS.get(raw_logic, raw_logic if isinstance(raw_logic, str) else "and_any")
    probability = (
        setting("probability", default=100) if setting("useProbability", "use_probability", default=True) else 100
    )
    raw_position = raw.get("position", "")
    if not native and isinstance(extensions.get("position"), int):
        # V2's before/after pair is lossy: ST writes `after_char` for at-depth and the rest
        # too, and reads its own integer back from here.
        raw_position = extensions["position"]
    position = {"before_char": "before", "after_char": "after", 0: "before", 1: "after"}.get(raw_position, "")

    # Trust boundary: the uploaded file does NOT get to choose its own scope/constant/secret.
    # Scope is pinned room-local. `constant` and `secret` are honored only for a KEEPER
    # importer: a player upload gets `constant` forced off (an always-on entry would inject
    # itself into every prompt regardless of keywords; an imported `@@activate` is ignored for
    # the same reason), while a keeper world import keeps it — ST module cards carry their
    # rules/timelines as constant entries and stripping the flag left every imported module
    # rule keyword-gated (2026-08-05 play-test finding). A non-keeper import of a
    # secret-flagged entry already returned `None` at the top of this function. The `id` is
    # always regenerated so a card cannot address (and thus
    # shadow) an existing entry. A `condition` is safe to honor: it can only NARROW injection,
    # and it is evaluated by the closed `core.condexpr` grammar, never executed. The trigger
    # semantics above can likewise only narrow/reorder — never widen — what injects.
    return LoreEntry.from_dict(
        {
            "id": _new_id(),
            "title": title,
            "content": content,
            "keys": keys,
            "category": raw.get("category", extensions.get("category", "lore")),
            "scope": IMPORT_SCOPE,
            "secret": bool(raw.get("secret", extensions.get("secret", False))),
            "constant": bool(raw.get("constant", False)) if is_keeper else False,
            "priority": priority,
            "enabled": enabled,
            "condition": condition,
            "secondary_keys": secondary_keys,
            "selective_logic": selective_logic,
            "probability": probability,
            "case_sensitive": setting("case_sensitive", "caseSensitive", default=False),
            "match_whole_words": setting("match_whole_words", "matchWholeWords", default=False),
            "scan_depth": setting("scan_depth", "scanDepth", default=0),
            "sticky": setting("sticky", default=0),
            "cooldown": setting("cooldown", default=0),
            "delay": setting("delay", default=0),
            "group": setting("group", default=""),
            "group_weight": setting("groupWeight", "group_weight", default=100) or 100,
            "position": position,
        }
    )


# --- Room lifecycle (M23 WS1) -----------------------------------------------
ROOM_FACETS = (
    RoomStateFacet(
        name="worldbook_timers",
        owner="core.worldbook",
        reset_scope="story",
        # Sticky/cooldown/delay windows count the narrative session's turns, so they
        # restart with it — unlike the entries they gate, which are module content.
        state_keys=frozenset({_TIMERS_STATE_KEY}),
        storages=frozenset({STORAGE_ROOM_STATE}),
    ),
    RoomStateFacet(
        name="world_lore",
        owner="core.worldbook",
        reset_scope="all",
        doc_types=frozenset({LORE_DOC_TYPE}),
        vector_collections=frozenset({WORLDBOOK_COLLECTION}),
        storages=frozenset({STORAGE_DOCUMENTS, STORAGE_VECTORS}),
    ),
)

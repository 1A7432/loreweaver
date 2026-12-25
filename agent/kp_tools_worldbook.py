"""AI-KP tools for the world lore / worldbook layer (`docs/specs/M11-worldbook.md` §3).

`WorldbookTools` is the function-calling surface over `core.worldbook.Worldbook`: the
structured, secret-aware WORLD setting (factions, history, geography, cosmology, world-rules,
recurring people/places) that grounds ALL AI generation and persists across sessions/modules --
deeper than any single adventure's module pool.

`query_lore` is `keeper_only` (its keeper view may surface `secret=True` entries -- matching the
`agent.kp_tools_npc`/`agent.kp_tools_knowledge` convention of prefixing keeper-only bodies with a
localized banner so the model is reminded, at the exact point it reads secret material, never to
quote it raw to players). Every other tool returns player-safe confirmations. All user-visible text
is looked up via `services.i18n` under `worldbook.tools.*` (`locales/{en,zh}/worldbook.json`); lore
titles/content/keys are game DATA supplied at runtime, not string literals here (same convention as
the other tool modules).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from agent.context import AgentCtx
from agent.services import Services
from agent.tools import tool
from core.lore_overlay import apply as apply_overlay
from core.lore_overlay import differs, stale_titles
from core.worldbook import LoreEntry
from infra.i18n import I18n

# `list_lore(scope=...)` doubles as the keeper view's one FILTER word: "show me what is
# off right now", which is the question an admin asks after importing a card whose
# switches its own frontend scripts used to throw. Kept English-only here (the model's
# vocabulary); `gateway.commands.world` maps its dialect words onto it.
_DISABLED_FILTER = "disabled"

# `update_lore`'s allowed field names and how each caller-supplied string value is coerced onto the
# `core.worldbook.LoreEntry` field. `id` is identity (never mutated); `keys` splits a list, the
# flags coerce to bool, `priority` to int, everything else stays a plain string.
_UPDATABLE_FIELDS = {"title", "content", "keys", "category", "scope", "secret", "constant", "priority", "enabled"}
_BOOL_FIELDS = {"secret", "constant", "enabled"}
_TRUTHY_STRINGS = {"true", "1", "yes", "y", "on", "开", "开启", "啟用", "開"}


def _split_keys(text: str) -> list[str]:
    """Split a comma/newline-separated trigger-keys string into a cleaned list."""
    if not text:
        return []
    return [part.strip() for part in re.split(r"[,\n]+", text) if part.strip()]


def _entry_markers(i18n: I18n, entry: LoreEntry, effective: LoreEntry) -> str:
    """The keeper listing's per-entry markers: what is off, what gates it, what the room
    changed. `*` means the OVERLAY differs from the file — the one place a reader can see
    that the stored entry and the effective one have parted ways."""
    markers: list[str] = []
    if not effective.enabled:
        markers.append(i18n.t("worldbook.tools.list.marker_off"))
    if effective.constant:
        markers.append(i18n.t("worldbook.tools.list.marker_const"))
    if effective.condition:
        markers.append(i18n.t("worldbook.tools.list.marker_when", expression=effective.condition))
    if effective is not entry:
        markers.append(i18n.t("worldbook.tools.list.marker_changed"))
    return (" " + " ".join(markers)) if markers else ""


def _coerce_field_value(field: str, value: str) -> Any:
    if field == "keys":
        return _split_keys(value)
    if field in _BOOL_FIELDS:
        return value.strip().lower() in _TRUTHY_STRINGS
    if field == "priority":
        try:
            return int(value.strip())
        except ValueError:
            return 0
    return value


class WorldbookTools:
    """AI-KP tools for authoring/retrieving structured world lore (the reusable, persistent world)."""

    def __init__(self, services: Services) -> None:
        self._services = services

    def _i18n(self, ctx: AgentCtx) -> I18n:
        return self._services.i18n.with_locale(ctx.locale)

    @tool(prep_only=True)
    async def add_lore(
        self,
        ctx: AgentCtx,
        title: str,
        content: str,
        keys: str = "",
        category: str = "lore",
        scope: str = "world",
        secret: bool = False,
        constant: bool = False,
        condition: str = "",
        secondary_keys: str = "",
        probability: int = 100,
    ) -> str:
        """Add a world-lore entry -- a durable fact about the WORLD (a faction, place, history,
        cosmology, world-rule, recurring person/item) that should ground future generation.

        Args:
            title: Short title / unique-ish name for the entry.
            content: The lore text itself (the authoritative fact).
            keys: Comma- or newline-separated trigger keywords that surface this entry when they
                appear in the scene; leave empty for a constant/always-on entry.
            category: One of faction/location/history/cosmology/rule/person/item/event/lore.
            scope: "world" (persists across sessions/modules), "module", or "session" (this chat only).
            secret: True = keeper-only; players/companions/NPC actors will NEVER see it.
            constant: True = always injected (core premise/world-rules), ignoring keys.
            condition: Optional variable condition gating injection (e.g. "town_fear >= 5" or
                "stage === 2 && !alerted") over the room's module variables; the entry only
                fires while it is true. Leave empty for unconditional.
            secondary_keys: Optional comma-/newline-separated SECONDARY keywords: the entry
                then fires only when a primary key AND at least one of these appear (finer
                targeting, e.g. keys "ritual" + secondary "chapel, crypt").
            probability: Percent chance (1-100) the entry injects each time it triggers;
                100 = always. Rolled by the engine, never by you.

        Returns:
            Confirmation naming the stored entry and its scope.
        """
        i18n = self._i18n(ctx)
        try:
            entry = LoreEntry(
                id="",
                title=title,
                content=content,
                keys=_split_keys(keys),
                category=category or "lore",
                scope=scope or "world",
                secret=secret,
                constant=constant,
                condition=condition or "",
                secondary_keys=_split_keys(secondary_keys),
                probability=min(100, max(1, probability)),
            )
            saved = await self._services.worldbook.add(ctx.chat_key, entry)
            secret_note = i18n.t("worldbook.tools.add.secret_suffix") if saved.secret else ""
            return i18n.t("worldbook.tools.add.done", title=saved.title, scope=saved.scope, secret=secret_note)
        except Exception as exc:
            return i18n.t("worldbook.tools.add.failed", error=str(exc))

    @tool(keeper_only=True, read_only=True)
    async def query_lore(self, ctx: AgentCtx, query: str) -> str:
        """Retrieve world lore relevant to `query` (KEEPER view -- may include secret entries; for
        your own reasoning, never quote secret lore to players). Matches by keyword + meaning.

        Args:
            query: What you are looking for (a place, name, theme, or the current scene text).

        Returns:
            The matching lore entries, each tagged with its category (and a secret marker if secret).
        """
        i18n = self._i18n(ctx)
        try:
            # Explicit keeper browse: conditions must not hide entries here (`query_lore` is the
            # "show me what exists" path; injection-time gating happens in the prompt builder),
            # and always-on entries do not select themselves — they are already in every prompt,
            # and a module with a few dense constants would otherwise return nothing but them.
            entries = await self._services.worldbook.match(
                ctx.chat_key, query, role="keeper", ignore_conditions=True, include_constant=False
            )
            if not entries:
                return i18n.t("worldbook.tools.query.empty", query=query)
            secret_tag = i18n.t("worldbook.tools.query.secret_tag")
            lines = [i18n.t("worldbook.tools.query.banner"), i18n.t("worldbook.tools.query.header", query=query, count=len(entries))]
            for entry in entries:
                lines.append(
                    i18n.t(
                        "worldbook.tools.query.item",
                        category=entry.category,
                        title=entry.title,
                        secret=secret_tag if entry.secret else "",
                        content=entry.content,
                    )
                )
            return "\n".join(lines)
        except Exception as exc:
            return i18n.t("worldbook.tools.query.failed", error=str(exc))

    @tool(prep_only=True, read_only=True)
    async def list_lore(self, ctx: AgentCtx, scope: str = "", *, _keeper: bool = True) -> str:
        """List world-lore entries (titles + scope/category only -- no secret content is revealed).

        Args:
            scope: Optionally restrict to "world", "module", or "session"; "disabled" lists
                only the entries that are currently off; empty lists everything.

        Returns:
            A roster of lore entries, or an empty-book notice.
        """
        # `_keeper` is caller-injected (never model-facing; see `agent.tools._skip_param`). A
        # non-keeper caller (a player's `.lore list`) must NOT even learn that a secret entry
        # exists, so secret entries are dropped entirely from their roster. The AI Keeper calls
        # this tool with the default keeper view (it may see that secrets exist; the keeper-secrecy
        # discipline still forbids it from quoting them to players).
        i18n = self._i18n(ctx)
        wanted = scope.strip()
        try:
            worldbook = self._services.worldbook
            if not _keeper:
                # The player roster is unchanged, byte for byte: no overlay is read (it is a
                # keeper-only document), so no marker and no filter can leak through it.
                entries = [
                    entry
                    for entry in await worldbook.list(ctx.chat_key, scope=wanted or None)
                    if not entry.secret
                ]
                if not entries:
                    return i18n.t("worldbook.tools.list.empty")
                lines = [i18n.t("worldbook.tools.list.header", count=len(entries))]
                lines.extend(
                    i18n.t("worldbook.tools.list.item", scope=entry.scope, category=entry.category, title=entry.title)
                    for entry in entries
                )
                return "\n".join(lines)

            disabled_only = wanted.casefold() == _DISABLED_FILTER
            overlay = await worldbook.overlay(ctx.chat_key)
            stored = await worldbook.list(ctx.chat_key, scope=None if disabled_only else (wanted or None))
            pairs = [(entry, apply_overlay(entry, overlay)) for entry in stored]
            if disabled_only:
                pairs = [pair for pair in pairs if not pair[1].enabled]
            if not pairs:
                return i18n.t("worldbook.tools.list.empty")
            lines = [i18n.t("worldbook.tools.list.header", count=len(pairs))]
            for entry, effective in pairs:
                lines.append(
                    i18n.t(
                        "worldbook.tools.list.item_keeper",
                        scope=effective.scope,
                        category=effective.category,
                        title=effective.title,
                        markers=_entry_markers(i18n, entry, effective),
                    )
                )
            stale = stale_titles(overlay, {entry.title for entry in stored})
            if stale:
                lines.append(
                    i18n.t(
                        "worldbook.tools.list.stale_line",
                        count=len(stale),
                        titles=i18n.t("common.list_separator").join(stale[:5]),
                    )
                )
            return "\n".join(lines)
        except Exception as exc:
            return i18n.t("worldbook.tools.list.failed", error=str(exc))

    @tool(prep_only=True)
    async def update_lore(self, ctx: AgentCtx, title: str, field: str, value: str) -> str:
        """Edit one field of a lore entry's stored copy: title/content/keys/category/scope/secret/
        constant/priority/enabled.

        This edits the entry ITSELF — the imported file's copy. It is not the room's switch:
        the keeper may have overridden `enabled`/`condition` for this title in the room's
        overlay (`.lore enable/disable/bind`), and the OVERLAY WINS wherever the two
        disagree. When that is the case the reply says so and names the effective state, so
        do not read a successful edit of `enabled` as "the entry is now off".

        Args:
            title: The entry's title or id.
            field: Which field to update.
            value: The new value (keys: comma-separated; secret/constant/enabled: true/false; priority: integer).

        Returns:
            Confirmation (plus the effective state when a room override differs), or a
            not-found/unsupported-field message.
        """
        i18n = self._i18n(ctx)
        if field not in _UPDATABLE_FIELDS:
            return i18n.t("worldbook.tools.update.bad_field", field=field, allowed=", ".join(sorted(_UPDATABLE_FIELDS)))
        try:
            worldbook = self._services.worldbook
            record = await worldbook.update(ctx.chat_key, title, **{field: _coerce_field_value(field, value)})
            if record is None:
                return i18n.t("worldbook.tools.update.not_found", title=title)
            done = i18n.t("worldbook.tools.update.done", title=record.title, field=field, value=value)
            # An edit that the room's overlay overrules must not read as success: reporting
            # "enabled is now false" for an entry the overlay keeps on is a lie the model
            # would then narrate around.
            overlay = await worldbook.overlay(ctx.chat_key)
            if differs(record, overlay):
                effective = apply_overlay(record, overlay)
                done += "\n" + i18n.t(
                    "worldbook.tools.update.overridden",
                    title=record.title,
                    enabled=i18n.t("common.yes" if effective.enabled else "common.no"),
                    condition=effective.condition or i18n.t("common.none"),
                )
            return done
        except Exception as exc:
            return i18n.t("worldbook.tools.update.failed", error=str(exc))

    @tool(prep_only=True)
    async def remove_lore(self, ctx: AgentCtx, title: str) -> str:
        """Remove a lore entry from the world.

        Args:
            title: The entry's title or id.

        Returns:
            Confirmation, or a not-found message.
        """
        i18n = self._i18n(ctx)
        try:
            removed = await self._services.worldbook.remove(ctx.chat_key, title)
            if not removed:
                return i18n.t("worldbook.tools.remove.not_found", title=title)
            return i18n.t("worldbook.tools.remove.done", title=title)
        except Exception as exc:
            return i18n.t("worldbook.tools.remove.failed", error=str(exc))

    @tool(prep_only=True)
    async def import_lorebook(self, ctx: AgentCtx, file_path: str, *, _keeper: bool = False) -> str:
        """Import a lorebook file into the world: a SillyTavern `character_book` JSON, a bare
        `{"entries": [...]}` object, or a plain list of entries. Imported entries are untrusted
        by default (room scope, constant off, secret stripped).

        Args:
            file_path: The sandbox/logical path to the lorebook JSON (resolved to a host path via ctx.fs).

        Returns:
            Confirmation with how many entries were imported.
        """
        # `_keeper` is caller-injected (never model-facing; see `agent.tools._skip_param`): only
        # the keeper-gated `.lore import` command path may honor a file's `secret` flags.
        i18n = self._i18n(ctx)
        if ctx.fs is None:
            return i18n.t("worldbook.tools.import.no_fs")
        try:
            host_path = Path(ctx.fs.get_file(file_path))
            if not host_path.exists():
                return i18n.t("worldbook.tools.import.no_file", path=file_path)
            data: Any = json.loads(host_path.read_text(encoding="utf-8-sig"))
            # A full character card (or a card's `data` block) -> use its embedded character_book.
            if isinstance(data, dict) and "entries" not in data:
                book = data.get("character_book") or (data.get("data") or {}).get("character_book")
                if isinstance(book, dict):
                    data = book
            source = host_path.name
            skipped_titles: list[str] = []
            filtered_titles: list[str] = []
            count = await self._services.worldbook.import_entries(
                ctx.chat_key,
                data,
                source=source,
                is_keeper=_keeper,
                skipped_titles=skipped_titles,
                filtered_titles=filtered_titles,
            )
            if not count and not skipped_titles:
                return i18n.t("worldbook.tools.import.none", source=source)
            done = i18n.t("worldbook.tools.import.done", count=count, source=source)
            if skipped_titles:
                done += "\n" + i18n.t(
                    "worldbook.tools.import.skipped_line",
                    count=len(skipped_titles),
                    titles=i18n.t("common.list_separator").join(skipped_titles[:5]),
                )
            if filtered_titles:
                done += "\n" + i18n.t("worldbook.tools.import.filtered_line", count=len(filtered_titles))
            return done
        except Exception as exc:
            return i18n.t("worldbook.tools.import.failed", error=str(exc))

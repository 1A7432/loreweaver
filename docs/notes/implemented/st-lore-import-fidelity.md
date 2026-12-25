# Implemented: SillyTavern lore keeps its switches, trigger settings and character filter

- **Problem:** the import read only V2 top-level names. ST's own world-info files say
  `disable` and `order`, so switched-off entries came back on and every priority was 0. A
  card's embedded book keeps trigger settings under each entry's `extensions`, so a 20%
  AND-ALL sticky entry became a 100% AND-ANY one. `characterFilter` was not read at all,
  so an entry limited to one character applied to everyone.
- **Verdict:** read each shape the way ST does. Embedded entries fall back to
  `extensions`; native entries (`key`) ignore it, because there it is a stale copy of the
  source card. The character filter is judged once, at import, against the card's name;
  an entry that does not pass is stored disabled and counted in the receipt.
- **Reason:** a room has no ST character, tag or persona to re-judge per turn, and tag and
  persona ids are local to the exporting install. Disabled-and-counted matches the other
  import-time switches: nothing vanishes, and `.lore enable` is the way back.
- **Rule home:** `core/worldbook.py` (`_normalize_import_entry`,
  `_passes_character_filter`), `docs/lwf/formats/cards.md` §6; tests
  `tests/agent/test_st_lore_import_fidelity.py`.
- **Date:** 2026-12-25.

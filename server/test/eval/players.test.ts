// A simulated player remembers its own commands and what it alone was answered.
import { expect, test } from "bun:test";

import { OWN_ANSWER_CHARS, OWN_MOVES, type OwnMove, ownMove, ownMovesText } from "../../eval/players.ts";

test("a command keeps the answer only its player got; a refusal keeps its code and words", () => {
  expect(ownMove(".st", { ok: true, text: " HP 11/11 \n" }, true)).toEqual({ line: ".st", answer: "HP 11/11" });
  expect(ownMove(".ra Spot", { ok: true }, true)).toEqual({ line: ".ra Spot", answer: "done, with no text" });
  expect(ownMove(".ra", { ok: false, code: "no_character", message: "Make a character first." }, true).answer).toBe("refused (no_character): Make a character first.");
  expect(ownMove("I wait.", { ok: false, code: "rate_limited" }, false).answer).toBe("refused (rate_limited)");
});

test("speech has no private answer unless the room gave one", () => {
  expect(ownMove("I open the door.", { ok: true }, false).answer).toBeNull();
  expect(ownMove("I throw [[9d]]", { ok: true, text: "9d: not a roll" }, false).answer).toBe("9d: not a roll");
});

test("a long answer is cut between characters and says so", () => {
  const cut = ownMove(".log", { ok: true, text: "𠮷".repeat(OWN_ANSWER_CHARS + 1) }, true).answer ?? "";
  expect(cut).toBe(`${"𠮷".repeat(OWN_ANSWER_CHARS)}… (cut)`);
});

test("the prompt part: nothing before the first move, then the latest moves, oldest first", () => {
  expect(ownMovesText([])).toBe("");
  const moves: OwnMove[] = Array.from({ length: OWN_MOVES + 2 }, (_, index) => ({ line: `.look ${index}`, answer: `seen ${index}` }));
  const text = ownMovesText(moves);
  expect(text).not.toContain(".look 1\n");
  expect(text.indexOf("> .look 2\nseen 2")).toBeGreaterThan(0);
  expect(text.indexOf("> .look 7\nseen 7")).toBeGreaterThan(text.indexOf("> .look 2\nseen 2"));
  expect(ownMovesText([{ line: "I wait.", answer: null }])).toContain("> I wait.\nUse what");
});

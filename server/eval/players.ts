// What a simulated player of the play-test is told before it writes its next line.
//
// The public transcript is not all a player knows: a command's answer goes to the member who
// typed it and to nobody else. A player shown only the transcript never learns that its command
// was answered (or refused) and types the same one again. So each seat keeps its own recent
// moves with the answers it got, and only that seat's prompt carries them — never the
// transcript, the judge or another player.
import type { Answer } from "../src/gateway/room.ts";

/** One thing a player typed, and what only that player was told in return. */
export interface OwnMove {
  readonly line: string;
  /** Null for speech the room took without a word: the table's reply to it is in the transcript. */
  readonly answer: string | null;
}

/** How many of its own moves a player remembers, and how much of each answer (in code points). */
export const OWN_MOVES = 6;
export const OWN_ANSWER_CHARS = 900;

/** The move a line and its answer make. `command` is false for a line of speech. */
export function ownMove(line: string, answer: Answer, command: boolean): OwnMove {
  if (!answer.ok) return { line, answer: `refused (${answer.code})${answer.message === undefined ? "" : `: ${clip(answer.message)}`}` };
  const text = answer.text?.trim() ?? "";
  if (text !== "") return { line, answer: clip(text) };
  return { line, answer: command ? "done, with no text" : null };
}

function clip(text: string): string {
  const points = [...text];
  return points.length <= OWN_ANSWER_CHARS ? text : `${points.slice(0, OWN_ANSWER_CHARS).join("")}… (cut)`;
}

/** The part of a player's prompt about its own moves; empty before its first one. */
export function ownMovesText(moves: readonly OwnMove[]): string {
  const recent = moves.slice(-OWN_MOVES);
  if (recent.length === 0) return "";
  const lines = recent.map((move) => `> ${move.line}${move.answer === null ? "" : `\n${move.answer}`}`);
  return (
    "What you yourself typed lately, oldest first, each with the private answer you got (nobody else saw it):\n" +
    `${lines.join("\n")}\n` +
    "Use what these answers told you. Do not type a command again when its answer is already here, unless something has changed since.\n\n"
  );
}

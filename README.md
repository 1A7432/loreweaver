# Loreweaver

**[简体中文 →](README.zh.md)**

<!-- owner 待填：下面三句英雄句是已锁定的旧稿（landing-redesign.md「用户锁定」）。
     若要为这一版换新句子，改这里；正文其余部分不写口号，只写事实。 -->

**"Your favorite character shouldn't live only in a chat window."**

Take them into a full world: dice decide what succeeds, rules keep it honest, and what you live through together leaves marks. You adventure together, fail together, and see the story through to the end.

Neither of you knows the script — **you create the story together.**

Loreweaver is an open-source **engine and open standard for AI-run tabletop RPGs**. You and your friends bring the characters. An AI Keeper reads the module, remembers the world, plays every NPC and keeps the clues until you find them. The dice are real: checks, damage, sanity and every number on a sheet are rolled and worked out by code, and the model tells you what they meant. **The AI tells the story. The code keeps the score.**

The server runs on your own machine and your friends connect to it directly. Call of Cthulhu 7e and D&D 5e (SRD) are included, in English and Chinese.

[![CI](https://github.com/1A7432/loreweaver/actions/workflows/ci.yml/badge.svg)](https://github.com/1A7432/loreweaver/actions/workflows/ci.yml) [![release](https://img.shields.io/github/v/release/1A7432/loreweaver)](https://github.com/1A7432/loreweaver/releases/latest) ![license](https://img.shields.io/badge/license-MIT-green) [![protocol](https://img.shields.io/badge/protocol-3.0-informational)](docs/protocol.md)

**Links:** [Homepage](https://1a7432.site) · [Play](docs/play.md) · [Run a table](docs/operating.md) · [Author a pack](docs/authoring.md) · [Roadmap](docs/roadmap.md)

> Loreweaver is a young project, built mostly by one person working with AI. What has been tested and what has not is written down in [Where this stands](#where-this-stands).

---

## Five minutes to a table

### 1. Install

macOS (Apple silicon) and Linux (x64, arm64):

```bash
curl -fsSL https://github.com/1A7432/loreweaver/releases/latest/download/install.sh | bash
```

Windows, in PowerShell:

```powershell
irm https://github.com/1A7432/loreweaver/releases/latest/download/install.ps1 | iex
```

This installs two programs, each a single file: `loreweaver-tui`, the terminal client you play in, and `loreweaver`, the server. The installer checks the download against its published checksum and needs no administrator rights. You can also download an archive from the [releases page](https://github.com/1A7432/loreweaver/releases/latest) and unpack it; keep the two programs in the same folder.

There is no build for Intel Macs or for Alpine Linux. There, [run it from source](#from-source).

On Windows, use **Windows Terminal** or **WezTerm**. The old console window draws broken borders and ignores the mouse.

**Have Loreweaver 2 installed?** Read [Coming from 2.x](#coming-from-2x) first.

### 2. Host

```bash
loreweaver-tui
```

Choose **⌂ Host locally & play**. The client starts the server on your machine, makes your admin key and opens the main menu. The server's data is kept in `~/.loreweaver/v3` unless you choose another folder.

Then open **Model** in the main menu and enter a provider, a model and an API key. Dice, sheets and commands work without a model, but the Keeper cannot answer until one is set. A capable model matters a great deal: the Keeper does everything through tool calls, and cheap models tend to say "you succeed" without rolling. The [operating guide](docs/operating.md) has advice on models and cost.

### 3. Invite

Open **Access keys** and make one key per friend. Send each of them the **ticket** (your server's address) and their own key. They install the same client, paste both on the connect screen and pick a nickname.

You need no domain, certificate or port forwarding. Connections are peer-to-peer over [Iroh](https://www.iroh.computer/), end-to-end encrypted, with a relay when a direct path cannot be made. The ticket stays the same when the server restarts.

There are no accounts: whoever holds a key is that player. An **admin** key can read the Keeper's secret material and change the model settings of the whole server, so give one only to somebody you would hand your laptop to.

### 4. Play

Make a character first, under **My character**: roll one, claim a ready-made one, or import a card. The first character also settles which rule system the room plays by.

Then choose **Enter game** and say what your character does, in plain language. When the outcome is uncertain the Keeper asks for a check and the engine rolls it. You can also roll yourself:

```
.r 3d6+2          roll dice       ⚄ Alice: 3d6 (2, 4, 3) + 2 = 11
.ra spot hidden   make a check    ⚄ Alice Spot Hidden 1d100 13 vs 25 -> Success
?                 open the help
```

Both the Chinese SealDice style (`.ra 侦查`, `.st 力量50`) and the English Avrae style (`/roll 4d6kh3`) work. The player's guide is [docs/play.md](docs/play.md); inside a room, `.help` lists every command.

---

## What it does

**Real dice and real rules.** A rule system is one YAML file: the sheet, the derived stats, the success tiers, the commands and their names in each language. CoC 7e, D&D 5e and World of Darkness are included, and the engine itself contains no rules of any of them. Your own house rules can be a patch of a few lines on top of one:

```yaml
resolution:
  roll: 1d100
  target: skill
  ranks:
    - {id: crit,    when: "roll == 1",          success: true, critical: true}
    - {id: extreme, when: "roll <= target / 5", success: true}
    - {id: hard,    when: "roll <= target / 2", success: true}
    - {id: regular, when: "roll <= target",     success: true}
    - {id: fail}
```

**Secrets are filtered by code.** Before anything is sent to a player it passes through one function that removes what that player may not see: secret lore, NPC agendas, the Keeper's private trackers. An NPC is played from its own record only and knows nothing else. The Keeper is the exception. It has to know the whole mystery to run it, so whether it keeps quiet depends on the model.

**A long campaign is remembered.** Every turn is recorded. When the conversation nears the model's limit, the oldest records are condensed into a running summary and the most recent turns are left alone. `.recap` tells the players the story so far, without spoilers.

**SillyTavern cards import.** A player's card brings in the character: who they are, not the world written around them. The world half of a card, with its lore, comes in only when the room's admin imports it. [docs/cards.md](docs/cards.md) explains what carries over and what does not run.

**Modules can change the table.** A pack can add its own code, commands, panels, pictures, letters, title cards, music and sound effects. It is one `.lwpack` file that can be shared from any Git release:

```bash
loreweaver install gh:owner/repo          # shows what the pack contains and whether it runs code
loreweaver install gh:owner/repo --yes    # installs it
```

A module's code runs on your machine without a sandbox, so install packs only from people you trust. An installed pack does nothing until a room's admin enables it.

**It is yours.** There is no cloud service and no account. The campaign, the keys and the pictures stay in a folder on your machine. What does leave it is what you send to a model provider; see [Security](#security).

### Who does what in a turn

| | what it is | what it does |
|---|---|---|
| **Keeper** | your main model, every turn | tells the story, speaks for the NPCs, decides what happens next |
| **Engine** | code | dice, sheets, clocks, permissions, and what each player may see |
| **Scribe** | a model, after a player's turn | compares the game's records with what was just told and proposes corrections, which the engine checks |
| **Stage Director** | a model, at turning points | title cards, letters, music cues and pictures, working only from what the players have already seen |

The Scribe exists because of a real session in which the Keeper told three days of story and never updated a single tracker.

---

## Where this stands

**Tested by code.** Dice, success tiers, sheets, permissions, the filtering of secrets, packs and the protocol are covered by more than 5,000 server tests and nearly 500 for the clients and the module SDK. They run offline with a scripted model. Before a release is published, its server plays one whole turn on each platform, with a scripted model.

**Measured with real models.** Whether a live model keeps a secret and rolls before it narrates is a different question, and passing tests do not answer it. We run scripted players against real models by hand, with a second model checking every turn for leaked secrets. The results hold for that model and that session. They are not a guarantee.

**Not done before 3.0.0.** No full campaign has been played on the final 3.0.0 build, and the server has not been left running under test for a day or more. If you hit something, please [open an issue](https://github.com/1A7432/loreweaver/issues).

**The desktop client.** [Loreweaver Studio](https://github.com/1A7432/loreweaver-studio/releases/latest) plays on a 3.0 server from version 0.2.0 on, and it is where you write cards and packs; 0.1.0 is for 2.x and cannot connect. Its installers are not signed yet, so macOS and Windows ask for one extra step, described in [its README](https://github.com/1A7432/loreweaver-studio#install).

**Not available yet.** There is no self-update: run the installer again to update. The [roadmap](docs/roadmap.md) lists the rest.

## Coming from 2.x

3.0 is a rewrite in TypeScript, not an update. It does not open 2.x rooms, saves, packs or modules, and a 2.x client cannot join a 3.0 table. SillyTavern cards still import. The QQ bridge, Docker and a number of smaller features were not carried over; the [roadmap](docs/roadmap.md#not-in-30-yet) has the full list.

On a machine with 2.x, the installer says so and asks before it does anything. If you go ahead, 2.x stays: its command is kept as `loreweaver.old`, and its files and data are not touched. To install 2.x again:

```bash
curl -fsSL https://github.com/1A7432/loreweaver/releases/download/v2.6.0/install.sh | bash
```

The 2.x source is at the tag [`v2.6.0`](https://github.com/1A7432/loreweaver/tree/v2.6.0).

---

## For developers

### From source

You need [Bun](https://bun.sh).

```bash
git clone https://github.com/1A7432/loreweaver && cd loreweaver
bun install
cd clients/tui && bun run dev                       # the terminal client; it hosts from this checkout
```

Or run the server by itself, from the root of the checkout:

```bash
cp .env.example .env                                # the model and other settings
bun server/src/cli/main.ts serve                    # prints its ticket and, the first time, an admin key
bun server/src/cli/main.ts key main player Alice    # another key for the room `main`, with the server stopped
```

The server works with OpenAI-compatible Chat Completions, Anthropic's Messages API and OpenAI's Responses API. `openai`, `anthropic`, `deepseek`, `openrouter` and `moonshot` are ready-made settings; for any other service, give its address. `.model set <provider> [model]` changes the model during a game.

### Tests

All of them run offline.

```bash
cd server && bun run check            # type check and tests
cd sdk && bun run check               # the module SDK
cd clients/protocol && bun run test   # the protocol package
cd clients/tui && bun run check       # the terminal client
cd server && bun run build            # the single-file server and its self-test
```

### Layout

```
server/src/   infra < core < agent < gateway < net, plus cli/ and worker/
              infra     storage, settings, languages, model clients, media, packs
              core      dice, rule systems, sheets, documents, panels: no model calls here
              agent     the Keeper's turn, its tools and prompt, and the other model roles
              gateway   rooms, commands, views
              net       connections and keys
              worker    module code, one worker thread per room
sdk/          the module SDK
clients/      protocol (the protocol package) and tui (the terminal client)
```

[AGENTS.md](AGENTS.md) has the architecture and the rules a change must respect.

**Writing a client or a bot?** The protocol is open and versioned: [docs/protocol.md](docs/protocol.md). Types, a decoder and a reference client session are on npm as [`loreweaver-protocol`](https://www.npmjs.com/package/loreweaver-protocol).

**Writing a module?** Start with [docs/authoring.md](docs/authoring.md), then [sdk/README.md](sdk/README.md).

**Running a server around the clock?** [docs/deploy.md](docs/deploy.md).

**Implementing the formats?** Packs, cards, rule systems, skills and panels are specified separately as the Loreweaver World Format, in [docs/lwf/](docs/lwf/README.md) (CC BY 4.0). This engine is the reference implementation; [loreweaver-dsh](https://github.com/1A7432/loreweaver-dsh) is an independent implementation of the rule system format.

## Documentation map

| For | Read |
|---|---|
| Players | [docs/play.md](docs/play.md) — five-minute start, keys, dice, panels, recaps |
| Module authors | [docs/authoring.md](docs/authoring.md) — build a `.lwpack` from zero, with a real module as the worked example |
| Module code | [sdk/README.md](sdk/README.md) — the module SDK: events, effects, views, commands, tests |
| Room admins & operators | [docs/operating.md](docs/operating.md) — models, quota, caching, backups, reset |
| Server operators | [docs/deploy.md](docs/deploy.md) — always-on deployment, keys, trust boundaries |
| Card authors | [docs/cards.md](docs/cards.md) — what imports, what runs, what differs from SillyTavern |
| Extension contract | [docs/plugins.md](docs/plugins.md) — the full layered specification |
| Client authors | [docs/protocol.md](docs/protocol.md) — the versioned wire protocol |
| Format implementers | [docs/lwf/](docs/lwf/README.md) — the format specification (LWF) |
| Contributors | [AGENTS.md](AGENTS.md) — architecture, iron rules, conventions |
| Design history | [docs/notes/](docs/notes/) — decisions taken and proposals rejected, five lines each; [docs/defensive-patterns.md](docs/defensive-patterns.md) — implementation rules paid for in bugs; specs stay internal until published into [docs/specs/](docs/specs/) |

Every page above except `AGENTS.md`, `sdk/README.md`, the format specification and the design-history records has a Chinese version; the link is at the top of each one.

## Contributing

PRs and issues welcome. Before submitting, get these green: `bun run check` in `server/`, `sdk/` and
`clients/tui/`, `bun run test` in `clients/protocol/`, and `bun run build` in `server/`. Respect the
iron rules in [AGENTS.md](AGENTS.md) — above all, every user-facing string comes from a catalog in
both languages, and information isolation is never broken. Rules content must be openly licensed
(SRD / Miskatonic Repository); bring your own modules at runtime. Where help is needed most is listed
in the [roadmap](docs/roadmap.md).

## Security

Self-hosting keeps the engine, campaign database, keys and files under your control. It does **not**
make model traffic local: a remote LLM receives the Keeper's prompt (including keeper-only lore),
relevant history, and the current player input, and a character made from a description or a card
sends that text too. Recall by meaning is off unless you configure an embedding endpoint; one you
configure receives lore entries and chronicle lines. Use a local OpenAI-compatible endpoint such as
Ollama or LM Studio if those prompts must stay on infrastructure you control. Iroh's end-to-end
encryption covers player-to-server transport; that is a separate boundary from the model provider.

API keys an admin sets at run time (`.model`, `.imagegen`) are stored **unencrypted** in the local
SQLite database so they survive a restart. The data directory and its secret files are restricted to
the local owner where the filesystem supports POSIX modes, but this is not a secret vault: protect
the host account, backups, `.env`, `keys.json`, `transport.key`, `loreweaver.db` and any room bundle
exported with `.save`, and never commit them.

There is no account recovery and no central identity service — a random key is the credential,
binding its holder to one room with a player, admin or observer role. Revoke lost keys; treat every
admin key as a trusted administrator for its room and for server-wide model configuration. Full
trust model: [docs/deploy.md](docs/deploy.md#data-flow-and-trust-boundaries).

Found a vulnerability? Open a private security advisory on GitHub, not a public issue.

## License & credits

MIT — see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE). Includes **D&D 5e SRD 5.1** (CC-BY-4.0)
material; Cthulhu content only within open / Miskatonic Repository licensing. The dice notation
follows **avrae/d20** (MIT); the Chinese command style, CoC success function and skill alias table
are rewritten with reference to **SealDice** (MIT); the terminal client is built on **OpenTUI**. No
copyrighted adventure text ships in this repository.

Community: [LINUX DO](https://linux.do/).

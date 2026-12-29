# Loreweaver

*[English](README.md) · 中文*

<!-- owner 待填：下面三句英雄句是已锁定的旧稿（landing-redesign.md「用户锁定」）。
     要换新句子改这里；正文其余部分不写口号，只写事实。 -->

**「你喜欢的角色，不该只活在对话框里。」**

带上 TA，去经历一个完整的世界：骰子决定成败，规则守住真实，留下共同历经世事的痕迹。你们一起冒险、一起失败、一起把故事走完。

你们都不知道剧本——**你们共同创造故事。**

Loreweaver 是一个开源的 **AI RPG 引擎与开放标准**。你和朋友出人，AI 守秘人读模组、记世界、扮演每个 NPC，线索在你们找到之前由它保管。骰子是真的：检定、伤害、理智，以及卡表上的每一个数，都由代码掷出并算好，模型负责把结果讲成故事。**故事归 AI，账归代码。**

服务器跑在你自己的电脑上，朋友直接连过来。自带《克苏鲁的呼唤》7 版和 D&D 5e（SRD），中文英文都能玩。

[![CI](https://github.com/1A7432/loreweaver/actions/workflows/ci.yml/badge.svg)](https://github.com/1A7432/loreweaver/actions/workflows/ci.yml) [![release](https://img.shields.io/github/v/release/1A7432/loreweaver)](https://github.com/1A7432/loreweaver/releases/latest) ![license](https://img.shields.io/badge/license-MIT-green) [![protocol](https://img.shields.io/badge/protocol-3.0-informational)](docs/protocol.zh.md)

**链接：**[项目主页](https://1a7432.site) · [玩家上手](docs/play.zh.md) · [开服带团](docs/operating.zh.md) · [制作内容包](docs/authoring.zh.md) · [路线图](docs/roadmap.zh.md)

> 项目还很年轻，基本是一个人带着 AI 写出来的。哪些测过、哪些没测过，写在[现状](#现状)那一节。

---

## 五分钟开一局

### 1. 安装

macOS（Apple 芯片）和 Linux（x64、arm64）：

```bash
curl -fsSL https://github.com/1A7432/loreweaver/releases/latest/download/install.sh | bash
```

Windows，在 PowerShell 里：

```powershell
irm https://github.com/1A7432/loreweaver/releases/latest/download/install.ps1 | iex
```

会装上两个程序，各是一个文件：`loreweaver-tui` 是玩的时候用的终端客户端，`loreweaver` 是服务器。安装脚本会核对下载文件的校验和，不需要管理员权限。也可以从[发布页](https://github.com/1A7432/loreweaver/releases/latest)下载压缩包自己解压，两个程序放在同一个文件夹里就行。

Intel 芯片的 Mac 和 Alpine Linux 没有现成的程序，请[从源码运行](#从源码运行)。

Windows 上请用 **Windows Terminal** 或 **WezTerm**。老式控制台会把边框画乱，鼠标也点不动。

**电脑上装过 Loreweaver 2？** 先看[从 2.x 过来](#从-2x-过来)。

### 2. 开服

```bash
loreweaver-tui
```

选「**⌂ 本地开服并开玩**」。客户端会在你的电脑上启动服务器，生成你的管理员钥匙，然后打开主菜单。服务器的数据默认放在 `~/.loreweaver/v3`，也可以换别的文件夹。

接着在主菜单打开「**模型**」，填服务商、模型和 API key。不配模型也能掷骰、看卡表、用命令，但守秘人要配好模型才会回话。模型的能力影响很大：守秘人做什么都靠调用工具，便宜的模型常常骰子都不掷就说“你成功了”。选什么模型、花多少钱，见[开服带团](docs/operating.zh.md)。

### 3. 叫人

打开「**访问钥匙**」，给每个朋友新建一把钥匙，把 **ticket**（你服务器的地址）和他自己的钥匙一起发过去。他装上同样的客户端，在连接界面贴进这两样，起个昵称，就进来了。

不用域名、证书，也不用端口转发。连接走 [Iroh](https://www.iroh.computer/) 点对点，端到端加密；直连不通时走中继。服务器重启后 ticket 不变。

这里没有账号，谁拿着钥匙谁就是那个玩家。**管理员**钥匙能看到守秘人的保密材料，还能改整个服务器的模型设置，所以只发给你敢把电脑交出去的人。

### 4. 开玩

先在「**我的角色**」里建一个角色：掷一个新的、认领现成的，或者导入角色卡。房间用哪套规则，也由第一个角色决定。

然后选「**进入游戏**」，用平常说话的方式讲你的角色要做什么。结果说不准的时候，守秘人会要一次检定，由引擎掷骰。也可以自己掷：

```
.r 3d6+2          掷骰          ⚄ Alice: 3d6 (2, 4, 3) + 2 = 11
.ra 侦查          做一次检定    ⚄ Alice 侦查 1d100 13 vs 25 -> 成功
?                 打开帮助
```

骰娘系的中文写法（`.ra 侦查`、`.st 力量50`）和 Avrae 系的英文写法（`/roll 4d6kh3`）都能用。玩家上手指南是 [docs/play.zh.md](docs/play.zh.md)；在房间里输入 `.help` 可以看到全部命令。

---

## 它能做什么

**真骰子，真规则。** 一个规则系统就是一个 YAML 文件：卡表、衍生属性、成功等级、命令，以及它们在各种语言里的名字。自带 CoC 7e、D&D 5e 和黑暗世界，引擎本身不含其中任何一套规则。想加房规，在现成的规则上写几行补丁就行：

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

**秘密由代码过滤。** 任何内容发给玩家之前，都要经过同一个函数，去掉这个玩家不该看到的东西：秘密设定、NPC 的盘算、守秘人自己的记录。NPC 只凭自己的那份档案来演，别的一概不知道。守秘人例外：它得知道全部真相才能主持，所以它守不守得住嘴，要看模型。

**长战役不会忘。** 每个回合都有记录。对话快到模型的长度上限时，最老的记录会被压缩成一份持续更新的摘要，最近几个回合保持原样。`.recap` 给玩家讲前情提要，不含剧透。

**能导入酒馆角色卡。** 玩家的卡只带进来角色本身，不带卡里写的世界。卡里关于世界的那一半，包括设定条目，要由房间管理员来导入。哪些能带过来、哪些不会运行，见 [docs/cards.zh.md](docs/cards.zh.md)。

**模组可以改变整张牌桌。** 内容包能带自己的代码、命令、面板、图片、信件、幕卡、音乐和音效，打成一个 `.lwpack` 文件，放在任何 Git Release 上就能分享：

```bash
loreweaver install gh:owner/repo          # 显示包里有什么、会不会运行代码
loreweaver install gh:owner/repo --yes    # 安装
```

模组的代码在你的电脑上运行，没有沙箱，所以只装信得过的人做的包。装上之后，要房间管理员在房间里启用才会生效。

**东西都在你手里。** 没有云服务，也没有账号。战役、钥匙和图片都放在你电脑上的一个文件夹里。会离开电脑的，是发给模型服务商的内容，见[安全](#安全)。

### 一个回合里谁做什么

| | 是什么 | 做什么 |
|---|---|---|
| **守秘人** | 你配的主模型，每回合 | 讲故事、替 NPC 说话、决定接下来发生什么 |
| **引擎** | 代码 | 骰子、卡表、时钟、权限，以及每个玩家能看到什么 |
| **书记官** | 模型，玩家的回合结束后 | 拿刚讲的故事核对游戏里的记录，提出更正，由引擎检查 |
| **演出导演** | 模型，在剧情转折处 | 幕卡、信件、音乐和图片，只依据玩家已经看到的内容来做 |

书记官来自一次真实的教训：那场游戏里守秘人讲完了三天的剧情，一个数值都没更新过。

---

## 现状

**有测试的部分。** 骰子、成功等级、卡表、权限、秘密的过滤、内容包和协议，由五千多个服务端测试以及近五百个客户端和模组 SDK 测试覆盖，全部离线运行，用的是脚本模拟的模型。每个发布版本在发布前，都会在每个平台上用模拟的模型把一个回合从头跑到尾。

**用真模型测过的部分。** 真的模型守不守得住秘密、会不会先掷骰再讲结果，是另一个问题，测试通过也回答不了。我们手动让脚本玩家和真模型玩，再由另一个模型逐回合检查有没有泄密。结果只对那个模型、那一场有效，不是保证。

**3.0.0 发布前没做的。** 没有用最终的 3.0.0 版本完整打过一场战役，也没有让服务器在测试下连续运行一天以上。遇到问题请[提 issue](https://github.com/1A7432/loreweaver/issues)。

**桌面客户端。** [Loreweaver Studio](https://github.com/1A7432/loreweaver-studio/releases/latest) 从 0.2.0 起可以连 3.0 的服务器，制卡和打包也在里面做；0.1.0 是给 2.x 用的，连不上。安装包还没有签名，macOS 和 Windows 第一次打开要多一步，做法见[它的 README](https://github.com/1A7432/loreweaver-studio#install)。

**现在还没有的。** 没有自动更新，更新时再跑一遍安装脚本。其余的见[路线图](docs/roadmap.zh.md)。

## 从 2.x 过来

3.0 是用 TypeScript 重写的，不是 2.x 的升级。它打不开 2.x 的房间、存档、内容包和模组，2.x 的客户端也进不了 3.0 的牌桌。酒馆角色卡照样能导入。QQ 桥接、Docker 和一些较小的功能没有带过来，完整清单在[路线图](docs/roadmap.zh.md#30-还没有的)里。

在装有 2.x 的电脑上，安装脚本会先说明情况，问过你再动手。如果继续，2.x 会保留：它的命令改名为 `loreweaver.old`，文件和数据都不动。想重新装 2.x：

```bash
curl -fsSL https://github.com/1A7432/loreweaver/releases/download/v2.6.0/install.sh | bash
```

2.x 的源码在标签 [`v2.6.0`](https://github.com/1A7432/loreweaver/tree/v2.6.0)。

---

## 给开发者

### 从源码运行

需要先装好 [Bun](https://bun.sh)。

```bash
git clone https://github.com/1A7432/loreweaver && cd loreweaver
bun install
cd clients/tui && bun run dev                       # 终端客户端，开服时用的是这份源码
```

也可以在源码根目录单独运行服务器：

```bash
cp .env.example .env                                # 模型和其他设置
bun server/src/cli/main.ts serve                    # 打印 ticket，第一次还会打印一把管理员钥匙
bun server/src/cli/main.ts key main player Alice    # 给房间 main 再建一把钥匙，要先停掉服务器
```

服务器支持三种模型接口：OpenAI 兼容的 Chat Completions、Anthropic 的 Messages API、OpenAI 的 Responses API。`openai`、`anthropic`、`deepseek`、`openrouter`、`moonshot` 有现成的预设，别的服务填上地址就能用。游戏中途可以用 `.model set <provider> [model]` 换模型。

### 测试

全部离线运行。

```bash
cd server && bun run check            # 类型检查和测试
cd sdk && bun run check               # 模组 SDK
cd clients/protocol && bun run test   # 协议包
cd clients/tui && bun run check       # 终端客户端
cd server && bun run build            # 单文件服务器和它的自检
```

### 目录

```
server/src/   infra < core < agent < gateway < net，外加 cli/ 和 worker/
              infra     存储、设置、语言、模型接口、媒体、内容包
              core      骰子、规则系统、卡表、文档、面板；这一层不调用模型
              agent     守秘人的回合、工具和提示词，以及其他几个模型角色
              gateway   房间、命令、视图
              net       连接和钥匙
              worker    模组代码，每个房间一个工作线程
sdk/          模组 SDK
clients/      protocol（协议包）和 tui（终端客户端）
```

架构和改代码要守的规矩在 [AGENTS.md](AGENTS.md)（英文）。

**想写客户端或机器人？** 协议是公开的，有版本号：[docs/protocol.zh.md](docs/protocol.zh.md)。类型、解码器和一个参考客户端会话在 npm 上，包名 [`loreweaver-protocol`](https://www.npmjs.com/package/loreweaver-protocol)。

**想写模组？** 先看 [docs/authoring.zh.md](docs/authoring.zh.md)，再看 [sdk/README.md](sdk/README.md)（英文）。

**想让服务器一直开着？** 见 [docs/deploy.zh.md](docs/deploy.zh.md)。

**想实现这些格式？** 内容包、角色卡、规则系统、技能和面板有一份独立的规范，叫 Loreweaver World Format，在 [docs/lwf/](docs/lwf/README.md)（英文，CC BY 4.0）。本引擎是参考实现；[loreweaver-dsh](https://github.com/1A7432/loreweaver-dsh) 是规则系统格式的一个独立实现。

## 文档地图

| 给谁 | 看哪份 |
|---|---|
| 玩家 | [docs/play.zh.md](docs/play.zh.md) — 五分钟上手、按键、骰子、面板、前情提要 |
| 模组作者 | [docs/authoring.zh.md](docs/authoring.zh.md) — 从零做一个 `.lwpack`，全程拿一个真模组当例子 |
| 模组代码 | [sdk/README.md](sdk/README.md) — 模组 SDK：事件、效果、视图、命令、测试（英文）|
| 房间管理员 / 运维 | [docs/operating.zh.md](docs/operating.zh.md) — 模型、配额、缓存、备份、重置 |
| 服务器运维 | [docs/deploy.zh.md](docs/deploy.zh.md) — 常驻部署、钥匙、信任边界 |
| 卡作者 | [docs/cards.zh.md](docs/cards.zh.md) — 什么能导入、什么真的会跑、和酒馆有什么不同 |
| 扩展契约 | [docs/plugins.zh.md](docs/plugins.zh.md) — 完整分层规格 |
| 客户端作者 | [docs/protocol.zh.md](docs/protocol.zh.md) — 带版本的协议 |
| 格式实现者 | [docs/lwf/](docs/lwf/README.md) — 格式规范（LWF，英文）|
| 贡献者 | [AGENTS.md](AGENTS.md) — 架构、铁律、工程约定（英文）|
| 设计沿革 | [docs/notes/](docs/notes/) — 定下的决策与否掉的提案，每条五行；[docs/defensive-patterns.md](docs/defensive-patterns.md) — 用 bug 换来的实现规矩；设计 spec 默认不公开，公开的进 [docs/specs/](docs/specs/)（英文）|

每份文档顶上都有中英切换链接。除 `AGENTS.md`、`sdk/README.md`、格式规范和设计沿革类文档之外，用户和作者会看的文档都有中文版。

## 参与贡献

欢迎 PR 和 issue。提交前请把这些跑绿：`server/`、`sdk/`、`clients/tui/` 里的 `bun run check`，`clients/protocol/` 里的 `bun run test`，以及 `server/` 里的 `bun run build`。遵守 [AGENTS.md](AGENTS.md) 里的铁律——最重要的两条是：每一句给人看的文字都来自中英两份文案表，信息隔离一次都不能破。规则内容必须是开放授权的（SRD / Miskatonic Repository）；模组请自己在运行时带。最缺人手的地方列在[路线图](docs/roadmap.zh.md)里。

## 安全

自托管让引擎、战役数据库、钥匙和文件都在你手上。但它**不会**顺带让模型流量也留在本地：远程大模型会收到守秘人的提示（里面有守秘人专属设定）、相关历史，以及当前这条玩家输入；按描述生成角色、导入角色卡时，那段文字也会发过去。语义召回默认关闭；你配了向量模型的话，设定条目和编年史记录会发到那个接口。这些内容必须留在你自己掌控的机器上的话，就用 Ollama 或 LM Studio 这类本地的 OpenAI 兼容接口。Iroh 的端到端加密管的是玩家到服务器这一段，和模型服务商那条边界是两回事。

管理员在运行时设的 API key（`.model`、`.imagegen`）**以明文存在本地 SQLite** 里，好让它们扛住重启。数据目录和里面的密钥文件在支持 POSIX 权限的文件系统上只有本人可读，但这不是密码保险箱：请保护好主机账号、备份、`.env`、`keys.json`、`transport.key`、`loreweaver.db`，以及用 `.save` 导出的房间存档，并且永远不要提交它们。

这里没有账号找回，也没有中心身份服务——一个随机钥匙就是凭证，把持有者绑到一个房间和一个角色（玩家、管理员或旁观者）。丢了就吊销；每一把管理员钥匙都要当成“这个房间的管理员 + 整个服务器的模型配置权”来对待。完整信任模型见 [docs/deploy.zh.md](docs/deploy.zh.md#数据流向与信任边界)。

发现漏洞？请在 GitHub 上开私有安全公告，不要开公开 issue。

## 许可与致谢

MIT——见 [`LICENSE`](LICENSE) 和 [`NOTICE`](NOTICE)。包含 **D&D 5e SRD 5.1**（CC-BY-4.0）材料；克苏鲁内容仅限开放 / Miskatonic Repository 授权范围。骰子写法沿用 **avrae/d20**（MIT）；中文指令写法、CoC 成功等级函数与技能别名表参考 **SealDice**（MIT）重写；终端客户端基于 **OpenTUI**。本仓库不包含任何有版权的模组正文。

社区：[LINUX DO](https://linux.do/)。

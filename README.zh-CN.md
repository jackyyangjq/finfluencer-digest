<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
    <img src="docs/assets/banner-light.svg" width="1280" alt="finfluencer-digest：Gemini 看视频，代码统计观点，你读一封邮件。">
  </picture>
</p>

[English](README.md) | **简体中文**

[![CI](https://github.com/jackyyangjq/finfluencer-digest/actions/workflows/ci.yml/badge.svg)](https://github.com/jackyyangjq/finfluencer-digest/actions/workflows/ci.yml)
[![最新版本](https://img.shields.io/github/v/release/jackyyangjq/finfluencer-digest?label=release)](https://github.com/jackyyangjq/finfluencer-digest/releases/latest)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](pyproject.toml)
[![许可证：MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**每天一封邮件，告诉你财经博主看多哪些股票、看空哪些股票，又在哪些股票上有分歧。**

由 [Jiaqi Yang](https://github.com/jackyyangjq) 设计并开发。

| **84** | **431** | **2,066** | **$0** |
|:---:|:---:|:---:|:---:|
| 已送达日报 | 已看视频 | 提取的个股观点 | Gemini 费用<br>（免费额度） |

以上是 2026 年 9 月 22 日至 12 月 27 日的生产运行数据，运行的是 1.0 和 1.1 版。

每个新视频都由 Gemini 直接通过 YouTube 链接观看，不下载视频，也不转成文字稿。看完后，它按固定格式返回视频里的个股观点。代码统计这些观点，判定哪些股票有共识、哪些有分歧，模型只负责把结果写成文字。这套流程在免费的基础设施上无人值守运行，免费环境里模型经常过载，定时任务也常常晚几个小时才启动。因此，很大一部分工程工作都花在可靠性上，1.2.0 版针对的正是三个月生产运行中发现的问题。

<p align="center">
  <a href="docs/sample-digest.zh-CN.md"><img src="docs/assets/digest.zh-CN.png" width="100%" alt="以邮件形式显示的演示日报：左边是共识与分歧，右边是自选股票，以及每只股票看多、看空、中性观点的统计表"></a>
</p>

<p align="center">演示日报。股票代码是真的，频道、观点和数字都是虚构的，页首横幅里的观点也是虚构的。<a href="docs/sample-digest.zh-CN.md">阅读全文</a></p>

## 工程亮点

每条末尾是相关代码和架构文档（英文）的链接。

- **Gemini 自己看视频。** 它收到 YouTube 链接，按固定格式返回每条个股观点：哪只股票，立场是看多、看空还是中性，理由是什么。[`summarize.py`](src/finfluencer_digest/summarize.py) · [观看视频](docs/architecture.md#watching-video)
- **什么算共识，由代码判定。** 至少两位博主站在同一边，并且没有人站在另一边，才算共识。生产运行中，模型有时会把一位博主的看法写成“共识”，所以 1.2.0 版不再让它来判断。[`stance_roster`](src/finfluencer_digest/aggregate.py) · [共识判定](docs/architecture.md#consensus)
- **模型过载时，运行不会中断。** 生产运行中，首选模型对约 76% 的请求回复“繁忙”。1.2.0 版让几个较好的模型轮流尝试，并留一个每日额度充足的模型保底。[`llm.py`](src/finfluencer_digest/llm.py) · [模型轮换](docs/architecture.md#model-rotation)
- **一次请求卡住，不再拖住整封邮件。** 每次请求、每个阶段都有时限。时间一到，日报就用已经完成的内容发出。[`pipeline.py`](src/finfluencer_digest/pipeline.py) · [时间预算](docs/architecture.md#time-budgets)
- **新闻必须有真实来源。** 在可选的持仓部分，模型写的内容要出现在“新闻”一行，它注明的来源必须是程序确实抓取过的。持股数量和成本从不写入提示词（发给模型的指令），并由[一项测试](tests/test_analysis.py)把关。[`analysis.py`](src/finfluencer_digest/portfolio/analysis.py) · [持仓部分](docs/architecture.md#portfolio-section)

## 工作原理

一条个股观点，就是一位博主对一只股票的看法。Gemini 按固定格式返回，下面这条来自虚构的演示数据：

```json
{
  "symbol": "NVDA",
  "name": "英伟达",
  "stance": "看空",
  "reason": "演示：博主认为估值已经透支未来几个季度的增长"
}
```

演示里另有两位博主看多 NVDA，所以代码把它判定为分歧。

```mermaid
flowchart TD
    gate(["定时启动<br/>检查：今天该发日报吗？"]) --> collect["收集新的 YouTube 视频<br/>和 X 帖子"]
    collect --> watch["Gemini 看视频、<br/>读帖子"]
    watch --> calls["结构化摘要：<br/>股票代码、立场、理由"]
    calls --> tally["代码统计立场，<br/>判定共识与分歧"]
    calls --> write
    tally --> write["Gemini 撰写<br/>共识与分歧部分"]
    calls -.-> portfolio["可选的持仓部分：<br/>价格、技术指标、新闻"]
    tally --> build["生成日报"]
    write --> build
    portfolio -.-> build
    build --> email(["邮件"])
    build --> archive[("日报存档<br/>和观点记录")]
    classDef gemini fill:#6d28d9,stroke:#a78bfa,color:#ffffff
    classDef plain fill:transparent,stroke:#8b949e
    class watch,write gemini
    class gate,collect,calls,tally,portfolio,build,email,archive plain
```

两个紫色实心步骤会向 Gemini 发送请求，可选的持仓部分另有一次请求，其余步骤都是普通的 Python 代码。正式运行、演示和测试共用同一个函数 [`run_digest`](src/finfluencer_digest/pipeline.py)，模型客户端、时钟和读取订阅源的函数都作为参数传入。频道读取失败、模型过载或持仓部分出错时，日报会写明情况，并照常发出。各个阶段的细节见[架构文档](docs/architecture.md)（英文）。

## 三个月的生产运行

- **来源：** 16 个 YouTube 频道（10 个中文、6 个英文）和 1 个 X 账号，后者另外提供了 39 批帖子。
- **个股观点：** 看多 883 条，看空 350 条，中性 833 条，涉及 390 个股票代码。
- **模型用量：** 三个模型共成功响应 642 次请求，输入 2,780 万、输出 120 万个 token。token 是模型计算用量的单位。
- **运行时间：** 在 GitHub 提供的服务器上，每次运行耗时的中位数约为 23 分钟，同时处理 3 个视频。

[可靠性复盘](docs/reliability-review.md)（英文）覆盖 2026 年 9 月 25 日至 12 月 27 日。这段时间应发日报 94 天，实际发出 **81 天（86%）**。84 份日报中的另外 3 份在复盘区间之前发出。

| 出了什么问题 | 漏发天数 | 1.2.0 版的改动 |
|---|:---:|---|
| 一次 Gemini 请求一直没有返回，直到整个任务被取消 | 7 | 每次请求都有时限 |
| GitHub 过了午夜才启动运行，被“8:00 之前不发”的规则拦下 | 6 | 漏发一天后，任何时间都可以补发 |

GitHub 的定时运行通常晚 4 到 12 小时才启动。因此，工作流（GitHub 上自动执行的任务）每天安排 12 次，每次启动后先经过[一道检查](src/finfluencer_digest/gate.py)，只有当天的日报还没有存档时才继续。1.2.0 版还把回看范围从 36 小时延长到 96 小时，让漏掉的视频能在之后补上。

以上是 1.0 和 1.1 版的数据，1.2.0 版据此改进。在三个较好的模型全部没有响应的模拟中，新版仍然处理完全部 15 个视频，用时 23.9 分钟。具体改动见[更新日志](CHANGELOG.md)（英文）。

## 快速开始

演示模式用录制好的模型回复跑完整个流程。安装完成后，它不需要配置、密钥，也不需要联网。如果装有 Python 包管理工具 [uv](https://docs.astral.sh/uv/)，一条命令就够了：

```bash
uvx --from git+https://github.com/jackyyangjq/finfluencer-digest finfluencer-digest --demo
```

也可以用 pip 安装，需要 Python 3.12 或更高版本：

```bash
pip install git+https://github.com/jackyyangjq/finfluencer-digest
finfluencer-digest --demo
```

日报会显示在终端里，并保存到 `demo-output/`。演示默认输出英文，用 `--demo --lang zh` 输出中文版。

正式使用需要一个 Gemini API 密钥（免费额度就够用），以及一个设置了应用专用密码的 Gmail 账号。应用专用密码是 Google 为单个程序生成的登录密码。

```bash
# 1. 下载两个设置文件，然后在 config.yaml 里修改频道，在 .env 里填写密钥
curl -fsSLo config.yaml https://raw.githubusercontent.com/jackyyangjq/finfluencer-digest/main/config.example.yaml
curl -fsSLo .env https://raw.githubusercontent.com/jackyyangjq/finfluencer-digest/main/.env.example

# 2. 检查密钥、模型、邮箱和每个频道
finfluencer-digest --check

# 3. 处理一个视频并保存日报，不发送邮件
finfluencer-digest --limit 1 --dry-run
```

要生成中文日报，把 `config.yaml` 里的 `language: en` 改成 `language: zh`。这项设置决定日报、邮件和提示词的语言，视频可以是任何语言。

之后直接运行 `finfluencer-digest`，不带任何选项，就会生成并发送完整的日报。要在 GitHub Actions（GitHub 的自动运行服务）上每天运行，请按[部署指南](deploy/README.md)（英文）操作，其中也说明了持仓部分的设置和准点送达的方法。

## 质量保障

- **210 项测试，覆盖率 96%**，分支也计算在内。覆盖率是测试实际执行到的代码所占的比例。测试不需要密钥，禁用网络后也能全部通过。
- **演示同时也是回归测试**，用来发现改动是否影响了原有输出。[测试](tests/test_demo.py)把中英文两种演示输出与公开的[英文样例](docs/sample-digest.md)和[中文样例](docs/sample-digest.zh-CN.md)逐字符比对。
- **[CI](.github/workflows/ci.yml)**（持续集成，代码有改动时自动运行检查）包括五部分：Ruff 代码检查，Python 3.12 和 3.13 上的测试，不安装持仓部分依赖时的测试，用构建好的安装包运行演示，以及在 Windows 上运行演示。

```bash
git clone https://github.com/jackyyangjq/finfluencer-digest && cd finfluencer-digest
pip install -e ".[dev,portfolio]"
ruff check . && pytest -q --cov
```

<details>
<summary>仓库结构</summary>

```text
src/finfluencer_digest/
├── cli.py              命令行：正式运行、gate、--check、--demo
├── pipeline.py         一次日报运行的完整流程
├── youtube.py          从频道订阅源找新视频，YouTube Data API 作备用
├── x_posts.py          读取 X 账号的新帖子
├── web.py              订阅源、帖子和新闻共用的 HTTP GET 请求
├── summarize.py        处理视频、帖子和共识部分的 Gemini 请求
├── schemas.py          Gemini 必须遵守的结构化输出格式
├── llm.py              模型轮换、时限、token 统计、录制的回复
├── aggregate.py        每只股票的立场统计、共识与分歧、股票代码合并
├── render.py           把日报生成为 Markdown 和邮件 HTML
├── mailer.py           通过 Gmail 发送
├── gate.py             判断现在是否该发日报
├── state.py            已处理的内容、观点记录、日报存档
├── check.py, config.py, i18n.py
├── locales/, prompts/  全部程序消息和提示词，分为 en/ 和 zh/
├── demo/               虚构的订阅源和录制的回复，分为 en/ 和 zh/
└── portfolio/          可选：holdings, market_data, technicals, news, longbridge,
                        commentary, analysis, report
tests/                  测试
deploy/                 GitHub Actions 工作流、外部定时器、部署指南
docs/                   架构文档、可靠性复盘、日报样例、图片
```

</details>

## 局限

- 日报只转述博主的说法，不构成投资建议。博主观点的命中率和观点提取的准确率都还没有测量过。
- 直接读取 YouTube 链接是 Gemini 的预览功能，只支持公开视频。免费额度每天大约够看 8 小时视频。
- X 帖子通过 FxTwitter 读取。这是一个免费的非官方接口，从 2026 年 11 月下旬起大部分时间读取不到内容。
- 持仓部分的价格通过 yfinance 从雅虎财经读取。这是一个免费的非官方库，有时会缺少某一天的数据；配置了长桥凭证时优先使用长桥行情。
- 程序先发送邮件，再把存档提交到仓库。如果提交失败，之后的运行可能会把日报再发一次。
- 日报日期和最早发送时间都按英国时间计算。

## 相关项目

- **观点记分。** 把 `data/calls.jsonl` 里的每条观点与之后的股价对照，算出每位博主的命中率。这项功能已经能在作者的 [catfolio fork](https://github.com/jackyyangjq/catfolio)（从原项目复制出来的独立版本）里使用，并已通过 [PR #7](https://github.com/irrwood/catfolio/pull/7) 向原项目提交。catfolio 是另一位开发者的开源项目。
- **[filings-qa-agent](https://github.com/jackyyangjq/filings-qa-agent)。** 一个独立项目，用来根据公司向美国证券交易委员会（SEC）提交的文件回答有关公司的问题。

## 许可证

[MIT](LICENSE)

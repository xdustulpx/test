# 论文雷达 · paper-radar

每天自动从 **arXiv** 和 **IEEE 期刊**（JSSC、TCAS-I/II、TPEL、SSC-L、OJ-SSCS、JESTPE）抓取新论文，按你关心的电源 IC 方向打分，生成每日 Markdown 摘要，并提供一个本地网页来浏览历史、标记"想读 / 已读"和收藏。

- **零依赖**：只用 Python 标准库（`urllib`、`sqlite3`、`http.server`），不需要 `pip install` 任何东西
- **数据都在本地**：一个 SQLite 文件，网页服务只监听 `127.0.0.1`，不对外暴露
- **要求**：Python 3.9 或更高（已在 3.9 / 3.11 / 3.12 / 3.13 上测试），能访问 `export.arxiv.org` 和 `api.crossref.org`

## 在 Mac 上开始用

```bash
# 1. 把代码放到个人目录下（不要放在「文稿 / 桌面 / 下载 / iCloud」里，原因见下文）
git clone https://github.com/xdustulpx/test.git ~/radar-repo
cd ~/radar-repo/paper-radar

# 2. 检查环境
python3 -m radar doctor

# 3. 第一次多抓一些，攒点历史
python3 -m radar run --days 30

# 4. 打开网页
python3 -m radar serve --open        # 浏览器访问 http://127.0.0.1:8765/ ，Ctrl+C 退出

# 5. 安装每日定时任务（默认每天 08:43；想改时间就写成 bash macos/install.sh 21 17）
bash macos/install.sh
```

每天的摘要会出现在 `digests/2026-11-28.md` 这样的文件里，网页左下角也能直接看。

### Mac 上可能遇到的两个问题

| 现象 | 原因与解决 |
|---|---|
| `doctor` 报 **HTTPS 证书校验失败** | python.org 安装的 Python 默认不带证书。打开「应用程序 → Python 3.x」，双击 **Install Certificates.command** |
| 定时任务没产生摘要，日志里有 `Operation not permitted` | macOS 不允许后台任务访问「文稿 / 桌面 / 下载 / iCloud」。把项目移到 `~/` 下面，重新运行 `bash macos/install.sh`（安装脚本会提前拦住这种情况） |

定时任务用的是 macOS 自带的 launchd：Mac **睡眠**时错过的运行会在唤醒后补上，**关机**时错过的不会。日志在 `logs/radar.log`。卸载：`bash macos/uninstall.sh`（数据会保留）。

## 命令

| 命令 | 作用 |
|---|---|
| `python3 -m radar doctor` | 检查 Python 版本、数据库、网络 |
| `python3 -m radar run [--days N]` | 抓取并生成今天的摘要（定时任务跑的就是这个） |
| `python3 -m radar fetch [--days N] [--source arxiv\|crossref]` | 只抓取，不生成摘要 |
| `python3 -m radar digest [--date YYYY-MM-DD]` | 重新生成某天的摘要 |
| `python3 -m radar rescore` | 改了 `config.json` 的关键词后，给库里所有论文重新打分 |
| `python3 -m radar serve [--port 8765] [--open]` | 启动本地网页和 API |

## 调整关注方向

所有规则都在 `config.json` 里，改完运行一次 `python3 -m radar rescore`，旧论文也会按新规则重排。

每个方向（topic）有两组关键词：

- `keywords`（**核心词**）：命中任何一个，论文就归入这个方向。例如 `LDO`、`buck converter`
- `supporting`（**辅助词**）：只有核心词也命中时才加分。例如 `capacitor-less`：单独出现可能是一篇 LNA，和 `LDO` 一起出现才说明问题
- `needs_context: true`：还必须命中 `context_keywords` 里的芯片类词（CMOS、converter、charge pump……）。能量收集方向开了这个开关，用来挡掉物理和机械领域的压电、热电论文

打分方式：标题命中算 2 倍，摘要命中算 1 倍，乘以关键词的权重。`negative_keywords` 会扣分（电网、微电网、宽禁带器件、通信里的 NOMA/RIS 等）。总分不低于 `min_score`（默认 4）的论文才进入摘要和网页默认视图。

一些匹配细节：
- 连字符和空格等价：`low-dropout` 也匹配 `low dropout`；末尾允许复数 `s`
- 全大写的缩写区分大小写：`COT` 不会匹配到普通单词 `cot`
- `DC–DC` 里的各种 Unicode 破折号都会统一成 `-`

想追踪别的期刊，在 `sources.crossref.journals` 里加上它的 ISSN 即可。

## 数据来源和局限

- **IEEE 期刊**通过 Crossref 获取，只有标题、作者、日期，**没有摘要**，所以只能按标题打分。日期是 DOI 注册的日期，通常就是 Early Access 上线的时间
- **arXiv** 上做电源 IC 的论文不多，主要用来补充系统和控制方向的工作
- ISSCC、VLSI Symposium 等会议论文目前不在追踪范围内

## 本地 API

网页就是用这些接口做的，你也可以用脚本调用：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/papers?topic=ldo&state=new&q=PSRR&sort=score&limit=50&offset=0` | 列表；`state` 取 `new/want/read`，`starred=1` 只看收藏，`sort` 取 `score/date/seen` |
| GET | `/api/topics` | 各方向的论文数和未读数 |
| GET | `/api/stats` | 库的统计和最近一次抓取的情况 |
| GET | `/api/digests`、`/api/digests/2026-11-28` | 摘要列表 / 某天的 Markdown |
| POST | `/api/papers/state` | `{"uid": "...", "state": "want"}` |
| POST | `/api/papers/star` | `{"uid": "...", "starred": true}` |

## 项目结构

```
paper-radar/
├── config.json        关注方向、关键词、期刊列表
├── radar/
│   ├── sources.py     arXiv（Atom）和 Crossref（JSON）抓取与解析
│   ├── scoring.py     关键词打分
│   ├── db.py          SQLite 存储；重复抓取只更新元数据，不动你的已读/收藏
│   ├── digest.py      每日 Markdown 摘要
│   ├── server.py      本地 API 与网页
│   ├── pipeline.py    抓取 → 打分 → 入库
│   └── cli.py         命令行入口
├── web/index.html     浏览界面
├── macos/             launchd 定时任务的安装和卸载脚本
└── tests/             单元测试，fixtures 是真实抓下来的 arXiv / Crossref 响应
```

运行测试：`python3 -m unittest discover -s tests`

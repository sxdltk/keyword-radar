# 关键词雷达 Keyword Radar

给平台一条线索（截图 / 文字 / 链接），平台在后台自动调查 11 个真实数据源，生成报告推送到你的收件箱；
**在你正式处理并结案之前，这个事件不会结束。**

> 零配置可用：本地 tesseract OCR + jieba 中文分词完成识别；
> 填入 API Key 后自动升级为「本地 OCR + 云端视觉大模型」双引擎。

---

## 快速开始

### Linux / macOS

```bash
cd keyword-radar
./run.sh            # 自动建虚拟环境、装依赖（默认源失败自动切阿里云镜像）、启动
```

### Windows

双击 `run.bat`，或在命令行执行 `run.bat`。

### 手动运行

```bash
pip install -r requirements.txt
python run.py
# 打开 http://127.0.0.1:8848
```

### Docker

```bash
docker build -t keyword-radar .
docker run --rm -p 8848:8848 -v "$PWD/data:/app/data" keyword-radar
```

---
---

## 本地服务器部署（Debian / Ubuntu + systemd）

给 512 MB ~ 1 GB 的小机器准备的一键安装包：自动按内存选模式、装依赖、写 systemd 常驻、生成访问口令。

```bash
unzip keyword-radar.zip && cd keyword-radar
sudo bash deploy/install.sh
```

| 项 | 说明 |
| --- | --- |
| 内存 < 900 MB 自动切轻量 | KR_LITE=1，不装 jieba/Pillow/lxml，常驻 33 MB |
| 程序 / 数据 / 配置 | /opt/keyword-radar · /var/lib/keyword-radar · /etc/keyword-radar |
| 访问口令 | 默认开启（Basic 认证 + X-Auth-Token），公网暴露必备 |
| 公网访问 | Cloudflare Tunnel（出站连接，不开入站端口），另附 nginx 反代示例 |
| 升级 / 卸载 | sudo bash deploy/install.sh --upgrade / --uninstall（数据保留） |

完整步骤、Cloudflare Tunnel 接入、备份与排错见 **deploy/README.md**。


## 线索类型：技术情报 vs 岗位 JD

平台会先判断你给的线索属于哪一类，走完全不同的调查管线：

| 线索 | 判定依据 | 调查方式 | 报告内容 |
| --- | --- | --- | --- |
| 技术情报 | 没有招聘 / 影视特征词 | 17 个渠道并行检索 | 源码、教程、安装命令、下载地址、部署方案 |
| **岗位 JD** | 出现「岗位职能 / 任职要求 / 公司福利 / 投递简历」等特征 | 只查学习资料类渠道（掘金 / CSDN / B站 / Bing / SO） | **岗位评价 · 准备清单 · 学习路线 · 投递面试建议** |
| **影视 / 资源** | 出现《片名》、集数、"在线观看 / 下载资源"等特征 | 只查网页类渠道（影视资源 / 中文网页 / Bing / B站） | **资源链接（网盘 / 磁力 / 在线观看）· 相关页面**，不出现安装命令 |

岗位 JD 的报告包含：

1. **岗位速览**：职位名称、岗位类型、经验 / 学历 / 薪资门槛、工作时间与地点、投递方式
2. **这个岗位怎么样**：职责宽度与竞争度、门槛强度、加班与稳定性、投递渠道风险（如第三方招聘平台域名）
3. **岗位职责原文**：JD 里逐条拆出来
4. **我要准备什么**：材料清单、经历清单、作品集要求、逐条自查表
5. **我要学什么**：按「必学 / 加分 / 进阶」分级的学习路线，每条给出「为什么学（JDK 哪一句）+ 要掌握什么 + 检索词」
6. **投递与面试**：投递渠道提示、简历怎么写、面试大概率问什么
7. **平台查到的学习资料**：B站 / 掘金 / CSDN 上对应的教程与文章

岗位 JD 线索**不会**出现「获取软件 / 安装命令」这类对求职无用的内容。
识别不准时可以在事件详情点「重新调查」，按当前策略重跑一次。

事件详情里的报告按栏目折叠：默认只开最关键的那一块，其余收起（标题右侧显示条数），

「获取软件 · 安装命令与下载地址」里每条命令都会附一句中文说明，这条命令到底在干什么、
装到哪、需不需要 root（例如「把 npm 包「xxx」装进当前项目」「从镜像仓库拉取镜像「xxx」到本地」）。
执行网络一键脚本的命令会额外标出安全提醒。导出的 Markdown / HTML 报告里同样带说明。

点标题展开；顶部有「全部展开 / 全部收起」。普通技术情报的报告同样折叠，
「调查资料」默认只显示前 24 条卡片，可以再点「展开全部」。

### 截图只看「主要内容」

一张截图里几十行 OCR 文字，真正有信息量的通常只有几处。平台按结构抽取主体：

| 截图里的写法 | 识别成 | 用途 |
| --- | --- | --- |
| `@坤仔电影` | 发布者 | 找这个号发过的内容 |
| `《嫌疑人》` | 作品 | 找这部片子的资源 |
| `第3集 \| 一口气看完精彩韩影` | 单集标题 | 这条视频讲什么 |
| `合集 猫鼠游戏电影系列` | 系列 | 整个系列一起找 |
| `热点 直播 商城 推荐 全屏` | —— | App 界面文字，不算内容 |
| `©@VUASe` `@Jll` | —— | OCR 碎片，不算账号 |

截图线索默认只保留这几条主体词（不把画面上的字全解析一遍），
事件标题也用主体拼（如「坤仔电影 · 嫌疑人」）。
识别歪了可以点事件里的「**重新识别**」按当前规则重算，
或者点事件台右上角「**全部重新调查**」把待处理的事件按新关键词重跑一遍。

影视 / 资源类事件（出现《片名》、集数、"在线观看 / 下载资源"等特征）走另一条管线：
只查网页类渠道，检索式围绕「片名 + 在线观看 / 下载 / 网盘 / 磁力」，
报告第一屏就是**资源链接**，不会出现安装命令。

## 事件工作台（主流程）

1. **登记线索** —— 三种入口
   - *文字*：描述要调查的事、报错、要找的方案；
   - *截图*：拖拽 / 点击 / 直接 `Ctrl+V` 粘贴，平台自动 OCR 出关键词；
   - *链接*：平台先读这个页面，抓住其中的技术线索再展开检索。
   可选优先级、限定渠道、追加检索要求（`site:github.com xxx`、`@github 源码`）。
2. **平台自动调查** —— 事件状态变成「调查中」，进度条实时推进；
   并行检索 17 个渠道 → 去重 → 按「相关度 + 热度 + 意图」排序 → 自动归类。
3. **报告送达** —— 调查完成后事件转为「**待我处理**」，报告进入收件箱：
   顶栏铃铛出现未读角标，浏览器弹出系统通知（首次点铃铛授权即可）。
   报告含：调查结论一句话、分类结果（部署 / 教程 / 源码 / 软件包 / 模型 / 视频 / 问答 / 网页）、
   获取软件的安装命令、关键线索原文、完整时间线。
4. **我正式处理** —— 写处理结论 → 点「我已处理，正式结案」；或「忽略」。
   结案写入时间线与备注，事件归入「已处理」，**至此这条线索才算真正结束**。
   误结案可「撤销结案，重新放回待处理」。

### 事件状态机

```
待调查 ──► 调查中 ──► 待我处理 ──► 已处理
                        └──────► 已忽略（可撤销结案回到待我处理）
```

---

## 批量上传：一次多张截图，自动分组 + 组间互相引用

一周攒下来的截图不用一张张传。在「登记线索 → 截图」里**一次选多张**
（Shift 多选 / 一次拖多张进来 / Ctrl+V 逐张粘贴），平台自动做三件事：

1. **逐张 OCR + 提关键词**，并从截图里抠时间线索（`2024-05-13 14:32`、`今天`、`昨天`），
   判断是不是同一时段截的；
2. **自动分组**：
   - 出现**具体词**重合（`bitmanage`、`minimax` 这类专有名词）→ 判定为**同一件事**，合并成一个事件；
   - 只有**环境/平台词**重合（`nas`、`server`、`docker` 这类只说明"在什么环境里"的词）
     → 是同一背景而不是同一件事，**不合并**，只建立关联；
3. **组间双向引用**：A 的报告里会写明「相关主题：B（共享关键词 nas）」，B 里同样写回 A，
   两边都能点过去；导出的 Markdown / HTML 报告里同样带这一节。

举例：一次上传 4 张截图 —— `群晖 NAS 存储`、`在 NAS 上部署 SQL + BitManage`、`BitManage 备份任务`、
`MiniMax 开放平台`，平台会拆成 3 个事件：**nas** / **部署 sql 和 bitmanage** / **minimax**，
其中 **nas** 与 **部署 sql 和 bitmanage** 互相引用（共享关键词 nas）。

文字线索同样支持：一行一条多条线索一次提交，平台自动分组。
合并与关联的依据都会写进事件时间线，判定过程透明可查。

---

## 通知

- **站内收件箱（默认、零配置）**：顶栏铃铛 → 收件箱，点任意通知直达对应事件；未读有角标。
- **浏览器系统弹窗**：页面打开时报告一到就弹窗提醒（点一次铃铛授权通知权限）。
- **Webhook / SMTP 邮件（可选）**：设置页填好地址或邮箱并勾选通道即可与站内同时送达。
  Webhook 默认发 JSON，也支持自定义模板（`{title}` `{body}` `{event_id}` 占位）。
- **链接推送（可选）**：设置页「链接推送」填一个地址，调查查到的链接会发过去。
  默认**只推最好、能直接用的那一条**（资源内容页优先，搜索结果页和首页会被排后）；
  想推更多可以改成「只推资源链接」或「全部命中都推」，条数上限自己填。

---

## 数据源（17 个，全部真实可用）

| 渠道 | 类型 | 用途 |
| --- | --- | --- |
| GitHub | 源码 | 仓库、Star、License、Release 安装包与源码归档 |
| npm | 软件包 | npm 包、版本、月下载量、`npm install` |
| PyPI | 软件包 | Python 库、版本、依赖推导出的相关库、`pip install` |
| Docker Hub | 软件 | 官方镜像、拉取量、`docker pull` / `docker run` |
| HuggingFace | 模型 | 模型与数据集、`huggingface-cli download` |
| 掘金 | 中文社区 | 实战文章、阅读量 |
| CSDN | 中文社区 | 教程、下载资源 |
| B站 | 视频 | 视频教程、播放量 |
| Stack Overflow | 问答 | 提问与已解决答案 |
| Hacker News | 讨论 | 开发者讨论、热度分 |
| 恩山无线 | 论坛 | 路由器 / NAS / 固件帖（配了 Cookie 走站内搜索，否则走定向检索） |
| 吾爱破解 | 论坛 | 破解 / 逆向 / 软件讨论 |
| 宽带技术网 | 论坛 | 宽带、IPTV、固件、组网 |
| ZNDS | 论坛 | 智能电视、影视资源、固件 |
| Bing | 网页 | 中英文通用网页搜索（支持 `site:` 检索式） |
| 中文网页 | 网页 | 搜狗 → 360 → Bing 降级，中文覆盖更全 |
| 影视资源 | 网页 | 搜狗 → 360 → Bing 降级，盯"能看 / 能下"的链接（网盘、磁力、在线观看） |

> 搜狗 / 360 对共享 IP 会限流，解析到验证页时自动降级到下一个引擎；
> 恩山、吾爱破解对未登录请求直接 403，配上站点 Cookie 才会走站内搜索（设置页「站点 Cookie」）。

---

## 搜集台（一次性检索）

不想走事件流程时，用「搜集台」直接丢一张图或一段话 → 抽关键词 → 立刻并发检索，
结果可按类型筛选、读页面摘要、收藏，并导出 Markdown / JSON / 独立 HTML 报告。

---

## 系统依赖

截图 OCR 依赖 tesseract 二进制：

| 系统 | 安装方式 |
| --- | --- |
| Ubuntu / Debian | `sudo apt install tesseract-ocr tesseract-ocr-chi-sim` |
| macOS | `brew install tesseract tesseract-lang` |
| Windows | 安装 [UB-Mannheim tesseract](https://github.com/UB-Mannheim/tesseract/wiki)，把安装目录加入 PATH |
| Docker | 镜像已内置 |

缺少 tesseract 时，事件与检索流程照常工作，只是截图线索无法 OCR。

---

## 资源占用与轻量模式

在 4 核 / Debian / Python 3.13 上实测（`tests/bench_resources.py`，完整跑一遍「截图识别 → 中文分析 → 建事件自动调查」）：

| 项目 | 完整模式（默认） | 轻量模式 `KR_LITE=1` |
| --- | --- | --- |
| 依赖磁盘 | 92 MB（jieba 42 + lxml 12 + Pillow 6.2） | **1.2 MB** |
| 空闲常驻内存 | 33 MB | 32 MB |
| 中文分析后常驻 | 186 MB（jieba 词典载入后不再释放） | **33 MB** |
| 一次事件调查峰值 | 291 MB | **67 MB** |
| 线程峰值 | 14 | 7 |
| 单次事件耗时 / CPU | 37 s / 4.7 s | 11 s / 3.2 s |
| 截图 OCR 耗时 | 5.5 s（Pillow 多预处理 6 轮择优） | 0.5 s（tesseract 子进程单轮） |
| 数据目录 | 约 3 MB / 数十个事件 | 同 |

**结论：内存紧张就用轻量模式。** 完整模式的大头是 jieba 词典（一次性占用约 150 MB 常驻内存），
轻量模式把它换成内置常用词典 + n-gram 兜底分词，中英关键词质量已对齐（实测同一段中文线索两边给出的关键词一致）。

完整模式还能再压一压（1~1.5 GB 机器的折中方案）：

| 配置 | 事件调查峰值 | 截图 OCR | 线程峰值 |
| --- | --- | --- | --- |
| 默认（12 线程 + Pillow OCR） | 291 MB | 5.9 s | 14 |
| `KR_MAX_WORKERS=6` | 约 230 MB | 5.9 s | 7 |
| `KR_MAX_WORKERS=6` + `KR_OCR_CLI=1` | **205 MB** | **0.8 s** | 7 |

`KR_OCR_CLI=1` 让完整模式也直接调 tesseract 子进程识别截图（不走 Pillow 多预处理），
快 10 倍、置信度持平（90.5 vs 90.0），代价是极小字/低清图精度略降。

轻量模式做了四件事：

1. 不装/不载入 jieba → 省 42 MB 磁盘、约 150 MB 内存；
2. 不依赖 Pillow / lxml，网页解析改用标准库 `html.parser` → 省约 18 MB 磁盘；
3. OCR 直接调用 `tesseract` 子进程（不需要 Pillow / pytesseract）→ 截图功能保留，且更快；
4. 并发线程 12 → 4。

```bash
# 轻量模式安装与启动
pip install -r requirements-lite.txt
KR_LITE=1 python run.py

# 或者用一键脚本
KR_LITE=1 ./run.sh
```

轻量模式唯一的要求是系统里有 `tesseract` 二进制（截图 OCR 用）；
没有 tesseract 时文字/链接线索依然完全可用，只是截图无法识别。
另外 `KR_MAX_WORKERS=2` 可以再压低并发，`KR_DISABLE_OCR=1` 可彻底关掉 OCR。

---

## 目录结构

```
keyword-radar/
├── run.py                 启动入口
├── run.sh / run.bat       一键脚本
├── Dockerfile
├── app/
│   ├── server.py          HTTP API + 静态资源
│   ├── events.py          事件工作台：登记→调查→报告→结案
│   ├── notify.py          通知通道（站内 / 浏览器 / Webhook / 邮件）
│   ├── collect.py         检索编排（并发、去重、排序、归类）
│   ├── classify.py        归类与打分
│   ├── keywords.py        关键词抽取与意图识别
│   ├── ocr.py             截图 OCR
│   ├── llm.py             可插拔云端模型（视觉理解 / 页面摘要）
│   ├── reader.py          网页正文抓取
│   ├── report.py          Markdown / JSON / HTML 导出
│   ├── store.py           SQLite（设置 / 历史 / 事件 / 通知 / 缓存）
│   └── providers/         17 个数据源适配器
├── web/                   前端看板（原生 HTML/CSS/JS，无构建步骤）
└── tests/                 端到端与 UI 验证脚本
```

## HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/events` | 登记事件（JSON 或 multipart 截图），立即开始调查 |
| POST | `/api/events/batch` | 批量登记（multipart 同名多图 `image`），自动分组 + 组间双向引用 |
| GET | `/api/events/{id}/images` | 事件配图清单 |
| GET | `/api/events/{id}/image/{n}` | 事件第 n 张线索截图 |
| GET | `/api/events` | 事件列表 + 状态统计 |
| GET | `/api/events/{id}` | 事件详情（报告、关键词、时间线） |
| GET | `/api/events/{id}/report.md｜.json｜.html` | 导出事件报告 |
| GET | `/api/events/{id}/image` | 事件线索截图 |
| POST | `/api/events/{id}/resolve｜dismiss｜reopen｜read｜delete` | 结案 / 忽略 / 撤销 / 已读 / 删除 |
| POST | `/api/events/{id}/keywords` | 改关键词（增删改），`rerun:true` 顺带重新调查 |
| POST | `/api/events/{id}/reidentify` | 按「主要内容」规则重新识别关键词 |
| POST | `/api/events/rerun-all` | 批量重新调查待处理事件 |
| GET | `/api/notifications` | 收件箱（?unread=1 只看未读，?since= 增量） |
| POST | `/api/notifications/read` | 标记已读 |
| GET/POST | `/api/settings/notify` | 通知通道配置 |
| POST | `/api/notify/test` | 测试通知通道 |
| GET | `/api/health` · `/api/sources` | 运行状态 · 渠道清单 |
| POST | `/api/analyze/image` · `/api/analyze/text` | 关键词识别 |
| POST | `/api/collect` · `GET /api/task/{id}` | 一次性检索 |
| GET | `/api/summary?url=` | 抓取网页并生成摘要 |
| GET | `/api/export/{id}.md｜.json｜.html` | 导出搜集台报告 |

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `KR_HOST` / `KR_PORT` | `127.0.0.1` / `8848` | 监听地址与端口 |
| `KR_LLM_BASE_URL` | `https://api.minimaxi.com/v1` | 云端模型接口地址（OpenAI 兼容） |
| `KR_LLM_API_KEY` | 空 | 云端模型 Key，设置后 `llm.enabled` 自动为真 |
| `KR_LLM_CHAT_MODEL` / `KR_LLM_VISION_MODEL` | `MiniMax-M3.1` / `MiniMax-VL-01` | 模型名 |
| `KR_GITHUB_TOKEN` | 空 | 提升 GitHub 搜索限额（设置页同样可填；只读用途，别给写权限） |
| `KR_OCR_LANG` | `chi_sim+eng` | OCR 语言包 |
| `KR_RESULT_LIMIT` / `KR_PER_SOURCE_LIMIT` | `120` / `8` | 结果总量与单渠道条数 |
| `KR_LITE` | 空 | 设 `1` 启用轻量模式：不装 jieba / Pillow / lxml，OCR 走 tesseract 子进程，线程降到 4 |
| `KR_MAX_WORKERS` | `12`（轻量 `4`） | 检索并发线程数，低配机器可设 `2` |
| `KR_BATCH_CONCURRENCY` | `2` | 批量上传时同时进行的调查数（低配机器可设 `1`） |
| `KR_MAX_UPLOAD` | `48`（MB） | 单次上传体积上限，批量传多张图时用 |
| `KR_DISABLE_OCR` | 空 | 设 `1` 彻底关闭截图 OCR |
| `KR_OCR_CLI` | 空 | 设 `1` 让完整模式也用 tesseract 子进程识别（快 10 倍、省 Pillow 内存） |
| `KR_TESSERACT` | 自动探测 | tesseract 可执行文件路径（轻量模式 OCR 用） |
| `KR_DATA_DIR` | `./data` | SQLite、上传截图、日志的存放目录 |

## 常见问题

**事件一直停在「调查中」？** 看顶部进度条与事件时间线；某个渠道超时会被跳过，
不影响整体报告。可在事件详情里看已完成的检索轮次。

**收件箱没弹窗？** 浏览器通知需要授权：点一次顶栏铃铛即可弹授权框；已授权时会用系统通知提醒，
未授权时站内收件箱与角标仍然有效。

**截图识别不到文字？** 画面分辨率过低或文字过小时 OCR 会失败，
可在设置里开启云端视觉模型直接理解画面。

**英文关键词在哪个渠道最有效？** GitHub / StackOverflow / HuggingFace / Hacker News；
中文关键词在掘金 / CSDN / B站 / Bing 上最有效。

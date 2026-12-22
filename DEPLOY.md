# 部署说明 · 关键词雷达 Keyword Radar（本机 instabox）

## 访问方式

本机的实际访问地址、端口模式与令牌**只保存在 `DEPLOY.local.md`**（已加入 .gitignore，不入库）。
本文件只留通用的模式切换与运维命令。

端口有三种状态：

```bash
instabox-port publish 8848 --public                       # 公开：裸地址即可访问
instabox-port publish 8848 --private                      # 私有：裸地址 401，需带令牌
instabox-port publish 8848 --private --rotate-token      # 私有并强制换新令牌
instabox-port unpublish 8848                             # 直接下线
```

> ⚠️ 公网暴露期间请务必注意：
> 平台**自带登录页**（网页登录 + 签名会话 Cookie）：没登录访问首页会跳到 `/login`，
> 调 API 直接返回 401，事件、截图、OCR 文本、历史都拿不到。
> 账号密码只写在本机 `.kr-auth` 文件里（已加入 .gitignore，不入库、不进日志）：
>
> ```bash
> # 在这台机器上设置 / 改口令（只写主机文件）
> cat > /data/workspace/keyword-radar/.kr-auth <<'EOF'
> export KR_AUTH_USER="${KR_AUTH_USER:-你的账号}"
> export KR_AUTH_PASS="${KR_AUTH_PASS:-你的密码}"
> EOF
> chmod 600 /data/workspace/keyword-radar/.kr-auth
> pkill -f "run[.]py"      # 两个实例的守护脚本会自动把服务拉起来
> ```
>
> 改完口令后旧会话立即全部失效。给脚本用（不开浏览器）可以再设 `KR_AUTH_TOKEN`，
> 请求头带 `X-Auth-Token: <令牌>`。
>
> 令牌只保存在本机 `DEPLOY.local.md`，**不入库**；2026-12-09 之前有一版令牌曾出现在公开仓库里，
> 已轮换作废（实测旧令牌返回 403）。

## 进程与数据

| 项 | 路径 |
| --- | --- |
| 程序 | /data/workspace/keyword-radar |
| 虚拟环境 | /data/workspace/keyword-radar/.venv |
| 数据（SQLite、上传截图） | /data/workspace/keyword-radar-data |
| 运行日志 | /data/workspace/keyword-radar-data/server.log |
| 守护脚本 | /data/workspace/keyword-radar/serve.sh（崩溃自动重启） |
| 守护配置 | /data/workspace/keyword-radar/.kr-env（KR_DATA_DIR / KR_HOST / KR_PORT） |
| 轻量实例 | /data/workspace/keyword-radar/.venv-lite，监听 127.0.0.1:8849（仅本机，不发布公网） |

`/data` 是本机持久盘，沙箱 stop/snapshot 后数据仍在；但 **stop 会结束进程**，恢复后需重新拉起。

另外本机还跑着一个轻量模式实例用于对照：**127.0.0.1:8849**（仅本机可访问，未发布到公网），
虚拟环境 `.venv-lite`，数据目录 `/data/workspace/keyword-radar-data-lite`，应用日志 `keyword-radar-data-lite/server.log`。

## 资源占用（实测）

4 核 / Debian 13 / Python 3.13，跑完「截图识别 → 中文分析 → 建事件自动调查」全链路的实测值：

| 项目 | 完整模式（8848） | 轻量模式（8849） |
| --- | --- | --- |
| 依赖磁盘 | 92 MB（jieba 42 + lxml 12 + Pillow 6.2） | 1.2 MB |
| 空闲常驻内存 | 33 MB | 32 MB |
| 中文分析后常驻 | 186 MB | 33 MB |
| 一次事件调查峰值 | 291 MB | 67 MB |
| 线程峰值 | 14 | 7 |
| 单次事件耗时 / CPU | 37 s / 4.7 s | 11 s / 3.2 s |
| 截图 OCR 耗时 | 5.5 s | 0.5 s |
| 数据目录 | 2.7 MB | < 1 MB |

内存大头是 jieba 词典（载入后常驻约 150 MB）。本机 8 GB 内存、目前 4.9 GB 空闲，
跑完整模式没有压力；若把这套搬到 1 GB 以下的机器，请改用轻量模式。

## 轻量模式

轻量模式 = 不装 jieba / Pillow / lxml（内置常用词典 + n-gram 兜底分词、html.parser），
OCR 直接调 tesseract 子进程，并发线程 12 → 4。关键词质量与完整模式一致（同一段中文线索两边结果一致）。

```bash
# 1) 建轻量虚拟环境（本机已存在 .venv-lite）
cd /data/workspace/keyword-radar
uv venv .venv-lite --python 3.13
uv pip install --python .venv-lite/bin/python -r requirements-lite.txt

# 2) 启动（监听本机 8849，不发布公网）
KR_LITE=1 KR_PORT=8849 KR_DATA_DIR=/data/workspace/keyword-radar-data-lite \
  setsid --fork ./.venv-lite/bin/python run.py >> /data/workspace/keyword-radar-data/lite.log 2>&1

# 3) 停掉轻量实例（按 PID，避免 pkill 误杀 SSH 会话）
pgrep -f '[.]venv-lite/bin/python run.py'
kill <PID>

# 4) 要把 8848 也切成轻量：停掉守护脚本后用 KR_LITE=1 重新拉起
pkill -f '[k]eyword-radar/run.py'
KR_LITE=1 setsid --fork /data/workspace/keyword-radar/serve.sh >/dev/null 2>&1
```

注意：`serve.sh` 固定使用 `.venv`（完整依赖）。切轻量前请确认 `.venv-lite` 已装好依赖，
或把 serve.sh 里的解释器改成 `.venv-lite/bin/python`。

## 常用运维命令

```bash
# 查看状态（两个实例：完整=8848，轻量=8849）
pgrep -af "run.py"
curl -s http://127.0.0.1:8848/api/health
curl -s http://127.0.0.1:8849/api/health

# 重启：serve.sh 自带崩溃自动重启，杀掉子进程 3 秒后自动拉起
pgrep -af "[k]eyword-radar/run.py"      # 完整实例
pgrep -af "[.]venv-lite/bin/python run.py"  # 轻量实例
kill <PID>

# 手动拉起守护脚本（两个实例各拉一个，注意别重复起）
# 完整：
setsid --fork /data/workspace/keyword-radar/serve.sh
# 轻量：
KR_LITE=1 KR_PORT=8849 KR_HOST=127.0.0.1 \
  KR_PYTHON=/data/workspace/keyword-radar/.venv-lite/bin/python \
  KR_DATA_DIR=/data/workspace/keyword-radar-data-lite \
  setsid --fork /data/workspace/keyword-radar/serve.sh

# 看日志
tail -f /data/workspace/keyword-radar-data/server.log          # 应用日志（完整实例）
tail -f /data/workspace/keyword-radar-data-lite/server.log    # 应用日志（轻量实例）

# 端口
instabox-port list
```

> 注意：两个守护脚本都是 `serve.sh`，按 PID 停，别用 `pkill -f serve.sh`（会一次停掉两个实例）。
> `pkill -f "run.py"` 也会误杀 SSH 会话自身，用 `pgrep` 拿 PID 再 `kill` 最稳。

## 环境依赖

- Python 3.13 + venv（uv 创建），依赖见 requirements.txt
- tesseract 5.5.0（chi_sim / eng）—— 已通过 apt 安装，缺失时截图线索无法 OCR
- 截图 OCR 默认走本地 tesseract；如需视觉大模型理解，在平台「设置」里填 API Key

## GitHub 凭据（推代码 / 建仓 / 管仓）

**给主机，不要给聊天窗口。** 任何贴进对话的 token 都等于公开泄露，必须由你本人在主机上写入。

三种做法，权限从小到大：

| 方案 | 需要什么权限 | 适合 |
| --- | --- | --- |
| SSH 部署密钥（推送首选） | 单仓库 SSH key，默认只读，勾上 "Allow write access" 才有写权限；一仓一密钥 | 只想让主机往固定的几个仓库推代码 |
| Fine-grained PAT（建仓/多仓首选） | "Repository creation: write"（建仓）+ 对指定仓库 "Contents: Read and write"（推代码）；"Metadata: Read" 必带 | 要自动建仓、改多个仓库 |
| Classic PAT（不建议） | `public_repo` 只管公开仓；`repo` = 你所有私有仓全权限 | 除非只操作公开仓 |

- 平台「设置」页里的 GitHub Token **只用来提高搜索接口限额**，不要给它写权限，它存在 SQLite 里；
  需要长期保存的搜索 token 请放环境变量 `KR_GITHUB_TOKEN`。
- 推代码的凭据**不要写进 remote URL**（`https://token@github.com/...` 会留在 .git/config 和日志里），
  用 SSH 或 credential helper。
- 主机已装好 git 2.47 / gh CLI / ssh-keygen，配置方式见下面「主机上的 GitHub 接入」。

⚠️ 顺序很重要：现在 8848 是 public 免口令暴露的。先收回公网或开访问口令，再放任何带写权限的凭据：

```bash
instabox-port publish 8848 --private          # 或给实例开 KR_AUTH_USER/KR_AUTH_PASS
```

---

## 批量上传与资源占用

- 一次可以上传多张截图，平台自动分组并在组间建立双向引用（详见 README「批量上传」一节）。
- 批量模式会自动降并发：单事件检索线程压到 ≤6，同时进行的调查数由 `KR_BATCH_CONCURRENCY` 控制（默认 2）。
- 低配机器（512MB~1GB）建议 `KR_BATCH_CONCURRENCY=1`、`KR_MAX_UPLOAD=33554432`（32MB）。
- 上传体积上限默认 48MB（`KR_MAX_UPLOAD`），超出直接返回 413，不会静默截断。

## 本地服务器部署（最终上线用）

这台 instabox 只做开发与测试。正式部署在本地服务器时，用包内的部署脚本：

```bash
unzip keyword-radar.zip && cd keyword-radar
sudo bash deploy/install.sh          # 自动按内存选模式，装依赖、写 systemd、生成访问口令
```

- 512MB~1GB 机器会自动切轻量模式（常驻 33MB，事件峰值 67MB）
- 公网访问推荐 Cloudflare Tunnel：`sudo bash deploy/cloudflared/setup.sh --token <TOKEN>`
- 详细步骤见 `deploy/README.md`

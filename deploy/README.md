# 本地服务器部署指南（Debian / Ubuntu + systemd）

面向 512 MB ~ 1 GB 的小机器。整套东西只依赖 Python 标准库 + requests/bs4（轻量模式），
不需要 Docker、不需要数据库、不需要外网也能跑（只有"调查"这一步要联网）。

---

## 一、选哪个模式

| 你的机器 | 建议模式 | 常驻内存 | 事件调查峰值 | 磁盘增量 |
| --- | --- | --- | --- | --- |
| 512 MB 以下 | 轻量 + 关 OCR | 33 MB | 67 MB | ~2 MB |
| 512 MB ~ 1 GB | **轻量（默认推荐）** | 33 MB | 67 MB（含 tesseract 瞬时 ~90 MB） | ~2 MB + tesseract |
| 1 ~ 2 GB | 轻量或完整都可 | 33 / 186 MB | 67 / 291 MB | 2 MB / 92 MB |
| 2 GB 以上 | 完整（关键词质量最佳） | 186 MB | 291 MB | 92 MB |

两种模式的差别只有一处：完整模式用 jieba 做中文分词（多 42 MB 磁盘、约 150 MB 常驻内存），
轻量模式用内置常用词典 + n-gram 兜底。**实测同一段中文线索，两种模式给出的关键词完全一致**，
但完整模式在长文本、专有名词、口语化表达上更稳。

安装脚本会读 /proc/meminfo 自动选模式，你也可以用 `--mode lite|full` 强制指定。

---

### 完整版的硬性要求

完整模式 = jieba 中文分词 + Pillow OCR + lxml 解析 + 12 线程并发检索。

| 项 | 要求 |
| --- | --- |
| 内存 | ≥ 2 GB 舒服；1.5 GB 可用；**1 GB 以下会 OOM**（jieba 词典载入后常驻约 150 MB 且不释放） |
| 磁盘 | 依赖 92 MB（jieba 42 + lxml 12 + Pillow 6.2），另加数据目录（每 100 个事件约 3 MB） |
| CPU | 2 核起步，4 核更舒服（调查时并发抓取 11 个渠道） |
| 系统 | Debian / Ubuntu + Python 3.9+（实测 3.11 / 3.13 均通过）+ tesseract（截图识别用） |
| 不需要 | 不用 MySQL / Redis / Docker / Node，全是标准库 + 4 个 Python 包 |

同一台机器上三种完整模式配置的实测值：

| 配置 | 空闲常驻 | 中文分析后 | 事件调查峰值 | 截图 OCR | 线程峰值 |
| --- | --- | --- | --- | --- | --- |
| 默认（12 线程 + Pillow OCR） | 33 MB | 186 MB | 291 MB | 5.9 s | 14 |
| `--workers 6` | 33 MB | 186 MB | 约 230 MB | 5.9 s | 7 |
| `--workers 6 --ocr-cli` | 33 MB | 181 MB | **205 MB** | **0.8 s** | 7 |

```bash
# 2 GB 以上的机器：直接完整模式
sudo bash deploy/install.sh --mode full

# 1~1.5 GB 的机器：压一压再上
sudo bash deploy/install.sh --mode full --workers 4 --ocr-cli

# 512 MB 的机器：还是轻量模式
sudo bash deploy/install.sh --mode lite
```

`--ocr-cli` 让完整模式也直接调 tesseract 子进程识别截图（不再走 Pillow 多预处理），
实测快 10 倍、置信度持平（90.5 vs 90.0），代价是极小字/低清图的识别精度略降。

---

## 二、装（3 条命令）

```bash
# 1. 传包
scp keyword-radar.zip user@your-server:/tmp/

# 2. 解压
ssh user@your-server 'cd /tmp && unzip -q keyword-radar.zip && cd keyword-radar'

# 3. 安装（自动建 venv、装依赖、写 systemd、开端口、生成访问口令）
ssh user@your-server 'cd /tmp/keyword-radar && sudo bash deploy/install.sh'
```

装完会打印：

```
局域网访问：http://192.168.x.x:8848/
访问口令：用户 radar / 密码 <随机生成>
```

常用参数：

```bash
sudo bash deploy/install.sh --mode lite      # 强制轻量
sudo bash deploy/install.sh --no-ocr         # 不装 tesseract（省磁盘与瞬时内存）
sudo bash deploy/install.sh --no-auth        # 不启用口令（仅限纯内网隔离网络）
sudo bash deploy/install.sh --auth-pass '我的密码'
sudo bash deploy/install.sh --port 9000
sudo bash deploy/install.sh --upgrade        # 覆盖新代码并重启（数据不动）
sudo bash deploy/install.sh --uninstall      # 卸载（数据保留）
```

安装位置：

| 用途 | 路径 |
| --- | --- |
| 程序 | /opt/keyword-radar |
| 数据（SQLite、上传截图） | /var/lib/keyword-radar |
| 配置（含访问口令） | /etc/keyword-radar/keyword-radar.env |
| 日志 | journalctl -u keyword-radar |

---

## 三、局域网访问

- 服务监听 `0.0.0.0:8848`，同网段设备直接开 `http://<服务器IP>:8848/`
- ufw 放行：`sudo ufw allow from 192.168.0.0/16 to any port 8848 proto tcp`
  （不建议对 0.0.0.0/0 开放，应用本身没有登录页，只有一层 Basic 口令）

---

## 四、公网访问：Cloudflare Tunnel（推荐）

隧道是**出站**连接，不用在你的服务器上开任何入站端口，也不暴露源站 IP。

```bash
# 安装 cloudflared 并接入（token 从 Cloudflare 控制台 Zero Trust → Tunnels 复制）
sudo bash deploy/cloudflared/setup.sh --token <TOKEN> --hostname radar.example.com
```

然后在控制台把 Public Hostname 指到 `http://127.0.0.1:8848`。

细节见 `deploy/cloudflared/README.md`，配置文件方式示例见 `deploy/cloudflared/config.yml.example`。

**更安全的做法**：在 Zero Trust 里给这条 hostname 加一条 Access 策略（邮箱验证码 / SSO），
这样连应用口令都不用输。两层可以叠加。

### 不想用 Cloudflare：nginx 反代

```bash
sudo cp deploy/nginx/keyword-radar.conf.example /etc/nginx/sites-available/keyword-radar
sudo ln -s /etc/nginx/sites-available/keyword-radar /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d radar.example.com
```

---

## 五、访问口令

公网暴露时必须有一层防护。安装脚本默认开启：

- 浏览器访问 → 弹 Basic 认证框（用户名 radar，密码安装时随机生成并打印）
- 命令行调用 → `curl -u radar:<密码>` 或 `curl -H "X-Auth-Token: <KR_AUTH_TOKEN>"`
- 改口令：编辑 `/etc/keyword-radar/keyword-radar.env` 后 `systemctl restart keyword-radar`
- 彻底关闭：删掉 env 里的 `KR_AUTH_USER` / `KR_AUTH_PASS` 两行再重启

> 注意：应用**没有多用户体系**，口令是"谁能进平台"的单道门，不是账号系统。

---

## 六、升级

把新版本包传上去：

```bash
ssh user@your-server 'cd /tmp && rm -rf keyword-radar && unzip -q keyword-radar.zip && cd keyword-radar && sudo bash deploy/install.sh --upgrade'
```

`--upgrade` 只覆盖代码与依赖，**不动** `/var/lib/keyword-radar` 里的数据。

---

## 七、备份

要备份的只有两样：SQLite 数据库和上传的截图。

```bash
sudo tar czf kr-backup-$(date +%F).tar.gz -C /var/lib keyword-radar
# 恢复
sudo systemctl stop keyword-radar
sudo rm -rf /var/lib/keyword-radar && sudo tar xzf kr-backup-2026-12-09.tar.gz -C /var/lib
sudo systemctl start keyword-radar
```

---

## 八、资源自检

```bash
systemctl status keyword-radar        # 运行状态
journalctl -u keyword-radar -f        # 实时日志
systemctl show keyword-radar -p MemoryCurrent -p MemoryPeak   # 当前/峰值内存
free -h                               # 整机内存
ps -o pid,rss,args -C python3         # 本进程占用
```

服务已设 `MemoryMax=400M`（含 tesseract 子进程的 cgroup 上限），超了会被 systemd 杀掉重启，
不会把整机内存吃光。嫌紧可以调小到 `MemoryMax=300M`。

---

## 九、让这台机器能推代码到 GitHub（SSH 部署密钥）

私钥只留在这台机器上，不会出现在 URL、命令行或日志里。

```bash
# 1) 生成密钥对 + 写好 ssh 别名 + 打印公钥（按提示把公钥贴到 GitHub）
bash deploy/github-setup.sh

# 2) 自检：公钥贴好、且勾了 "Allow write access" 才会通过
bash deploy/github-push.sh --check

# 3) 推送某个本地仓库
bash deploy/github-push.sh --repo 你的账号/你的仓库 --dir /path/to/repo
bash deploy/github-push.sh --repo 你的账号/你的仓库 --dir /path/to/repo --dry-run   # 只试推
```

贴公钥的位置：目标仓库 → **Settings → Deploy keys → Add deploy key**，Title 随便填，
Key 粘贴脚本打印的那一整行；要能推送就勾上 **Allow write access**。

要点：

- 部署密钥**只对添加它的那个仓库有效**；要推多个仓库，就在每个仓库各加一次同一把公钥。
- 部署密钥不随账号删除而失效、没有过期机制 —— 不用了请到仓库 Settings 里删掉。
- 建仓 / 管仓（列仓库、开 PR）是账号级操作，部署密钥做不到；那需要 fine-grained PAT 或 `gh auth login`。
- 最终上线的本地服务器才是长期放凭据的地方，instabox 上的密钥随时可删。

### 把这台机器上的代码整体推上去

```bash
# 先看看会带哪些文件、哪些被排除了
bash deploy/github-upload.sh --repo 你的账号/你的仓库 --dry-run

# 提交并推送（首次会自动 git init、写 .gitignore、提交）
bash deploy/github-upload.sh --repo 你的账号/你的仓库 --message "这次改了什么"

# 只提交不推 / 换个分支 / 换远端
bash deploy/github-upload.sh --repo 你的账号/你的仓库 --no-push
bash deploy/github-upload.sh --repo 你的账号/你的仓库 --branch main
```

自动排除（写进 `.gitignore`）：`data/`、`*.sqlite3`、`.venv/`、`.venv-lite/`、`__pycache__/`、
`*.log`、`.kr-env`、`*.pub`、`*.pem`、`docs/`、`tests/fixtures/batch/`
—— 运行数据、上传的截图、日志和密钥都不会进仓库。

### 一键收回主机上的 GitHub 凭据

```bash
bash deploy/github-unlock.sh
```

会删掉部署密钥、移除 ssh 别名、退出 gh 登录、清掉 `~/.git-credentials` 和 remote URL 里可能残留的 token。
还需要你去 GitHub 仓库 Settings → Deploy keys 删掉对应条目。

---

## 十、常见问题

**打不开页面？** `systemctl status keyword-radar` 看是否 running；再看
`journalctl -u keyword-radar -n 50`；最后确认防火墙 `ufw status`。

**反复重启？** 多半是内存超限或端口被占：
```bash
sudo systemctl show keyword-radar -p MemoryPeak
sudo ss -ltnp | grep 8848
```

**截图识别不了？** 确认 tesseract 在：`tesseract --version`、`tesseract --list-langs`（要含 chi_sim）。
没有就 `sudo apt install tesseract-ocr tesseract-ocr-chi-sim`，或重装时加 `--no-ocr` 关闭该功能。

**反代后一直转圈？** 事件调查要 40~60 秒，把 `proxy_read_timeout` 调到 180s（示例配置已改好）。

**想要更准的中文关键词？** `sudo bash deploy/install.sh --mode full --upgrade`（需要 ~92 MB 磁盘和更多内存）。

**怎么确认部署成功？** `curl -u radar:<密码> http://127.0.0.1:8848/api/health` 返回 `{"ok": true, ...}` 即正常。

# Cloudflare Tunnel 接法（关键词雷达）

## 前提

- 一个 Cloudflare 账号，域名已托管在 Cloudflare
- Zero Trust（Tunnels）在免费额度内可用

## A. Token 方式（推荐，1 分钟）

1. 控制台 → **Zero Trust** → **Networks** → **Tunnels** → **Create a tunnel**
2. 名字填 `keyword-radar`，平台选 **Debian / Ubuntu**，会显示一条带 token 的命令
3. 在服务器上执行（token 用控制台给的那一串）：

   ```bash
   sudo bash deploy/cloudflared/setup.sh --token <TOKEN>
   ```

   这一步会：下载 cloudflared → `cloudflared service install <TOKEN>` → 注册成 systemd 服务并启动。

4. 回到控制台 → 你的隧道 → **Public Hostnames** → **Add a public hostname**：

   | 字段 | 值 |
   | --- | --- |
   | Subdomain | radar |
   | Domain | 你的域名 |
   | Type | HTTP |
   | URL | 127.0.0.1:8848 |

5. 访问 `https://radar.你的域名`，输入 install.sh 打印的口令。

## B. 配置文件方式（要管多条域名时）

```bash
cloudflared tunnel login                      # 浏览器授权
cloudflared tunnel create keyword-radar
cloudflared tunnel route dns keyword-radar radar.example.com

sudo mkdir -p /etc/cloudflared
cp ~/.cloudflared/<TUNNEL_ID>.json /etc/cloudflared/
sudo chmod 600 /etc/cloudflared/<TUNNEL_ID>.json
sudo cp deploy/cloudflared/config.yml.example /etc/cloudflared/config.yml
sudo nano /etc/cloudflared/config.yml         # 填 TUNNEL_ID 与 hostname

sudo systemctl enable --now cloudflared
```

## 安全建议

- **优先用 Zero Trust Access 策略**（邮箱验证码 / Google / GitHub SSO）代替应用口令；
  两者可叠加：Access 在外层，应用口令在内层。
- 隧道不需要开放入站端口，源站 IP 也不会暴露。
- 应用本身只有一道单用户口令，不是多账号体系，别把口令发到群里。

## 排错

```bash
systemctl status cloudflared
journalctl -u cloudflared -n 50
cloudflared tunnel ingress validate
curl -I http://127.0.0.1:8848/api/health     # 确认源站本身活着
```

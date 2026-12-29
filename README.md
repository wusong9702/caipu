# 八方食单 · 家庭菜谱工作台

可自托管的家庭菜谱系统：按八大菜系、食材、餐次找菜，录入冰箱库存做食材匹配，安排三餐，记录每次下厨的点赞/点踩与菜谱改良。后端使用 Python 标准库 + SQLite，无第三方运行时依赖，单容器即可运行。

内置 **85 道菜谱**（鲁 21、粤 14、川 10、苏 8、闽 8、浙 8、湘 8、徽 8）、**108 种食材**与 **8 条示例库存**，每道菜都有明确用量与可照做的步骤。

## 功能一览

- **菜谱检索**：菜系标签、分类、难度、关键词（菜名/食材/场景）、耗时排序、食材匹配排序
- **看做法**：分组食材清单、1 / 1.5 / 2 倍用量缩放、步骤、成败关键、打印视图
- **食材素材库**：常见形态、保存建议、常备标记；支持自定义食材（默认私有，可选公开）
- **我的冰箱**：按现有食材计算每道菜的匹配数量与百分比，自定义食材别名归一
- **三餐计划**：按日期与餐次（早餐/午餐/晚餐/加餐）安排菜谱与人数
- **收藏**：按账号独立保存
- **下厨反馈**：每次做完可点赞或点踩，可留言；无留言的点赞/点踩计入公开统计，留言默认仅自己可见
- **菜谱改良**：记录改良标题、食材调整、步骤/火候调整、口感结果，默认仅自己可见
- **自定义菜谱**：录入自家菜谱，默认私有，可选公开给同实例其他用户
- **数据备份**：登录后可导出当前账号可见的数据为 JSON；完整备份直接复制 `./data` 目录

## 快速开始

```bash
git clone https://github.com/<your-username>/bafang-caipu.git
cd bafang-caipu
cp .env.example .env
# 编辑 .env，把 ADMIN_PASSWORD 改成自己的强密码（至少 8 位；留空则自动生成随机密码）
docker compose up -d --build
```

浏览器打开 <http://服务器IP:8573>，使用配置的管理员账号（默认 `admin`）登录。首次登录会强制要求修改初始密码。

也可以不使用 Compose 直接运行：

```bash
cd app
ADMIN_PASSWORD='your-strong-password' DATA_DIR=./data python3 server.py
```

不设置 `ADMIN_PASSWORD` 直接运行 Python 时，会自动生成随机初始密码并打印到启动日志，该密码只显示一次；首次登录后仍会强制改密。使用 `compose.yaml` 时 `.env` 中的 `ADMIN_PASSWORD` 为必填，未设置会拒绝启动。

### 单文件直接部署（极空间 / 无需 build / `.env` 可选）

仓库根目录另提供 `docker-compose.yml`，**无需构建镜像、`.env` 可选**，把仓库下载后直接粘贴部署即可：

- 极空间 Docker → Compose → 新增项目 →「查询路径」选本仓库目录 → 粘贴 `docker-compose.yml`
- 其他 Docker 主机：`docker compose -f docker-compose.yml up -d`

该文件使用官方 `python:3.13-alpine` 镜像并只读挂载 `./app`，数据写入 `./data`。`ADMIN_PASSWORD` 默认留空，容器首次启动会生成随机强密码并输出到日志：

```bash
docker logs bafang-caipu | grep 首次初始密码
```

用它以 `admin` 登录后立即改密；如需固定初始密码，在同目录 `.env` 中设置 `ADMIN_PASSWORD`（至少 8 位），compose 会自动读取。`.env` 已被 `.gitignore` 排除，**不要把它提交到公开仓库**。

> 两个 Compose 文件的分工：`compose.yaml` 用 `Dockerfile` 构建自包含镜像（推荐标准部署）；`docker-compose.yml` 免构建、粘贴即用（适合 NAS Compose 面板）。

## 配置说明

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `ADMIN_PASSWORD` | 无 | `compose.yaml` 必填（至少 8 位）；`docker-compose.yml` 可选，留空自动生成随机密码，优先从 `.env` 读取 |
| `ADMIN_USER` | `admin` | 管理员用户名 |
| `PORT` | `8573` | 监听端口 |
| `HOST` | `0.0.0.0` | 监听地址 |
| `DATA_DIR` | `/data`（容器内） | SQLite 数据库目录，数据库文件为 `bafang-caipu.db` |
| `TZ` | `Asia/Shanghai` | 时区 |
| `SECURE_COOKIE` | `false` | 仅在全程 HTTPS（含反向代理）访问时设为 `true` |
| `TRUST_PROXY` | `false` | 仅在受信任的反代之后设为 `true`，此时从 `X-Forwarded-For` 取客户端 IP 用于登录限流 |

## 部署与安全建议

- **不要直接把 8573 暴露到公网**。家庭使用建议放在内网，外网访问通过反向代理 + HTTPS。
- 启用 HTTPS 后设置 `SECURE_COOKIE=true`；若经反向代理访问并希望按真实客户端 IP 限流，再设置 `TRUST_PROXY=true`（仅当代理会覆盖而非透传 `X-Forwarded-For` 时开启，避免被伪造头绕过）。
- 登录接口具备频率限制：15 分钟窗口内，同一 IP+账号失败 5 次或同一 IP 累计失败 20 次，即锁定 15 分钟并返回 `429` 与 `Retry-After`。
- 会话使用 `HttpOnly` + `SameSite=Lax` Cookie，写操作校验 CSRF Token；密码使用 PBKDF2-HMAC-SHA256（200000 次迭代）加盐存储。
- 数据隔离：收藏、三餐、冰箱库存严格按 `user_id` 隔离；自定义菜谱、食材、评价备注与改良默认私有；`/api/bootstrap` 与 `/api/export` 只返回当前用户可见内容，不会泄露其他用户的私有数据。
- 首次启动会自动导入 85 道公共菜谱、108 种公共食材，并为首个管理员创建 8 条示例库存；清空 `data` 目录会重新导入。

### 反向代理示例（Nginx）

```nginx
server {
    listen 443 ssl;
    server_name recipes.example.com;

    location / {
        proxy_pass http://127.0.0.1:8573;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

对应 `.env` 中设置 `SECURE_COOKIE=true` 与 `TRUST_PROXY=true`。

## 备份与升级

- **完整备份**：停止容器后复制整个 `./data` 目录（包含 `bafang-caipu.db` 及 WAL 文件）；只复制 `.db` 单文件可能丢失最近写入。
- **用户数据导出**：页面右上角「备份」或 `GET /api/export`，导出当前账号可见数据的 JSON 文件。
- **升级**：备份 `./data` → 拉取/更新代码 → `docker compose up -d --build`。启动时自动执行数据库迁移，不删除已有数据。

## 目录结构

```text
bafang-caipu/
├── Dockerfile
├── compose.yaml          # 标准构建版（Dockerfile 自包含镜像）
├── docker-compose.yml    # 直接部署版（免 build / 免 .env，粘贴即用）
├── .env.example
├── .dockerignore
├── .gitignore
├── LICENSE
├── README.md
├── app/
│   ├── server.py          # HTTP 服务、SQLite 初始化与迁移、全部 API
│   ├── static/            # 前端页面、样式与脚本
│   └── seed/              # 菜谱、食材与示例库存 JSON
└── tests/
    └── test_app.py        # 自动化接口与权限隔离测试
```

## 主要接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/bootstrap` | 当前用户可见的菜谱、食材、库存、收藏、三餐、评价与改良 |
| GET | `/api/export` | 导出当前账号可见数据（需登录） |
| POST | `/api/login` / `/api/logout` / `/api/change-password` | 登录、退出、改密 |
| POST | `/api/favorites` | 收藏/取消收藏 |
| POST | `/api/mealplan` | 添加三餐计划 |
| POST | `/api/pantry` | 添加冰箱库存 |
| POST | `/api/feedback` | 记录点赞/点踩与留言 |
| POST | `/api/improvements` | 记录菜谱改良 |
| POST | `/api/recipes` / `/api/materials` | 新增自定义菜谱/食材 |
| DELETE | `/api/{favorites,mealplan,pantry,feedback,improvements}/<id>` | 删除对应记录 |

写操作需要登录并携带 `X-CSRF-Token`；首次登录改密前写操作会被拒绝。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

测试使用临时目录作为 `DATA_DIR`，不会污染真实数据库。

## 许可与数据说明

- **代码**：MIT License，详见 [LICENSE](LICENSE)。
- **内置菜谱与食材数据**：85 道菜谱标注为「传统配方家庭化整理」，用量与步骤为本项目重新编写的家常版本，不含第三方图片或摘录文章；传统菜名与通用烹饪方法不受版权限制。若在此基础上引用具体书籍、网站或作者的原创表述，请自行确认授权并注明出处。代码许可证不自动覆盖第三方内容。

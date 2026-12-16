# 康音留痕 | Kangyin Follow-up Quality Control Platform

[中文](#中文) · [English](#english) · [本地试用 / Quick start](#quick-start)

康音留痕（Kangyin FQC）帮助社区医护人员记录随访，并让质控人员按患者查找录音、复核转录和跟踪任务完成情况。

Kangyin FQC helps community care teams record follow-up visits. Reviewers can find a recording by patient, check the transcript against the audio, and track completion across care sites.

## 中文

### 一次随访，多名患者

一次随访如果有三位患者参加，医生只需要录音一次。归档后，系统完成三项患者任务，保存一份录音，提交一次转录。质控人员用任一患者的姓名或编号都能找到这条记录。CSV 按录音导出一行，姓名与编号按勾选顺序一一对应。所有参与者共用同一份转录全文，系统不区分说话人。

| 工作场景 | 操作与结果 |
| --- | --- |
| 患者随访 | 选择服务站和医生，在同一活动中搜索并勾选一名或多名患者，核对名单并确认所有人同意录音。 |
| 团体活动 | 在“我们一起玩儿”中选择第 1～5 次活动。同一序号可录多场，每场独立归档，不登记患者名单。 |
| 中断恢复 | 录音片段先缓存在浏览器，再逐片上传。网络恢复后继续同步。使用原设备、原浏览器和同一医生身份恢复草稿。 |
| 质控复核 | 按院区、医生、活动或任务状态筛选，查看完整名单、回放录音、核对转录版本并导出 CSV。 |

每位医生同时只能保留一条未完成的草稿。每次录音最长两小时。关闭页面可能丢失最后几秒，清除浏览器数据会删除未上传的片段。结束时请等待同步完成并确认归档。

> **访问控制**　当前医护端通过选择医生进入工作台，没有独立的医生身份验证。使用真实资料前，请在页面和 API 前配置身份验证与访问限制，并落实录音授权、数据保留和备份措施。匿名隧道只适合虚构数据演示。

## English

### One recording for a shared visit

When three patients attend a visit together, the clinician records the conversation once. Archiving completes three patient tasks and queues one recording for transcription. Reviewers can search for any participant by name or ID. The CSV contains one row per recording, with names and IDs in selection order. All participants share the full transcript. The system does not identify individual speakers.

| Workflow | What happens |
| --- | --- |
| Patient follow-up | Select a site and clinician, choose one or more patients from the same event, review the roster, and confirm that everyone has consented. |
| Group activity | Choose a round from 1 to 5. Each session has its own recording without a patient roster. A round can have multiple sessions. |
| Interrupted recording | The browser buffers chunks locally and resumes uploads when connectivity returns. Reopen the draft with the same device, browser profile, and clinician. |
| Quality review | Filter by site, clinician, event, or task status. Review the full roster, play the audio, compare transcript versions, and export CSV. |

Each clinician can have one open draft. Sessions can last up to two hours. Closing the page may lose the last few seconds, and clearing site data removes unsent audio. Wait for synchronization and archive confirmation before leaving.

> **Access control**　Selecting a clinician opens the staff workspace without individual authentication. Protect both the UI and API with authenticated access before using real records. Establish consent, retention, and backup procedures. Use anonymous tunnels only with fictional data.

## Quick start

### 1. 配置环境 / Configure the environment

安装 Docker 和 Docker Compose v2。以下命令适用于新建的本地演示环境。

Install Docker and Docker Compose v2. Run these commands in a fresh local demo environment.

```sh
git clone https://github.com/AAAGUAI31/Kangyin-Follow-up-Quality-Control-Platform.git
cd Kangyin-Follow-up-Quality-Control-Platform
cp .env.example .env
```

Windows PowerShell 用户可将最后一行换为 `Copy-Item .env.example .env`。

In Windows PowerShell, replace the last line with `Copy-Item .env.example .env`.

编辑 `.env`，替换所有示例密码。`POSTGRES_PASSWORD` 须与 `DATABASE_URL` 中的密码一致。为 `SECRET_KEY` 设置至少 32 个字符的随机值。保留 `HTTP_BIND=127.0.0.1` 和 `ASR_BACKEND=mock` 即可在本机试用。

Edit `.env` and replace all example passwords. Match `POSTGRES_PASSWORD` to the password in `DATABASE_URL`. Set `SECRET_KEY` to a random value of at least 32 characters. Keep `HTTP_BIND=127.0.0.1` and `ASR_BACKEND=mock` for local testing.

### 2. 启动演示 / Start the demo

```sh
docker compose --env-file .env -f infrastructure/compose.yaml up --build -d --wait
docker compose --env-file .env -f infrastructure/compose.yaml exec -T api python /scripts/seed_demo.py
docker compose --env-file .env -f infrastructure/compose.yaml exec -T api python /scripts/seed_preview.py
```

仅在空白演示库中按顺序执行。第一个脚本在没有活动时创建管理员和虚构任务，第二个脚本添加三个演示社区。已有数据的实例请跳过这两个脚本。

Run the seed scripts in this order only on an empty demo database. The first creates the admin account and fictional tasks if no event exists. The second adds three preview communities. Skip both on existing deployments.

| 入口 / Entry | 使用方法 / How to use |
| --- | --- |
| [医护端 / Staff](http://localhost:8080/staff/) | 选择演示社区和医生，授予麦克风权限。 / Select a demo site and clinician, then allow microphone access. |
| [管理端 / Admin](http://localhost:8080/admin/) | 演示账号 / Demo username `aaaguai` · 密码取自 / Password from `ADMIN_PASSWORD` |
| [健康检查 / Health](http://localhost:8080/api/v1/health) | 预期返回 / Expected response `{"status":"ok"}` |

浏览器录音需要 `localhost` 或 HTTPS。界面目前使用中文。

Microphone access requires `localhost` or HTTPS. The current user interface is in Chinese.

### 3. 转录与验证 / Transcription and tests

| `ASR_BACKEND` | 配置 / Configuration |
| --- | --- |
| `mock` | 返回固定演示文本，适合验证流程。 / Returns a fixed sample transcript for workflow tests. |
| `server` | 设置 `ASR_SERVER_URL` 和 `ASR_MODEL`，连接已有的 FunASR HTTP 服务。 / Point these variables at a compatible FunASR HTTP service and model. |
| `funasr` | 使用 `infrastructure/compose.cpu.yaml` 或 `infrastructure/compose.gpu.yaml` 覆盖配置。 / Add the CPU or GPU Compose override to run inference in the worker. |

```sh
docker compose --env-file .env -f infrastructure/compose.yaml exec -T -e DATABASE_URL=sqlite:// api python -m unittest discover -s tests -v
```

测试使用内存数据库和模拟转录，覆盖多人归档、重复提交、权限冲突、历史迁移与导出。

The tests use an in-memory database and mock transcription to check shared visits, duplicate submissions, permissions, migrations, and export.

## 项目结构 / Repository layout

| 路径 / Path | 职责 / Purpose |
| --- | --- |
| [frontend/staff](frontend/staff/) · [frontend/admin](frontend/admin/) | 医护录音与管理复核 / Staff recording and admin review |
| [backend/app](backend/app/) | FastAPI、SQLAlchemy、PostgreSQL 任务队列 / API, data access, and transcription queue |
| [backend/alembic](backend/alembic/) | 数据库迁移 / Database migrations |
| [infrastructure](infrastructure/) | Docker Compose、Nginx 与备份脚本 / Deployment, reverse proxy, and backups |
| [scripts](scripts/) | 演示数据、导入与验收 / Demo data, imports, and verification |

API 启动时自动运行 Alembic 迁移。自 `0005` 起，`followup_record_tasks` 是录音与患者任务关联的唯一来源。升级前请备份 PostgreSQL 和录音目录，单独保管 `.env`。

The API applies Alembic migrations on startup. Since `0005`, `followup_record_tasks` is the sole link between recordings and patient tasks. Back up PostgreSQL and the audio directory before upgrading. Store `.env` separately.

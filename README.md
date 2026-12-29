# 康音留痕 | Kangyin Follow-up Quality Control Platform

[中文](#中文) · [English](#english) · [本地试用 / Quick start](#quick-start)

康音留痕（Kangyin FQC）帮助社区医护人员记录随访，并让质控人员按患者查找录音、复核转录和跟踪任务完成情况。

Kangyin FQC helps community care teams record follow-up visits. Reviewers can find a recording by patient, check the transcript against the audio, and track completion across care sites.

## 中文

### 六次随访达标

患者编号在全项目唯一，导入时按文本保留前导零。同一患者跨医生、站点和活动累计六次后达标。可用同一编号、不同站点或医生的多行 CSV 进行分配。姓名或已知性别发生冲突时，请先核对资料。

- 仅计已上传并归档的患者录音。每位患者在同一录音中只计一次。转录失败仍计入，草稿、放弃记录和团体活动不计。
- 看板按患者去重，达标率为达标人数除以纳入人数。人次完成率为累计有效人次（每人最多六次）除以计划人次（人数 × 6）。筛选改变患者范围，个人进度仍取全局历史。
- 站点和医生可共同管理患者。实际人次按录音站点和录音医生统计，多人录音的时长只计一次。医护端共享进度，其他医生的录音和转录不随进度共享。
- 管理员点击次数分布查看患者，再点击日期查看录音。可分别导出患者进度、医生工作量和录音档案。用电子表格打开 CSV 时请将患者编号列指定为文本。

### 一次随访，多名患者

一次随访如果有三位患者参加，医生只需要录音一次。归档后，三位患者各增加一次随访，保存一份录音，提交一次转录。质控人员用任一患者的姓名或编号都能找到这条记录。CSV 按录音导出一行，姓名与编号按勾选顺序一一对应。所有参与者共用同一份转录全文，系统不区分说话人。

| 工作场景 | 操作与结果 |
| --- | --- |
| 患者随访 | 选择服务站和医生，在同一活动中搜索并勾选1 至 3 名患者，核对名单并确认所有人同意录音。 |
| 团体活动 | 在“我们一起玩儿”中选择第 1～5 次活动。同一序号可录多场，每场独立归档，不登记患者名单。 |
| 中断恢复 | 录音片段先缓存在浏览器，再逐片上传。网络恢复后继续同步。使用原设备、原浏览器和同一医生身份恢复草稿。 |
| 质控复核 | 按院区、医生、活动或任务状态筛选，查看完整名单、回放录音、核对转录版本并导出 CSV。 |

可直接录音，也可从手机或电脑选择已有音频（如 MP3、M4A、WAV），单个文件上限 512 MB、2 小时。上传后确认归档即可自动排队转录。

每位医生同时只能保留一条未完成的草稿。每次录音最长两小时。关闭页面可能丢失最后几秒，清除浏览器数据会删除未上传的片段。结束时请等待同步完成并确认归档。

> **访问控制**　当前医护端通过选择医生进入工作台，没有独立的医生身份验证。使用真实资料前，请在页面和 API 前配置身份验证与访问限制，并落实录音授权、数据保留和备份措施。匿名隧道只适合虚构数据演示。

## English

### Six visits per patient

Patient codes are project-wide text identifiers. Keep leading zeros when importing or opening CSV files. Repeat a code on separate assignment rows for different sites or clinicians. Resolve any conflicting names or known sex values before importing.

- Each uploaded, archived patient recording counts once per participant across all sites, clinicians and events, even if transcription fails. Drafts, abandoned sessions and group activities do not count.
- Filters select patients without resetting their progress. The attainment rate measures the share of unique patients with six visits. Visit completion divides credited visits (up to six per patient) by six times the patient count.
- Workload follows the actual site and recording clinician. Shared audio counts once for duration. Sharing progress does not grant access to another clinician’s recordings or transcripts.
- In the dashboard, select a visit count to see the patient matrix and a date to open a recording. Export patient progress, clinician workload or recordings separately.

### One recording for a shared visit

When three patients attend a visit together, the clinician records the conversation once. Archiving adds one visit to each patient’s history and queues one recording for transcription. Reviewers can search for any participant by name or ID. The CSV contains one row per recording, with names and IDs in selection order. All participants share the full transcript. The system does not identify individual speakers.

| Workflow | What happens |
| --- | --- |
| Patient follow-up | Select a site and clinician, choose one to three patients from the same event, review the roster, and confirm that everyone has consented. |
| Group activity | Choose a round from 1 to 5. Each session has its own recording without a patient roster. A round can have multiple sessions. |
| Interrupted recording | The browser buffers chunks locally and resumes uploads when connectivity returns. Reopen the draft with the same device, browser profile, and clinician. |
| Quality review | Filter by site, clinician, event, or task status. Review the full roster, play the audio, compare transcript versions, and export CSV. |

Record live or select an audio file such as MP3, M4A or WAV from a phone or computer. Each file can be up to 512 MB and two hours long. Confirm archival to queue transcription.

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


### 升级到 0006 / Upgrading to 0006

升级前停写并在隔离库恢复最新备份，核对同号冲突、患者人数、录音关联和随访次数分布。迁移将同号患者合并为全局档案，保留站点和医生关系。回退需恢复升级前的数据库备份和对应版本代码。请勿直接对生产库运行测试。

Pause writes and rehearse the migration on an isolated copy of the latest backup. Check identity conflicts, unique patients, recording links and visit counts. Revision 0006 merges matching patient codes and retains site and clinician assignments. Rollback requires restoring the pre-upgrade database and matching application version.

Run the dashboard and CSV tests with Node.js from the repository root. 看板与导出测试可在项目根目录运行。

```sh
node --test scripts/test_visit_stats.js
```

# **社区随访录音与转录系统｜完整架构实施方案 v1.0**

Local-first

Docker

FastAPI

FunASR

**实施目标：先在你的个人电脑上完成全部业务闭环，再把同一套系统部署到学校或机构办公室的 RTX 4090 主机，最后通过现有 Cloudflare Tunnel 提供外部访问。**

这版只做**随访任务管理、录音上传、音频归档、自动转录、后台查询与导出**。AI 质量分析留到第二阶段。

## **1. 项目规模和架构决策**

活动轮次

# **30+**

每轮随访

# **600**

累计记录

# **18,000+**

假设每段录音 15 分钟、32 kbps 压缩音频，总量约 65 GB；实际还需考虑备份、临时文件和更高码率。这个规模不需要 Kubernetes、分布式数据库或云 GPU。

### **最终采用的技术组合**

| 模块       | 技术                       | 第一阶段安排                     |
| ---------- | -------------------------- | -------------------------------- |
| 医护端     | 现有 HTML / JS             | 修改，对接后端                   |
| 管理端     | 现有 HTML / JS             | 修改，增加转录详情               |
| API 服务   | FastAPI                    | Docker                           |
| 数据库     | PostgreSQL                 | Docker + 持久化                  |
| 数据库迁移 | SQLAlchemy + Alembic       | 从第一天启用                     |
| 音频存储   | 本地文件系统               | 封装可替换接口                   |
| 上传       | HTTPS + HTTP 文件上传      | 单文件上传、可重试               |
| 任务队列   | PostgreSQL                 | 暂不引入 Redis                   |
| ASR        | FunASR                     | 本地 CPU 调试，4090 GPU 正式运行 |
| 网关       | Nginx                      | 本地与正式共用                   |
| 外网访问   | Cloudflare Tunnel          | 服务器阶段接入                   |
| 备份       | PostgreSQL 备份 + 音频副本 | 真实数据试点前完成               |

核心原则是：**同一份代码、同一套数据库模型、同一套 API，通过环境配置从开发机迁移到服务器。**

## **2. 系统总体架构**

Cloudflare Tunnel 在服务器阶段接到 Nginx 前面，数据库和转录服务只在内部容器网络中通信。

### **个人电脑和 4090 主机的区别**

| 项目       | 个人电脑开发       | 4090 服务器         |
| ---------- | ------------------ | ------------------- |
| 网页       | `localhost`        | HTTPS 正式域名      |
| PostgreSQL | Docker             | Docker              |
| 录音       | 本地开发目录       | 持久化数据目录      |
| ASR        | Mock / CPU         | GPU                 |
| Worker     | 1 个               | 先 1 个，测试后调整 |
| Tunnel     | 不需要             | 使用现有 Tunnel     |
| 数据       | 虚构患者与测试音频 | 授权的真实数据      |
| 备份       | 可恢复的开发数据   | 自动备份及恢复测试  |

重要的是，不需要在开发机上模拟完整 GPU 环境。你可以先用 Mock ASR 跑通 API 和任务状态，再用 CPU 对少量录音进行真正转录，最后在 4090 上验证 GPU 环境。

## **3. 项目代码目录**

建议采用一个 Git 仓库，前后端和部署配置放在一起。

```
community-followup/
├── frontend/
│   ├── staff/
│   │   ├── index.html
│   │   ├── app.js
│   │   ├── api.js
│   │   └── recorder.js
│   └── admin/
│       ├── index.html
│       ├── app.js
│       └── api.js
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── security.py
│   │   │   └── database.py
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── api/
│   │   │   ├── auth.py
│   │   │   ├── events.py
│   │   │   ├── patients.py
│   │   │   ├── tasks.py
│   │   │   ├── followups.py
│   │   │   └── dashboard.py
│   │   ├── services/
│   │   │   ├── storage.py
│   │   │   └── transcription.py
│   │   ├── workers/
│   │   │   └── asr_worker.py
│   │   └── repositories/
│   ├── alembic/
│   ├── tests/
│   ├── requirements.txt
│   └── Dockerfile
│
├── infrastructure/
│   ├── nginx.conf
│   ├── compose.yaml
│   ├── compose.dev.yaml
│   ├── compose.gpu.yaml
│   └── backup/
│
├── scripts/
│   ├── seed_demo.py
│   ├── verify_storage.py
│   └── test_upload.py
│
├── .env.example
├── .gitignore
└── README.md
```

`frontend/staff/` 和 `frontend/admin/` 直接基于你上传的两份 HTML 改造，不需要重写 React 或 Next.js。

你现有原型中的 `MediaRecorder`、暂停/恢复、录音预览和三级选择逻辑都可以保留。需要替换的主要是 `localStorage` 中的业务数据，以及 `IndexedDB` 作为最终录音归档的做法；IndexedDB 以后只承担临时缓存和失败恢复。

## **4. 数据库：第一版需要的 8 张表**

建议用 UUID 作为主键。因为同一个患者会参加多轮活动，必须分清楚“患者”“随访任务”和“实际录音”。

| 表名                 | 关键字段                                                     | 用途         |
| -------------------- | ------------------------------------------------------------ | ------------ |
| `communities`        | `id, name, code`                                             | 社区档案     |
| `users`              | `id, community_id, role, password_hash`                      | 医护和管理员 |
| `patients` | `id, patient_code, name` | 全项目唯一编号，累计六次归档随访达标 |
| `patient_communities` | `patient_id, community_id` | 患者与服务站的多对多关联 |
| `events`             | `id, name, starts_at, ends_at`                               | 30 多轮活动  |
| `followup_tasks` | `id, event_id, patient_id, community_id, is_shared` | 分站点、活动的随访任务 |
| `task_doctors` | `task_id, user_id` | 指定医生，站内共享任务按站点授权 |
| `followup_records`   | `id, kind, staff_id, audio_key, upload_status, duration_seconds` | 每次录音一条记录 |
| `followup_record_tasks` | `record_id, task_id, sort_order` | 录音与患者任务的唯一关联来源。患者随访按选择顺序关联一至多个任务，团体活动无关联行 |
| `transcription_jobs` | `id, record_id, status, attempts, lease_until`               | 转录队列     |
| `transcripts`        | `id, record_id, full_text, segments, model_version`          | 转录结果     |

其中有三个关键关系：

- 一位患者可以关联多条不同活动的随访任务。
- 一条任务可以有多次录音尝试，但必须能明确认定哪次提交有效。
- 一条录音可以重新转录，因此最好支持转录版本，而不是覆盖唯一的原始文本。

**数据库约束也要一起建立：** 每个社区内患者业务编号唯一；每条录音有唯一 ID；转录 Worker 同一时刻不能重复领取同一个任务；必要的外键必须有效。

另外要增加两个经常被忽略的字段：`consent_recorded_at` 和 `created_by`，分别保留录音授权确认和操作者信息。正式环境还应有访问日志表或独立审计日志。

### **音频和文本保存方式**

**PostgreSQL 记录**

```
{
  "record_id": "f827...uuid",
  "event_id": "event-01",
  "patient_id": "patient-018",
  "audio_key": "2026/11/f827...uuid.webm",
  "upload_status": "uploaded",
  "transcription_status": "completed",
  "duration_seconds": 918
}
  
```

**本地音频文件**

```
data/audio/2026/11/f827...uuid.webm
```

**转录文本**

保存 `full_text`，同时保存带 `start_ms`、`end_ms` 和 `text` 的 JSON 分段结构。这样未来 AI 质控可引用时间戳，后台也能点击文字跳转到对应音频位置。

## **5. API 设计：先实现最小的完整闭环**

采用 `/api/v1` 作为统一前缀。

### **业务查询**

| Method | 路由                 | 用途                     |
| ------ | -------------------- | ------------------------ |
| POST   | `/auth/login`        | 登录                     |
| GET    | `/me`                | 当前账户和权限           |
| GET    | `/events`            | 活动列表                 |
| GET    | `/communities`       | 社区列表                 |
| GET    | `/tasks`             | 按活动、医生、状态查任务 |
| GET    | `/patients`          | 按权限查询患者           |
| GET    | `/dashboard/summary` | 汇总统计                 |
| GET    | `/followups`         | 分页查随访记录           |

### **录音与转录**

| Method | 路由                                  | 用途               |
| ------ | ------------------------------------- | ------------------ |
| POST   | `/followups`                          | 创建录音记录       |
| POST   | `/followups/{id}/audio`               | 上传音频文件       |
| POST   | `/followups/{id}/finalize`            | 确认完整上传并入队 |
| GET    | `/followups/{id}`                     | 查询录音状态       |
| GET    | `/followups/{id}/audio`               | 授权后播放音频     |
| GET    | `/followups/{id}/transcript`          | 查看转录文本       |
| POST   | `/followups/{id}/retry-transcription` | 管理员重新转录     |

上传 API 建议支持 `Idempotency-Key`，重试时重复请求不会重复创建记录；同一 `record_id` 上传不同内容则拒绝覆盖，要求明确创建新录音尝试。

### **一次随访具体怎么执行？**

1. **加载任务**

   医护端请求 `GET /tasks`，展示该医生需要随访的患者。

2. **点击开始随访**

   创建一条 `followup_record`，后端返回唯一 `record_id`。浏览器同时启动麦克风录音。

3. **录音过程中本地暂存**

   `MediaRecorder` 定期产生音频片段，写入 IndexedDB。页面记录 `record_id`，便于中断恢复。

4. **结束并确认**

   浏览器整理录音，计算 SHA-256，通过 `POST /followups/{id}/audio` 传送文件。

5. **后端原子归档**

   后端将文件流式写入临时文件，校验大小及哈希，安全地移动到正式音频目录，再通过数据库事务登记上传成功状态和转录任务。

6. **医护端收到确认**

   `finalize` 返回 `uploaded`，前端显示“上传已完成，等待转录”，医生可以立即开始下一位患者。

7. **后台异步转录**

   Worker 从数据库读取任务，执行 FunASR，将结果写入 `transcripts`。

8. **管理端查询**

   管理后台可以看到录音、文本及处理状态，无须依赖医护人员的浏览器缓存。

如果服务器保存了文件但数据库事务提交失败，应有后台对账任务，识别“存在音频但没有有效数据库记录”的孤儿文件，而不是静默丢弃。

## **6. 后台 Worker：先不用 Redis**

我建议使用 PostgreSQL 实现可靠的简单队列。

`transcription_jobs` 的状态采用：

```
queued → processing → completed
```

失败则进入 `retry_wait`；重复失败才进入 `failed`。

Worker 每次使用数据库事务领取任务，利用 `FOR UPDATE SKIP LOCKED` 避免多个 Worker 抢同一条记录。这正是 PostgreSQL 文档明确提到适合队列式消费的应用方式。

PostgreSQL



但要注意，**数据库行锁只用于短暂领取任务，不要在整个 GPU 转录期间持有事务**。领取后写入 Worker ID 和租约到期时间，再释放锁；超时任务通过恢复程序重新入队。

建议第一版参数如下：

| 配置                | 初始值                    |
| ------------------- | ------------------------- |
| Worker 数量         | 1                         |
| 同时运行的 ASR 任务 | 1                         |
| 队列轮询间隔        | 5 秒                      |
| 最大自动重试        | 3 次                      |
| 租约与心跳          | 按最长单条转录耗时设定    |
| 失败处理            | 保留音频、日志与重试入口  |
| 推理模型            | FunASR 离线模型，版本固定 |

如果之后需要更高吞吐，可以增加批处理或 Worker，而不是立即添加 Redis、Celery 和多个 GPU 服务。

## **7. ASR 接口要能更换实现**

即使你决定最终使用本地 4090，也建议设计统一的 ASR 接口。

```
from typing import Protocol

class Transcriber(Protocol):
    def transcribe(self, audio_path: str) -> dict:
        ...
```

提供三个实现：

| 实现                  | 什么时候使用                |
| --------------------- | --------------------------- |
| `MockTranscriber`     | 本地调试完整业务流程        |
| `FunASRTranscriber`   | 本地 CPU / 4090 GPU 运行    |
| `CloudASRTranscriber` | 将来需要商业 API 作为备用时 |

所有实现输出统一格式：

```
{
  "full_text": "您好，请问您最近身体怎么样？",
  "segments": [
    {
      "start_ms": 0,
      "end_ms": 2600,
      "text": "您好，请问您最近身体怎么样？"
    }
  ],
  "model": "funasr-model-version",
  "language": "zh"
}
```

这里的时间戳结构是目标接口格式，不代表所有 FunASR 模型都会原生返回相同的时间戳。实际实现需要选择支持时间戳的模型或增加对齐步骤。

FunASR 官方区分 Python SDK、C++ CPU 服务和 C++ GPU 服务，它们不是可以任意互换的同一套镜像。我建议先使用 Python SDK 做本地开发，模型和依赖验证完成后再制作固定版本的 GPU Worker 镜像。

GitHub



## **8. Docker 部署：本地与服务器共用配置**

这是我建议的最小 `compose.yaml` 骨架。正式创建项目时需要补齐 Dockerfile、健康检查、环境变量和数据库迁移脚本。

```
services:
  nginx:
    image: nginx:stable-alpine
    ports:
      - "127.0.0.1:8080:80"
    volumes:
      - ./infrastructure/nginx.conf:/etc/nginx/conf.d/default.conf:ro
      - ./frontend:/usr/share/nginx/html:ro
    depends_on:
      - api
    restart: unless-stopped

  api:
    build: ./backend
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000
    env_file: .env
    volumes:
      - ./data/audio:/data/audio
      - ./data/uploads_tmp:/data/uploads_tmp
    depends_on:
      - postgres
    restart: unless-stopped

  worker:
    build: ./backend
    command: python -m app.workers.asr_worker
    env_file: .env
    volumes:
      - ./data/audio:/data/audio:ro
      - ./data/models:/data/models
    depends_on:
      - postgres
    restart: unless-stopped

  postgres:
    image: postgres:17
    environment:
      POSTGRES_DB: followup
      POSTGRES_USER: followup
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - ./data/postgres:/var/lib/postgresql/data
    restart: unless-stopped
```

这是用于说明服务划分的基础骨架，不应直接作为医疗数据生产配置。正式版还需要固定镜像版本、保护密钥、限制容器权限、数据库健康检查、资源限制和持久化验证。

如果开发机是 Windows，可以使用 Docker Desktop + WSL2；如果是 Linux，可以直接使用 Docker Engine。保持容器内路径一致即可。

### **GPU 环境只在服务器上开启**

`compose.gpu.yaml` 可以单独覆盖 Worker 的 GPU 配置：

```
services:
  worker:
    build:
      context: ./backend
      dockerfile: Dockerfile.gpu
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

Docker Compose 官方支持这种 GPU 设备预留方式，前提是宿主机 NVIDIA 驱动和容器 GPU 运行环境已正确配置。

Docker Docs



服务器验证顺序：

```
nvidia-smi
docker version
docker compose version
docker run --rm --gpus all \
  nvidia/cuda:<compatible-tag> nvidia-smi
```

这里 `<compatible-tag>` 要替换成与你的驱动兼容、实际存在的 CUDA 镜像标签。

先确认 GPU 能被容器识别，再安装或构建 FunASR 环境。不要在 GPU 容器里混装未经验证的 CUDA、PyTorch 和 FunASR 版本。

### **环境变量**

建议使用 `.env.example` 统一管理：

```
APP_ENV=development
DATABASE_URL=postgresql+psycopg://followup:password@postgres:5432/followup

STORAGE_BACKEND=local
AUDIO_ROOT=/data/audio
UPLOAD_TMP_ROOT=/data/uploads_tmp

ASR_BACKEND=mock
ASR_DEVICE=cpu

MAX_AUDIO_MB=100
```

正式部署时切换：

```
APP_ENV=production
ASR_BACKEND=funasr
ASR_DEVICE=cuda
```

数据库凭证、会话密钥等不应该直接写在仓库里。开发配置和生产配置需要分开，生产密钥由服务器安全注入。

## **9. Cloudflare Tunnel 如何接入？**

本地开发阶段不需要 Tunnel。

个人电脑访问：

```
http://localhost:8080
```

服务器阶段：

```
https://你的正式域名 → Cloudflare Tunnel → Nginx:8080 → FastAPI
```

Cloudflare Tunnel 使用主机向 Cloudflare 主动建立的出站连接，不要求学校网络有公网 IP，也不需要为应用打开公网入站端口。

Cloudflare Docs



建议使用你现有的 Named Tunnel，配置一条正式 hostname 指向 4090 主机的本地 Nginx；不要将开发用的临时 Quick Tunnel 作为正式入口。Cloudflare 官方也区分了正式 Tunnel 与开发用 Quick Tunnel。

Cloudflare Docs



### **接入时必须验证的内容**

- Cloudflare 能否稳定访问 Nginx。
- `POST /api/v1/followups/{id}/audio` 是否能上传完整文件。
- 长时间上传是否触发代理超时。
- Cloudflare、Nginx、FastAPI 的大小限制是否匹配。
- 30 人同时上传时是否发生请求排队或中断。
- 真实数据经过 Cloudflare 的路径是否获机构批准。

初期可以用 20 MB、50 MB、100 MB 的模拟文件进行上传测试，之后再用实际录音格式测试。

**不要把上传压力测试与 GPU 转录压力测试混为一项。** 先单独测网络上传，再开启 ASR Worker 测整体系统，这样才能知道瓶颈在哪里。

## **10. 音频存储和备份策略**

建议本地正式服务器的数据放在独立的持久化目录，不随 Docker 镜像更新而删除：

```
data/
├── audio/
├── uploads_tmp/
├── models/
└── postgres/
```

音频采用 UUID 命名，不将患者姓名写进文件名。

上传流程实现：

```
临时文件 → 完整性校验 → 持久化 → 原子重命名 → 数据库确认
```

如果录音很长或校园网络不稳定，可以在后续升级为分片上传，但第一版先使用可重试的完整文件上传更容易测试和维护。

### **备份不能等上云才做**

对于真实患者记录，我建议至少保留：

- 一份服务器上的正式录音与 PostgreSQL 数据。
- 一份位于独立设备的加密备份。
- 一份经机构批准的异地备份，避免办公室整机故障。

数据库每天做完整备份，正式运行后根据允许的数据丢失窗口增加 WAL 归档；音频采用增量备份并定期校验文件哈希。备份必须包含录音、数据库、转录结果和恢复所需的配置版本。

**最重要的验收不是“备份任务运行成功”，而是能在另一台干净的电脑上实际恢复并播放录音、查询转录结果。**

## **11. 开发和迁移的具体执行顺序**

实施检查清单

0/24 已完成

阶段 1｜个人电脑基础环境

创建 Git 项目与 Docker Compose

启动 PostgreSQL 和 FastAPI

Alembic 创建数据库表

导入 30 个社区和模拟患者

阶段 2｜医护端录音与上传

接入真实任务查询 API

录音绑定 record_id

完成本地文件上传接口

实现上传状态与失败重试

阶段 3｜本地语音转录

实现 PostgreSQL 任务队列

先接入 Mock ASR

再接入 FunASR CPU 推理

保存文本、时间戳及错误信息

阶段 4｜管理端

接入活动和社区筛选 API

查看录音及转录全文

展示转录成功与失败状态

导出元数据与文本

阶段 5｜迁移 4090 主机

验证 NVIDIA 驱动和 Docker GPU

部署 GPU Worker

使用全新生产密钥及数据卷

完成数据库迁移和 GPU 压测

阶段 6｜外网、备份与试点

接入机构批准的 Cloudflare Tunnel

完成权限及安全测试

建立备份和恢复演练

测试多设备并发上传

 复制实施清单

### **推荐的验收关卡**

| 关卡      | 必须达到的结果                                 |
| --------- | ---------------------------------------------- |
| M1 基础   | 所有模拟任务能正确创建和查询                   |
| M2 上传   | 录音上传成功、哈希一致、重复提交不产生重复记录 |
| M3 转录   | 成功、失败、重试、服务器重启后恢复都能正常处理 |
| M4 管理端 | 管理员能按活动和社区找到录音与文字             |
| M5 迁移   | 4090 上使用真实 GPU 推理，同一测试音频处理成功 |
| M6 试点   | 多设备上传、权限隔离、恢复演练通过             |

## **12. 压力测试与上线标准**

建议先在本地开发环境执行功能测试，再在 4090 服务器上做真实网络测试。

| 测试项   | 测试规模             | 通过标准                 |
| -------- | -------------------- | ------------------------ |
| 单人录音 | 15–30 分钟           | 文件完整，可播放         |
| 上传重试 | 人为断网 3 次        | 最终成功，不产生重复记录 |
| 并发上传 | 5、10、20、30、50 人 | 记录最终完整归档         |
| ASR 任务 | 一次放入 600 条      | 不丢任务，可持续处理     |
| 服务重启 | 转录中重启 Worker    | 超时任务可恢复           |
| 存储恢复 | 模拟主机数据故障     | 从独立备份恢复           |
| 权限隔离 | 不同社区账户         | 无法访问未授权患者信息   |

建议用测试音频和虚构患者资料压测。对于 600 条录音进入队列，Worker 的处理时间可以长于一轮活动的持续时间，只要明确满足业务期望的完成时限即可；不应因为转录排队而阻塞前台上传。

正式试点前还要完成医疗数据授权、访问审计、密钥管理、主机磁盘加密和异地备份。Cloudflare Tunnel 不替代这些控制。

## **13. 第一版明确不做什么**

为了避免你花大量时间在暂时不需要的功能上，我建议先不做 Kubernetes、微服务拆分、Redis/Celery、实时语音转录、云 GPU、自动 AI 评分、复杂的消息推送，以及同时维护多套技术栈。

**第一版交付的功能就是：**

医护人员可以登录、选择任务并录音

录音能安全上传到本地服务器

4090 自动执行语音转录

录音、文字与活动、社区、患者正确关联

管理员能筛选、播放、查看和导出

数据可以备份、恢复，转录失败可以重试

## **14. 其他**

我本地docker有funasr

我也有cloudflare和域名
# 社区随访录音与转录系统

第一阶段本地闭环：医护登录、任务录音与上传、PostgreSQL 排队转录、管理端查询播放和 CSV 导出。演示数据均为虚构数据。`ASR_BACKEND=mock` 用于本地流程验证，切换至 `funasr` 后由独立 Worker 推理。

## 启动

1. 复制 `.env.example` 为 `.env`，修改所有密码和 `SECRET_KEY`（至少 32 字符），保持 `POSTGRES_PASSWORD` 与 `DATABASE_URL` 中的密码一致。若 PyPI 无法访问，可在 `.env` 设置可用的 `PIP_INDEX_URL`。
2. 启动 Docker Desktop，运行 `docker compose --env-file .env -f infrastructure/compose.yaml up --build -d`。
3. 运行 `docker compose --env-file .env -f infrastructure/compose.yaml exec api python /scripts/seed_demo.py` 导入演示数据。脚本导入 30 个社区及每社区 16 个虚构患者和任务。演示管理员 `admin`，医护账户 `staff01` 至 `staff30`，密码取自 `.env`。
4. 打开 `http://localhost:8080/staff/` 或 `http://localhost:8080/admin/`。若 8080 已被占用，在 `.env` 设置 `HTTP_PORT=8081`，然后改用 8081 访问。

管理员可在“活动与任务配置”中新建活动、创建社区医护账号，并下载模板导入任务 CSV。每行需要 `community_code,patient_code,patient_name,doctor_username`，可选 `sex,age`。单次最多 1000 行；新患者会建立档案，重复导入同一活动的任务会跳过，错误行会使整批回滚。演示环境中的 30 个社区代码和 `staff01` 至 `staff30` 账号由种子脚本创建。

可运行 `docker compose --env-file .env -f infrastructure/compose.yaml exec -T -e SMOKE_BASE_URL=http://localhost:8000/api/v1 api python /scripts/smoke_test.py`，用合成 WAV 验证登录、权限隔离、幂等上传、转录和导出。脚本使用容器中的虚构账户密码。若提供 `SMOKE_AUDIO_FILE=/scripts/某个合成语音.wav`，还会校验非空转录文本。

`docker compose --env-file .env -f infrastructure/compose.yaml exec -T -e SMOKE_BASE_URL=http://localhost:8000/api/v1 api python /scripts/test_task_management.py` 验证活动、医护账号和原子 CSV 导入，结束时清除测试档案。

若本机已有 FunASR HTTP 服务，在 `.env` 中设置 `ASR_BACKEND=server`、`ASR_MODEL=sensevoice` 和 `ASR_SERVER_URL=http://host.docker.internal:10095/v1/audio/transcriptions`；该接口返回的秒级时间戳会转换为数据库中的毫秒。若需要在 Worker 容器里运行 FunASR Python SDK，可叠加 `-f infrastructure/compose.cpu.yaml` 并设置 `ASR_BACKEND=funasr`；该镜像需要额外下载模型和依赖。

## 服务器部署

GPU 主机验证驱动和容器 GPU 后，使用 `-f infrastructure/compose.yaml -f infrastructure/compose.gpu.yaml -f infrastructure/compose.prod.yaml` 启动，设置 `ASR_BACKEND=funasr`、`ASR_DEVICE=cuda`。生产覆盖文件启用只读容器文件系统、权限和资源限制；内存限制可由环境变量调整。在切换前验证模型在现有 FunASR 环境中的实际兼容性。Nginx 仅绑定本机 8080，Cloudflare Named Tunnel 可指向它。正式患者数据前，需完成机构授权、权限测试、独立加密备份和恢复演练。不要直接复用演示密码。

在目标主机先设置与驱动兼容且实际存在的 `CUDA_PROBE_IMAGE`，运行 `scripts/server_preflight.sh` 检查 NVIDIA、Docker GPU 可见性和生产 Compose 配置。这个脚本不部署应用，也不验证 GPU 转录质量；部署后仍需用合成语音完成 M5 验收。

正式主机可在 `.env` 设置 `DATA_ROOT=/srv/followup-data` 等仓库外的持久化目录；默认仍使用仓库下的 `data/`。Linux 备份脚本使用 `AUDIO_SOURCE` 指向该目录下的 `audio/`，并将 `BACKUP_ROOT` 指向独立加密备份盘。

`infrastructure/cloudflared.example.yml` 展示正式 hostname 指向本机 Nginx 的规则。将该规则合并进服务器上已有的 Named Tunnel 配置，并保留其他业务规则及末尾的 404 规则；不要直接覆盖现有 Tunnel。正式域名和机构授权确认后，再做 20/50/100 MB 上传、长期连接和多设备测试。

## 备份

`infrastructure/backup/backup.ps1 -Destination <独立备份盘目录>` 导出数据库、音频副本、代码版本和 SHA-256 清单。在一台干净的主机上启动数据库后，运行 `infrastructure/backup/restore.ps1 -Dump <dump文件> -AudioZip <音频zip> -Checksums <校验CSV>`，再登录管理端播放抽样录音并检查转录。恢复脚本先校验文件哈希，再清理目标数据库中的已有表，因此只能用于空白演练环境。定期运行 `docker compose --env-file .env -f infrastructure/compose.yaml exec api python /scripts/verify_storage.py` 可检查丢失、哈希不符和孤儿音频。

Linux 正式主机可将 `BACKUP_ROOT` 设为独立加密备份盘的绝对路径，运行 `infrastructure/backup/backup.sh`；脚本每天导出数据库，音频使用硬链接快照复用未变化文件，并逐文件生成及验证 SHA-256。`infrastructure/backup/followup-backup.service.example` 和 `.timer.example` 是每日 02:00 运行的 systemd 模板，部署时需按实际仓库位置修改 `ExecStart` 并配置 `/etc/followup-backup.conf`。异地副本仍需按机构批准的渠道另行配置。

## 本机验收记录（2026-11-16）

本机演示栈在 8081 端口运行，复用已有 FunASR SenseVoice 容器。合成语音完成了登录、权限隔离、哈希校验与重传、授权播放、转录全文保存、重新转录版本和 CSV 导出。Mock Worker 下的 5、10、20、30、50 并发上传均成功，600 条 PostgreSQL 队列任务全部完成。隔离数据库恢复演练恢复了任务、录音记录和转录，并逐条核对音频 SHA-256。上述测试使用虚构账户与合成音频；尚未在 4090 主机、Cloudflare Tunnel 或真实多设备网络完成验收。

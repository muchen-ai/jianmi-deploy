# 简秘部署工具 · jianmi-deploy

[运行预检](#运行预检) · [V1 交付与恢复设计](docs/v1.md) · [五仓架构](#五仓架构) · [本仓目录](#本仓目录)

在决定沿用现有 NAS 还是准备独立主机之前，先查看目标机器和数据卷的基本条件。提供只读预检、离线安装与本机运行管理工具。

**本仓库不含业务软件、商业许可或模型权重。** 完成预检不代表设备已经兼容或软件已经安装。

## 离线交付

客户安装请优先使用[签名发行包与离线安装说明](docs/offline.md)。在本地通过独立渠道核对验签公钥。缺包、签名错误、架构不匹配时停止，不向外拉取镜像。每个架构单独打包。参阅[双架构打包规则](docs/offline.md#amd64-与-arm64-分别构建)。

轻量 NAS 可以从同一份完整签名包安装 OCR 与规则识别，保留票据识别能力，免去大模型运行时的内存占用。

```sh
sh scripts/install.sh --bundle /path/to/release --key /path/to/trusted-release.pem \
  --home "$HOME/jianmi" --ocr-only
```

默认启用签名包内全部服务。`--ocr-only` 要求包中有识别服务，`--no-worker` 则关闭全部自动识别。两者互斥。[备份、恢复和升级](docs/recovery.md)沿用原实例的服务组合。

使用包含移动端的企业版 1.1.0 镜像时，电脑工作台位于 `/`，移动 H5 位于 `/m/index.html`。二者共用企业 API。部署工具只在启用本地模型的实例内向企业服务和识别服务传入 `http://llama:8080/v1` 与模型名 `Qwen3`。该地址在容器内部使用，不需要将推理端口映射到宿主机。应用端还需由管理员配置对应模型并关联智能体。

## 本机安装

在 Linux x86-64 或 Apple Silicon 的本地 Linux 容器环境准备 Python 3.9+、Docker Compose v2.24+，确认磁盘、备份、权限和运行资源。NAS 的容器宿主必须提供上述能力。先核对设备和供应商发行物，仓库不下载或生成企业镜像。

仅限构建机或已独立核验的本机镜像，可使用以下命令。默认需要 postgres:17、jianmi-server:1.0.0、jianmi-web:1.0.0 和 jianmi-worker:1.0.0。指定 --no-worker 可使用人工处理模式。

```sh
sh scripts/install.sh --local --home "$HOME/jianmi" --dry-run
sh scripts/install.sh --local --home "$HOME/jianmi"
sh scripts/manage.sh --home "$HOME/jianmi" status
```

打开 http://127.0.0.1:4880，首次创建管理员时从实例目录 bootstrap-token 文件读取引导码。不要把它发给他人。实例目录须为尚不存在的新路径，不要选在代码仓库内。脚本不会覆盖已有目录。数据库持久化在独立 Docker 卷中，应用资料位于实例目录 data，state.json 含本地运行凭据。妥善保护实例目录和容器管理权限。

- --subnet 可指定与企业内网、VPN 和既有容器网络不重叠的私有 IPv4 /26 网段。默认随机分配一个 10 段内的 /26，拆分为四个专用容器网络。
- --port 修改本机端口。企业员工接入请配合[企业 HTTPS 网关](https://github.com/muchen-ai/jianmi-connect)和 --secure，先验证域名、证书与安全 Cookie。
- --license-key 指向另行核实的许可验签公钥。缺少它时不能导入扩展授权。
- --model 指向已独立核验的本地 GGUF，另需兼容的 jianmi-llama:1.0.0 镜像。镜像以 llama-server 为入口。模型仅挂载给内网推理容器。
- 管理脚本支持 start、stop、status。安装中断后先核对日志和已有实例，修复原因后用 start 重试。禁止因启动失败删除数据库或原件。
- 本机只发布 Web 回环端口。数据库、服务端、识别、推理均在内部网络。严格离线还应在宿主机和网关限制出站，验证网络切断后仍可重启。

## 五仓架构

![简秘私有化部署架构与五个仓库的职责](docs/architecture.svg)

[打开架构图](docs/architecture.svg) · 五个仓库可放在同一工作目录下，按需单独获取。下表第一列是仓库文件夹，最后一列的路径相对于各自仓库根目录。

| 仓库文件夹 | 可见性 | 职责 | 从哪里开始 |
| --- | --- | --- | --- |
| `jianmi-core/` | 私有 | 企业端与统一工作台 | 手机和电脑打开企业工作台，按岗位展示资料与操作 |
| `jianmi-platform/` | 私有 | 运营、交付与授权 | 服务商管理客户开通和授权签发 |
| **[`jianmi-deploy/`](#本仓目录)** | 公开 | 私有化部署 | `scripts/install.sh` 安装签名发行包，`docs/recovery.md` 说明备份、恢复与升级 |
| [`jianmi-connect/`](https://github.com/muchen-ai/jianmi-connect) | 公开 | 企业自建连接 | `agent/` 配置企业 HTTPS 网关，`relay/` 提供可选自建中继，`tests/` 验证断连行为 |
| [`jianmi-integrations/`](https://github.com/muchen-ai/jianmi-integrations) | 公开 | 开放工具集成 | `mcp/jianmi-mcp-server/` 提供本人待办数量工具，`skills/` 提供离线示例 |

## 本仓目录

### 部署与运维

安装工具在企业主机运行。容器只访问本服务所需的网络和卷。

- [`docker/`](docker/)　容器部署
  - [`compose.yaml`](docker/compose.yaml)　基础编排清单
  - [`profiles/`](docker/profiles/)　可选服务配置
- [`nas/`](nas/)　NAS 适配
  - [`synology/`](nas/synology/)　群晖
  - [`ugreen/`](nas/ugreen/)　绿联
  - [`generic/`](nas/generic/)　通用 NAS
- [`models/`](models/)　模型运行环境
  - [`ollama/`](models/ollama/)　Ollama 适配
  - [`llama-cpp/`](models/llama-cpp/)　llama.cpp 适配
- [`scripts/`](scripts/)　运维脚本
  - [`install.sh`](scripts/install.sh)　安装
  - [`upgrade.sh`](scripts/upgrade.sh)　[升级与回退](docs/recovery.md#从签名包升级与回退)
  - [`backup.sh`](scripts/backup.sh)　[加密备份](docs/recovery.md)
  - [`restore.sh`](scripts/restore.sh)　[隔离恢复](docs/recovery.md#还原到独立实例)
- [`skills/`](skills/)　部署技能
  - [`jianmi-install/`](skills/jianmi-install/)　安装准备与主机预检
- [`examples/`](examples/)　部署示例
- [`docs/`](docs/)　部署文档与架构图

### 现有工具、测试与文档

| 路径（相对仓库根目录） | 用途 |
| --- | --- |
| 根目录 | [README.md](README.md) 提供命令行预检步骤，[LICENSE](LICENSE) 说明使用许可。 |
| [`skills/`](skills/) | 存放可供 AI 工具加载的部署技能。 |
| [`skills/jianmi-install/`](skills/jianmi-install/) | [SKILL.md](skills/jianmi-install/SKILL.md) 指导 AI 工具收集环境信息并列出待确认事项。 |
| [`skills/jianmi-install/scripts/`](skills/jianmi-install/scripts/) | [preflight.sh](skills/jianmi-install/scripts/preflight.sh) 是只读预检入口，检查主机、数据卷和运行环境，可从仓库根目录直接执行。 |
| [`tests/`](tests/) | [tests/preflight.sh](tests/preflight.sh) 是自测脚本，检查参数、输出及只读行为。测试结束时自动清理临时目录 `.preflight-test.*`。 |
| [`docs/`](docs/) | [系统架构图](docs/architecture.svg) 标出部署工具在整体系统中的位置。 |

## 运行预检

在带 POSIX shell 的 Linux 或 macOS 主机上，从仓库根目录执行。将路径替换为实际已挂载的本地数据目录。

```sh
sh skills/jianmi-install/scripts/preflight.sh "/本地数据盘/目录"
```

无需管理员权限。脚本只读取系统与卷信息，不列出目录文件，不联网，不启动容器或安装依赖。参数不正确或目录无法进入时返回状态码 2。

| 输出 | 继续核对 |
| --- | --- |
| 系统、架构和内存 | 软件发行包支持的架构、服务可用内存及资源限制 |
| 数据卷可用空间 | 是否挂载到预期数据盘、实际配额、原件增长、索引及回退空间 |
| Docker 命令 | 容器服务是否可用，当前用户是否有权使用 |
| 加速设备线索 | 驱动、显存和容器设备访问能力。未发现设备节点不能据此排除所有加速能力 |

## 交给 AI 助手

将 [部署 Skill](skills/jianmi-install/SKILL.md) 连同同目录下的 `scripts/` 一并交给支持 Skill 的工具。提供本地数据盘目录和业务约束即可。

> 为这台 NAS 做只读预检。资料全部留在公司内网。列出待确认的主机条件、缺少的交付物和备份验收步骤，不要安装或更改系统。

管理员也可自行运行脚本，只分享经审核的摘要。请勿在公开问题中附上商业许可、密码、密钥、真实单据或未经处理的日志。

## 测试与许可

1. 运行 `python3 -B tests/offline.py` 和 `python3 -B tests/modes.py`，使用真实 Ed25519 签名和合成文件验证平台选择、篡改拒绝及三种运行模式的安装、备份、恢复和升级。模式测试模拟 Docker、restic 和服务就绪探针。
2. 准备 OpenSSL 3、restic 与本地镜像 postgres:17、caddy:2.10-alpine、python:3.13-slim 后运行 `python3 -B tests/smoke.py`。演练合成环境创建、签名校验、禁止覆盖、数据库角色、加密备份、新实例还原、迁移失败回退和正常升级。测试只清理自身容器、卷和临时镜像标签。
3. 若需在一台机器演练两种架构，先按[双架构打包规则](docs/offline.md#amd64-与-arm64-分别构建)准备独立镜像。以 amd64 为例，另备 `jianmi-base/caddy:2.10-amd64` 和相应架构的 Python 镜像，执行 `JIANMI_TEST_PLATFORM=linux/amd64 PYTHON_IMAGE=python:3.13-slim-amd64 python3 -B tests/smoke.py`。按实际本地标签设置 `PYTHON_IMAGE`。仿真环境只验证功能，仍需在客户目标主机复验。

在仓库根目录运行 `sh tests/preflight.sh`。测试只创建并清理自身的临时目录。

本仓库的部署工具采用 [Apache License 2.0](LICENSE)。企业软件、模型和其他独立交付物的许可由各自的授权文件说明。

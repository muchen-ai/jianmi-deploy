# 简秘部署工具 · jianmi-deploy

[运行预检](#运行预检) · [V1 交付与恢复设计](docs/v1.md) · [五仓架构](#五仓架构) · [本仓目录](#本仓目录)

在决定沿用现有 NAS 还是准备独立主机之前，先查看目标机器和数据卷的基本条件。当前提供一个只读预检脚本和一份部署准备 Skill。

**本仓库不含业务软件、商业许可、模型权重或自动安装程序。** 完成预检不代表设备已经兼容或软件已经安装。

## 五仓架构

![简秘私有化部署架构与五个仓库的职责](docs/architecture.svg)

[打开架构图](docs/architecture.svg) · 五个仓库可放在同一工作目录下，按需单独获取。下表第一列是仓库文件夹，最后一列的路径相对于各自仓库根目录。

| 仓库文件夹 | 可见性 | 职责 | 从哪里开始 |
| --- | --- | --- | --- |
| `jianmi-core/` | 私有 | 企业端与统一工作台 | 一套客户端，按岗位展示资料与操作 |
| `jianmi-platform/` | 私有 | 运营、交付与授权 | 服务商管理客户开通和授权签发 |
| **[`jianmi-deploy/`](#本仓目录)** | 公开 | 私有化部署准备 | `skills/jianmi-install/` 提供只读主机预检与部署 Skill |
| [`jianmi-connect/`](https://github.com/muchen-ai/jianmi-connect) | 公开 | 企业自建连接 | `docs/` 提供接入方式选型和断网、撤权验收清单 |
| [`jianmi-integrations/`](https://github.com/muchen-ai/jianmi-integrations) | 公开 | 开放工具集成 | `contracts/` 放工具契约，`examples/` 和 `skills/` 提供离线示例 |

## 本仓目录

### 部署与运维

当前可运行的是[只读预检](skills/jianmi-install/scripts/preflight.sh)。Compose 清单暂未定义服务，四个运维脚本均提示尚未实现并返回退出码 `1`，不会更改主机或数据。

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
  - [`upgrade.sh`](scripts/upgrade.sh)　升级
  - [`backup.sh`](scripts/backup.sh)　备份
  - [`restore.sh`](scripts/restore.sh)　恢复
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

在仓库根目录运行 `sh tests/preflight.sh`。测试只创建并清理自身的临时目录。

本仓库的部署工具采用 [Apache License 2.0](LICENSE)。企业软件、模型和其他独立交付物的许可由各自的授权文件说明。

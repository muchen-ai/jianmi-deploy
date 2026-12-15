# 签名与离线安装

发行机与目标机均需 OpenSSL 3。先通过独立的可信渠道核实部署工具版本和验签公钥指纹，使用只读介质或仅管理员可写的专用目录保存发行包。不接受由同一待验包自带的信任根。发行私钥与商业授权签发私钥隔离。企业客户无需持有任何签发私钥。

## 发行机

在受控的发行机本地准备当前架构的完整镜像。使用 Ed25519 签发。下列密钥生成示例只用于独立测试，新建目录且不要提交密钥。生产使用专用密钥管理设施保管与轮换。

```sh
umask 077
mkdir "$HOME/jianmi-signing" &&
openssl genpkey -algorithm Ed25519 -out "$HOME/jianmi-signing/release.key" &&
openssl pkey -in "$HOME/jianmi-signing/release.key" -pubout -out "$HOME/jianmi-signing/release.pem"
openssl dgst -sha256 "$HOME/jianmi-signing/release.pem"
sh scripts/package.sh --signing-key "$HOME/jianmi-signing/release.key" \
  --version 1.0.0 --notices /path/to/third-party-notices.txt --out "$HOME/jianmi-release"
```

每个架构各执行一次。脚本将本机实际镜像 ID 归档，清单包含目标架构、版本、服务与镜像对应关系及逐文件 SHA-256。可选 --no-worker 或 --model /path/to/model.gguf。模型运行程序与权重必须配套交付。以 release 目录里的 manifest.json、manifest.sig、images.tar 和声明的可选文件为准。打包前审核所有依赖、NOTICE 和许可，镜像与模型不在本仓公开。验签只证明来源与内容一致，不覆盖未签名的安装脚本、运行主机或第三方商用权。

## 企业主机

公钥由企业独立核实，存放在包目录以外。目录路径可替换为实际只读介质与部署位置。

```sh
sh scripts/install.sh --bundle /path/to/release --key /path/to/trusted-release.pem \
  --home "$HOME/jianmi" --dry-run
sh scripts/install.sh --bundle /path/to/release --key /path/to/trusted-release.pem \
  --home "$HOME/jianmi"
```

预检只核验签名、内容、架构和主机条件。安装增加本地镜像导入、镜像 ID 和平台校验、持久化与业务就绪检查。端口冲突、签名不符或内容缺失时停止，不能改用未核验的本机标签绕过签名。另存原版本发行物以便换机恢复。

完成后按[安装说明](../README.md#本机安装)完成管理员初始化，按[恢复验收](v1.md#恢复验收)验证后开放使用。

## 同一签名包选择不同运行模式

| 安装参数 | 服务范围 |
| --- | --- |
| 不附加模式参数 | 使用包内全部服务。含大模型的发行包会复制并加载模型 |
| `--ocr-only` | 必须包含 worker。保留本地 OCR 和规则，跳过 GGUF 副本与 llama 服务 |
| `--no-worker` | 只启用 Web、业务服务和数据库，采用人工处理 |

轻量 NAS 可在预检与正式安装时使用相同参数。

```sh
sh scripts/install.sh --bundle /path/to/release --key /path/to/trusted-release.pem \
  --home "$HOME/jianmi" --ocr-only --dry-run
sh scripts/install.sh --bundle /path/to/release --key /path/to/trusted-release.pem \
  --home "$HOME/jianmi" --ocr-only
sh scripts/manage.sh --home "$HOME/jianmi" status
```

确认有 worker 且无 llama 运行，提交一份合成票据检查识别结果。入口就绪后仍应单独验证识别服务。两种模式参数互斥。`--ocr-only` 仅用于签名包，本机镜像安装默认使用 OCR 与规则。

所有模式都要验证完整签名清单和每个文件的摘要，并导入整个镜像归档。即使不运行大模型，也要保留包内原始 GGUF 和磁盘上的镜像空间。若交付介质也需精简，发行机可在打包时省略 `--model`，生成包含识别服务的独立签名包。

## amd64 与 arm64 分别构建

在目标主机本机部署时无需指定平台。脚本核对 Docker 引擎平台、清单和镜像元数据。不同架构使用单独的发行目录和镜像，不能把一个平台的镜像同时标成两种架构。

若要在同一发行机维护多套镜像，显式传入 --platform linux/amd64 或 --platform linux/arm64 时，本地打包和本地安装读取带架构后缀的标签。

| 用途 | 默认本机标签 | 显式 linux/amd64 |
| --- | --- | --- |
| 服务 | jianmi-server:1.0.0 | jianmi-server:1.0.0-amd64 |
| 入口 | jianmi-web:1.0.0 | jianmi-web:1.0.0-amd64 |
| 数据库 | postgres:17 | jianmi-base/postgres:17-amd64 |
| 识别 | jianmi-worker:1.0.0 | jianmi-worker:1.0.0-amd64 |
| 可选推理 | jianmi-llama:1.0.0 | jianmi-llama:1.0.0-amd64 |

arm64 使用同样的 -arm64 标签规则。安装签名包始终采用清单内的镜像 ID，不依赖本机标签。只有已配置相应仿真的测试主机才应显式覆盖本机平台运行异构容器。仿真演练不能代替目标架构实机的性能和兼容性验收。还原和升级需要相同架构，不能原地切换。

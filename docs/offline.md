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

# llama.cpp 适配

适合有足够内存和本地推理需求的企业。默认只运行 OCR。先核对目标主机、Docker 实际内存上限、模型与推理镜像版本、来源和许可，另预留安装副本、升级和恢复空间。本仓不分发权重或推理镜像。

在发行机准备与业务服务版本和架构相同的 `jianmi-llama` 镜像。入口必须是支持离线运行的 llama-server。随[签名发行包](../../docs/offline.md)一起交付时，在打包命令中加入以下参数。

```sh
--model /path/to/approved.gguf --notices /path/to/third-party-notices.txt
```

发行清单覆盖镜像、GGUF 和许可声明。企业安装签名包时无需另传模型路径。安装器把文件复制到权限受限的实例目录，单文件只读挂载到 `/models/model.gguf`。请勿将实例目录或权重目录共享给非运维用户。

推理容器在识别网络使用 `Qwen3` 别名提供兼容接口，识别服务通过 `http://llama:8080/v1` 访问。主机不发布推理端口。安装结束后，执行 `sh scripts/manage.sh --home "$HOME/jianmi" status` 检查容器，然后提交合成样本，核对识别结果与人工复核流程。业务入口就绪不保证大模型已加载。断开外网再复测，确认未启用外部模型或公网降级。

恢复需要对应版本和摘要相同的原始模型。另保存原版发行物，权重不写入企业备份。参阅[恢复操作](../../docs/recovery.md)和[本地处理选项](../../docker/profiles/README.md)。

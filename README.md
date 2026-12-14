# AI Agent Orchestrator

一个供本机多个智能体协作的文件队列。调度者指定负责人，执行者认领任务、更新心跳并提交结果，验收者决定通过或退回。每一步都能通过命令行查看。

本项目从已有文件交接协议和 Python 监控脚本整理而来，保留了超时判断、事件指纹和原子投递逻辑。本次开源整理新增了统一命令行、互斥认领、轮次校验和人工恢复。生产任务、机器配置和模型账号均未随项目分发。

## 安装与首次运行

使用 macOS 或 Linux、Python 3.10+ 和支持文件锁、硬链接的本地文件系统。仅用标准库，开发测试环境为 macOS 和 Python 3.15。下载仓库 ZIP 并解压，在包含 bridge.py 的目录打开终端。也可以用 Git 克隆仓库后进入项目目录。

先运行测试，再创建一个全新的临时工作区。以下命令在同一终端执行。

```sh
python3 -B -m unittest -v
work="$(mktemp -d)/queue"
python3 bridge.py "$work" init
python3 bridge.py "$work" submit guide writer "整理安装步骤"
python3 bridge.py "$work" claim guide writer 1
python3 bridge.py "$work" beat guide writer 1
python3 bridge.py "$work" check
python3 bridge.py "$work" finish guide writer 1 "示例回执，等待复核"
python3 bridge.py "$work" accept guide writer 1
python3 bridge.py "$work" list
```

正常情况下 check 返回空数组，最后一条记录的 status 为 done。示例只演示交接。生成文档或调用模型由外部执行者负责。工作区会保留，路径可用 `echo "$work"` 查看。

## 处理失败

沿用上面的工作区，模拟执行失败后换人。

```sh
python3 bridge.py "$work" submit review editor "核对说明"
python3 bridge.py "$work" claim review editor 1
python3 bridge.py "$work" fail review editor 1 "输入缺失"
python3 bridge.py "$work" retry review backup 1
python3 bridge.py "$work" claim review backup 2
```

先检查外部产物并确认旧执行者已停止，再执行 retry。新执行者须使用返回的 run_id。验收退回使用 `reject 任务号 当前负责人 轮次 原因`，随后同样可以 retry。

## 适用范围

适合单机、可信、小规模队列。没有常驻进程、自动重试、模型驱动、远程控制或外部通知。调度者需自行定期调用 check。原系统的专用后台脚本与本工具不共用目录。

[架构与通信协议](ARCHITECTURE.md) · [安全边界](SECURITY.md) · [MIT 许可证](LICENSE)

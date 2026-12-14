# 架构与通信协议

## 一次交接

```text
调度者 ── submit / retry ──┐
执行者 ── claim / beat ────┼── bridge.py ── .lock ── watch-registry.json
执行者 ── finish / fail ───┤       │
验收者 ── accept / reject ─┘       └── check ── outbox/<事件指纹>.json
```

原交接板上的任务单、执行进度和回执分别映射到 brief、last_progress_at 和 result。统一登记表包含 version=2 和 members 数组，每个任务一行。字段名沿用监控脚本，work_item_id 取 task_id。旧版登记表不保证兼容，必须新建工作区。

| 操作 | 起点 | 结果 |
|---|---|---|
| submit | 新任务 | queued，轮次 1 |
| claim | queued | active，登记起点和心跳 |
| beat | active | 刷新心跳 |
| finish / fail | active | review / failed，附回执 |
| accept / reject | review | done / failed |
| retry | failed 或超时的 active | queued，轮次加一，允许更换负责人 |

## 执行者接入

1. 用 list 读取 JSON 数组，筛选 member 匹配的 queued 行。任务号和成员名仅允许 1 至 64 个英文字母、数字、下划线或短横线。
2. 用 task_id、member、run_id 调用 claim。只有退出码 0 才可开始工作。并发认领失败后重新读取列表。
3. 工作期间建议每分钟调用 beat。返回失败时暂停外部操作并核实轮次。使用参数数组调用程序，禁止把 brief 拼接到 shell。
4. 提交简短回执或产物编号。验收者独立检查产物，再传入当前负责人名称执行 accept 或 reject。history 保留各轮交接记录，心跳仅保存最新时间。

## 一致性与恢复

同一工作区的命令使用独立锁文件和排他 flock。写入临时文件、刷新并 fsync 后用原子替换更新登记表。进程被中断时可能留下临时文件。目录未做 fsync，断电后仍需检查文件及备份。

check 仅检查 active。按 UTC 时间计算，距最后心跳达到 600 秒时生成 stall 事件。指纹由类型、任务号、轮次、负责人、工作项和最后心跳秒数组成。硬链接创建目标文件，已存在则保留原件。重复检查仍返回相同 ID。消费方应按 ID 去重并保留事件文件，删除后再次检查可能重新生成。

超时仅代表缺少心跳。人工确认旧进程、外部副作用和产物后再换人。轮次校验拒绝旧回执，但无法阻止旧进程继续操作外部资源。共享设备或渲染应用还需要独立的单写入控制。

读取失败、时钟倒退或 JSON 损坏时检查会报错。先检查权限、系统时间与备份，勿将错误解释为任务停滞。多行检查中途失败时，之前已写入的事件仍有效。恢复登记表前停止所有写入并核对最新轮次。

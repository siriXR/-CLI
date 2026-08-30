# 第 12 步：检查点仓库——让中断后的同步能安全恢复

## 本步目标

实现 `SqliteCheckpointRepository`。它把每个任务最后一条**已确认写入目标端**的源端位置持久化到 SQLite 文件；程序重启后仍能读取。它还记录检查点推进和人工重置的审计历史。

## 与需求文档逐项比对

| 需求 | 本步实现 |
|---|---|
| BR-03：成功写入后才推进 checkpoint | Engine 仍严格先得到目标端 `WriteResult`，再调用 `commit()`；仓库不提供“读取后直接推进”的接口 |
| FR-08：断点续传 | SQLite 文件保存当前安全位置；重新创建仓库对象后仍可读取 |
| FR-10：可查看、可人工重置、可审计 | `get_latest()` 查询当前位置；`reset()` 替换位置并写入操作者、时间、旧位置和新位置 |
| 配置版本兼容性 | 普通提交发现版本变化会拒绝；必须通过人工 reset 明确重新初始化 |
| 同一任务互斥后的安全推进 | Engine 按源顺序调用 `commit()`；仓库额外拒绝位置倒退，作为最后一道保护 |
| 不同任务互不影响 | SQLite 以 `job_id` 为主键保存当前检查点，审计日志也按任务查询 |

## 新名词解释

- **持久化**：数据写入磁盘。程序关闭或崩溃后，数据仍存在。
- **SQLite**：Python 自带的轻量级关系型数据库；数据库就是一个本地文件，无需单独启动数据库服务。
- **事务**：一组数据库操作要么全部成功，要么全部撤销。本模块把“更新当前检查点”和“写审计事件”放在同一事务中。
- **审计日志**：记录谁在什么时间做了什么管理操作，便于追溯。
- **高水位（high watermark）**：本次任务启动时固定的源端上界。写入结果不能超过它，否则说明状态不可信。
- **位置倒退**：例如已经确认到订单 20，却错误地把 checkpoint 写回订单 10；恢复时会重复大量数据，并可能掩盖并发问题。

## 数据流

```text
目标端事务成功
      ↓ WriteResult（最后成功位置）
Engine 按源顺序调用 commit(job, plan, result)
      ↓ 同一 SQLite 事务
更新 checkpoints 当前值 + 追加 checkpoint_audit 审计事件
      ↓
下次 plan 读取 get_latest(job_id)，从安全位置继续
```

人工执行 `checkpoint reset --confirm` 时，CLI 先构造包含操作者和时间的 `CheckpointResetRequest`，仓库再在一个事务中更新当前位置并写审计事件。

## 关键边界与本步不做的事

1. 本仓库只记录同步状态，不写任何业务数据；业务数据由目标写入器负责。
2. SQLite 适合单机 CLI 的 MVP。若未来要让多台机器共同运行，应替换为独立元数据数据库，并保持同一个 `CheckpointRepository` 接口。
3. 当前 Engine 已有任务锁；仓库仍用 SQLite 的写事务和“不可倒退”校验防止误用。
4. 所有位置以带类型的 JSON 保存：主键模式与“更新时间 + 主键”复合水位不会混淆；复合时间必须带时区。

## 如何验证

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
python -m compileall -q src
```

新增测试覆盖：

- 重建仓库对象后仍能读取 checkpoint；
- checkpoint 只前进、不倒退；
- 写入位置超过固定高水位时拒绝保存；
- 人工重置写入旧值、新值、操作者与时间；
- 配置版本变更必须显式 reset；
- 主键增量位置可以完整保存和恢复。

## 本步知识点总结

- “至少一次投递 + 幂等写入 + 成功后推进 checkpoint”是断点续传的可靠组合。
- checkpoint 不是“读到哪里”，而是“目标端已经确认成功到哪里”。
- 数据库事务保证当前状态和审计记录不会只写其中一半。
- 配置版本属于恢复状态的一部分；改变增量字段或排序规则不能偷偷沿用旧 checkpoint。

## 学习资料

- [Python sqlite3 官方文档](https://docs.python.org/3.11/library/sqlite3.html)：SQLite 连接、参数化查询和事务。
- [SQLite 事务文档](https://www.sqlite.org/lang_transaction.html)：事务与 `BEGIN IMMEDIATE` 的行为。
- [Python datetime 官方文档](https://docs.python.org/3.11/library/datetime.html)：带时区时间的表示和解析。

## 面试题与参考答案

### Q1：为什么 checkpoint 必须在目标写入成功后才更新？

**答**：如果先更新 checkpoint、后写目标，进程在中间崩溃，恢复时会从更靠后的位置开始，尚未写入的数据会永久丢失。先写后记最多造成少量重放；配合目标端 upsert，重放是安全的。

### Q2：为什么还要保存 high watermark？

**答**：high watermark 说明这次运行处理的是启动时固定的数据范围。仓库校验写入位置不超过该上界，能防止错误的写入结果把 checkpoint 推到一个并未经过本次稳定计划验证的位置。

### Q3：配置版本变化为什么不自动继续？

**答**：如果更新了增量字段、主键排序或字段映射，旧 checkpoint 的含义可能已经改变。自动沿用可能漏数或重复大量数据，所以系统拒绝普通推进，要求操作者通过带审计的 reset 明确承担这个变更。

### Q4：SQLite 能用于生产吗？

**答**：单机单实例 CLI 可以，部署简单、事务可靠。多机高可用场景应使用共享的元数据数据库，例如 PostgreSQL；替换实现时不改变 Engine，因为它只依赖 `CheckpointRepository` 接口。

## 下一步预告

第 13 步建议实现运行记录仓库与结构化日志：让 `status --run` 能从持久化存储查询运行过程、计数、状态和失败摘要。

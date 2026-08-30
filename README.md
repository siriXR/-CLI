# SyncCtl：高性能增量数据同步 CLI

一个使用 Python 构建的增量数据同步命令行工具，用于面试展示和学习。它通过“固定高水位、稳定排序、幂等写入、成功后推进检查点”的组合，实现可恢复的数据同步流程。

> 当前版本提供可直接执行的内存演示，以及 PostgreSQL SQL 契约层；真实 PostgreSQL 驱动连接器仍在后续开发中。

## 核心能力

- 增量策略：递增主键，或“更新时间 + 主键”的复合水位。
- 固定高水位：任务启动时锁定本次处理上界，防止同步范围无限增长。
- 流式批处理：按批读取，避免把全量数据一次性装入内存。
- 并发与背压：受限线程池和有界队列，避免目标端变慢时内存失控。
- 目标幂等写入：按唯一键 Upsert，允许崩溃恢复时安全重放。
- 检查点：只在目标端确认成功后推进，使用 SQLite 持久化并保留重置审计记录。
- 可靠性：仅对连接和超时类临时错误进行有限指数退避重试。
- 可观测性：持久化运行状态、JSON Lines 结构化事件和脱敏错误摘要。
- 安全性：密钥仅允许环境变量引用；日志不写入完整业务 payload。

## 技术栈

- Python 3.11+
- Python 标准库（MVP）
- SQLite（本地检查点和运行记录）
- 可选：Psycopg 3（后续 PostgreSQL 真实连接器）

## 快速开始：完整内存演示

无需安装数据库即可跑通 `validate → plan → sync → status → checkpoint show`。

```powershell
$env:PYTHONPATH = "src"
$env:SYNCCTL_MEMORY_SOURCE = "local-demo"
$env:SYNCCTL_MEMORY_TARGET = "local-demo"

python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo validate --job orders-memory-demo
python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo plan --job orders-memory-demo
python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo sync --job orders-memory-demo
python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo checkpoint show --job orders-memory-demo
```

`sync` 输出包含 `run_id`，可继续查询：

```powershell
python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo status --run <run_id>
```

## 开发与测试

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
python -m compileall -q src
```

## 项目结构

```text
src/syncctl/
├── application/     # Engine 与任务编排
├── checkpoint/      # SQLite 检查点和审计
├── config/          # 配置与环境变量密钥解析
├── incremental/     # 增量计划和固定高水位
├── source/          # 源读取器
├── target/          # 目标 Upsert 写入器
├── scheduling/      # 有界并发和背压
├── observability/   # 运行记录、JSONL 日志与脱敏
├── retry/           # 有限指数退避重试
└── postgres/        # PostgreSQL SQL 契约层
```

## 学习与面试文档

完整的架构、需求和逐步学习文档在 [docs](docs/) 中。重点推荐：

- [需求文档](incremental-sync-cli-requirements.md)
- [架构与任务文档](incremental-sync-cli-architecture-task-doc.md)
- [检查点仓库](docs/step-12-checkpoint-repository.md)
- [错误与观测](docs/step-13-errors-and-observability.md)
- [重试与超时](docs/step-14-retry-and-timeout.md)
- [CLI 启动装配](docs/step-15-cli-bootstrap.md)
- [内存端到端演示](docs/step-16-memory-demo.md)
- [PostgreSQL SQL 设计](docs/step-17-postgresql-selection-and-sql.md)

## 面试表达：高性能如何实现？

1. **源端键集分页**：按稳定水位读取，避免 `OFFSET` 大偏移扫描。
2. **批量与并发受控**：批大小、worker 数和队列容量都可配置。
3. **背压保护**：目标写入慢时，有界队列阻塞读取，内存不会无限增长。
4. **并发不破坏正确性**：写入可乱序完成，但检查点只按源顺序连续推进。
5. **重放安全**：目标端唯一键 Upsert 保证至少一次投递下不会产生重复业务记录。

## 当前边界与路线图

- 已完成：架构核心、内存闭环、SQLite 状态、可观测性、重试、PostgreSQL SQL 契约。
- 开发中：Psycopg 真实 PostgreSQL 连接器、元数据预检、流式读取和事务性批量写入。
- 后续：MySQL 适配器、连接池、分布式锁、压测报告、删除同步与 CDC。

## 安全提示

不要提交 `.env`、数据库连接串、状态目录或真实业务数据。配置中的密钥使用 `env:变量名` 引用。

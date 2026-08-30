# 第 16 步：可执行内存演示——无需数据库也能跑完整闭环

## 本步目标

新增 `memory` 演示适配器和两份示例 JSON。它把声明的内存数据、表结构和索引能力接入预检、增量水位读取、源读取器及目标 upsert，让你可以亲手运行完整 CLI 流程。

## 与需求文档逐项比对

| 需求 | 演示如何证明 |
|---|---|
| 预检 | fixture schema 让 `validate` 校验字段、稳定增量顺序和目标唯一键 |
| 固定水位 | `InMemorySourceWatermarkReader` 在 plan 前捕获最后一个位置 |
| 流式批处理 | 源读取器按 `batch_size` 生成批次 |
| 目标幂等写入 | 使用既有内存 upsert 目标写入器 |
| 检查点恢复 | 同一 `--state-dir` 的 SQLite checkpoint 在各命令进程间保留 |
| CLI 闭环 | 测试实际执行 validate、plan、sync 与 checkpoint show |

## 新名词解释

- **fixture（测试夹具）**：为演示或测试准备的固定输入数据和元数据，不是生产数据库。
- **内存适配器**：把数据放在程序内存中的连接器。速度快、零安装，但进程结束后业务数据消失。
- **元数据**：表的列名、类型、是否允许空值、索引等描述数据的数据；预检只看元数据，不读取业务结果。

## 亲手运行

```powershell
$env:PYTHONPATH = "src"
$env:SYNCCTL_MEMORY_SOURCE = "local-demo"
$env:SYNCCTL_MEMORY_TARGET = "local-demo"

python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo validate --job orders-memory-demo
python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo plan --job orders-memory-demo
python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo sync --job orders-memory-demo
python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo checkpoint show --job orders-memory-demo
```

`sync` 输出包含本次 `run_id`。复制它后可以查询：

```powershell
python -m syncctl --config examples/memory-jobs.json --memory-data examples/memory-data.json --state-dir .syncctl-demo status --run <run_id>
```

## 重要边界

每次 CLI 命令都会重新载入 fixture，目标业务数据不跨进程保存；只有状态目录中的运行记录、检查点和事件日志会持久化。这正是教学闭环需要验证的内容，不应把它当作真实数据库实现。

## 如何验证

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

新增端到端测试实际连续执行四条 CLI 命令，并验证 3 条记录写入、checkpoint 保存到主键 3。

## 面试题与参考答案

### Q1：为什么要先做内存演示，而不是直接接 PostgreSQL？

**答**：内存演示能在零外部依赖下验证编排、增量边界、检查点、CLI 和可观测性是否真正闭环。它不替代真实数据库压测；在核心语义稳定后，再用同一接口接入 PostgreSQL 能显著缩小排错范围。

### Q2：为什么 fixture 要同时声明 schema，不能只给几行数据？

**答**：需求中预检需要验证字段、类型和唯一键，这些是元数据。仅从几行样本推断会不完整且不可靠，所以 fixture 显式提供 source 和 target schema。

## 下一步预告

第 17 步应选择一种真实数据库（建议 PostgreSQL），确认驱动与版本后实现它的连接器、元数据预检、固定水位 SQL 和批量 upsert。

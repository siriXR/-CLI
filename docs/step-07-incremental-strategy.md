# 第 7 步：增量策略——确定“从哪里读到哪里”

## 本步目标

实现 `IncrementalPlanner`。它根据上次成功 checkpoint 和源端在任务开始时捕获的 `WatermarkSnapshot`，生成一次运行不可变的 `SyncPlan`。

它不写 SQL、不读取订单等业务记录；数据库特定的“查询最大水位”将在后续 `SourceWatermarkReader` 适配器实现。这个分层避免在没选定数据库时假设 SQL 语法。

## 与需求文档逐项比对

| 需求 | 本步实现 |
|---|---|
| 主键增量 | `primary_key` 模式，排序字段为主键 |
| 更新时间 + 主键复合水位 | `composite_watermark` 模式，排序字段固定为 `(updated_at, id)` |
| 首次全量初始化 | checkpoint 不存在时，计划从 `None` 开始 |
| 固定本次上界 | `WatermarkSnapshot` 在开始时只捕获一次，写入 `SyncPlan.high_watermark` |
| 空增量 | `has_work=False`，不伪造 checkpoint 或最高水位 |
| 配置变化的安全性 | checkpoint 配置版本不一致时拒绝恢复 |
| plan 展示范围 | `SyncPlan` 包含起点、上界、是否有工作、稳定排序字段 |

## 新名词解释

- **增量策略（incremental strategy）**：决定“哪些数据属于本次同步”的规则。
- **起点（start position）**：上一次成功 checkpoint 的位置；本次从它之后开始读取。
- **最高水位（high watermark）**：本轮开始时看到的最后一个位置；本轮只同步到这里。
- **固定边界（fixed boundary）**：运行开始后不再扩大上界，确保不断有新数据时任务也能结束。
- **水位快照（WatermarkSnapshot）**：源端在开始时做的一次只读观察，包含最高水位和是否存在要处理的数据。
- **配置版本**：任务关键规则的版本号。改变增量字段或排序规则后，旧 checkpoint 不能被不加判断地继续使用。

## 本步关键规则

1. 复合水位必须严格排序为“更新时间，再主键”，否则同一时间戳的数据可能漏掉。
2. 所有批次必须受同一个固定 `high_watermark` 限制；运行中新增的数据留给下一次。
3. 空增量不打开读取/写入连接器，Engine 直接以成功状态结束。
4. checkpoint 的类型、任务名、配置版本必须与当前 Job 一致；不一致时拒绝恢复而不是猜测。
5. `SourceWatermarkReader` 只捕获边界，不传输业务行；真正流式读取将在后续源读取器阶段完成。

## 如何验证本步

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

新增测试验证：复合计划固定上界和排序、空增量、主键模式、配置版本变化、错误水位类型。

## 本步知识点总结

- “增量”不是简单记一个时间；它必须是一条稳定、可比较的排序规则。
- 固定上界让一次同步成为有限任务，避免持续追赶实时新增数据。
- checkpoint 与配置版本绑定，防止 schema 或排序规则改变后错误续跑。
- 空增量是成功结果，不是异常；不应创建无意义的数据库连接和写入。

## 学习资料

- [Python dataclasses 官方文档](https://docs.python.org/3.11/library/dataclasses.html)：理解不可变计划与水位快照。
- [Python Protocol 官方文档](https://docs.python.org/3.11/library/typing.html)：理解数据库边界读取适配器的合同。
- [Python datetime 官方文档](https://docs.python.org/3.11/library/datetime.html)：理解带时区时间水位。

## 面试题与参考答案

### Q1：为什么需要固定 high watermark？

**答**：如果本轮同步一边读取一边把新产生的数据加入范围，源端持续写入时任务可能永远无法结束。开始时固定上界后，本轮只处理一个有限区间，新增数据由下一轮处理，既保证可结束也不丢数据。

### Q2：为什么复合水位要用更新时间加主键？

**答**：很多记录更新时间精度相同。只保存时间戳，恢复时无法准确区分同一时间点已处理和未处理的记录；加稳定主键后可形成全序，读取条件和 checkpoint 都不会漏边界数据。

### Q3：为什么配置版本变化要阻止恢复？

**答**：若增量字段、主键或排序规则变了，旧 checkpoint 的语义就可能不同。继续使用会造成漏数或重复，因此要求明确 reset 或重新初始化。

### Q4：空增量为什么算成功？

**答**：它表示源端在本次范围内没有变化，系统完成了正确检查。把它视为错误会制造无意义告警；跳过连接器也减少资源消耗。

## 下一步预告

第 8 步应实现源读取器：让它根据 `SyncPlan` 的起点、固定上界和排序字段流式产生 `RecordBatch`；真实数据库适配器仍须在数据库技术选型确认后实现。

# 第 11 步：目标连接器与写入器——批量幂等写入

## 本步目标

实现 `InMemoryTargetConnector` 和 `InMemoryTargetWriter`。它们是本地验证版的目标端适配器：按配置的目标唯一键执行批量 upsert，保证重复写同一业务键时更新而不是新增；整批校验通过后才原子提交，并在提交后返回 `WriteResult`。

## 与需求文档逐项比对

| 需求 | 本步实现 |
|---|---|
| 目标批量写入 | `write_batch` 以 `RecordBatch` 为单位写入 |
| 幂等写入 | 同一 `target_unique_key` 覆盖/合并已有记录，不创建重复行 |
| 目标唯一键 | 写前检查每条记录都有唯一键 |
| 提交成功后推进 checkpoint | Writer 仅在 store 原子提交后返回 `WriteResult`；Engine 随后提交 checkpoint |
| 失败不产生部分写入 | 整批预校验后才写入；任一记录缺唯一键则整批不提交 |
| 并发安全 | `InMemoryTargetStore` 使用锁保护批量合并 |

## 新名词解释

- **目标连接器（TargetConnector）**：按目标端技术创建写入器的模块。
- **upsert**：目标键已存在就更新，不存在就插入的操作。
- **原子提交（atomic commit）**：一批操作要么全部生效，要么全部不生效；不会只成功一半。
- **唯一键（unique key）**：唯一标识一条目标业务记录的字段，本项目用它消除重放产生的重复。
- **事务（transaction）**：真实数据库中实现原子提交的机制；内存版本以锁和替换整张表快照模拟。

## 本步关键设计

1. 写入器先检查整批每条记录都有 `target_unique_key`，再改变存储；因此不会出现“前几条已写、后几条失败”的部分提交。
2. 目标记录通过 `{旧字段, 新字段}` 合并，模拟 upsert 更新配置中映射的字段，同时保留其他已有字段。
3. `WriteResult.highest_committed_position` 只在成功提交后返回，Engine 据此安全推进 checkpoint。
4. store 在锁内构建下一份表快照并一次替换，保证多个写入 worker 并发时不会丢失互不相干的更新。
5. 内存 writer 用于验证语义；真实数据库 writer 必须使用目标数据库的事务和 upsert/merge 语法。

## 如何验证本步

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

新增测试覆盖：重复同键 upsert 不重复、非法批次零部分提交、连接器创建 writer。全部测试也回归了 Engine 的 checkpoint 顺序和背压逻辑。

## 本步知识点总结

- “至少一次读取”必须搭配目标唯一键和 upsert，才能在重试时最终不重复。
- 写入结果不是“请求已经发出”，而是“目标事务已经提交”；只有后者可推进 checkpoint。
- 批量原子性与单条幂等性同时保障恢复正确性。
- 并发写入器必须明确线程安全/连接池策略，不能假设一个连接可被多个线程随意使用。

## 学习资料

- [Python threading 官方文档](https://docs.python.org/3.11/library/threading.html)：锁与线程安全基础。
- [Python Mapping 官方文档](https://docs.python.org/3.11/library/collections.abc.html#collections.abc.Mapping)：字典式数据合同。
- [Python dataclasses 官方文档](https://docs.python.org/3.11/library/dataclasses.html)：不可变 WriteResult。

## 面试题与参考答案

### Q1：为什么目标写入选择 upsert，而不是普通 insert？

**答**：中断恢复或网络超时会让同一批数据被再次发送。普通 insert 会产生重复或唯一键冲突；upsert 以业务唯一键为依据，重复发送会更新同一条记录，从而支持至少一次读取下的最终幂等。

### Q2：为什么 checkpoint 只能在 writer 返回后推进？

**答**：writer 返回代表目标端已完成原子提交。如果提前推进，写入失败时恢复会跳过未落库数据；如果提交后、checkpoint 前失败，重跑会重放但 upsert 能保证结果正确。

### Q3：如何保证批量写入失败不出现部分数据？

**答**：内存版先预校验整批唯一键，之后在锁内构建下一份状态再替换；真实数据库版会在一个事务中执行批量 upsert，异常时回滚整个事务。

### Q4：真实数据库 writer 选型前要问什么？

**答**：要确认目标是 PostgreSQL/MySQL 等哪种数据库及版本、唯一键/主键是否存在、upsert/merge 语法、连接池上限、事务隔离级别、批量参数限制和死锁重试策略。这些决定 SQL 和并发安全设计。

## 下一步预告

第 12 步应实现 checkpoint 仓库与运行状态仓库的持久化模型，替换目前仅供演示的内存实现，并补充重试与错误治理。

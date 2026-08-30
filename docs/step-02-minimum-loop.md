# 第 2 步：跑通最小闭环——同步引擎

## 本步目标

实现 `SyncEngine`，按既定顺序串联接口：

```text
创建运行记录 → 校验 → 获取任务锁 → 读取 checkpoint → 制定计划
→ 流式读取批次 → 幂等写入目标 → 提交 checkpoint → 保存最终状态
```

本步的 `demo.py` 使用纯内存演示适配器。它只是用字典模拟源端、目标端和 checkpoint，不会连接真实数据库、文件或网络。

## 为什么要有 Engine

`SourceReader`、`TargetWriter` 和 `CheckpointRepository` 各自只做一件事；但没有任何一个组件知道它们必须按什么顺序协作。Engine 是**核心调度器**：它不关心具体数据库，只依赖这些接口合同，并把正确的调用顺序固化下来。

## 这一步修正的一处接口

`CheckpointRepository.commit` 改为接收 `JobSpec`、`SyncPlan` 和 `WriteResult`。

原因：写入结果只知道“某一批写到了哪里”，而 checkpoint 还需要任务编号、固定上界和配置版本。将这三个对象都传入，接口才拥有创建完整 checkpoint 所需的信息。这是先搭接口、再跑闭环时发现并修正合同的正常过程。

## 如何运行演示

在 PowerShell 中进入项目目录后执行：

```powershell
$env:PYTHONPATH = "src"
python -m syncctl.demo
```

预期输出：

```text
status=succeeded; read=2; written=2
```

含义是：两条模拟订单被读取并写入内存目标，运行成功。这个结果证明了 Engine 已按“校验、计划、读取、写入、checkpoint”的顺序完成最小闭环；它**不代表**已经完成真实数据库同步。

## 新名词解释

- **依赖注入（dependency injection）**：Engine 在创建时接收校验器、读取器连接器、写入器连接器等依赖，而不是自己写死具体数据库。这使测试和替换实现更容易。
- **适配器（adapter）**：把接口合同接到某一项具体技术上的对象。`DemoReader` 和 `DemoWriter` 是内存适配器；以后可替换成 MySQL 或 PostgreSQL 适配器。
- **编排（orchestration）**：规定多个模块的调用顺序和状态转换，本项目由 `SyncEngine` 完成。
- **任务锁（job lock）**：保证同一任务同一时刻只有一次运行，防止两个运行实例同时推进 checkpoint。
- **finally**：Python 的清理区。即使同步失败，Engine 也会在这里释放已获得的任务锁。

## 本步关键规则

1. 校验发现错误时，任务失败，且不会获取锁或访问源/目标数据。
2. 先获取任务锁，再读取 checkpoint 和生成计划。
3. 每个批次必须先成功写入目标端，再提交 checkpoint。
4. 任意未处理异常都会把 Run 标记为失败；锁仍会释放。
5. Demo 的写入按源主键覆盖字典项，模拟 upsert 的“重复写入不重复计数”特性。

## 本步知识点总结

- 接口定义完成后，第二步应该先做“编排顺序”，而不是急着接数据库。
- Engine 依赖抽象接口，符合**依赖倒置**：高层业务规则不依赖低层数据库细节。
- checkpoint 的安全推进顺序是恢复正确性的核心。
- 内存演示是**测试替身**，用来验证流程，而不是生产数据库方案。

## 学习资料

- [Python Protocol 官方文档](https://docs.python.org/3.11/library/typing.html)：理解接口合同和结构化子类型。
- [Python dataclasses 官方文档](https://docs.python.org/3.11/library/dataclasses.html)：理解不可变运行状态对象。
- [Python try 语句官方文档](https://docs.python.org/3.11/reference/compound_stmts.html#the-try-statement)：理解异常处理和 `finally` 清理。

## 面试题与参考答案

### Q1：Engine 为什么不直接依赖 MySQL 客户端？

**答**：Engine 的职责是保证同步顺序和状态，而不是执行某种数据库语法。通过 `SourceConnector` 和 `TargetConnector` 接口，它可以在不改 Engine 的情况下切换 MySQL、PostgreSQL 或内存测试替身；这降低耦合，也方便单元测试。

### Q2：为什么 checkpoint 在 write_batch 之后提交？

**答**：只有目标端事务提交成功，才说明数据确实同步完成。若读到数据时就推进 checkpoint，进程在写入前崩溃会漏数；若写成功但 checkpoint 未保存，恢复会重放，而 upsert 会保证最终不重复。

### Q3：最小闭环为什么使用内存适配器？

**答**：此阶段要验证的是编排和状态顺序，不是数据库驱动。内存适配器不引入网络、账号、数据库安装等变量，能快速证明接口真的能被串联。真实数据库接入是下一阶段的独立任务。

### Q4：Engine 捕获异常后为什么还必须释放锁？

**答**：如果锁没有释放，后续重试任务会误以为仍有任务运行，造成无法恢复。`finally` 确保无论成功、校验失败还是异常，已经获得的锁都会被清理。

## 下一步预告

第 3 步将实现配置文件读取和 `validate` 的真实校验规则；仍先使用本地配置与内存替身，不连接真实数据库。

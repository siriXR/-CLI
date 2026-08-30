# 第 6 步：任务编排器——把用户命令变成受控同步任务

## 本步目标

实现 `TaskOrchestrator`。它位于 CLI 与 Engine 之间，负责根据任务名取得配置、先预检再计划、把同步交给 Engine、查询运行状态，以及查询/重置 checkpoint。

它不直接读取数据库记录、不执行批量写入，也不保存具体元数据；这些工作仍由 Engine、连接器和仓库接口负责。

## 与需求文档逐项比对

| 需求 | 编排器处理方式 |
|---|---|
| 通过任务名执行命令 | `JobCatalog.get_job` 查找 `JobSpec`，未知任务返回明确错误 |
| `validate` | 调用预检器并返回完整报告 |
| `plan` 不写目标端 | 先预检，成功后读取 checkpoint、生成只读 `PlanPreview` |
| plan 展示风险 | 将预检 warning 一并放入 `PlanPreview` |
| `sync` | 查找 Job 后交由已存在的 Engine 执行 |
| `status` | 委托 RunRepository 查询 runId |
| checkpoint 查询与重置 | 查询最新 checkpoint；重置解析水位并生成带操作者的审计请求 |
| 配置不安全时阻止执行 | plan 遇到 error 级预检问题直接拒绝，不产生计划 |

## 新名词解释

- **任务编排器（orchestrator）**：负责安排多个模块调用顺序的组件。它像项目经理，不亲自搬数据，但决定谁在何时做什么。
- **计划预览（PlanPreview）**：同步范围和风险提示的组合。用户在 `plan` 中既看范围，也看索引等风险。
- **审计请求（CheckpointResetRequest）**：高风险操作的结构化记录，包含任务、目标位置、配置版本、操作者和时间。
- **水位文本**：管理员在 reset 命令中输入的位置。主键模式使用一个值；复合水位使用 `ISO-8601 时间|主键`，例如 `2026-08-30T08:00:00+00:00|42`。

## 本步关键设计

1. `plan` 必须先预检；有 error 级问题时不会调用 planner。
2. warning 不阻塞计划，但随 `PlanPreview` 返回，满足“显示风险”的需求。
3. `sync` 交给 Engine；运行状态、任务锁和 checkpoint 提交顺序仍只有一个执行核心。
4. checkpoint reset 由 CLI 的 `--confirm` 护栏进入；编排器补充操作者和时间，仓库负责持久化审计。
5. 复合水位重置要求带时区的 ISO-8601 时间，避免时区歧义。

## 如何验证本步

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

新增测试验证：计划先预检、预检错误阻止 plan、sync 委托 Engine、复合水位 reset 解析、未知任务拒绝。

## 本步知识点总结

- CLI、编排器和 Engine 是三个不同层次：CLI 处理输入输出，编排器处理用例顺序，Engine 执行一次同步。
- 计划不是简单查询；它必须携带预检风险，帮助使用者在写数据前发现问题。
- 高风险管理动作应保存“谁、何时、将什么改成什么”的审计上下文。
- 预检失败应尽早阻止，不要让无效任务进入读取与写入阶段。

## 学习资料

- [Python Protocol 官方文档](https://docs.python.org/3.11/library/typing.html)：理解编排器依赖接口而非具体数据库。
- [Python datetime 官方文档](https://docs.python.org/3.11/library/datetime.html)：理解带时区时间与 ISO-8601 解析。
- [Python UUID 官方文档](https://docs.python.org/3.11/library/uuid.html)：理解计划和运行的唯一标识。

## 面试题与参考答案

### Q1：TaskOrchestrator 与 Engine 有什么区别？

**答**：TaskOrchestrator 是用例层，负责按任务名查配置、控制 validate/plan/sync 的入口、处理 checkpoint 管理；Engine 是执行层，负责一次同步中读取、写入、锁、状态和 checkpoint 提交的顺序。分开后 CLI 不会直接碰执行细节，Engine 也不依赖配置来源。

### Q2：为什么 plan 要先预检？

**答**：计划使用的增量字段、目标唯一键和连接权限都可能无效。先预检能避免对错误配置给出看似可信的计划；error 直接阻止，warning 随计划展示给用户。

### Q3：为什么 reset 要求带时区的时间？

**答**：复合水位依赖精确排序。没有时区的时间在不同机器或夏令时环境下可能指向不同瞬间，导致漏数或重放范围错误。因此强制 ISO-8601 加时区。

### Q4：为什么通过接口注入 JobCatalog 和仓库？

**答**：编排规则不应该绑定 JSON 文件、内存字典或某一种数据库。通过接口，测试能用替身，生产可换成配置缓存或持久化元数据，而用例逻辑不变。

## 下一步预告

第 7 步应实现“运行时装配”：读取 JSON 配置，创建预检器、planner、Engine 和 TaskOrchestrator，让 CLI 的 `validate`、`plan`、`sync` 从同一个入口运行内存演示任务。真实数据库连接器仍作为之后的独立步骤。

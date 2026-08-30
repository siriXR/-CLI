# 第 15 步：CLI 启动装配——从命令到完整应用

## 本步目标

新增真实进程入口。现在可执行 `python -m syncctl --config <文件> --state-dir <目录> <命令>`；入口负责解析进程级参数、加载配置、创建状态库和事件日志，再将业务子命令交给已有 `SyncCtlCli`。

## 与需求文档逐项比对

| 需求 | 本步实现 |
|---|---|
| CLI 命令 | 使用既有 `validate`、`plan`、`sync`、`status`、`checkpoint show/reset` 子命令 |
| 配置文件 | `--config` 必填，复用 JSON 配置校验与环境变量密钥引用 |
| 状态与日志 | `--state-dir` 下创建 `checkpoints.sqlite3`、`runs.sqlite3`、`events.jsonl` |
| 退出码 | 成功为 0；业务失败为 1；配置问题为 2；查询不存在资源为 3 |
| 不偏离能力边界 | 没有已安装的 PostgreSQL/MySQL 驱动时，预检产生 `DRIVER_NOT_AVAILABLE`，不会假装同步成功 |

## 新名词解释

- **启动装配（composition root）**：程序最外层集中创建并连接所有模块的地方。业务模块不用自己创建数据库、日志或配置对象。
- **进程级参数**：影响整个程序的参数，例如配置路径和状态目录；它们放在子命令前面。
- **状态目录**：CLI 在本机保存运行记录、检查点和事件日志的目录。
- **依赖注入**：把连接器、日志器等对象从外部传进 Engine，而不是让 Engine 自己决定用哪个实现。

## 命令格式

```powershell
$env:PYTHONPATH = "src"
python -m syncctl --config examples/jobs.json --state-dir .syncctl-state validate --job orders-to-analytics
```

安装为包后也可使用：

```powershell
syncctl --config examples/jobs.json --state-dir .syncctl-state status --run <runId>
```

> 当前示例配置使用 PostgreSQL，但项目尚未安装数据库驱动适配器。因此 `validate` 会明确报 `DRIVER_NOT_AVAILABLE`；这是保护机制，不是成功连接。`status` 与 `checkpoint show` 仍可读取本地持久化状态。

## 模块连接关系

```text
main.py
  ↓
runtime.build_service()
  ├─ JsonConfigurationLoader
  ├─ PreflightValidator
  ├─ IncrementalPlanner
  ├─ SyncEngine
  │   ├─ SQLite checkpoint repository
  │   ├─ SQLite run repository
  │   └─ JSONL event logger
  └─ TaskOrchestrator → SyncCtlCli
```

## 如何验证

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
python -m compileall -q src
```

新增测试验证：入口能创建持久化状态依赖；未安装的驱动会在预检阶段被阻止；新进程仍能通过 `status --run` 读取此前保存的运行记录。

## 本步知识点总结

- 启动装配让业务逻辑保持可测试：测试可替换 `RuntimeIntegrations`，而不是依赖真实数据库。
- 清晰地拒绝未支持的数据库比“看似成功、实际没同步”可靠得多。
- SQLite 状态目录使 CLI 的查询命令跨进程、跨重启可用。
- 真正支持 PostgreSQL/MySQL 时，只需实现并注册检查器、水位读取器、源连接器和目标连接器，不应改 Engine。

## 学习资料

- [Python argparse 官方文档](https://docs.python.org/3.11/library/argparse.html)：命令行参数解析。
- [Python packaging entry points](https://packaging.python.org/en/latest/specifications/entry-points/)：安装后生成 `syncctl` 命令。
- [Python pathlib 官方文档](https://docs.python.org/3.11/library/pathlib.html)：安全处理配置和状态文件路径。

## 面试题与参考答案

### Q1：为什么要单独做启动装配，而不在 CLI 类里直接创建数据库连接？

**答**：CLI 只应负责解析命令和输出结果；创建依赖属于最外层。这样 Engine 和编排器依赖接口，单元测试可替换为内存实现，新增数据库驱动也不需要修改命令解析逻辑。

### Q2：示例配置写了 PostgreSQL，为什么工具现在不直接执行？

**答**：架构和接口已准备好，但真实驱动、连接池、SQL 方言和超时参数都必须按具体数据库验证。当前入口在预检中明确报驱动不可用，避免产生“同步成功”的假象。这是面向生产的失败安全设计。

### Q3：本地状态目录有什么风险？

**答**：它适合单机 CLI，但多机运行会各自看到不同状态。未来应把检查点和运行库替换成共享元数据数据库，并升级进程内锁为分布式锁；接口边界已经预留。

## 下一步预告

第 16 步建议实现内存演示连接器的完整运行时适配与可执行示例配置，先让所有命令在无外部数据库时完成一次真实闭环；之后再选择并接入一种真实数据库驱动。

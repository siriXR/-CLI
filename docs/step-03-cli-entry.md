# 第 3 步：CLI 入口模块——命令、退出码与需求边界

## 本步目标

实现 CLI（命令行界面）入口 `SyncCtlCli`。它只负责四件事：解析用户输入、校验危险操作的确认参数、调用应用服务、打印结果和返回退出码。

CLI **不**负责：读取 YAML/JSON 配置、连接数据库、写 SQL、执行同步算法或保存 checkpoint。这些职责分别属于后续的配置模块、连接器和 Engine。这样不会把所有代码堆在“命令行文件”里。

## 与需求文档逐项比对

| 需求命令 | 本步实现 | 是否已经真实连接数据库 |
|---|---|---|
| `syncctl validate --job <任务名>` | 已实现参数解析、服务调用和校验失败退出码 | 否 |
| `syncctl plan --job <任务名>` | 已实现参数解析、服务调用和只读语义边界 | 否 |
| `syncctl sync --job <任务名>` | 已实现参数解析、调用 Engine 对应服务、依据 Run 状态返回退出码 | 否 |
| `syncctl status --run <runId>` | 已实现 UUID 参数与未找到退出码 | 否 |
| `syncctl checkpoint show --job <任务名>` | 已实现 | 否 |
| `syncctl checkpoint reset --job <任务名> --to <位置> --confirm` | 已实现；`--confirm` 缺失时拒绝执行 | 否 |

需求中的“配置文件加载”和“真实数据库连接”还不存在，因此当前 CLI 通过 `CliApplicationService` 接口调用上层服务。下一步实现配置模块后，才可以把 `--job orders` 映射为磁盘上的真实 JobSpec。

## 新名词解释

- **子命令（subcommand）**：一个主程序下的动作名称，例如 `syncctl sync` 里的 `sync`。
- **退出码（exit code）**：命令执行完交给操作系统的数字。`0` 表示成功，非 `0` 表示失败，定时任务可以据此判断是否告警或重试。
- **UUID**：通用唯一标识符，是一种几乎不会重复的编号。本项目用它作为 `runId`。
- **适配器（adapter）**：把命令行这种外部输入转换成程序内部服务调用的层；`SyncCtlCli` 就是适配器。
- **服务接口（CliApplicationService）**：CLI 允许调用的业务能力清单。它让 CLI 不必知道配置、数据库或 Engine 的内部细节。

## 退出码约定

| 退出码 | 含义 | 例子 |
|---:|---|---|
| `0` | 成功 | 同步成功、校验无错误、找到 checkpoint |
| `1` | 业务执行或校验失败 | `validate` 返回错误级问题、Run 状态失败 |
| `2` | 命令用法错误 | 缺少必填参数、未知子命令、漏传 `--confirm` |
| `3` | 找不到资源 | 指定 `runId` 或任务 checkpoint 不存在 |

## 安全设计：为什么 reset 强制 `--confirm`

重置 checkpoint 会改变下次同步的起点，可能造成大范围重放或错误跳过。`--confirm` 是命令行中的明确确认信号；真正的 checkpoint 重置服务在后续还必须记录操作者、旧值、新值和时间。

## 如何验证本步

在 PowerShell 中执行：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

测试覆盖了：`sync` 成功分发、`validate` 的失败退出码、缺失 `--confirm` 时拒绝执行、找不到 Run 时返回退出码 `3`。

## 本步知识点总结

1. CLI 是“输入和输出适配器”，不是业务核心。
2. 退出码是 CLI 与定时系统、持续集成系统之间的机器可读合同。
3. 高风险命令需要显式确认，避免误操作。
4. 先用服务接口隔离配置和数据库，能保证 CLI 不因基础设施变化而重写。

## 学习资料

- [Python argparse 官方文档](https://docs.python.org/3.11/library/argparse.html)：子命令、必填参数、自动帮助信息。
- [Python sys.exit 官方文档](https://docs.python.org/3.11/library/sys.html#sys.exit)：退出码如何传递给操作系统。
- [Python UUID 官方文档](https://docs.python.org/3.11/library/uuid.html)：唯一运行编号的含义。

## 面试题与参考答案

### Q1：为什么 CLI 不直接调用数据库？

**答**：CLI 的职责是适配用户输入和操作系统输出；数据库读取、写入与 checkpoint 是业务和基础设施职责。通过 `CliApplicationService`，CLI 可以独立测试，并且未来替换配置来源或数据库实现时不需要修改命令解析逻辑。

### Q2：为什么要设计退出码，而不只打印一行“失败”？

**答**：人可以读日志，定时调度和持续集成系统需要读取退出码。`0/1/2/3` 分别表达成功、业务失败、参数错误、资源不存在，调用方能够据此决定是否重试、告警或提示用户修正参数。

### Q3：为什么 checkpoint reset 要 `--confirm`？

**答**：checkpoint 决定下一次从哪里开始同步。错误重置可能带来大规模重放或漏数风险，因此要求使用者在命令中显式确认，并在后续实现审计记录。

### Q4：现在为什么不能把 CLI 直接作为生产命令运行？

**答**：需求要求 `--job` 从 YAML/JSON 配置找到任务，同时还需真实数据库连接器。这两个模块尚未实现。现在已完成 CLI 的命令合同和分发逻辑；下一步补配置加载和应用服务装配后，才会得到可操作真实任务的生产入口。

## 下一步预告

第 4 步建议实现 YAML/JSON 配置读取、`JobSpec` 映射和基础校验，再由应用服务把 CLI、Engine 和具体依赖装配起来。

# 第 9 步：转换与校验——把源记录安全变成目标记录

## 本步目标

实现 `MappingBatchTransformer`，并将它接入 Engine 的“读取 → 转换/校验 → 写入”路径。它依据 Job 中的字段映射选择字段、执行显式命名转换、检查必填字段，并产出目标记录或结构化错误。

## 与需求文档逐项比对

| 需求 | 本步实现 |
|---|---|
| 字段重命名与字段选择 | `FieldMapping(source_field, target_field)` |
| 基础类型转换 | `string_to_integer`、`string_to_decimal`、`integer_to_decimal` |
| 必填字段校验 | `required=True` 时拒绝 `None` 或空字符串 |
| 错误带源主键、字段和原因 | `Issue` 记录 source primary key、field name、error code |
| 默认不静默跳过 | `fail_run` 时抛出批次转换错误，Engine 将 Run 标记失败 |
| 显式允许跳过 | `report_and_skip` 时保留有效记录、报告无效记录 |
| 不泄露敏感值 | 错误报告只保存字段名、主键和错误码，不保存 payload 值 |
| 写入前转换 | Engine 已在调用 target writer 前调用 transformer |

## 新名词解释

- **字段映射**：把源字段换名、选择后写入目标字段的规则。
- **值转换**：把一个值改成另一种类型，例如文本 `"12"` 转为整数 `12`。
- **脏数据**：不符合规则、不能安全处理的单条记录，例如必填字段为空或格式错误。
- **fail_run**：默认策略；遇到脏数据，整次任务失败，避免悄悄丢失数据。
- **report_and_skip**：明确选择的策略；记录错误后跳过脏数据，并继续写入有效数据。
- **错误报告器**：接收结构化错误元数据的接口；生产环境可接文件、数据库或监控平台。

## 本步关键设计

1. 转换名称必须显式配置；未知转换被拒绝，不做猜测性自动转换。
2. 转换器会保留每条记录的 `source_position` 和源主键，供 checkpoint 和错误定位使用。
3. `fail_run` 时批次不会交给目标写入器；Engine 记录失败数量、报告错误并结束为 `FAILED`。
4. `report_and_skip` 时只有有效记录进入目标写入器；错误记录必须经过 `BatchErrorReporter`，不能静默消失。
5. 本步只实现内置的基础转换。复杂清洗、脱敏规则与脚本表达式不属于 MVP。

## 如何验证本步

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

新增测试覆盖：字段重命名、文本转整数、必填字段失败、报告并跳过、未知转换。测试也会回归 Engine 与之前所有模块。

## 本步知识点总结

- 配置驱动的转换比在同步流程中硬编码字段更可维护。
- 数据质量策略必须显式：默认失败保护正确性，跳过只能经业务同意并保留报告。
- 转换错误应有机器可读 code 和可定位主键，但不能带原始敏感值。
- 转换器应位于源读取器之后、目标写入器之前，形成清晰数据管道。

## 学习资料

- [Python decimal 官方文档](https://docs.python.org/3.11/library/decimal.html)：理解十进制定点数和金额转换。
- [Python dataclasses 官方文档](https://docs.python.org/3.11/library/dataclasses.html)：理解不可变批次与转换结果。
- [Python exceptions 官方文档](https://docs.python.org/3.11/library/exceptions.html)：理解业务异常的建模。

## 面试题与参考答案

### Q1：为什么默认 fail_run，而不是默认跳过脏数据？

**答**：同步系统最怕“看起来成功，但数据悄悄少了”。默认失败能尽早暴露数据质量问题；业务若接受跳过，必须显式使用 `report_and_skip`，并保留源主键和原因用于补偿。

### Q2：为什么转换要有名字，而不自动把字符串转数字？

**答**：自动转换会掩盖语义错误，比如订单号是数字字符串但不应变成数值。显式转换名让配置可审计，预检也能验证源/目标类型是否支持该转换。

### Q3：report_and_skip 时 checkpoint 能推进吗？

**答**：可以，但前提是业务明确接受该记录不写入，并且错误已被可靠记录。此时跳过是有审计的业务决策，而不是系统静默丢数；如果业务要求零丢失，应使用默认 fail_run。

### Q4：为什么错误报告不保存原始 payload？

**答**：payload 可能含个人信息、密码或交易敏感字段。排查通常需要主键、字段名和错误码即可；需要查看原值时应回源端按最小权限查询。

## 下一步预告

第 10 步应实现目标连接器与写入器：按目标唯一键进行批量幂等 upsert，并在目标提交成功后才让 Engine 推进 checkpoint。

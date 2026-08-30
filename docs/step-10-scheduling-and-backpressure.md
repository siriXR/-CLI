# 第 10 步：调度与背压——并发写得快，也要可控

## 本步目标

实现 `BoundedWriteScheduler`，并接入 Engine。读取线程持续产出转换后的批次，写入线程池并发执行目标写入；当“正在写入 + 排队等待”的批次数达到容量，下一次提交会阻塞，读取自然减速。

## 与需求文档逐项比对

| 需求 | 本步实现 |
|---|---|
| 支持最大并发度 | `ExecutionOptions.max_concurrency` 决定写入 worker 数 |
| 有界队列 | `ExecutionOptions.queue_capacity` 决定额外等待批次数 |
| 背压 | 容量满时 `submit()` 阻塞，读取器不能无限产生批次 |
| 读写隔离 | 主线程读取/转换；线程池只执行 I/O 型目标写入 |
| 批量写入 | 每个调度单元仍是一个 `RecordBatch` |
| checkpoint 不越过失败批 | Future 可乱序完成，但 Engine 按提交序号依次等待并提交 checkpoint |
| 失败可恢复 | 后方批次即使已写成功但前方失败，checkpoint 仍不越过前方；重启时幂等重放 |

## 新名词解释

- **worker（工作线程）**：专门执行目标写入的后台线程。
- **线程池（thread pool）**：预先限制数量的一组 worker，避免每个批次都创建线程。
- **有界队列**：容量有上限的等待区，防止待处理数据无限占用内存。
- **背压（backpressure）**：下游（写入端）变慢时，上游（读取端）被迫减速的机制。
- **Future**：代表一个后台任务未来结果的对象。它可能先完成，也可能后完成。
- **连续 checkpoint**：只能确认从起点开始、前面没有缺口的完成位置。

## 本步关键设计

1. 总容量 = `max_concurrency + queue_capacity`。例如并发 4、队列 8，最多 12 个批次处于运行或等待状态。
2. 使用 `BoundedSemaphore` 保护容量；每个完成的 Future 归还一个名额，避免无界积压。
3. `ThreadPoolExecutor` 适用于此处的 I/O 型数据库写入并发；CPU 重型转换不应盲目依赖线程池。
4. Engine 按**源读取顺序**从 pending 队列取 Future 并提交 checkpoint，而不是按谁先完成。这样保证前方批失败时 checkpoint 不会跳过它。
5. 并发写入要求目标写入器对配置的并发安全；真实数据库连接器通常需为每个 worker 使用独立连接或受控连接池。

## 如何验证本步

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

新增测试验证：当一个 worker 正在运行且一个批次在队列中时，第三次 submit 被阻塞；任务完成后背压解除；提交序号保持读取顺序；后方批次先写完时 checkpoint 仍按源顺序提交。

## 本步知识点总结

- 高性能不是无限增加线程，而是设置并发和队列两个明确上限。
- 背压的目标是保护内存、源库和目标库，而不是让吞吐无限上涨。
- 目标写入可乱序完成，但 checkpoint 必须按连续顺序推进。
- 对数据库 I/O，有限线程并发通常有用；对 CPU 密集型转换，应另行评估进程或专门计算资源。

## 学习资料

- [Python ThreadPoolExecutor 官方文档](https://docs.python.org/3.11/library/concurrent.futures.html)：Future、线程池与关闭语义。
- [Python BoundedSemaphore 官方文档](https://docs.python.org/3.11/library/threading.html#threading.BoundedSemaphore)：容量控制与阻塞。
- [Python queue 官方文档](https://docs.python.org/3.11/library/queue.html)：线程安全队列的基础概念。

## 面试题与参考答案

### Q1：为什么不直接把并发数调得很大？

**答**：并发受源库连接、目标库锁和连接池、网络、内存限制。无限并发会让排队、超时和错误放大。我们用 worker 数限制实际写入并发，用有界容量限制在途数据，目标变慢时背压自动保护系统。

### Q2：后面的批次先写成功，为什么不立即更新 checkpoint？

**答**：若前面的批次仍失败，直接跳到后方 checkpoint 会把前面未成功的数据永久跳过。我们允许目标写入乱序完成，但只按源顺序确认连续成功的批次；重启时后方已写成功的批会通过 upsert 安全重放。

### Q3：为什么这里用线程池而不是多进程？

**答**：目标数据库写入主要等待网络和数据库响应，是 I/O 密集型任务。线程池能用较低开销重叠这些等待；多进程更适合 CPU 密集型计算，但会增加序列化和资源管理成本。

### Q4：queue_capacity 是不是内存上限？

**答**：它是主要上限之一。总在途批次约为 `max_concurrency + queue_capacity`，峰值数据内存还与批大小、每行平均大小和转换临时对象有关。因此压测时要以这几个参数共同评估。

## 下一步预告

第 11 步应实现目标连接器与写入器：使用目标唯一键完成批量幂等 upsert，并在目标事务提交成功后返回 `WriteResult`，供已完成的连续 checkpoint 机制使用。

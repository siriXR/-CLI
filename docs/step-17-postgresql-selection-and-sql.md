# 第 17 步：PostgreSQL 适配——先固化正确 SQL，再接真实连接

本步按 PostgreSQL 推进。新增了可测试的 SQL 构造器：复合水位使用 `(updated_at, id)` 键集范围和稳定排序；目标端使用 `INSERT ... ON CONFLICT ... DO UPDATE` 实现原子幂等 upsert。动态表名与列名必须通过标识符校验和引用，数据值一律由驱动 `%s` 参数绑定。

## 为什么这样做

- 键集分页避免大偏移量 `OFFSET` 随数据量变慢，也与 checkpoint 的稳定顺序一致。
- `ON CONFLICT` 以目标唯一键解决重复投递；这是重试和崩溃恢复安全的前提。
- SQL 标识符不能像数据值那样参数化，因此必须白名单校验；值继续使用驱动参数绑定。

## 本步范围

已完成 SQL 契约和可选依赖声明；尚未安装 `psycopg` 或连接任何真实数据库。下一小步会实现 Psycopg 连接工厂、只读预检、固定水位执行、流式读取和事务性 `executemany` 写入，并要求你提供本地 PostgreSQL 测试环境或 Docker 授权。

## 面试回答

**为什么复合水位用更新时间加主键？** 同一时刻可能有多行更新，单独用时间会漏掉边界行；加主键后形成全序，读取条件使用严格大于旧 checkpoint、小于等于固定上界，既不漏数也可安全重放。

**为什么要区分标识符和参数？** `%s` 参数只用于值，不能代替表名或列名。表名来自配置仍需验证并引用，避免配置错误或注入风险；记录值由驱动绑定，避免值注入。

## 官方资料

- [Psycopg 连接与事务文档](https://www.psycopg.org/psycopg3/docs/api/connections.html)
- [Psycopg 批量执行文档](https://www.psycopg.org/psycopg3/docs/basic/usage.html)
- [PostgreSQL INSERT / ON CONFLICT 文档](https://www.postgresql.org/docs/current/sql-insert.html)

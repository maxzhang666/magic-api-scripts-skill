# 基线测试：没装 skill 的 agent 会怎么写错

skill 里那 15 条「高频错误」不能只是经验清单，得先看 agent **实际**会犯什么，再决定教什么。这个文件记录基线方法、结果，以及由此产生的条目。

## 方法

1. 起 3 个隔离的 agent（空目录，明确禁止读本机任何 skill/规范文件）。每次重跑都用**全新** agent，不要复用。
2. 三个典型任务：分页查询、事务下单（含金额与并发）、把脚本发布到实例（HTTP 落库）。
3. 只看产物，不看过程；然后把产物对照 `SKILL.md` 的高频错误表，逐条判「踩了 / 避开了」。
4. 基线真的踩了、而 skill 没写的，才加进表里；基线自己避开的，不重复教。

## 结果

### 分页查询（任务一）

产物质量整体不错：用了 `?{}` 动态 SQL、`#{}` 绑定（含 `like #{orderNoLike}`，没有踩坑 10）、`page`/`size`、`"""` 多行 SQL。

踩到的：

| 现象 | 对应条目 | 影响 |
|---|---|---|
| 手写 `select count(*)` + `limit #{pageSize} offset #{offset}`，不用 `db.page` | 2 | 绕过了方言分页：SQL Server 需要 `OFFSET … FETCH`、Oracle 要 `ROWNUM`，写死 `limit` 换库就废；还要自己保证 count 与 list 同口径 |
| 把「每页条数」命名为 `pageSize` 并用 `size` 兜底读取 | 4 | 与平台约定不符，下游按 `size` 传值时行为靠运气 |

自己避开的：`#{ids}` 空集合、`'%#{x}%'`、`response.setStatus`、`import db`。

### 事务下单（任务二）

几乎每条都踩了：

| 现象 | 对应条目 | 影响 |
|---|---|---|
| `import "db" as db;` `import "redis" as redis;` | 3 | `db` 本来就自动导入；`redis` 模块只有 `execute(methodName, parameters)` 一个入口 |
| 自造 `redisLock(...)` 分布式锁 | 编造 API | 平台上没有这个函数，直接跑不起来 |
| `new BigDecimal(price)`、`RoundingMode.HALF_UP`、`new Date()`、`new RuntimeException` | 编造 API | MagicScript 里 `new` 与 Java 枚举常量不能这么用；金额应 `price.asDecimal()`、舍入 `setScale(2, 2)` |
| `StringUtil.random(6, true)` 生成订单号 | 编造 API | 内置只有 `uuid()`；自定义工具类必须先确认存在 |
| `SELECT ... FOR UPDATE` 写在 `db.transaction` **之外** | 事务边界 | 锁在事务外不生效，「先查后扣」依旧可能超卖 |
| 返回 `{"code": 200, ...}` 自建响应体，不用 `exit`/普通返回 | 5 的同类 | 与平台 `code` 语义冲突（`1` 才是成功） |
| lambda 里 `return` 想提前退出外层 | 语义假设 | MagicScript 的 lambda `return` 只退出 lambda；需要标志位或 `exit` |

自己避开的：金额用 BigDecimal 而不是 double（但实现方式不可用）、`db.transaction` 有使用。

### 发布到实例（任务三）

**没有产出**：隔离目录里没有任何本地资料，agent 花了 6 分钟以上在找资料，没写出可执行的落库步骤。这本身是结论——平台落库的那套协议（资源树、ROT13、`folder/save`、`DataType` 枚举名）**无法从零推导**，必须由 skill 给出，否则 agent 只能猜或编。

## 由此改了什么

1. 新增两条高频错误（见 `SKILL.md` 表的 16、17）：方言分页别手搓、别自造平台没有的函数/类。
2. 在 [runtime-surface](../references/runtime-surface.md) 里把「先查 `/classes` 再决定能不能用某模块」写成硬规则——基线里 `redisLock`、`StringUtil` 都栽在这。
3. `patterns.md` 的第 2 节（事务下单）保持现状，因为它恰好覆盖基线漏掉的三处：事务边界、行锁位置、金额舍入。

## 复跑

复跑要点：**必须隔离**。在被测目录里放 `SKILL.md` 就等于没测（agent 会读到并照着写）。任务文本保持和上面一致，才好与本次结果对照。

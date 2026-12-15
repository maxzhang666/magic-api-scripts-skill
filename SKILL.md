---
name: magic-api-script
description: Use when writing, reviewing, debugging or explaining magic-api API/function scripts, MagicScript syntax, `db` SQL markers and dynamic SQL tags, `exit`/`assert` error responses, read-without-lock (NOLOCK) data conventions, or when creating, updating and maintaining APIs on a magic-api 1.x / 2.x / 3.x instance through its HTTP workbench API — including checking a deployment's real modules with `/classes`, probing which syntax it supports, and gating writes behind user approval.
---

# magic-api 脚本与平台操作

一个 skill，覆盖 magic-api 的两半：**写脚本**和**操作平台**。它们不是并列关系——脚本编写是平台操作生命周期里的一个步骤。

```
需求 → 设计契约 → 【写脚本】 → 落库 → 验证 → 迭代 → 维护
                     ↑                    ↑              ↑
                脚本知识            平台操作知识    平台操作知识
```

只有脚本没有落库，等于代码没提交；只有落库不懂脚本，就会写出查不到数据的接口。

脚本侧结论来自 `magic-api 2.2.2` + `magic-script 1.9.0` 的源码对照或实跑验证；标「实测」的都在 `verify/` 有可执行断言。平台操作覆盖 1.x（1.7.5）、2.x、3.x（3.0.1）三套工作台接口。3.0.1 是 2.2.2 的二开，脚本语义同 2.2.2，脚本结论直接适用。1.x 带的是 `magic-script 1.6.x`，用 [兼容性探针](references/compat-probe.md) 让目标部署自己证明（已在 1.7.5 上跑过：14/14 与 1.9.0 一致）。

## 先看生命周期

| 阶段 | 做什么 | 命令 / 读 |
|---|---|---|
| 0 探活 | 版本、管理接口是否开、插件、**真实模块**、资源树、**数据库类型** | `magic_api_guard.py classes`、`tree` → [runtime-surface](references/runtime-surface.md)；数据库类型见 [sql-and-db](references/sql-and-db.md)「读不加锁」 |
| 1 设计契约 | 定输入/输出/失败码；类型、必填、默认值进 API 定义 | [context-and-result](references/context-and-result.md) |
| 2 写脚本 | 实现 | [syntax](references/syntax.md)、[sql-and-db](references/sql-and-db.md)、[patterns](references/patterns.md)、模块签名见 [runtime-surface](references/runtime-surface.md) |
| 3 落库 | 建分组、建接口、填参数与选项 | `magic_api_guard.py --mode write api`（预览→批准） |
| 4 验证 | 调真实接口，先分流是脚本错还是落库错 | `magic_api_guard.py --mode destroy run`（会执行业务逻辑，先确认参数） |
| 5 迭代 | 读当前实体 → 合并 → 写回 | `magic_api_guard.py --mode write update` |
| 6 维护 | 迁移、锁定、搜索、导出、删除 | `magic_api_guard.py search/move/lock/delete`（删/锁要 `--mode destroy`） |
| 7 换部署 | 语法与平台能力自证 | `magic_api_guard.py --mode destroy probe --group /沙箱` → [compat-probe](references/compat-probe.md) |

没有实例可连时只做 1–2，交付完整脚本 + 部署前提，并写明「未在目标运行时验证」。

## 四条硬约束

1. **执行环境是 `magic-script`，不是 Node/浏览器。** 没有 `console`、`require`、`fetch`、`Promise`、`function(){}` 匿名函数，也没有 C 风格 `for(;;)`。
2. **业务失败不靠 HTTP 状态码。** `ResponseModule` 没有 `setStatus`，`response.json()` 固定 `ResponseEntity.ok()`。失败用 `exit code, msg[, data]` 或 `assert 条件 : code, msg[, data]`。
3. **类型、必填、默认值、正则校验写在 API 定义里。** 脚本里引用参数名不代表它已转换类型或一定存在。
4. **查询默认不加共享锁（数据规范）。** SQL Server 每个表引用写 `WITH (NOLOCK)`；MySQL、PostgreSQL、Oracle 的普通读本来就不阻塞写，不加；DB2 非分页查询加 `WITH UR`；库不支持就不加。写入的目标表、事务里决定写入的读、要求结果精确的读不加。细则见 [sql-and-db](references/sql-and-db.md)「读不加锁」。

## 高频错误（全部实测踩过）

| # | 错误写法 | 正确写法 | 实测症状 |
|---|---|---|---|
| 1 | `body.name` 读 query 参数 | 参数名直接是变量：`name` | `body` 只在请求体能解析出非 null 时才有 |
| 2 | `db.selectInt("select count(1)...")` + 手拼 `limit` | `return db.page(sql)` | 自动取 `page`/`size`、自动 count、返回 `{total,list}` |
| 3 | `import db;` | 不用 import | `autoImportModule` 默认 `"db"`；`request`/`response`/`http`/`env`/`log` 才需要 |
| 4 | `body.page` 当分页参数 | 直接用 `page`、`size`（**不是 `pageSize`**） | `DefaultPageProvider` 按这两个名字取 |
| 5 | `response.setStatus(400)` | `exit 400, '参数错误'` | 该方法不存在 |
| 6 | `<choose>/<when>/<otherwise>` | `<if>` / `<elseif>` / `<else>` | 抛 `MagicAPIException: SQL解析错误` |
| 7 | 前端值 `order by ${sortField}` | 列名+方向分开走白名单 | [patterns](references/patterns.md) 第 3 节 |
| 8 | `id in (#{ids})`，ids 为空 | 包条件判空 + fail-closed | 实测输出 `in ()`，SQL 语法错误 |
| 9 | 插入后 `select ... where 单号=...` 查主键 | `db.insert(sql, 'id')` 直接返回 | 白跑一次往返 |
| 10 | `'%#{name}%'` | `concat('%', #{name}, '%')` | 引号内标记**不解析**，永远查不到 |
| 11 | `pageSize` 当分页参数名 | `page` + `size` | 内部类 `Page` 默认就这两个 |
| 12 | `price::decimal` | `price.asDecimal()` | `::decimal` 未注册，返回 `null` |
| 13 | `[..].sort()` / `.reverse()` / `'x'.length` | `sort((a,b)=>a-b)` / `.reserve()` / `length()` | 无参报错、方法不存在、属性不存在 |
| 14 | 落库 body 用表单类型 | `application/octet-stream` + ROT13(Base64(JSON)) | 返回 `code:-1, message:null` |
| 15 | 参数类型写 `int` | `DataType` 枚举名 `Integer` | 落库 `code:-1` |
| 16 | 手写 `count(*)` + `limit #{size} offset #{offset}` | `db.page(sql)` | 绕开方言：SQL Server 要 `OFFSET…FETCH`、Oracle 要 `ROWNUM`，写死 `limit` 换库就废（基线测试里 agent 就是这么写的） |
| 17 | 自造平台没有的函数/类：`redisLock(...)`、`StringUtil.random(...)`、`new BigDecimal(...)`、`RoundingMode.HALF_UP` | 先跑 `guard classes` 看真实模块；金额 `price.asDecimal()` + `setScale(2, 2)`；订单号 `uuid()` | 基线测试里这三类全部踩中，脚本保存成功但一调用就报错 |

后两条来自 [基线测试](verify/baseline.md)：那是**没装 skill 的 agent** 实际写出来的东西。

## 平台操作要点

两个工具：`scripts/magic_api_guard.py`（**唯一写入口**，零依赖）和 `scripts/magic_api_client.py`（底层，只读可直接用）。

### 门禁：写操作必须先给用户看变更

涉及删除的必须用户同意，涉及修改的必须让用户看到改了哪里。这不是自觉，是硬门禁：

```bash
export MAGIC_URL=http://host/magic/web      # = 站点根 + context-path + magic-api.web，不一定是 /magic/web
export MAGIC_TOKEN=...                      # 实例开了登录时

# 读：直接看，不需要批准
python3 scripts/magic_api_guard.py tree
python3 scripts/magic_api_guard.py show --id <id>

# 写：第 1 步只出预览（不会执行），拿摘要
python3 scripts/magic_api_guard.py --mode write update --id <id> --script-file new.ms
#   -> 打印字段级 diff + 「待批准：… --approve 3f9a1c2b7d40」
# 第 2 步：用户看过并同意后，把摘要加回去
python3 scripts/magic_api_guard.py --mode write update --id <id> --script-file new.ms --approve 3f9a1c2b7d40
```

规则：

| 级别 | 包含 | 需要 |
|---|---|---|
| 只读 | `tree`/`find`/`show`/`search`/`config`/`audit` | 无 |
| `write` | 建/改分组、建/改接口与函数、迁移 | `--mode write` + `--approve <摘要>` |
| `destroy` | 删除、锁定、解锁、**调用已发布接口** | `--mode destroy` + `--approve <摘要>` |

调用已发布接口放在 `destroy` 级：它会真的执行脚本——写库、扣库存、调外部接口，不可撤销，和删除同级。

- **`--allow-group /sandbox`**：给写操作加分组白名单。设了它就只能在列出的分组路径（含子路径）下写，数据源一律拒绝。线上操作务必带上，这是防止「顺手改到别的分组」的机制。
- 授权码：guard 每次运行生成一次性 nonce，先 `arm()` 再 `grant(level, nonce)`。**没有 nonce 的 `grant()` 直接失败**，所以「自己 import 客户端绕一下」不再是随手一行代码。
- 摘要 = 本轮计划（操作 + 目标 + 载荷）的 sha256 前 12 位。**计划一变摘要就变**，改了参数必须重新预览、重新批准。
- `--mode` 默认 `ro`：连批准也不放行。
- 每次执行写进审计日志（默认 `~/.cache/magic-api-guard/audit.jsonl`，用 `audit` 子命令看）。
- `magic_api_client.py` 现在只有只读 CLI（`login`/`config`/`tree`/`show`/`search`）。写函数保留给 guard 调用，未授权时抛 `GateError`。

### 最容易绊住的

- **先认版本。** `GET {web}/config.json` 的 `version`：1.x、2.x、3.x 是三套工作台接口（3.x 保存是明文 JSON，1.x 连 `/resource` 都没有），客户端自动切换；手写请求时按 [workbench-api](references/workbench-api.md) 对应章节。
- **保存 body 各版本不同。** 2.x 是 ROT13(Base64(JSON)) + `application/octet-stream`，用表单类型会被 Spring 提前消费成空串，症状是 `code:-1, message:null`；1.x、3.x 是明文 JSON。接口选项：1.x 是 `option` 字符串，2.x/3.x 是 `options` 数组。
- **文件类型必须与分组类型一致。** 2.x 服务端抛 `ClassCastException`；1.x 服务端不拦，错放后函数会混进接口列表。
- **URL = 站点根 + `prefix` + 分组 path 链 + 文件 path**。改分组 path 会让该分组下所有接口 URL 一次性全变。
- **更新用「读当前实体再合并」**，接口和分组都是整体覆盖，凭记忆重建会丢参数定义、选项，分组还会被移到根。1.x 分组冲突时服务端不更新却返回成功，要回读确认。
- **动作类接口发参数、别发 JSON**：3.0.1 的前端对 delete/move/lock 发 JSON body，服务端却按 request param 绑定，发 JSON 一律回 `1007`。文件保存才发 JSON。
- **权限按实例配置，不按版本。** 有的账号能建能改能锁、却不能删也不能解锁（`-10`）。**动手前拿一次性分组试删**；确认不了就别锁——锁了自己解不开。建的东西删不掉时改成 `exit 0, '…待清理'` 交给管理员。
- **只在自己建的沙箱里做实测。** 用户没明确放行的分组，一个写操作都不要做；「建个文件夹」不等于「可以建接口/迁移/锁定」。

完整流程（建/改/调试/迁移/锁/搜索/导出/删除）见 [workbench-api](references/workbench-api.md)；1.x 与 3.x 的差异各在 [workbench-api-1x](references/workbench-api-1x.md)、[workbench-api-3x](references/workbench-api-3x.md)，只在对应版本时打开。

## 路由表

**写脚本时**

| 任务涉及 | 读 |
|---|---|
| 语法边界、类型字面量、`::` 转换、`import`、循环、lambda、集合方法矩阵、null/越界 | [references/syntax.md](references/syntax.md) |
| 上下文变量、模块导入、返回值包装、`exit`/`assert`/code 语义 | [references/context-and-result.md](references/context-and-result.md) |
| SQL 标记、动态标签、`db` 方法、分页/缓存/多数据源/单表 API、事务、注入防护 | [references/sql-and-db.md](references/sql-and-db.md) |
| 改改就能用的完整脚本（分页查询、事务下单、动态报表、出站 HTTP、跨脚本调用） | [references/patterns.md](references/patterns.md) |

**操作平台时**

| 任务涉及 | 读 |
|---|---|
| 建/改/删/迁移/锁定/搜索/导出、请求体加密、错误码、函数调用约定 | [references/workbench-api.md](references/workbench-api.md) |
| 目标部署是 1.x / 3.x 时的接口差异 | [workbench-api-1x](references/workbench-api-1x.md) / [workbench-api-3x](references/workbench-api-3x.md) |
| 换了个部署、要确认语法是否通用 | [references/compat-probe.md](references/compat-probe.md) |
| 确认这个部署到底有哪些模块、方法签名 | [references/runtime-surface.md](references/runtime-surface.md) |
| 直接敲命令 | `python3 scripts/magic_api_guard.py --help` |

## 交付前自查

脚本侧：参数名与 API 定义一致、无 `query` 假设 · 值条件全 `#{}` 且不写进引号 · 空集合 fail-closed · 分页用 `db.page` · 读查询按库类型处理 NOLOCK，例外场景不加 · 失败用 `exit`/`assert` 不伪造成功 · 金额不经过 `double` · 插件模块已确认注册 · 跨脚本只传位置参数。

平台侧：先看 `config.json` 的版本和 `web`/`prefix` · 2.x 落库用 octet-stream + ROT13 · 文件类型匹配分组类型 · 参数类型写 `DataType` 枚举名 · 接口和分组更新都走读-合并-写回 · 改 `path` 后已通知调用方 · 删分组前确认过子树 · 并发编辑用了锁 · 线上临时资源已删除或已失效并标记。

## 证据与复跑

```bash
bash verify/run.sh              # 语法与 SQL：59 条断言
python3 verify/workbench_e2e.py # 平台协议：29 条，起真实实例
python3 verify/client_protocol.py # 三套协议的分发：37 条，不起实例
python3 verify/guard_test.py    # 门禁与探针：63 条，不起实例
python3 verify/client_e2e.py    # 客户端生命周期：39 条（2.2.2）
MAGIC_API_VERSION=1.7.5 python3 verify/client_e2e.py   # 同一流程跑 1.x：40 条

换版本后重跑，就知道哪几条结论过期了。官方文档部分条目旧于实现，已知冲突列在 [context-and-result](references/context-and-result.md) 的「文档与实现冲突」；语法坑集中在 [syntax](references/syntax.md) 结尾。冲突时以目标部署实际运行结果为准。

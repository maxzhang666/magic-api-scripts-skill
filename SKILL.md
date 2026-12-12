# magic-api 脚本与平台操作

一个 skill，覆盖 magic-api 的两半：**写脚本**和**操作平台**。它们不是并列关系——脚本编写是平台操作生命周期里的一个步骤。

```
需求 → 设计契约 → 【写脚本】 → 落库 → 验证 → 迭代 → 维护
                     ↑                    ↑              ↑
                脚本知识            平台操作知识    平台操作知识
```

只有脚本没有落库，等于代码没提交；只有落库不懂脚本，就会写出查不到数据的接口。

所有结论来自 `magic-api 2.2.2` + `magic-script 1.9.0` 的源码对照或实跑验证；标「实测」的都在 `verify/` 有可执行断言。

## 先看生命周期

| 阶段 | 做什么 | 命令 / 读 |
|---|---|---|
| 0 探活 | 版本、管理接口是否开、插件、资源树 | `magic_api_client.py tree` → [workbench](references/workbench-api.md) |
| 1 设计契约 | 定输入/输出/失败码；类型、必填、默认值进 API 定义 | [context-and-result](references/context-and-result.md) |
| 2 写脚本 | 实现 | [syntax](references/syntax.md)、[sql-and-db](references/sql-and-db.md)、[patterns](references/patterns.md) |
| 3 落库 | 建分组、建接口、填参数与选项 | `magic_api_client.py api` |
| 4 验证 | 调真实接口，先分流是脚本错还是落库错 | `magic_api_client.py run` |
| 5 迭代 | 读当前实体 → 合并 → 写回 | `magic_api_client.py update` |
| 6 维护 | 迁移、锁定、搜索、导出、删除 | `magic_api_client.py move/lock/search/delete` |

没有实例可连时只做 1–2，交付完整脚本 + 部署前提，并写明「未在目标运行时验证」。

## 三条硬约束

1. **执行环境是 `magic-script`，不是 Node/浏览器。** 没有 `console`、`require`、`fetch`、`Promise`、`function(){}` 匿名函数，也没有 C 风格 `for(;;)`。
2. **业务失败不靠 HTTP 状态码。** `ResponseModule` 没有 `setStatus`，`response.json()` 固定 `ResponseEntity.ok()`。失败用 `exit code, msg[, data]` 或 `assert 条件 : code, msg[, data]`。
3. **类型、必填、默认值、正则校验写在 API 定义里。** 脚本里引用参数名不代表它已转换类型或一定存在。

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

## 平台操作要点

工具：`scripts/magic_api_client.py`，零依赖。

```bash
export MAGIC_URL=http://host/magic/web      # 含 magic-api.web 前缀
export MAGIC_TOKEN=...                      # 实例开了登录时
python3 scripts/magic_api_client.py tree
```

四条最容易绊住的：

- **落库 body 是 ROT13(Base64(JSON))**，且必须 `Content-Type: application/octet-stream`。用表单类型会被 Spring 提前消费成空串，症状是 `code:-1, message:null`。
- **文件类型必须与分组类型一致**，否则 `ClassCastException`。
- **URL = 分组 path 链 + 文件 path**。改分组 path 会让该分组下所有接口 URL 一次性全变。
- **更新用「读当前实体再合并」**，别凭记忆重建整个实体——会丢参数定义和选项。

完整流程（建/改/调试/迁移/锁/搜索/导出/删除）见 [workbench-api](references/workbench-api.md)。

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
| 直接敲命令 | `python3 scripts/magic_api_client.py --help` |

## 交付前自查

脚本侧：参数名与 API 定义一致、无 `query` 假设 · 值条件全 `#{}` 且不写进引号 · 空集合 fail-closed · 分页用 `db.page` · 失败用 `exit`/`assert` 不伪造成功 · 金额不经过 `double` · 插件模块已确认注册 · 跨脚本只传位置参数。

平台侧：落库用 octet-stream + ROT13 · 文件类型匹配分组类型 · 参数类型写 `DataType` 枚举名 · 更新走读-合并-写回 · 改 `path` 后已通知调用方 · 删分组前确认过子树 · 并发编辑用了锁。

## 证据与复跑

```bash
bash verify/run.sh              # 语法与 SQL：50 条断言
python3 verify/workbench_e2e.py # 平台协议：29 条，起真实实例
python3 verify/client_e2e.py    # 客户端生命周期：28 条
```

换版本后重跑，就知道哪几条结论过期了。官方文档部分条目旧于实现，已知冲突列在 [context-and-result](references/context-and-result.md) 的「文档与实现冲突」；语法坑集中在 [syntax](references/syntax.md) 结尾。冲突时以目标部署实际运行结果为准。

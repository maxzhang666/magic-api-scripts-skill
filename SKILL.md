---
name: magic-api-script
description: Write, review, explain, or debug API, function, and dynamic SQL scripts for this magic-api project. Use when working with MagicScript, magic-api script modules, request context, or db SQL markers.
---

# magic-api 脚本编写规范

当任务要求编写、修改或排查本项目 magic-api 接口脚本、函数脚本或 SQL 动态片段时使用本 Skill。目标平台不是 Node.js 或浏览器，脚本由项目依赖的 `magic-script` 执行；本仓库当前将其版本固定为 `1.9.0`。

本仓库当前版本为 magic-api `2.2.2`，依赖的 MagicScript 为 `1.9.0`。编写前先识别脚本类型，再按需读取附属参考；部署版本、插件和自定义模块可能与仓库不同。

## 按需参考

- [MagicScript 语法与核心模式](references/language-and-core-patterns.md)：脚本语法边界、经过仓库源码验证的模式和不确定语法的处理流程。
- [请求上下文与内置模块](references/request-context-and-modules.md)：API 请求变量、模块能力、返回值和出站 HTTP。
- [SQL、事务与数据安全](references/sql-and-data-safety.md)：SQL 标记、参数绑定、动态 SQL 标签、事务与安全审查。
- [编写与验证流程](references/authoring-and-verification.md)：需求澄清、实现步骤、边界测试和交付说明。

默认先读本文件；只有任务涉及相应主题时才加载参考文档。不要把一个参考文档里的示例当作适用于所有脚本类型。

## 开始前确认

1. 先确定目标是 API 脚本、函数脚本还是 SQL 动态片段。不同执行入口传入的上下文可能不同。
2. 以当前部署的 magic-api 版本、编辑器补全和运行时调试结果为准。不要因为语法看起来像 JavaScript，就假定标准 JS/ES、Node.js 全局对象或第三方库可用。
3. 内置模块以本项目代码为准；插件模块和自定义模块只有在目标部署已安装、注册后才能使用。对版本或运行环境不确定的 API，先查项目源码、模块提示或现有脚本，不要臆造。
4. 不确定某项语法或方法是否受支持时，优先使用编辑器补全和目标运行时调试验证；不要仅凭 JavaScript 外观推断兼容性。

## API 脚本上下文

普通 API 请求执行时，接口参数和路径参数会按名称放入脚本上下文，因此可按标识符读取；路径参数同时可从 `path` 变量读取。项目还提供：

| 变量 | 含义 |
| --- | --- |
| `body` | 已解析的请求体；仅在请求体存在时设置 |
| `header` | 已验证的请求头映射 |
| `path` | 路径参数映射 |
| `cookie` | Cookie 上下文对象 |
| `session` | Session 上下文对象 |

不要把 query 参数假设成特殊的 `query` 对象：查询参数作为已声明的 API 参数直接注入脚本上下文。请求参数、请求体及路径参数的校验配置应在 API 定义中完成，不要只依赖脚本内判断。

脚本执行结果会作为接口结果交给项目的结果处理器。正常返回业务值时，用 `return` 明确表达结果；只有需要自定义 HTTP 响应行为时才使用 `response` 模块。

## 默认模块

本项目自动配置以下常用模块；具体 Bean 可被应用自定义配置替换：

- `db`：数据库操作。常用方法包括 `select`、`selectOne`、`selectValue`、`selectInt`、`count`、`insert`、`update`、`page`、`transaction` 和 `table`。`select` 返回列表，`selectOne` 返回单行或 `null`，`update` 返回受影响行数，`insert` 返回生成的主键。
- `request`：`get()` 获取请求对象；`getValues(name)`、`getHeaders(name)` 读取多值参数或请求头；`getClientIP(...)` 获取客户端 IP；`getFile(name)` / `getFiles(name)` 获取上传文件。
- `response`：`json(value)`、`text(text)`、`page(total, values)`、`download(value, filename)`、`image(value, mime)`、`redirect(url)`，以及 `addHeader`、`setHeader`、`end` 等响应操作。
- `http`：通过 `connect(url)` 创建调用；可链式使用 `param`、`header`、`body`、`method`、`expectString` / `expectBytes`，最后调用 `get`、`post` 等方法或 `execute`。
- `env`：`get(key)` 或 `get(key, defaultValue)` 读取 Spring 配置。

Redis、MongoDB、Elasticsearch、Nebula 等模块来自可选插件或扩展，生成脚本前应确认目标应用是否引入并启用相应插件。

## 数据库与 SQL

`db` 的 SQL 方法接受 SQL 字符串；需要独立传参时可传参数映射。普通 SQL 字符串支持以下项目级标记：

- `#{expression}`：求值后作为 JDBC 绑定参数，支持集合展开。优先用于值条件，避免拼接造成 SQL 注入。
- `?{condition, sql fragment}`：条件为真时保留后面的 SQL 片段，否则移除。条件应来自脚本上下文。
- `${expression}`：求值后直接拼接进 SQL 文本，不是安全的参数绑定。绝不可将用户输入、请求参数或未校验的外部数据直接放入；表名、列名等不能绑定的位置须使用严格白名单映射。
- SQL 动态节点支持项目解析器识别的 MyBatis 风格标签（如 `<if>`、`<where>`、`<set>`、`<trim>`、`<foreach>`）；按项目解析器语法编写，不要假定任意 MyBatis 功能都支持。

示例：使用绑定参数读取一条记录，`id` 来自 API 参数定义。

```javascript
var userId = id;
return db.selectOne("select id, name from users where id = #{userId}");
```

使用事务时传入 MagicScript 回调；项目代码明确支持箭头回调形式：

```javascript
return db.transaction(() => {
    db.update("update accounts set status = #{status} where id = #{id}");
    return db.selectOne("select id, status from accounts where id = #{id}");
});
```

事务回调抛出异常时会回滚；正常结束时提交。把所有需要原子提交的数据库操作放在同一回调内。

## 编写与检查流程

1. 先确定输入、输出、必填/可选字段及错误行为；复用 API 参数和请求体定义的类型、必填校验。
2. 先用 `db` 绑定参数执行数据库操作，再组织结果；避免把 SQL 值插入字符串，也避免无必要的全表查询。
3. 使用平台变量和已注册模块；不要导入 JavaScript 包、访问 `process`/`window` 等宿主对象，除非目标应用明确提供了对应扩展。
4. 确认所有分支都能返回预期结果，空查询、缺省参数和失败路径有明确处理；不要吞掉异常或伪造成功结果。
5. 优先在 magic-api 编辑器中检查语法补全并运行调试请求。验证真实部署提供的模块和数据源，不以普通 JavaScript linter 的通过作为脚本正确性的依据。
6. 如果无法连接目标运行时，说明哪些行为尚未验证，避免把静态检查描述成运行成功。

## 仓库依据

本规范对应本仓库 `pom.xml` 的 `magic-script.version`，`RequestHandler` 的上下文构造与脚本返回处理，`SQLModule` / `BoundSql` / `TextSqlNode` 的 SQL 行为，以及 `MagicModuleConfiguration` 和各模块类公开的默认接口。应用配置、插件版本和自定义 Bean 可能改变运行时能力；出现冲突时以目标部署的实际注册和编辑器提示为准。

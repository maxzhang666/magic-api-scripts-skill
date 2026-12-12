# 上下文、返回值与失败表达

## API 脚本拿到的变量

`RequestHandler.invoke` 的执行顺序决定了可用变量。按源顺序：

1. `wrap` 指定的参数包裹对象（API 选项 `WRAP_REQUEST_PARAMETERS` 配置了才有）。
2. API 参数 / query / form 参数：**按参数名逐个放进上下文**（`context.putMapIntoContext(parameters)`）。所以 `?id=1` 直接就是变量 `id`。
3. 路径变量：同样按名字放进上下文（`putMapIntoContext(pathVariables)`）。
4. `cookie` — `CookieContext`。
5. `header` — 大小写不敏感的 `Map`（`LinkedCaseInsensitiveMap`）。
6. `session` — `SessionContext`。
7. `path` — 路径变量映射（与第 3 步同一份数据，额外提供一个 `path` 对象名）。
8. `body` — **仅当请求体能被 `HttpMessageConverter` 解析出非 null 值时才设置**。表单、无 `Content-Type`、解析失败都是 `null`。

接口没有 `query`、`params`、`request.query` 这类对象。`Constants.VAR_NAME_QUERY = "query"` 只被 Swagger/SpringDoc 插件用来给参数打 `in: query` 标签，**脚本上下文里没有这个变量**。

参数值此时已被 `doValidate` 按 API 定义的类型转换过（`DataType` 是数字类型时转成 `BigDecimal` 再转目标类型）。原始 query 全是字符串，脚本里不要再当字符串处理。

## 其它脚本类型的上下文

- **函数脚本**：`FunctionMagicDynamicRegistry` 用调用方 `context.getRootVariables()` 新建上下文，再按函数定义顺序把实参绑定到参数名。没有 `header`/`cookie`/`session`/`body`，除非调用方自己传。
- **表达式校验**：`RequestHandler.doValidate` 里 `context.set(EXPRESSION_DEFAULT_VAR_NAME, value)`，即变量名固定为 `value`，其它参数也放进去了。
- **定时任务 / 插件回调**：上下文由插件定义，不要照搬 API 脚本的假设。

## 返回值与结果包装

`RequestHandler.response()` 的判定顺序：

| 脚本返回 | 结果 |
|---|---|
| `ResponseEntity`（`response.json/text/image/download` 的返回） | **原样返回**，绕过包装 |
| `ResponseModule.NullValue`（`response.end()` / `response.redirect()`） | 返回 `null`，不写任何东西 |
| 其它任意值 | `resultProvider.buildResult(requestEntity, value)` 包成 `{code, message, data, timestamp, executeTime}` |

`exit` 也被这里处理：`ResultProvider.buildResult` 检测到 `ExitValue` 后取前三个值当 `code`、`message`、`data`。

分页结果是 `PageResult { total, list }`，由 `ResultProvider.buildPageResult` 生成——它成为 `data` 的内容，不是顶层字段。

`DefaultResultProvider` 构造时读 `magic-api.response` 配置项：配了自定义响应脚本，就用那段脚本重新渲染（上下文有 `code`/`message`/`data`/`apiInfo`/`request`/`response`/`timestamp`/`requestTime`/`executeTime`）；没配就用 `JsonBean`。所以**返回结构的最终形态取决于部署配置**，脚本侧只负责给出 `code/message/data` 三段语义。

### 平台内置 code

| code | 常量 | 含义 |
|---|---|---|
| `1` | `RESPONSE_CODE_SUCCESS` | 成功 |
| `-1` | `RESPONSE_CODE_EXCEPTION` | 异常 |
| `0` | `RESPONSE_CODE_INVALID` | 参数/请求体/path/header 校验失败 |

自定义业务 code 由项目自己约定；不要复用 `0`/`1`/`-1` 表示别的含义。

## 业务失败怎么写

**HTTP 状态码在 magic-api 里不由脚本控制。** `ResponseModule` 只有 `json`/`text`/`page`/`download`/`image`/`redirect`/`addHeader`/`setHeader`/`getOutputStream`/`end`，**没有 `setStatus`**；`json()` 固定 `ResponseEntity.ok()`。

正确做法：

```javascript
// 参数问题：用平台内置的 0，或项目约定的业务码
assert quantity > 0 : 0, 'quantity 必须为正数';

// 业务拒绝：exit code/message，可选第三段 data
if (stock < quantity) {
    exit 4001, '库存不足', { goodsId: goodsId, available: stock };
}
```

`assert` 的条件为假时抛 `MagicScriptAssertException`，`RequestHandler.processException` 捕获后直接用它带的 code/message 构建结果——**不会**被记成堆栈错误。而普通异常（`throw`、空指针、SQL 报错）在两处都有兜底：`ResultProvider.buildResult(Throwable)` 对 `MagicScriptException` 走 `buildException`，否则 `code = -1`。所以：

- 可预期的业务失败 → `exit` / `assert`。
- 真正异常 → 让它抛出去，平台的异常处理会记录并返回；**不要 `catch` 后 `return` 一个"成功"形状**，那会把故障伪装成正常。
- 需要在失败时同时记录上下文 → `catch` 里用 `log.error` 记一笔再 `throw`，不要吞。

## 模块清单与显式导入

`MagicAPIAutoConfiguration.setupMagicModules` 注册所有带 `@MagicModule` 注解的 bean；`MagicAPIProperties.autoImportModule` 默认值是 `"db"`，只有列在里面的模块会被 `MagicScriptEngine.addDefaultImport`。

| 模块 | 默认自动导入 | 说明 |
|---|---|---|
| `db` | **是** | `SQLModule` |
| `log` | 否 | 注册成 `DynamicModuleImport(Logger.class, ctx -> LoggerFactory.getLogger(scriptName))`，即 SLF4J `Logger`，日志器名是脚本名。方法按 SLF4J 用法：`log.info('x={}', x)`、`log.error(...)` |
| `request` | 否 | `RequestModule` |
| `response` | 否 | `ResponseModule` |
| `http` | 否 | `HttpModule`，内部是 `RestTemplate` |
| `env` | 否 | `EnvModule`，`get(key[, default])` 返回字符串 |

插件模块（`redis`、`mongo`、`es`、`nebula`、`task`、`component`）只有部署引入依赖并启用后才注册。看到 monorepo 里有插件源码 ≠ 运行环境注册了模块。

| 插件 | 依赖 | 注册的模块名 | 说明 |
|---|---|---|---|
| Redis | `magic-api-plugin-redis` + `spring-boot-starter-data-redis` | `redis` | `RedisModule implements DynamicMethod`：脚本里 `redis.get(k)`、`redis.set(k, v)`、`redis.del(k)` 的**方法名直接当 Redis 命令透传**，不是逐个包装成 Java 方法（依据 `RedisModule.execute(methodName, parameters)`；本机无 Redis，未做端到端实测） |
| Mongo | `magic-api-plugin-mongo` | `mongo` | — |
| ElasticSearch | `magic-api-plugin-elasticsearch` | `es` | — |
| Nebula | `magic-api-plugin-nebula` | `nebula` | — |
| 定时任务 | `magic-api-plugin-task` | —（管理界面能力） | 提供任务分组的脚本 |
| component | `magic-api-plugin-component` | —（界面组件） | — |

确认方式：`GET {magic-api.web}/plugins` 返回已启用的插件列表（实测未装插件时是 `[]`）。注册了哪些模块也可以从启动日志里的 `注册模块:xxx -> class` 看。插件缺依赖时模块名根本不存在，脚本里引用它会在解析期就失败。

## 各模块能力

### request（需 `import request;`）

| 方法 | 返回 |
|---|---|
| `request.get()` | `MagicHttpServletRequest`（平台包装，不是 Servlet 原对象） |
| `request.getValues(name)` | `List<String>`，同名参数多值 |
| `request.getHeaders(name)` | `List<String>` |
| `request.getClientIP([其他头名...])` | 客户端 IP 字符串 |
| `request.getFile(name)` / `getFiles(name)` | `MultipartFile` / `List<MultipartFile>`，非 multipart 时为 `null` |

上传文件的字段类型用 `MultipartFile`/`MultipartFiles` 时，`doValidate` 会从参数表里取文件对象，不需要脚本再去 `getFile`。

### response（需 `import response;`）

| 方法 | 行为 |
|---|---|
| `response.json(v)` | `ResponseEntity.ok(v)`，**绕过**默认包装 |
| `response.text(s)` | `text/plain` |
| `response.page(total, list)` | 用 `ResultProvider` 生成 `{total, list}`；手写 count 的场景才需要 |
| `response.download(v, filename)` | `Content-Disposition: attachment`，文件名 URL 编码 |
| `response.image(v, mime)` | 设 `Content-Type` |
| `response.redirect(url)` | `sendRedirect`，等价 `end()` |
| `response.addHeader` / `setHeader` | 写响应头 |
| `response.getOutputStream()` | 直接写流 |
| `response.end()` | 返回 `NullValue`，框架不再输出任何内容 |

常规接口优先 `return 业务值`，不要为了"看起来更像 REST"而手动 `response.json`——那会绕掉项目统一的响应结构。

### http（需 `import http;`）

```javascript
import http;
import 'org.springframework.http.HttpMethod' as HttpMethod;   // method() 需要枚举，通常直接用 get/post

var resp = http.connect('https://api.example.com/orders')
    .header('X-Token', token)
    .param('page', 1)
    .body({ id: 1 })
    .contentType('application/json')
    .expectString()
    .post();
```

- 链式方法：`param`（URL 参数）、`data`（form 参数）、`header`、`method`、`body`（请求体）、`entity`、`contentType`、`expectString`、`expectBytes`。
- 终结方法：`get` / `post` / `put` / `delete` / `head` / `options` / `trace` / `patch` / `execute`，都返回 `ResponseEntity`。默认方法是 GET。
- 默认 `RestTemplate` 注册了一个 `charset=UTF-8` 且 `supports()` 全返回 `true` 的 `StringHttpMessageConverter`——这对中文响应体是有益的，但也意味着非字符串期望类型时要显式 `expectBytes()`。
- 目标 URL 来自可信配置/allowlist。用户可控 URL 会让脚本变成 SSRF 通道。
- 没有 `fetch`，没有 Promise；要并发用 `async`。

### env（需 `import env;`）

`env.get(key)` / `env.get(key, defaultValue)`，读 Spring `Environment`，返回字符串。它**不是**密钥管理工具，不要把它读到的值再返回给调用方。

## 文档与实现冲突

「实测」= 用 2.2.2 / 1.9.0 的 jar 直接跑过。

| 官方文档说法 | 实现 | 依据 |
|---|---|---|
| for 循环注释“不支持 `+=` `-=` `++` `--`” | 支持 | 实测 `var i=0; i+=5; i++;` → `6`；`TokenType.PlusEqual` 在赋值运算符组 |
| `if` 真假值列表把“非空字符串”列为 false | 反了：空串为假，非空为真 | 实测 `if('')` → F，`if('x')` → T；`BooleanLiteral.isTrue` |
| 有 `query` 变量 | 2.2.2 没有 | `Constants.VAR_NAME_QUERY` 只被 swagger/springdoc 插件引用 |
| `log` 是普通模块 | 需 import，但包装的是 SLF4J `Logger`，名字取脚本名 | `MagicAPIAutoConfiguration` 第 268 行 |
| `response` 直接可用 | 需 `import response;` | `autoImportModule` 默认只含 `"db"` |
| `::` 能转 `decimal` | **不能**，未注册，返回 `null` | 实测 `'9.9'::decimal` → `null`；`ClassConverter` 只注册 int/double/long/byte/float/short/string/date |
| `::int` 转换失败抛异常 | 不抛，返回默认值或 `null` | 实测 `'abc'::int` → `null`，`'abc'::int(7)` → `7` |
| 集合有 `reverse()` | 库里拼写是 **`reserve()`**，`reverse()` 不存在 | 实测 `[1,2,3].reverse()` → `NoSuchMethodException` |
| `sort()` 可直接排序 | 必须传比较器 | 实测 `sort()` → `NoSuchMethodException`，`sort((a,b)=>a-b)` 正常 |
| `is_blank` 是字符串方法 | 是**全局函数** | 实测 `'abc'.is_blank()` → `NoSuchMethodException` |
| `sum()` 返回整数 | 返回 `Double` | 实测 `[1,2,3].sum()` → `6.0` |

未逐条对照的条目：遇到写法与行为不一致时，以目标部署的实际运行结果为准，并在交付说明里写明验证方式。

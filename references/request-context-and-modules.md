# 请求上下文与内置模块

## API 请求上下文

普通 API 执行时，`RequestHandler` 校验参数后，将参数映射及路径变量映射按名称放入脚本上下文，并设置下列具名变量：

| 名称 | 来源与可用性 |
| --- | --- |
| API 参数 | 按 API 定义的名称注入；查询参数、表单参数并不保证通过名为 `query` 的专用对象提供。 |
| `path` | 路径变量映射；路径参数同时按名称注入。 |
| `body` | 已解析的请求体；仅当解析结果非 `null` 时设置。请求体结构校验取决于 API 定义及选项。 |
| `header` | 已验证的请求头映射。 |
| `cookie` | 从当前请求构造的 Cookie 上下文。 |
| `session` | 当前请求的 Session 上下文。 |

参数类型、必填、默认值和校验应优先在 API 定义中配置。脚本引用一个参数名并不能保证它必填、已转换类型或一定存在。函数脚本和通过 `magic` 调用的脚本应单独核对调用时传入的上下文，上表不是所有脚本的全局变量清单。

## 本仓库默认模块

这些模块由默认 Spring Boot 配置装配；Bean 替换、缺少依赖、自定义配置或运行时差异都可能改变能力。

| 模块 | 源码中确认的操作 | 注意事项 |
| --- | --- | --- |
| `db` | `select`、`selectOne`、`selectValue`、`selectInt`、`count`、`insert`、`update`、`page`、`transaction`、`table`、缓存/列名转换辅助方法 | 需要已配置数据源。`select` 返回行列表，`selectOne` 返回单行或 `null`，`update` 返回影响行数，`insert` 返回生成主键。 |
| `request` | `get`、`getValues`、`getHeaders`、`getClientIP`、`getFile`、`getFiles` | `get()` 返回平台请求包装类型；文件方法在非 multipart 或无文件时可能返回 `null`/过滤后的列表。 |
| `response` | `json`、`text`、`page`、`download`、`image`、`redirect`、`addHeader`、`setHeader`、`getOutputStream`、`end` | 仅在需要自定义响应时使用。`end()` 会阻止常规结果处理。 |
| `http` | `connect`、`param`、`data`、`header`、`method`、`body`、`entity`、`contentType`、`expectBytes`、`expectString`、`get`、`post`、`put`、`delete`、`head`、`options`、`trace`、`patch`、`execute` | 使用应用配置的 `RestTemplate`，不是浏览器 `fetch`。响应类型和错误行为须在目标部署验证。 |
| `env` | `get(key)`、`get(key, defaultValue)` | 读取 Spring Environment 属性并返回字符串；不要把它当作秘密管理工具或把敏感值返回给 API 客户端。 |

Redis、MongoDB、Elasticsearch、Nebula、task、component 等来自可选插件或应用扩展。使用前确认目标应用引入依赖、完成配置并实际注册模块；仅在 monorepo 中看到插件源码不能证明运行环境启用了它。

## 返回值与自定义响应

普通数据由配置的结果处理器包装。常规 API 优先直接返回业务值。只有确实需要自定义响应形态时才使用 `response.json`、`response.text`、`response.download`、`response.image` 或 `response.redirect`。除非具体响应契约要求，不要同时写响应流并再返回另一份普通 payload。

## 出站 HTTP

目标地址应来自可信配置或严格 allowlist，不接受任意用户提供 URL，避免脚本成为 SSRF 通道。调用前确认 `http` 模块已注册以及目标主机允许访问。模块返回 Spring `ResponseEntity`；具体读取响应体的方法以编辑器提示和运行时为准，不要猜方法名。

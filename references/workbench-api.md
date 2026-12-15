# 通过 HTTP 管理接口（工作台 API）

magic-api 的管理界面背后是一组 REST 接口，可以直接用 HTTP 调用：建分组、建/改/删接口、建函数脚本、锁、迁移、搜索。自动化创建和更新 API 时走这条路，不必手工点界面。

**优先用 `scripts/magic_api_guard.py`，不要手搓加密和 URL。** 它把本文所有步骤封装成了命令，按实例版本区分 1.x 与 2.2.2（更高版本按 2.2.2 处理），并且**写操作必须先出预览、拿摘要、经用户批准**才执行（底层是 `magic_api_client.py`，那个的写函数没有一次性授权码就直接拒绝）。对共享实例务必加 `--allow-group` 限定写入范围，`run`（调用已发布接口）属于 destroy 级：

```bash
export MAGIC_URL=http://host/magic/web      # 必填 = 站点根 + context-path + magic-api.web
export MAGIC_TOKEN=...                      # 实例开了登录时
python3 scripts/magic_api_guard.py tree          # 读：直接看
python3 scripts/magic_api_guard.py --mode write group --name demo --path /demo
#   -> 只打印预览和摘要，不执行；用户同意后把 --approve <摘要> 加回去
```

只有当客户端缺一个子命令、或你在别的语言里实现时，才需要读下面的协议细节。

**本文以 2.2.2 为基准，高于 2.2.2 的版本也按它处理。** 只有两处需要另看：

| 版本 | 读 |
|---|---|
| 1.x（如 1.7.5） | [workbench-api-1x.md](workbench-api-1x.md) |
| 高于 2.2.2 的版本（保存编码、动作接口参数） | [workbench-api-newer.md](workbench-api-newer.md) |

## 先认版本：只有 1.x 与 2.2.2 两类

```bash
curl http://host/magic/web/config.json     # 不需要登录；三个大版本都有
# 1.x => {"version":"1.7.5","web":"/workbench","prefix":"/", ...}
# 更高 => {"version":"3.0.1","web":"<某前缀>/workbench","prefix":null, ...}
```

| `version` | 走哪一节 | 判定依据 |
|---|---|---|
| `1.` | [workbench-api-1x](workbench-api-1x.md) | 没有 `/resource`，分组走 `/group/*` |
| `2.2.2` 及以下 | 本文各节 | 文件保存 body 加密 |
| `3.` 及更高 | 按 2.2.2 处理，只有两处查 [workbench-api-newer](workbench-api-newer.md) | 有 `/resource`，但保存 body 是明文 JSON、动作接口仍要参数 |

- `web` 是管理接口前缀，不一定是 `/magic/web`，也可能**不带前导 `/`**；拼 URL 时按「去尾斜杠 + 补路径」处理。
- `prefix` 是已发布接口的 URL 前缀，可能为 `null`。接口 URL = 站点根 + context-path + `prefix` + 分组 path 链 + 接口 path。
- `resource.prefix` 是**资源存储路径前缀**，不是接口 URL 前缀，别混用。

本文「前提」到「错误码」各节全部在 **magic-api 2.2.2 实跑验证**（Spring Boot 2.7 + H2，`magic-api.web=/magic/web`）。端口、前缀按部署替换。高于 2.2.2 的版本同样适用，例外见 [workbench-api-newer](workbench-api-newer.md)。

## 前提：`magic-api.web` 必须配置

```properties
magic-api.web=/magic/web
magic-api.resource.location=/data/magic-api
```

管理接口只在 `properties.getWeb() != null` 时注册（`MagicAPIAutoConfiguration` 里 `if (base != null)`）。没配 `magic-api.web` 就只有 `/magic/web/index.html` 那套静态页不存在，管理接口也不存在。

全部路径前缀 = `magic-api.web` 的值。下文用 `/magic/web/...` 表示。

## 认证

默认 `DefaultAuthorizationInterceptor` 开启登录，用户名/密码来自 `magic-api.security.username` / `magic-api.security.password`（默认都是 `admin`）。

```bash
# 登录，token 在响应头 Magic-Token 里返回
curl -i -X POST 'http://host/magic/web/login' -d 'username=admin&password=admin'
# => Magic-Token: <token>
```

后续请求带 `Magic-Token` 头。想跳过登录，可在新建/更新接口时把选项 `require_login` 设为 `false`（实测：接口自身可匿名访问，与工作台登录是两回事）。

## 请求体加密（创建/更新接口时必用）

唯一的例外：`POST /magic/web/resource/file/{folder}/save` 的**请求体不是 JSON**，而是：

```
明文 JSON → Base64 → ROT13(仅字母) → 原样放进 body
```

`MagicResourceController.saveFile` 读原始 body → `ROT13Utils.decrypt`（先 ROT13 再 Base64 解码）。

```python
import base64, json

def rot13(s):
    return ''.join(
        chr((ord(c) - 97 + 13) % 26 + 97) if 'a' <= c <= 'z' else
        chr((ord(c) - 65 + 13) % 26 + 65) if 'A' <= c <= 'Z' else c
        for c in s)

def encrypt_entity(obj):
    return rot13(base64.b64encode(json.dumps(obj, ensure_ascii=False).encode()).decode())
```

```bash
curl -X POST 'http://host/magic/web/resource/file/api/save' \
     -H 'Content-Type: application/octet-stream' \
     --data-binary @encrypted.txt
```

- **必须显式给 `Content-Type: application/octet-stream`（或除 `application/x-www-form-urlencoded` 以外的类型）**。实测：用 curl 默认的 `--data-binary` 且不设头时，Spring 会按表单参数消费掉 body，服务端读到空串，`decrypt` 返回空 → `entity == null` → 控制器在 `new JsonBean<>((String) null)` 处空指针，返回 `code:-1`。这是最容易卡住的一步。
- `saveFile` 里 `entity == null` 时返回 `new JsonBean<>(null)`，而 `JsonBean<T>(T data)` 与 `JsonBean(int,String)` 的重载决议在函数式接口场景下会 NPE——所以**看到 `code:-1, message:null` 就等于"body 没送到"**，先查 Content-Type。

## 实体结构

### 接口（`folder=api`，文件后缀 `.ms`）

```json
{
  "id": null,
  "groupId": "752b0842a0864f1d9b8f75cb7dfee076",
  "name": "hello",
  "path": "hello",
  "method": "GET",
  "script": "return 1;",
  "parameters": [],
  "options": [{"name": "require_login", "value": "false"}],
  "headers": [],
  "paths": [],
  "description": ""
}
```

- `id` 传 `null` 新建；传已有 id 更新（同 id 同 path 改 script 即可，实测旧脚本立刻失效、新脚本立刻生效）。
- `method` 必填（`ApiInfoMagicResourceStorage.validate` 里 `notBlank(entity.getMethod(), REQUEST_METHOD_REQUIRED)`）。
- `path` 是相对分组路径的片段，**不带前导 `/`**；`paths` 是额外的别名路径。
- `options` 是 `[{name, value}]`；常用 `require_login`、`default_data_source`、`disabled_unknown_parameter`、`wrap_request_parameters`。可用 `GET /magic/web/options` 列出全部可选名字。
- `parameters` / `headers` / `paths` / `requestBodyDefinition` / `responseBodyDefinition` 对应界面里的参数、请求头、路径变量与请求/响应体结构定义；做类型校验时填在这里，脚本里就不必重复校验。

### 函数脚本（`folder=function`，文件后缀 `.ms`）

同结构，去掉了 `method`/`headers`/`paths`，`parameters` 里按顺序定义形参。脚本里用 `return` 返回给调用方。

### 数据源（`folder=datasource`，文件后缀 `.json`）

`{key, url, driverClassName, username, password, maxRows, type}`，`key` 必填且必须唯一、必须是合法文件名。`key` 就是脚本里的 `db.{key}`。

## 接口清单（实测）

前缀省略，均相对 `magic-api.web`。

| 方法 | 路径 | 作用 | 参数 | 实测返回 |
|---|---|---|---|---|
| POST | `/login` | 登录 | `username`、`password` | 响应头 `Magic-Token` |
| POST | `/resource` | 资源树 | 空 body 也要 POST | `{api: {...}, function: {...}, datasource: {...}}`；**只包含已存在分组的类型** |
| POST | `/resource/folder/save` | 新建/更新分组 | JSON `{id?, name, type, parentId, path}` | `data` = 分组 id；新建时 `id` 可为 `null` 并由服务端生成 |
| POST | `/resource/folder/copy` | 复制分组 | `src`、`target` | `data` = 新分组 id；名字加 `(Copy)`，path 加 `_copy` |
| POST | `/resource/file/{folder}/save` | 新建/更新文件 | 加密 body；可带 `auto=1` | `data` = 文件 id；`auto=1` 且内容未变时直接返回 id 不落盘 |
| GET | `/resource/file/{id}` | 读文件详情 | — | 完整实体（含 script） |
| POST | `/resource/delete` | 删除文件或分组 | `id` | `data: true`；删除后 URL 立即 404 |
| POST | `/resource/move` | 迁移文件/分组 | `src`、`groupId` | `data: true`；迁移后新 URL 立即生效 |
| POST | `/resource/lock` / `/resource/unlock` | 锁定/解锁 | `id` | `data: true`；锁定后写操作返回 `code 1008` |
| POST | `/search` | 全库脚本搜索 | `keyword` | `[{id, text, line}]`，按脚本内容匹配 |
| GET | `/plugins` | 已启用插件 | — | 插件清单 |
| GET | `/options` | 接口选项枚举 | — | `[[value, name, defaultValue]]` |
| GET | `/config.json` | 实例配置 | — | `{version, web, prefix, autoImportModuleList, ...}` |
| POST | `/datasource/jdbc/test` | 测试数据源连通性 | JSON `{driverClassName, url, username, password}` | `data: "ok"` 或异常消息 |
| GET | `/backups` | 备份列表 | `timestamp` | 未启用时 `code 1034` |
| POST | `/backup/full` | 立即全量备份 | — | 同上 |

`folder` 的取值必须和分组的 `type` 一致（`api` / `function` / `datasource`）。

## 关键约束（全部实测踩过）

1. **文件类型必须与分组类型一致。** 往 `type=function` 的分组里存 `folder=api` 会抛 `ClassCastException: ApiInfo cannot be cast to FunctionInfo`（反方向同理）。这是因为控制器按 `folder` 选存储，而 `saveFile` 后面按分组类型取注册表。
2. **`path` 冲突返回 `code 1009`**「该路径已被使用,请换一个路径在试」。同一分组下 `name`+`path` 唯一。
3. **URL 是「分组路径链 + 文件 path」**。分组 `/lc` 下有 `/lc2/sub` 的嵌套，则分组 `/lc2/sub` 里的接口 `deep` 的 URL 是 `/lc2/sub/deep`；分组 `/lc` 里的 `useFn` 是 `/lc/useFn`。分组 `name` 与 `path` 是两回事——URL 只取 `path`。
4. **锁定期间写操作返回 `code 1008`**「当前资源已被锁定，请解锁后在操作。」但**接口照常可调用**（锁只挡写入）。
5. **`resource/delete` 删分组会连带删除子项**，且立即从路由表移除。
6. **`resource/file/{id}` 是 GET**，`resource/delete`/`resource/move`/`resource/lock` 是 POST 且取**表单参数**（不是 JSON body）。
7. **`resource` 树是 POST 且要求有请求体**（哪怕是空串）；GET 会 405。返回的顶层 key **只含已有分组的类型**：全新实例只有 `datasource`，建过 `api` 分组后才出现 `api`。写客户端时不要假设三个 key 都在，用 `.get()` 取。

## 函数脚本的调用约定

接口里引用函数脚本：

```javascript
import '@/f1/double' as double;
return double(21);          // 传位置参数，返回 42
```

- **只接受位置参数**，按 `parameters` 声明顺序依次绑定。实测 `d({times:5})`、`d([5])` 都是 `code:-1`（参数个数/类型不匹配），`d()` 缺参同样失败。
- 路径是「分组 path 链 + 函数脚本 path」，前缀 `@/`。
- 函数内的 `exit` 会以 `MagicExitException` 抛给调用方，终止整个请求。

## 最小可用代码

**别自己抄下面这段**——用 `scripts/magic_api_guard.py`，它已经是验证过的实现：

```python
import sys; sys.path.insert(0, "scripts")
import magic_api_client as m
m.WEB = "http://host/magic/web"

gid = m.save_group("api", "demo", "/demo")
aid = m.save_api(gid, "hello", "hello", "return 1;")
m.update_from_current(aid, script="return 2;")     # 读当前实体再合并，不丢参数
m.run_api("/demo/hello")                            # 调已发布接口
m.delete(aid)
```

只有当你要换语言实现时，才需要照抄下面这个最小闭环（等价于上面四行）：

```python
import base64, json, urllib.parse, urllib.request

BASE = "http://host/magic/web"

def rot13(s):
    return ''.join(chr((ord(c)-97+13)%26+97) if 'a' <= c <= 'z'
                   else chr((ord(c)-65+13)%26+65) if 'A' <= c <= 'Z' else c for c in s)

def enc(obj):
    return rot13(base64.b64encode(json.dumps(obj, ensure_ascii=False).encode()).decode())

def post(path, body, ctype):
    req = urllib.request.Request(BASE + path, data=body.encode(), method="POST")
    req.add_header("Content-Type", ctype)
    req.add_header("Magic-Token", TOKEN)      # 未开登录则省略
    return json.loads(urllib.request.urlopen(req).read())

gid = post("/resource/folder/save",
           json.dumps({"name": "demo", "type": "api", "parentId": "0", "path": "demo"}),
           "application/json")["data"]

aid = post("/resource/file/api/save", enc({
    "id": None, "groupId": gid, "name": "hello", "path": "hello", "method": "GET",
    "script": "return 1;",
    "parameters": [], "options": [{"name": "require_login", "value": "false"}],
    "headers": [], "paths": [], "description": ""
}), "application/octet-stream")["data"]

# 更新：先 GET /resource/file/{id} 拿全量实体，改 script 再写回
detail = json.loads(urllib.request.urlopen(BASE + "/resource/file/" + aid).read())["data"]
detail["script"] = "return 2;"
post("/resource/file/api/save", enc(detail), "application/octet-stream")

# 调用：分组 path 是 demo，文件 path 是 hello
urllib.request.urlopen("http://host/demo/hello").read()

post("/resource/delete", urllib.parse.urlencode({"id": aid}), "application/x-www-form-urlencoded")
```

## 错误码（工作台接口）

| code | 常量 | 含义 |
|---|---|---|
| `1` | `SUCCESS` | 成功 |
| `-1` | `RESPONSE_CODE_EXCEPTION` | 异常（含 body 未送达导致的 NPE） |
| `-2` | `IS_READ_ONLY` | 只读模式 |
| `-10` | `PERMISSION_INVALID` | 无权限 |
| `1001` | `GROUP_NOT_FOUND` | 找不到分组信息 |
| `1007` | `FILE_NOT_FOUND` | 找不到对应文件或分组 |
| `1008` | `RESOURCE_LOCKED` | 资源已锁定 |
| `1009` | `PATH_CONFLICT` | 该路径已被使用 |
| `1010` | `RESOURCE_PATH_CONFLICT` | 资源中[%s]有冲突 |
| `1011` | `MOVE_PATH_CONFLICT` | 移动后路径冲突 |
| `1012` | `REQUEST_METHOD_REQUIRED` | 请求方法不能为空 |
| `1016` | `REQUEST_PATH_CONFLICT` | 接口与应用冲突 |
| `1017` | `SCRIPT_REQUIRED` | 脚本内容不能为空 |
| `1020`/`1021`/`1022` | `DS_URL_REQUIRED` / `DS_KEY_REQUIRED` / `DS_KEY_CONFLICT` | 数据源校验 |
| `1025` | `NAME_INVALID` | 名称含非法字符 |
| `1027` | `FILE_SAVE_FAILURE` | 保存失败（同组重名/非法字符） |
| `1028`–`1031` | `PARAMETER_INVALID` / `HEADER_INVALID` / `PATH_VARIABLE_INVALID` / `BODY_INVALID` | 请求期参数校验 |
| `1034` | `BACKUP_NOT_ENABLED` | 未启用备份 |
| `1035` | `API_NOT_FOUND` | 找不到接口 |
| `1036` | `SAVE_GROUP_PATH_CONFLICT` | 保存后分组路径冲突 |

其余码见 `JsonCodeConstants`。

## 未在本文验证的能力

这些接口存在但没做端到端：

- `POST /push` 与 `receivePush`：集群同步，需要两端都配 `magic-api.secret-key` 与目标地址，签名算法是 `SignUtils.sign(timestamp, secretKey, mode, bytes)`。
- `POST /download` 的 `resources` 参数：`[]` 表示全部；只导部分资源时传 `SelectedResource` 列表。
- `/backup/*`：需要 `magic-api.backup.enable=true` 且配置备份实现，否则统一返回 `code 1034`。
- 2.2.2 的数据库模式资源存储（`magic-api.resource.type=database`）：行为应与文件模式一致，未实测。1.x 的数据库模式可用，上面的 1.x 结论都成立。
- 1.x 的 `/datasource/save`：按源码实现，未建过数据源（避免改动共享实例的配置）。

## 与界面行为等价性

界面本身走的就是这些接口（`magic-editor` 里的 Vue 应用）。因此通过 HTTP 建出来的接口与手工建的无差别：都会经过 `validate`、都会进入路由表、都受锁与权限约束、都写进 `magic-api.resource.location` 指向的目录（文件模式下是 `{type}/{分组路径}/{name}.ms`，上半是 JSON 元数据、`================================` 分隔、下半是脚本正文）。

只读部署（`location` 以 `classpath:` 开头）下写入会返回只读错误，此类环境只能用 HTTP 调用、不能改配置。

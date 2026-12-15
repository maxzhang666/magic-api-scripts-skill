# 3.x 工作台接口（3.0.1，2.2.2 二开）

返回 [workbench-api.md](workbench-api.md)（2.x 与三版共有部分）。

3.0.1 是**私有分支**（内部说是最新的 2.x 二次开发），Maven Central 上最高只有 2.2.2，拿不到它的源码或 jar。依据三处：

1. 3.x 工作台前端（`{web}/assets/index.*.js`）实际发出的请求——它是最权威的客户端。
2. 只读接口实测：`config.json`、`/resource`、`/resource/file/{id}`、`/options`、`/plugins`、`/backup*`、`/classes`、`/todo`。
3. 在一次性分组里做过的写实测：建分组、建接口、调用、更新、迁移、锁定。

## 和 2.x 的差别

| 项 | 3.x（实测） | 2.x |
|---|---|---|
| 资源树 | `POST /resource`，形状同 2.x，多一棵 `json-config`（另有 `api`、`function`、`datasource`） | `POST /resource`，只有三棵 |
| 保存文件 | `POST /resource/file/{type}/save?auto=0`，**明文 JSON**，`Content-Type: application/json` | ROT13(Base64(JSON))，`application/octet-stream` |
| 删除/迁移/锁定 | **仍按 request param 绑定，要发表单**；验证/迁移/锁定都实测通过 | 表单参数 |
| 分组保存 | `POST /resource/folder/save`，**只发** `{id,name,parentId,type,path,paths,options}`——前端会先 `delete children/opened/folder` | 整个 Group 实体 |
| 接口选项 | `options` 数组（同 2.x）；没有 1.x 那种 `option` 字符串 | `options` 数组 |
| 资源存储 | 常见是 `resource.type=database`，表名带版本后缀（见 `config.json`） | 文件或数据库 |

## 前端发 JSON、服务端只认参数（实测踩到）

工作台前端对 delete / move / lock 用的是 `Y.send(url, {id})`，axios 会发 JSON body。但 3.0.1 服务端对应方法签名是 `String id` 这类 request param，JSON body 里的值**绑定不上**，结果是：

| 请求 | 结果 |
|---|---|
| `POST /resource/delete` + `{"id":"<id>"}` | `code:1007`「找不到对应文件或分组」（id 为 null） |
| `POST /resource/delete` + 表单 `id=<id>` | 绑定成功，进入权限判断 |
| `POST /resource/move` + 表单 `src=&groupId=` | `true`，迁移生效 |

所以写客户端时：**文件保存发 JSON，动作类接口发表单**。别照抄前端。

## 写操作行为（实测）

| 操作 | 结果 |
|---|---|
| `folder/save` 建分组（顶层、子分组） | 成功，返回 32 位 id |
| `file/api/save?auto=0` 建接口（带 `Integer` 参数和默认值） | 成功；立即映射成 URL，匿名可调用 |
| 读详情→改 script→写回 | 立即生效；参数定义和默认值保留 |
| `resource/move` 换分组 | 成功；旧 URL 立即 404，新 URL 立即生效 |
| `resource/lock` | 成功；之后保存回 `1008`「当前资源已被锁定」，接口仍可调用 |

## 改坏了怎么退：`/backup*`

3.x 的每个资源都有版本历史，改脚本写错可直接回滚，不必手工恢复。

```bash
# 某资源的备份列表（按时间倒序）
GET  /backup/{id}

# 取某个版本的内容（脚本正文），用来对比或取回
GET  /backup?id={id}&timestamp={createDate}

# 回滚到该版本
POST /backup/rollback   {"id": "...", "timestamp": 1796957796531}

# 全量备份 / 全局备份列表（分页游标是 timestamp）
POST /backup/full
GET  /backups?timestamp=
```

- 备份记录里有 `createBy`（谁改的）、`createDate`、`type`、`name`，`content` 字段在列表里通常是 `null`，正文要单独取。
- 保存时**脚本内容有变化才会记一条**备份；只改名称/参数不产生新版本。
- 回滚属于写操作：经 `guard update` 或直接 `POST` 前都要用户批准。`guard` 目前没有封装回滚，直接调时记得这条路径不走 `/resource/*`。
- `/backup/*` 的权限未必与资源写权限一致；先 `GET /backup/{id}` 试读，比直接回滚安全。

## 断点调试：`/console`（WebSocket）

2.x/3.x 的工作台调试不是普通 HTTP，而是 WebSocket：`ws(s)://<host>/<web>/console`。编辑器用它传断点、单步、变量值和控制台输出。

对自动化的意义：

- **不要为了取变量而改脚本加 `log.info` 再部署**——能连上 console 就直接看变量。
- 但它是有状态的会话，脚本化成本高；一次性排查用 `try/catch` 返回 `e.getMessage()` 更快（见「现状与坑」里 `throwException=false` 那条）。
- 连不上 console 说明部署关了调试或网关不放行 WebSocket，这不影响接口本身。

## 3.x 多出来的接口

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/reload` | 重新加载资源（改完存储后刷新路由表） |
| GET | `/plugins` | 已启用插件（每个部署不同，以响应为准） |
| GET | `/backup/{id}` | 某资源的备份列表 |
| GET | `/backup?id=&timestamp=` | 取某个历史版本的脚本内容 |
| POST | `/backup/rollback {id,timestamp}` | 回滚到历史版本 |
| POST | `/backup/full` | 全量备份 |
| GET | `/backups?timestamp=` | 全局备份列表（分页游标是 `timestamp`） |
| GET/下载 | `/download?groupId=` | 按分组导出 zip |
| POST | `/resource/folder/copy {src,target}` | 复制分组 |
| WS | `/console` | 调试控制台（WebSocket），传断点/变量/控制台输出 |

## 与 2.x 的行为差异（协议层面）

- **`tree` 不含脚本**：要取正文用 `GET /resource/file/{id}`；详情里多了 `createBy`/`updateBy`，`lock` 为 `"1"` 表示已锁。
- **保存走 `?auto=0`**：`auto=1` 是编辑器自动保存语义；程序化保存统一发 `0`。
- **`/options` 比 2.x 多 `disabled_validate_request_body`**：每个部署的选项集合都可能不同，以 `GET /options` 为准。
- **`require_login` 不产生访问控制**：接口级、分组级都设成 `true` 时匿名照样能调。实例没开强制登录（`requireLogin()` 为 false）时这个选项只是标记；要真的挡住得用 `permission` / `role` 或网关。
- **权限按实例配置，不按版本**：同一个 3.x 可以有只读账号、能建不能删的账号、全权限账号。**先探权限再动手**：拿一个一次性分组试建、试删，再决定要不要在线上写。

`config.json` 里的 `web`、`prefix`、`autoImportModule`、`sqlColumnCase`、`throwException`、`responseCodeConfig` 逐部署不同，全部以目标实例返回值为准，不要照抄本文的示例值。

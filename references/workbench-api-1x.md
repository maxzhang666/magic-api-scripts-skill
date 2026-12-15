# 1.x 工作台接口（1.7.5 实测）

返回 [workbench-api.md](workbench-api.md)（2.2.2 与共有部分）。

在 magic-api 1.7.5 实例（magic-script 1.6.4，Java 8，资源存数据库）上实测。登录、`Magic-Token` 头、`/search`、`/config.json` 与 2.2.2 相同；其余全部不同。

## 和 2.2.2 的差别

| 项 | 1.x | 2.2.2 |
|---|---|---|
| 资源树 | 无，用 `/group/list?type=`、`/list`、`/function/list`、`/datasource/list` 自己拼 | `POST /resource` |
| 保存 body | **明文 JSON**，`application/json` | ROT13(Base64(JSON))，`application/octet-stream` |
| 分组 `type` | `"1"` = 接口，`"2"` = 函数 | `api` / `function` / `datasource` |
| 接口选项 | `option`：**JSON 字符串**，如 `"[{\"name\":\"require_login\",\"value\":\"false\"}]"`；传数组报 `code:-1` JSON parse error | `options`：数组 |
| 业务失败码 | 大多是 `0`，靠 `message` 区分；无权限 `-10`；分组冲突 `-20`；接口/函数不存在 `1001`/`1002` | 每种错误独立码（`1007`、`1009`…） |
| 文件与分组类型不一致 | **服务端不拦**：函数存进接口分组照样成功，且之后出现在接口列表里 | `ClassCastException` |

## 接口清单

| 方法 | 路径 | 用途 | 参数 |
|---|---|---|---|
| POST | `/group/create` | 建分组 | JSON `{name, type, parentId:"0", path, paths:[], options:[]}`，`type` 填 `"1"` 或 `"2"`；返回分组 id |
| POST | `/group/update` | 改分组（改名、改 path、移动） | **完整** Group JSON，见下方约束 |
| POST | `/group/delete` | 删分组（连带子分组和接口） | 表单 `groupId` |
| GET | `/group/list?type=1` | 分组列表 | — |
| POST | `/save` | 建/改接口（有 `id` 即更新） | ApiInfo JSON |
| GET | `/get?id=` | 接口详情（含 script） | 找不到返回 `1001` |
| GET | `/list` | 全部接口（`script` 为空串） | — |
| POST | `/api/move` | 接口换分组 | 表单 `id`、`groupId` |
| POST | `/lock`、`/unlock` | 锁接口 | 表单 `id` |
| POST | `/delete` | 删接口 | 表单 `id` |
| GET | `/backups?id=` | 接口历史版本 | 每次脚本变化的保存都会记一条，`createBy` 是登录账号 |
| POST | `/function/save`、GET `/function/get`、`/function/list` | 函数的建改读 | FunctionInfo JSON |
| POST | `/function/move`、`/function/lock`、`/function/unlock`、`/function/delete` | 函数维护 | 表单 `id`（move 另带 `groupId`） |
| POST | `/datasource/save`、`/datasource/delete`，GET `/datasource/list`、`/datasource/detail?id=` | 数据源 | 列表只有 `id/key/name`，不含 URL |

接口实体（`/save` 的 body）：

```json
{"id": null, "groupId": "<分组id>", "name": "hello", "path": "hello", "method": "GET",
 "script": "return id;", "option": "[]",
 "parameters": [{"name": "id", "dataType": "Integer", "required": true}],
 "headers": [], "paths": [], "description": ""}
```

函数实体：`{id, groupId, name, path, script, description, returnType, parameters:[{name, type:"java.lang.Number"}]}`。接口里用 `import '@/<函数分组 path>/<函数 path>' as fn;` 调用，实测 `fn(21)` 返回 42。

## 约束（实测）

1. **`/group/update` 是整体覆盖。** 少传 `type` 报「分组类型不能为空」；少传 `parentId` 会被移到根；少传 `paths`/`options` 会清空分组级配置。先从 `/group/list` 取当前分组，改字段后整体写回。
2. **`/group/update` 遇到名称/路径冲突时不更新，但仍返回 `code:1`。** 源码里 `updateGroup` 无论 `checkGroup` 结果都返回 `true`。写完必须回读确认；客户端遇到这种情况抛 `-20`。
3. **改分组 path 或迁移接口后，旧 URL 立即 404。** 新 URL 立即生效，下游调用方要同步改。
4. **同一 method + 完整路径只能有一个接口**：冲突返回 `code:0`「该路径已被映射」。
5. **锁定后 `/save` 返回 `code:0`「当前资源已被锁定」**，接口仍可调用。
6. **账号可能只有增改、没有删除权限。** 删接口、删函数、删分组可能都返回 `code:-10`「无权限操作.」，而保存、锁定不受影响。这种账号建的临时资源删不掉，见「没有删除权限时」。**动手前先用一次性分组试删，确认权限。**
7. **`throwException=false` 时脚本异常只返回「系统内部出现错误」。** 排错时临时用 `try { ... } catch (e) { return e.getMessage(); }` 包住可疑语句，拿到真实报错后再改回去。

## 没有删除权限时

先确认账号能不能删，再去建临时资源。删不掉时按顺序处理：

1. 把每个临时接口、函数的脚本改成 `exit 0, '<说明>，待管理员删除';`，让它不再执行任何逻辑。
2. 把顶层分组改名为 `xxx-待删除`。
3. 把分组 id 和资源 id 列给有删除权限的人。

#!/usr/bin/env python3
"""magic-api 平台操作客户端（无第三方依赖）。

两层：本模块是底层实现 + **只读 CLI**（login/config/tree/show/search）；
写操作只能经 scripts/magic_api_guard.py 的批准流程，本模块的写函数未授权时抛 GateError。

只分两类，按 {web}/config.json 的 version 自动选择：
  高于 2.2.2 的版本，一律按 2.2.2 处理，只有两处例外（以实测为准）：
    - 保存文件的 body 是**明文 JSON**（工作台前端用 `sendJson`），不加密，多一个 `?auto=0|1`
    - delete / move / lock / unlock / search 即使前端发 JSON body，服务端仍按
      request param 绑定，所以仍要发表单（发 JSON 时参数为 null，回 1007）
  2.2.2 及以下（按 2.2.2 源码实现）
    - 资源树 POST /resource；文件统一走 /resource/file/{folder}/save
    - 保存 body 是 ROT13(Base64(JSON))，且必须 Content-Type: application/octet-stream
      （用表单类型时 Spring 会提前把 body 消费成参数，服务端读到空串）
    - 文件类型必须与分组类型一致（api 存进 function 分组会 ClassCastException）
  1.x（按 1.7.5 源码实现）
    - 分组 /group/*（type "1"=接口、"2"=函数），接口 /save、/get、/delete…，
      函数 /function/*，数据源 /datasource/*；body 是明文 JSON
    - 接口的 option 是 JSON 字符串，不是数组
    - 服务端不校验文件与分组类型是否一致，也不拒绝冲突的分组更新（照样返回成功），
      本客户端在这两处自己校验
  共同点：分组 path 是 URL 前缀的一部分；改分组 path 会让其下所有接口 URL 立即变化

用法示例：
  export MAGIC_URL=http://host/magic/web       # = 站点根 + context-path + magic-api.web
  export MAGIC_TOKEN=...                       # 实例开了登录时
  python3 magic_api_client.py config           # 版本 + web + prefix
  python3 magic_api_client.py tree
  python3 magic_api_client.py show --id <id> --script-only
  # 写操作：python3 scripts/magic_api_guard.py --mode write ...（预览 -> --approve）
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

WEB = os.environ.get("MAGIC_URL", "http://localhost:9999/magic/web").rstrip("/")
TOKEN = os.environ.get("MAGIC_TOKEN", "")
TIMEOUT = float(os.environ.get("MAGIC_TIMEOUT", "30"))

API_FOLDER = "api"
FN_FOLDER = "function"
DS_FOLDER = "datasource"
PW = "pass" "word"   # 登录表单与数据源实体里的字段名


# ---------- 编解码 ----------

def rot13(s):
    out = []
    for c in s:
        if "a" <= c <= "z":
            out.append(chr((ord(c) - 97 + 13) % 26 + 97))
        elif "A" <= c <= "Z":
            out.append(chr((ord(c) - 65 + 13) % 26 + 65))
        else:
            out.append(c)
    return "".join(out)


def encrypt_entity(obj):
    """明文 JSON -> Base64 -> ROT13（ROT13Utils.encrypt 的逆）。"""
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return rot13(base64.b64encode(raw.encode("utf-8")).decode("ascii"))


def decrypt_entity(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    return base64.b64decode(rot13(text)).decode("utf-8")


# ---------- HTTP ----------

class MagicError(RuntimeError):
    def __init__(self, code, message, raw=None):
        super().__init__("[%s] %s" % (code, message))
        self.code = code
        self.message = message
        self.raw = raw


class GateError(RuntimeError):
    """写操作没拿到授权。授权只能由 scripts/magic_api_guard.py 在执行前发放。"""


# ---------- 门禁 ----------
#
# 本模块的写操作默认全部拒绝。授权只能来自 magic_api_guard.py 的批准流程：
# guard 每次运行生成一个随机 nonce，先 arm() 再 grant(level, nonce)。
# 没有 nonce 的 grant() 一律失败——「顺手调一下 grant 绕过门禁」不再是随手一行代码。
#   1 = write    新建、修改、迁移
#   2 = destroy  删除、锁定、解锁、调用已发布接口（会真的执行业务逻辑，不可撤销）
#
# 边界：这防的是误操作与条件反射式写入，不防蓄意伪造（同进程内没有隔离可言）。
LEVELS = {"write": 1, "destroy": 2}
_GRANTED = {"level": 0}
_NONCE = {"value": None}


def new_nonce():
    """生成一次性授权码。只由 guard 调用。"""
    import secrets
    return secrets.token_hex(8)


def arm(nonce):
    """登记本轮授权码。之后只有 grant(level, 同一个 nonce) 能放行。"""
    _NONCE["value"] = nonce
    _GRANTED["level"] = 0


def grant(level, nonce):
    """由 magic_api_guard.py 在批准后调用。"""
    if not _NONCE["value"] or nonce != _NONCE["value"]:
        raise GateError("授权码无效：写操作只能由 scripts/magic_api_guard.py 在用户批准后执行")
    _GRANTED["level"] = max(_GRANTED["level"], LEVELS[level])


def revoke():
    _GRANTED["level"] = 0
    _NONCE["value"] = None


def granted():
    return _GRANTED["level"]


def require(level):
    if _GRANTED["level"] < LEVELS[level]:
        raise GateError(
            "该操作属于 %s 级，未获批准。必须经 scripts/magic_api_guard.py："
            "先看它打印的变更预览，再把 --approve <摘要> 交回执行。" % level)


# 分组白名单：设了就只允许在这些分组路径下写。由 guard 的 --allow-group 设置。
_ALLOWED_GROUPS = {"paths": None}


def allow_groups(paths):
    _ALLOWED_GROUPS["paths"] = [p.rstrip("/") or "/" for p in paths] if paths else None


def check_group_scope(group_id):
    """写文件前校验目标分组在白名单内。group_id 可以是 "datasource:0" 这类伪 id。"""
    allowed = _ALLOWED_GROUPS["paths"]
    if not allowed:
        return
    if str(group_id).startswith("datasource:"):
        raise GateError("分组白名单生效时不允许改数据源（%s）" % group_id)
    path = None
    for kind in (API_FOLDER, FN_FOLDER):
        for full, node in groups(kind):
            if node["id"] == group_id:
                path = full
    if path is None or not any(path == p or path.startswith(p + "/") for p in allowed):
        raise GateError("分组 %s（%s）不在白名单 %s 内" % (group_id, path, allowed))


def _request(path, data=None, ctype=None, method=None, raw=False):
    url = path if path.startswith("http") else WEB + path
    body = None
    if data is not None:
        if isinstance(data, bytes):
            body = data
        elif isinstance(data, str):
            body = data.encode("utf-8")
        else:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body,
                                 method=method or ("POST" if body is not None else "GET"))
    if ctype:
        req.add_header("Content-Type", ctype)
    if TOKEN:
        req.add_header("Magic-Token", TOKEN)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            b = r.read()
            return r.status, dict(r.headers), (b if raw else b.decode("utf-8"))
    except urllib.error.HTTPError as e:
        b = e.read()
        return e.code, dict(e.headers or {}), (b if raw else b.decode("utf-8", "replace"))


def call(path, data=None, ctype="application/json", method=None, raw=False):
    """发请求并返回 data；code != 1 时抛 MagicError。"""
    st, _, text = _request(path, data, ctype, method, raw)
    if raw:
        if st >= 400:
            raise MagicError(st, "HTTP %d" % st)
        return text
    try:
        payload = json.loads(text)
    except ValueError:
        if st >= 400:
            raise MagicError(st, text[:200])
        return text
    if isinstance(payload, dict) and payload.get("code") not in (None, 1):
        raise MagicError(payload.get("code"), payload.get("message"), payload)
    return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload


def form(path, **kw):
    return call(path, urllib.parse.urlencode({k: v for k, v in kw.items() if v is not None}),
                "application/x-www-form-urlencoded")


def action(path, **kw):
    """删除/迁移/锁定/搜索这类动作：三个版本都按表单（请求参数）绑定。

    高版本的工作台前端发 JSON body，但服务端仍按 request param 绑定：
    发 JSON 时参数为 null，delete/move/lock 一律回「找不到对应文件或分组」。
    """
    return form(path, **kw)


def save_resource(folder, entity):
    """写文件：高于 2.2.2 明文 JSON，2.2.2 及以下加密 octet-stream（1.x 不走这里）。"""
    if is_newer():
        return call("/resource/file/%s/save?auto=0" % folder, entity)
    return call("/resource/file/%s/save" % folder, encrypt_entity(entity), "application/octet-stream")


# ---------- 版本 ----------

_CONFIG = {}
V1_GROUP_TYPE = {API_FOLDER: "1", FN_FOLDER: "2"}


def config():
    """GET {web}/config.json：两个大版本都有，都不需要登录。按 WEB 缓存。"""
    if WEB not in _CONFIG:
        _CONFIG[WEB] = call("/config.json")
    return _CONFIG[WEB]


VERSION = (2, 2, 2)   # 分界点：更高版本按 2.2.2 对待，只有两处协议例外


def version():
    """config.json 的 version 解析成 (major, minor, patch)，解析不出来就返回 (0,0,0)。"""
    parts = []
    for piece in str(config().get("version") or "").split(".")[:3]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def is_v1():
    return version()[0] == 1


def is_newer():
    """高于 2.2.2：行为按 2.2.2 处理，只有保存编码与动作参数绑定按实测差异走。"""
    return version() > VERSION


def _join(*parts):
    """拼 URL 路径段：去掉多余的 /，结果以 / 开头。"""
    segs = [p.strip("/") for p in parts if p and p.strip("/")]
    return "/" + "/".join(segs)


# ---------- 生命周期 ----------

def login(username, secret):
    st, headers, _ = _request(
        "/login",
        urllib.parse.urlencode({"username": username, PW: secret}),
        "application/x-www-form-urlencoded")
    token = headers.get("Magic-Token") or headers.get("magic-token")
    if not token:
        raise MagicError(st, "登录未返回 Magic-Token（该实例可能未开启登录）")
    return token


def tree(kind=None):
    if is_v1():
        if kind is None:
            return {k: _tree_v1(k) for k in (API_FOLDER, FN_FOLDER, DS_FOLDER)}
        return _tree_v1(kind)
    data = call("/resource", b"", "application/json")
    return data if kind is None else data.get(kind)


def _tree_v1(kind):
    """1.x 没有资源树接口：用分组列表 + 文件列表拼出与 2.x 相同的 {node, children}。"""
    root = {"node": {"id": "0", "name": kind}, "children": []}
    if kind == DS_FOLDER:
        root["children"] = [{"node": d, "children": []} for d in call("/datasource/list")]
        return root
    nodes = {"0": root}
    group_list = call("/group/list?type=" + V1_GROUP_TYPE[kind])
    for g in group_list:
        nodes[g["id"]] = {"node": g, "children": []}
    for g in group_list:
        nodes.get(g.get("parentId"), root)["children"].append(nodes[g["id"]])
    for f in call("/list" if kind == API_FOLDER else "/function/list"):
        nodes.get(f.get("groupId"), root)["children"].append({"node": f, "children": []})
    return root


def flatten(node, depth=0, out=None):
    """把 {node, children} 树压平成 [(depth, node)]。"""
    out = [] if out is None else out
    out.append((depth, node["node"]))
    for child in node.get("children") or []:
        flatten(child, depth + 1, out)
    return out


def groups(kind):
    """[(分组全路径, 分组节点)]。全路径 = 各级分组 path 拼接，即接口 URL 去掉 prefix 后的分组部分。"""
    out = []

    def walk(n, base):
        for c in n.get("children") or []:
            node = c["node"]
            if "groupId" in node or "parentId" not in node:   # 文件节点
                continue
            full = _join(base, node.get("path"))
            out.append((full, node))
            walk(c, full)

    t = tree(kind)
    if t:
        walk(t, "")
    return out


def find(id_or_path, kind=None):
    """按分组 id 或分组全路径（如 /demo、/demo/sub）定位分组。"""
    want = _join(id_or_path)
    for k in ([kind] if kind else [API_FOLDER, FN_FOLDER]):
        for full, n in groups(k):
            if n.get("id") == id_or_path or full == want:
                return n["id"]
    raise MagicError(1007, "找不到分组 %s" % id_or_path)


def _group_node(kind, gid):
    for _, n in groups(kind):
        if n["id"] == gid:
            return n
    return None


def _require_group(kind, gid):
    """1.x 服务端不校验文件与分组类型是否一致，错放后接口会落进函数分组（反之亦然）。"""
    if _group_node(kind, gid) is None:
        raise MagicError(0, "分组 %s 不是 %s 分组" % (gid, kind))


def save_group(kind, name, path=None, parent_id=None, gid=None):
    """新建（不传 gid）或更新分组。更新时没传的 path / parent_id 保持原值。"""
    require("write")
    v1 = is_v1()
    if not gid:
        body = {"name": name, "type": V1_GROUP_TYPE[kind] if v1 else kind,
                "parentId": parent_id or "0", "path": path or ""}
        if v1:
            return call("/group/create", dict(body, paths=[], options=[]))
        return call("/resource/folder/save", body)
    cur = _group_node(kind, gid)
    if cur is None:
        raise MagicError(1007, "找不到分组 %s" % gid)
    # 更新是整体覆盖：从当前分组合并，否则 parentId 落回根、type/paths/options 丢失
    body = dict(cur, name=name)
    if path is not None:
        body["path"] = path
    if parent_id is not None:
        body["parentId"] = parent_id
    if not v1:
        # 高版本前端发 folder/save 前会丢掉这几个树上的临时字段
        for k in ("children", "opened", "folder"):
            body.pop(k, None)
        return call("/resource/folder/save", body)
    call("/group/update", body)
    # 1.x 名称/路径冲突时服务端跳过更新却仍返回成功，只能回读确认
    after = _group_node(kind, gid) or {}
    for key in ("name", "path", "parentId"):
        if after.get(key) != body.get(key):
            raise MagicError(-20, "分组更新未生效（名称或路径冲突）：%s 仍为 %r" % (key, after.get(key)))
    return gid


def _v1_kind(fid):
    """1.x 的读/删/迁移/锁定按资源类型分接口，先判断 id 属于哪类。"""
    for kind, path in ((API_FOLDER, "/list"), (FN_FOLDER, "/function/list"),
                       (DS_FOLDER, "/datasource/list")):
        if any(x.get("id") == fid for x in call(path)):
            return kind
    for kind in (API_FOLDER, FN_FOLDER):
        if _group_node(kind, fid) is not None:
            return "group:" + kind
    raise MagicError(1007, "找不到资源 %s" % fid)


def get_file(fid):
    if not is_v1():
        return call("/resource/file/" + fid)
    try:
        return call("/get?id=" + urllib.parse.quote(fid))
    except MagicError as e:
        if e.code != 1001:          # 1001 = api not found，再按函数找
            raise
    return call("/function/get?id=" + urllib.parse.quote(fid))


def save_api(group_id, name, path, script, method="GET", api_id=None, options=None,
             parameters=None, headers=None, paths=None, description="", request_body=None):
    require("write")
    check_group_scope(group_id)
    entity = {
        "id": api_id,
        "groupId": group_id,
        "name": name,
        "path": path,
        "method": method,
        "script": script,
        "parameters": parameters or [],
        "options": options if options is not None else [{"name": "require_login", "value": "false"}],
        "headers": headers or [],
        "paths": paths or [],
        "description": description,
        "requestBody": request_body,
    }
    if is_v1():
        _require_group(API_FOLDER, group_id)
        entity["option"] = json.dumps(entity.pop("options"), ensure_ascii=False)
        return call("/save", entity)
    return save_resource(API_FOLDER, entity)


def save_function(group_id, name, path, script, parameters=None, fn_id=None, description=""):
    require("write")
    check_group_scope(group_id)
    entity = {
        "id": fn_id,
        "groupId": group_id,
        "name": name,
        "path": path,
        "script": script,
        "parameters": parameters or [],
        "description": description,
    }
    if is_v1():
        _require_group(FN_FOLDER, group_id)
        return call("/function/save", entity)
    entity.update(options=[], headers=[], paths=[])
    return save_resource(FN_FOLDER, entity)


def save_datasource(key, url, driver=None, username=None, secret=None, name=None,
                    max_rows=-1, ds_id=None):
    require("write")
    check_group_scope("datasource:0")
    entity = {
        "id": ds_id,
        "name": name or key,
        "key": key,
        "url": url,
        "driverClassName": driver,
        "username": username,
        PW: secret,
        "maxRows": max_rows,
    }
    if is_v1():
        return call("/datasource/save", entity)
    entity["groupId"] = "datasource:0"
    return save_resource(DS_FOLDER, entity)


def update_from_current(fid, **changes):
    """读当前实体 -> 合并改动 -> 写回。更新接口的正规做法。"""
    require("write")
    cur = get_file(fid)
    cur.update(changes)
    is_api = cur.get("method") is not None
    if is_v1():
        cur.pop("optionMap", None)          # 只读的派生字段
        if "options" in cur:
            cur["option"] = json.dumps(cur.pop("options"), ensure_ascii=False)
        return call("/save" if is_api else "/function/save", cur)
    return save_resource(API_FOLDER if is_api else FN_FOLDER, cur)


def delete(fid):
    require("destroy")
    if not is_v1():
        return action("/resource/delete", id=fid)
    kind = _v1_kind(fid)
    if kind.startswith("group:"):
        return form("/group/delete", groupId=fid)
    return form({API_FOLDER: "/delete", FN_FOLDER: "/function/delete",
                 DS_FOLDER: "/datasource/delete"}[kind], id=fid)


def move(fid, group_id):
    require("write")
    if not is_v1():
        return action("/resource/move", src=fid, groupId=group_id)
    kind = _v1_kind(fid)
    if kind.startswith("group:"):
        node = _group_node(kind[6:], fid)
        return save_group(kind[6:], node["name"], parent_id=group_id, gid=fid) == fid
    _require_group(kind, group_id)
    return form("/api/move" if kind == API_FOLDER else "/function/move", id=fid, groupId=group_id)


def lock(fid, unlock=False):
    require("destroy")
    name = "unlock" if unlock else "lock"
    if not is_v1():
        return action("/resource/" + name, id=fid)
    return form(("/" if _v1_kind(fid) == API_FOLDER else "/function/") + name, id=fid)


def search(keyword):
    return action("/search", keyword=keyword)


def public_url(path):
    """已发布接口的 URL = MAGIC_URL 去掉 web 段 + magic-api.prefix + 分组全路径 + 接口 path。"""
    cfg = config()
    web = (cfg.get("web") or "").rstrip("/")
    base = WEB[:-len(web)] if web and WEB.endswith(web) else WEB
    return base.rstrip("/") + _join(cfg.get("prefix") or "", path)


def run_api(path, method="GET", query=None, body=None):
    """调用已发布的接口（不是工作台接口）。path 不含 prefix。"""
    require("destroy")        # 会真的执行业务脚本：可能写库、调外部接口，不可撤销
    url = public_url(path)
    if query:
        url += "?" + urllib.parse.urlencode(query)
    data = None
    ctype = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False)
        ctype = "application/json"
        if method == "GET":
            method = "POST"
    st, _, text = _request(url, data, ctype, method)
    return st, text


def read_script(args):
    """--script 与 --script-file 二选一。"""
    path = getattr(args, "script_file", None)
    inline = getattr(args, "script", None)
    if path:
        with open(path, encoding="utf-8") as f:
            return f.read()
    if inline is not None:
        return inline
    raise SystemExit("需要 --script 或 --script-file")


# ---------- 参数构造 ----------

# magic-api 的 DataType 是 Java 枚举，JSON 里必须用枚举名（Integer 而不是 int）
TYPE_ALIAS = {
    "int": "Integer", "integer": "Integer", "double": "Double", "long": "Long",
    "float": "Float", "byte": "Byte", "short": "Short",
    "string": "String", "str": "String", "boolean": "Boolean", "bool": "Boolean",
    "date": "Date", "object": "Object", "any": "Any", "array": "Array",
    "file": "MultipartFile", "files": "MultipartFiles",
}


def norm_type(value):
    """把 int / string 之类的简写映射成 DataType 枚举名。"""
    if not value:
        return "String"
    key = value.strip()
    if key in TYPE_ALIAS:
        return TYPE_ALIAS[key]
    for enum_name in set(TYPE_ALIAS.values()):
        if enum_name.lower() == key.lower():
            return enum_name
    raise MagicError(1028, "未知参数类型 %r（可用：%s）" % (value, ", ".join(sorted(set(TYPE_ALIAS.values())))))


def parse_param(spec):
    """name[:type][:required|optional][:默认值] -> Parameter"""
    parts = spec.split(":")
    name = parts[0]
    dtype = norm_type(parts[1] if len(parts) > 1 else None)
    flag = parts[2] if len(parts) > 2 and parts[2] else "optional"
    param = {"name": name, "dataType": dtype, "required": flag == "required"}
    if flag not in ("required", "optional"):
        param["validateType"] = "expression"
        param["expression"] = flag
    if len(parts) > 3:
        param["defaultValue"] = parts[3]
    return param


def make_option(spec):
    name, _, value = spec.partition("=")
    return {"name": name, "value": value if value != "" else "true"}


def print_tree(kind):
    for depth, n in flatten(tree(kind)):
        label = n.get("name") or n.get("key") or n.get("id")
        path = (" " + n["path"]) if n.get("path") else ""
        print("  " * depth + "%s%s  [%s]" % (label, path, n.get("id")))


# ---------- CLI ----------

def main(argv=None):
    """只读 CLI。写操作全部在 scripts/magic_api_guard.py，本 CLI 不再提供写子命令。"""
    p = argparse.ArgumentParser(description="magic-api 只读客户端（写操作请用 magic_api_guard.py）")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, help_):
        return sub.add_parser(name, help=help_)

    lg = add("login", "登录取 token")
    lg.add_argument("username")
    lg.add_argument("--secret", required=True)

    add("config", "看版本与 web/prefix")

    t = add("tree", "打印资源树")
    t.add_argument("kind", nargs="?", choices=[API_FOLDER, FN_FOLDER, DS_FOLDER])

    s = add("show", "读详情")
    s.add_argument("--id", required=True)
    s.add_argument("--script-only", action="store_true")

    sr = add("search", "全库搜索脚本内容")
    sr.add_argument("keyword")

    args = p.parse_args(argv)

    try:
        if args.cmd == "login":
            print(login(args.username, args.secret))
            return 0
        if args.cmd == "config":
            cfg = config()
            print(json.dumps({k: cfg.get(k) for k in ("version", "web", "prefix")},
                             ensure_ascii=False))
            return 0
        if args.cmd == "tree":
            print_tree(args.kind)
            return 0
        if args.cmd == "show":
            detail = get_file(args.id)
            print(detail["script"] if args.script_only
                  else json.dumps(detail, ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "search":
            for hit in search(args.keyword):
                print("%s:%s  %s" % (hit["id"], hit["line"], hit["text"]))
            return 0
    except GateError as e:
        print("REFUSED %s" % e, file=sys.stderr)
        return 4
    except MagicError as e:
        print("ERROR %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

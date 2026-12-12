#!/usr/bin/env python3
"""magic-api 平台操作客户端（无第三方依赖）。

一个文件的 CLI，覆盖接口生命周期的全部步骤：登录、建分组、建/改/删接口、
读详情、迁移、锁定、搜索、调用、建数据源。

设计要点（按 magic-api 2.2.2 源码实现，已在真实实例上验证）：
  - 管理接口前缀 = magic-api.web 配置值（下文 MAGIC_URL 包含它）
  - 创建/更新文件的 body 是 ROT13(Base64(JSON))，且必须
    Content-Type: application/octet-stream
    （用表单类型时 Spring 会提前把 body 消费成参数，服务端读到空串）
  - 文件类型必须与分组类型一致（api 存进 function 分组会 ClassCastException）
  - 分组 path 是 URL 前缀的一部分；改分组 path 会让其下所有接口 URL 立即变化

用法示例：
  export MAGIC_URL=http://host/magic/web
  export MAGIC_TOKEN=...                       # 实例开了登录时
  python3 magic_api_client.py tree
  python3 magic_api_client.py group --name demo --path /demo
  python3 magic_api_client.py api --group /demo --name hello --path hello \
        --script 'return 1;' --param id:int:required
  python3 magic_api_client.py run --path /demo/hello --query page=1
  python3 magic_api_client.py update --id <aid> --script 'return 2;'
  python3 magic_api_client.py delete --id <aid>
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
    data = call("/resource", b"", "application/json")
    return data if kind is None else data.get(kind)


def flatten(node, depth=0, out=None):
    """把 {node, children} 树压平成 [(depth, node)]。"""
    out = [] if out is None else out
    out.append((depth, node["node"]))
    for child in node.get("children") or []:
        flatten(child, depth + 1, out)
    return out


def find(id_or_path, kind=None):
    """按分组 path（如 /demo）或 32 位 id 定位分组。"""
    kinds = [kind] if kind else [API_FOLDER, FN_FOLDER]
    for k in kinds:
        for _, n in flatten(tree(k)):
            if id_or_path in (n.get("path"), n.get("id")):
                return n["id"]
    raise MagicError(1007, "找不到分组 %s" % id_or_path)


def save_group(kind, name, path=None, parent_id="0", gid=None):
    body = {"name": name, "type": kind, "parentId": parent_id}
    if path is not None:
        body["path"] = path
    if gid:
        body["id"] = gid
    return call("/resource/folder/save", body)


def get_file(fid):
    return call("/resource/file/" + fid)


def save_api(group_id, name, path, script, method="GET", api_id=None, options=None,
             parameters=None, headers=None, paths=None, description="", request_body=None):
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
    return call("/resource/file/%s/save" % API_FOLDER, encrypt_entity(entity), "application/octet-stream")


def save_function(group_id, name, path, script, parameters=None, fn_id=None, description=""):
    entity = {
        "id": fn_id,
        "groupId": group_id,
        "name": name,
        "path": path,
        "script": script,
        "parameters": parameters or [],
        "options": [],
        "headers": [],
        "paths": [],
        "description": description,
    }
    return call("/resource/file/%s/save" % FN_FOLDER, encrypt_entity(entity), "application/octet-stream")


def save_datasource(key, url, driver=None, username=None, secret=None, name=None,
                    max_rows=-1, ds_id=None):
    entity = {
        "id": ds_id,
        "groupId": "datasource:0",
        "name": name or key,
        "key": key,
        "url": url,
        "driverClassName": driver,
        "username": username,
        PW: secret,
        "maxRows": max_rows,
    }
    return call("/resource/file/%s/save" % DS_FOLDER, encrypt_entity(entity), "application/octet-stream")


def update_from_current(fid, **changes):
    """读当前实体 -> 合并改动 -> 写回。更新接口的正规做法。"""
    cur = get_file(fid)
    cur.update(changes)
    folder = API_FOLDER if cur.get("method") is not None else FN_FOLDER
    return call("/resource/file/%s/save" % folder, encrypt_entity(cur), "application/octet-stream")


def delete(fid):
    return form("/resource/delete", id=fid)


def move(fid, group_id):
    return form("/resource/move", src=fid, groupId=group_id)


def lock(fid, unlock=False):
    return form("/resource/unlock" if unlock else "/resource/lock", id=fid)


def search(keyword):
    return form("/search", keyword=keyword)


def run_api(path, method="GET", query=None, body=None):
    """调用已发布的接口（不是工作台接口）。"""
    base = WEB[:-len("/magic/web")] if WEB.endswith("/magic/web") else WEB
    url = base + path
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
    p = argparse.ArgumentParser(description="magic-api 平台操作客户端")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, help_):
        return sub.add_parser(name, help=help_)

    lg = add("login", "登录取 token")
    lg.add_argument("username")
    lg.add_argument("--secret", required=True)

    t = add("tree", "打印资源树")
    t.add_argument("kind", nargs="?", choices=[API_FOLDER, FN_FOLDER, DS_FOLDER])

    g = add("group", "建/改分组")
    g.add_argument("--kind", default=API_FOLDER, choices=[API_FOLDER, FN_FOLDER])
    g.add_argument("--name", required=True)
    g.add_argument("--path")
    g.add_argument("--parent", default="0")
    g.add_argument("--id")

    a = add("api", "建/改接口")
    a.add_argument("--group", required=True, help="分组 id 或 path")
    a.add_argument("--name", required=True)
    a.add_argument("--path", required=True)
    a.add_argument("--script", help="脚本正文；长脚本用 --script-file")
    a.add_argument("--script-file")
    a.add_argument("--method", default="GET")
    a.add_argument("--id")
    a.add_argument("--param", action="append", default=[])
    a.add_argument("--option", action="append", default=[])
    a.add_argument("--description", default="")

    f = add("fn", "建/改函数脚本")
    f.add_argument("--group", required=True)
    f.add_argument("--name", required=True)
    f.add_argument("--path", required=True)
    f.add_argument("--script", help="脚本正文；长脚本用 --script-file")
    f.add_argument("--script-file")
    f.add_argument("--id")
    f.add_argument("--param", action="append", default=[])
    f.add_argument("--description", default="")

    u = add("update", "按 id 更新（读当前实体再合并）")
    u.add_argument("--id", required=True)
    u.add_argument("--script")
    u.add_argument("--script-file")
    u.add_argument("--name")
    u.add_argument("--path")
    u.add_argument("--method")
    u.add_argument("--option", action="append", default=[])
    u.add_argument("--param", action="append", default=[])

    s = add("show", "读详情")
    s.add_argument("--id", required=True)
    s.add_argument("--script-only", action="store_true")

    d = add("delete", "删除文件或分组")
    d.add_argument("--id", required=True)

    m = add("move", "迁移文件到另一个分组")
    m.add_argument("--id", required=True)
    m.add_argument("--group", required=True)

    k = add("lock", "锁定/解锁")
    k.add_argument("--id", required=True)
    k.add_argument("--unlock", action="store_true")

    sr = add("search", "全库搜索脚本内容")
    sr.add_argument("keyword")

    r = add("run", "调用已发布接口")
    r.add_argument("--path", required=True)
    r.add_argument("--method", default="GET")
    r.add_argument("--query", action="append", default=[])
    r.add_argument("--body")

    rf = add("run-script", "临时建接口执行一段脚本，跑完即删")
    rf.add_argument("--group", required=True)
    rf.add_argument("--script", help="脚本正文；长脚本用 --script-file")
    rf.add_argument("--script-file")
    rf.add_argument("--param", action="append", default=[])
    rf.add_argument("--query", action="append", default=[])

    ds = add("datasource", "建/改数据源")
    ds.add_argument("--key", required=True)
    ds.add_argument("--url", required=True)
    ds.add_argument("--driver")
    ds.add_argument("--username")
    ds.add_argument("--secret")
    ds.add_argument("--name")
    ds.add_argument("--id")

    args = p.parse_args(argv)

    try:
        if args.cmd == "login":
            print(login(args.username, args.secret))
            return 0
        if args.cmd == "tree":
            print_tree(args.kind)
            return 0
        if args.cmd == "group":
            print(save_group(args.kind, args.name, args.path, args.parent, args.id))
            return 0
        if args.cmd == "api":
            print(save_api(find(args.group), args.name, args.path, read_script(args), args.method,
                           args.id,
                           [make_option(o) for o in args.option] or None,
                           [parse_param(x) for x in args.param] or None,
                           description=args.description))
            return 0
        if args.cmd == "fn":
            print(save_function(find(args.group, FN_FOLDER), args.name, args.path, read_script(args),
                                [parse_param(x) for x in args.param] or None, args.id,
                                args.description))
            return 0
        if args.cmd == "update":
            changes = {}
            if args.script is not None or args.script_file:
                changes["script"] = read_script(args)
            for key in ("name", "path", "method"):
                v = getattr(args, key)
                if v is not None:
                    changes[key] = v
            if args.option:
                changes["options"] = [make_option(o) for o in args.option]
            if args.param:
                changes["parameters"] = [parse_param(x) for x in args.param]
            print(update_from_current(args.id, **changes))
            return 0
        if args.cmd == "show":
            detail = get_file(args.id)
            print(detail["script"] if args.script_only
                  else json.dumps(detail, ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "delete":
            print(delete(args.id))
            return 0
        if args.cmd == "move":
            print(move(args.id, find(args.group)))
            return 0
        if args.cmd == "lock":
            print(lock(args.id, args.unlock))
            return 0
        if args.cmd == "search":
            for hit in search(args.keyword):
                print("%s:%s  %s" % (hit["id"], hit["line"], hit["text"]))
            return 0
        if args.cmd == "run":
            query = dict(q.split("=", 1) for q in args.query) if args.query else None
            body = json.loads(args.body) if args.body else None
            st, text = run_api(args.path, args.method, query, body)
            print(text)
            return 0 if st < 400 else 2
        if args.cmd == "run-script":
            gid = find(args.group)
            name = "__probe_%d" % int(os.getpid())
            fid = save_api(gid, name, name, read_script(args),
                           parameters=[parse_param(x) for x in args.param] or None)
            try:
                group_node = [n for _, n in flatten(tree(API_FOLDER)) if n.get("id") == gid][0]
                url = group_node["path"].rstrip("/") + "/" + name
                query = dict(q.split("=", 1) for q in args.query) if args.query else None
                st, text = run_api(url, "GET", query)
                print(text)
                return 0 if st < 400 else 2
            finally:
                delete(fid)
        if args.cmd == "datasource":
            print(save_datasource(args.key, args.url, args.driver, args.username,
                                  args.secret, args.name, ds_id=args.id))
            return 0
    except MagicError as e:
        print("ERROR %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

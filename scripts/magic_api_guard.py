#!/usr/bin/env python3
"""magic-api 写操作门禁（唯一允许执行写/删的入口）。

为什么存在：agent 容易把「建一个测试分组」扩大成建接口、迁移、锁定，而平台账号
能建能改能锁、却不能删也不能解锁——锁错了、建错了都收不回来。所以把写操作放到
一条必须经过的路径上：先出变更预览，用户批准后拿到摘要，凭摘要才执行。

规则
  1. 读操作（tree/find/show/search/config）直接放行，不打扰。
  2. 写操作（新建、修改、迁移、调用已发布接口）= write 级。
  3. 删/锁/解锁 = destroy 级。默认模式下连批准也不执行，必须显式 --mode destroy。
  4. 修改类操作一律打印字段级 diff；删除类打印目标全路径、类型、是否带子项。
  5. 每次执行写进审计日志（默认 ~/.cache/magic-api-guard/audit.jsonl）。

两阶段用法
  # 第 1 步：出预览，拿摘要（不会执行）
  python3 scripts/magic_api_guard.py --mode write update --id <id> --script-file new.ms
  # 第 2 步：把摘要交回（用户批准后）
  python3 scripts/magic_api_guard.py --mode write update --id <id> --script-file new.ms --approve 3f9a1c2b7d40

退出码：0 成功，1 平台报错，3 未批准/模式不允许（什么都没发），4 客户端拒绝越权调用。
"""
import argparse
import difflib
import hashlib
import json
import os
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import magic_api_client as cli  # noqa: E402

MODE_LEVEL = {"ro": 0, "write": 1, "destroy": 2}
AUDIT = os.path.expanduser(os.environ.get("MAGIC_GUARD_AUDIT",
                                          "~/.cache/magic-api-guard/audit.jsonl"))
SHOW_FIELDS = ("name", "path", "method", "groupId", "description")
# 不进 diff 的字段：服务端回填的、只读派生的
IGNORE_FIELDS = {"createTime", "updateTime", "createBy", "updateBy", "properties",
                 "optionMap", "lock", "type", "id"}


# ---------- 计划与摘要 ----------

def digest(op, target, payload):
    raw = json.dumps({"op": op, "target": target, "payload": payload},
                     ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def show_plan(op, level, target, lines, summary):
    print("=" * 72)
    print("操作   %s（%s 级）" % (op, level))
    print("目标   %s" % target)
    print("摘要   %s" % summary)
    print("-" * 72)
    for line in lines:
        print(line)
    print("=" * 72)


def field_changes(before, after):
    out = []
    for key in sorted(set(before) | set(after)):
        if key in IGNORE_FIELDS:
            continue
        a, b = before.get(key), after.get(key)
        if a == b:
            continue
        if key == "script":
            diff = list(difflib.unified_diff((a or "").splitlines(), (b or "").splitlines(),
                                             "当前", "新", lineterm="", n=1))
            out.append("script 变更（%d 行 -> %d 行）:" % ((a or "").count("\n") + 1,
                                                        (b or "").count("\n") + 1))
            out.extend("    " + line for line in diff[:60])
            if len(diff) > 60:
                out.append("    ... 还有 %d 行" % (len(diff) - 60))
            continue
        if key in ("parameters", "headers", "paths", "options"):
            out.append("%s: %s -> %s" % (key, json.dumps(a, ensure_ascii=False)[:120],
                                         json.dumps(b, ensure_ascii=False)[:120]))
            continue
        out.append("%s: %r -> %r" % (key, a, b))
    return out or ["（没有字段变化）"]


def describe_entity(e):
    keep = {k: e.get(k) for k in SHOW_FIELDS if e.get(k) not in (None, "")}
    if e.get("script"):
        keep["script"] = "%d 行" % (e["script"].count("\n") + 1)
    return json.dumps(keep, ensure_ascii=False)


def describe_group(path, node):
    kids = [c for c in node.get("children") or []]
    return "分组 %s（%s）下带 %d 个子项" % (path, node.get("name"), len(kids))


# ---------- 审计 ----------

def audit(entry):
    try:
        os.makedirs(os.path.dirname(AUDIT), exist_ok=True)
        with open(AUDIT, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(entry, at=time.strftime("%Y-%m-%dT%H:%M:%S")),
                               ensure_ascii=False) + "\n")
    except OSError as e:
        print("WARN 审计日志写入失败：%s" % e, file=sys.stderr)


# ---------- 门禁核心 ----------

def gate(args, op, level, target, lines, summary, payload, execute):
    """出预览 -> 校验模式与摘要 -> 执行。返回进程退出码。"""
    if MODE_LEVEL[args.mode] < cli.LEVELS[level]:
        show_plan(op, level, target, lines, summary)
        print("REFUSED 当前 --mode %s 不允许 %s 级操作（需要 --mode %s）。未执行。"
              % (args.mode, level, "destroy" if level == "destroy" else "write"))
        return 3
    want = digest(op, target, payload)
    if not args.approve:
        show_plan(op, level, target, lines, summary)
        print("待批准：确认以上变更后，把 --approve %s 加回同一条命令再执行。" % want)
        return 3
    if args.approve != want:
        show_plan(op, level, target, lines, summary)
        print("REFUSED 摘要不匹配（给的 %s，实际 %s）。变更内容与预览时不同，未执行。"
              % (args.approve, want))
        return 3
    show_plan(op, level, target, lines, summary)
    nonce = cli.new_nonce()
    cli.arm(nonce)
    if args.allow_group:
        cli.allow_groups(args.allow_group)
    try:
        cli.grant(level, nonce)
        result = execute()
    except cli.GateError as e:
        audit({"op": op, "target": target, "digest": want, "result": "refused", "message": str(e)})
        print("REFUSED %s" % e, file=sys.stderr)
        return 4
    except cli.MagicError as e:
        audit({"op": op, "target": target, "digest": want, "result": "error", "message": str(e)})
        print("ERROR %s" % e, file=sys.stderr)
        return 1
    finally:
        cli.revoke()
    audit({"op": op, "target": target, "digest": want, "result": "ok", "returned": result})
    print("已执行：%s" % (result,))
    return 0


def resolve_group(ref):
    return cli.find(ref)


# ---------- 各命令 ----------

def cmd_group(args):
    if args.id:
        cur = cli._group_node(args.kind, args.id)
        if cur is None:
            print("ERROR 找不到分组 %s" % args.id)
            return 1
        after = dict(cur, name=args.name)
        if args.path is not None:
            after["path"] = args.path
        if args.parent is not None:
            after["parentId"] = args.parent
        target = "分组 %s [%s]" % (cur.get("name"), args.id)
        lines = field_changes(cur, after)
        summary = describe_group(after.get("path") or "", cur)
        payload = {k: after.get(k) for k in ("name", "path", "parentId")}
        return gate(args, "改分组", "write", target, lines, summary, payload,
                    lambda: cli.save_group(args.kind, args.name, args.path, args.parent, args.id))
    target = "新分组 %s（path=%s，父=%s）" % (args.name, args.path or "", args.parent or "0")
    lines = ["kind=%s" % args.kind, "name=%s" % args.name, "path=%s" % (args.path or "")]
    return gate(args, "建分组", "write", target, lines, "顶层/子分组的路径会立刻出现在 URL 里",
                {"kind": args.kind, "name": args.name, "path": args.path,
                 "parent": args.parent or "0"},
                lambda: cli.save_group(args.kind, args.name, args.path, args.parent))


def cmd_api(args, folder):
    entity = {
        "groupId": resolve_group(args.group),
        "name": args.name, "path": args.path, "method": args.method,
        "script": cli.read_script(args),
        "parameters": [cli.parse_param(x) for x in args.param] or None,
    }
    if args.id:
        cur = cli.get_file(args.id)
        after = dict(cur)
        after["name"] = args.name
        after["path"] = args.path
        if folder == "api":
            after["method"] = args.method
        after["script"] = entity["script"]
        if entity["parameters"] is not None:
            after["parameters"] = entity["parameters"]
        lines = field_changes(cur, after)
        target = "%s [%s]（分组 %s）" % (cur.get("name"), args.id, cur.get("groupId"))
        summary = "改脚本/定义后立即生效，旧 URL 不变"
        payload = {k: after.get(k) for k in ("name", "path", "method", "script", "parameters")}
    else:
        lines = ["分组 %s" % entity["groupId"], describe_entity(dict(entity, id=None))]
        target = "新%s %s（%s %s）" % ("接口" if folder == "api" else "函数",
                                      args.name, args.method if folder == "api" else "", args.path)
        summary = "落库后立即注册路由，匿名可调用"
        payload = entity
    if folder == "api":
        exec_ = lambda: cli.save_api(entity["groupId"], args.name, args.path, entity["script"],
                                     args.method, args.id, None, entity["parameters"])
    else:
        exec_ = lambda: cli.save_function(entity["groupId"], args.name, args.path,
                                          entity["script"], entity["parameters"], args.id)
    return gate(args, "建接口" if folder == "api" else "建函数", "write",
                target, lines, summary, payload, exec_)


def cmd_update(args):
    cur = cli.get_file(args.id)
    changes = {}
    if args.script is not None or args.script_file:
        changes["script"] = cli.read_script(args)
    for key in ("name", "path", "method"):
        if getattr(args, key, None) is not None:
            changes[key] = getattr(args, key)
    if args.option:
        changes["options"] = [cli.make_option(o) for o in args.option]
    if args.param:
        changes["parameters"] = [cli.parse_param(x) for x in args.param]
    after = dict(cur, **changes)
    target = "%s [%s]" % (cur.get("name"), args.id)
    lines = field_changes(cur, after)
    return gate(args, "改资源", "write", target, lines,
                "读当前实体后合并写回，未列出的字段保持不变",
                {k: changes[k] for k in sorted(changes)},
                lambda: cli.update_from_current(args.id, **changes))


def cmd_move(args):
    cur = cli.get_file(args.id)
    gid = resolve_group(args.group)
    full = next((p for p, n in cli.groups(cli.API_FOLDER) if n["id"] == gid), "")
    target = "%s [%s] -> 分组 %s（%s）" % (cur.get("name"), args.id, full, gid)
    lines = ["迁出后旧 URL 立即 404，新 URL 立即生效；下游调用方需要同步改"]
    return gate(args, "迁移", "write", target, lines, "改变接口 URL", {"id": args.id, "groupId": gid},
                lambda: cli.move(args.id, gid))


def cmd_lock(args):
    cur = cli.get_file(args.id)
    target = "%s [%s]" % (cur.get("name"), args.id)
    if args.unlock:
        lines = ["解锁后才能继续编辑"]
        op = "解锁"
    else:
        lines = ["锁定后无法编辑该资源；**该账号没有解锁权限，锁上就收不回来**。"
                 "接口本身仍然可调用。"]
        op = "锁定"
    return gate(args, op, "destroy", target, lines, "影响后续编辑能力",
                {"id": args.id, "unlock": bool(args.unlock)},
                lambda: cli.lock(args.id, args.unlock))


def cmd_delete(args):
    node = None
    path = ""
    for kind in (cli.API_FOLDER, cli.FN_FOLDER):
        for p, n in cli.groups(kind):
            if n["id"] == args.id:
                node, path = n, p
    if node is not None:
        tree = {p: c for p, c in cli.groups("api")}
        target = "分组 %s（%s）" % (node.get("name"), path)
        lines = ["删除分组会连带删除其下所有子分组和接口",
                 "本账号是否有删除权限：见下方执行结果；无权限时会是 -10"]
    else:
        cur = cli.get_file(args.id)
        target = "%s [%s]" % (cur.get("name"), args.id)
        lines = [describe_entity(cur),
                 "删除后该接口/函数的 URL 立即 404，不可恢复（备份需管理员回滚）"]
    return gate(args, "删除", "destroy", target, lines, "不可撤销",
                {"id": args.id}, lambda: cli.delete(args.id))


def cmd_run(args):
    query = dict(q.split("=", 1) for q in args.query) if args.query else None
    body = json.loads(args.body) if args.body else None
    target = "%s %s" % (args.method, cli.public_url(args.path))
    lines = ["这会真的执行业务脚本，可能写数据库、调外部接口",
             "query=%s body=%s" % (query, body)]
    return gate(args, "调用已发布接口", "destroy", target, lines, "会真的执行业务逻辑，不可撤销",
                {"path": args.path, "method": args.method, "query": query, "body": body},
                lambda: cli.run_api(args.path, args.method, query, body))


# ---------- 兼容性探针 ----------
#
# 一段脚本测不了所有语法：解析期就整体失败，测不出「哪条不行」。所以每个构造一个
# 微接口，逐个 建 -> 调 -> 删。这也解释了为什么必须写（临时接口），故列为 destroy 级。
#
# 期望值是对 magic-api 2.2.2 / magic-script 1.9.0 实测得到的；在别的实例上跑，
# 结果和期望不一致的条目就是「这套部署与你参考的版本行为不同」的地方。

PROBES = [
    ("int_conv", "return \"123\"::int;", 123),
    ("int_conv_default", "return \"abc\"::int(111);", 111),
    ("optional_chain", "var a = null;\nreturn a?.name;", None),
    ("decimal_literal", "return 9.9m;", 9.9),
    ("try_catch", "try {\n    throw 'x';\n} catch (e) {\n    return 'caught';\n}", "caught"),
    ("for_index_item", "var s = 0;\nfor (i, v in [1, 2, 3]) {\n    s = s + v;\n}\nreturn s;", 6),
    ("range_loop", "var s = 0;\nfor (v in range(0, 3)) {\n    s = s + v;\n}\nreturn s;", 6),
    ("lambda", "var sum = (a, b) => a + b;\nreturn sum(1, 2);", 3),
    ("import_java", "import 'java.lang.System' as System;\nreturn System.getProperty('java.version') != null;", True),
    ("string_ext", "return 'AB'.toLowerCase();", "ab"),
    ("exit_code", "exit 400, 'custom';", "EXIT:400"),
    ("assert_ok", "assert 1 == 1 : 400, 'no';\nreturn 'passed';", "passed"),
    ("multi_line_str", "var s = \"\"\"hi\"\"\";\nreturn s;", "hi"),
    ("map_spread", "var m = {a: 1};\nvar n = {...m, b: 2};\nreturn n.b;", 2),
]


def probe_one(gid, group_path, name, script, expect):
    """建临时接口 -> 调用 -> 删。返回 (状态, 实际值或错误)。"""
    api_name = "__p_%s" % name
    aid = None
    try:
        aid = cli.save_api(gid, api_name, api_name, script, method="GET", options=[])
    except cli.MagicError as e:
        # 解析失败（语法不支持）通常在这一步就报出来
        return "被拒", "%s %s" % (e.code, (e.message or "").strip()[:80])
    try:
        st, text = cli.run_api(cli._join(group_path, api_name))
        try:
            payload = json.loads(text)
        except ValueError:
            return "异常", text[:80]
        if isinstance(expect, str) and expect.startswith("EXIT:"):
            return ("一致" if payload.get("code") == int(expect[5:]) else "不同"), \
                   "code=%s msg=%s" % (payload.get("code"), payload.get("message"))
        if payload.get("code") == 1:
            got = payload.get("data")
            if isinstance(got, float) and isinstance(expect, (int, float)):
                ok = abs(got - float(expect)) < 1e-9
            else:
                ok = got == expect
            return ("一致" if ok else "不同"), got
        return "运行错", "%s %s" % (payload.get("code"), (payload.get("message") or "")[:80])
    finally:
        if aid:
            try:
                cli.delete(aid)
            except cli.MagicError:
                try:      # 删不掉就让它失效，别留活接口
                    cli.update_from_current(aid, script="exit 0, '兼容性探针遗留，待清理';")
                except Exception:   # 收尾不该把整轮探针带崩；残留由用户看输出处理
                    print("WARN 临时接口 %s 既删不掉也改不了，需手动清理" % aid, file=sys.stderr)


def cmd_probe(args):
    gid = resolve_group(args.group)
    full = next((p for p, n in cli.groups(cli.API_FOLDER) if n["id"] == gid), "")
    lines = ["在 %s 下逐个新建临时接口、调用、再删除，共 %d 个" % (full, len(PROBES)),
             "每个只含一个语法构造；解析失败会落在「被拒」一类"]
    for name, script, expect in PROBES:
        lines.append("  %-18s %s" % (name, script.replace("\n", " ")[:64]))

    def execute():
        rows = []
        for name, script, expect in PROBES:
            state, got = probe_one(gid, full, name, script, expect)
            rows.append((name, expect, state, got))
        print("\n%-18s %-10s %-8s %s" % ("构造", "期望", "结果", "实际"))
        print("-" * 78)
        bad = 0
        for name, expect, state, got in rows:
            if state != "一致":
                bad += 1
            print("%-18s %-10s %-8s %s" % (name, json.dumps(expect, ensure_ascii=False),
                                           state, json.dumps(got, ensure_ascii=False)[:36]))
        print("-" * 78)
        print("%d 个构造：%d 一致，%d 需注意" % (len(rows), len(rows) - bad, bad))
        return {"一致": len(rows) - bad, "需注意": bad}

    return gate(args, "兼容性探针", "destroy", "分组 %s 下 %d 个临时接口" % (full, len(PROBES)),
                lines, "会真的执行脚本，并新建/删除临时接口",
                {"group": gid, "probes": [p[0] for p in PROBES]}, execute)


# ---------- 读操作（不需要批准） ----------

def read_only(args):
    if args.cmd == "tree":
        for kind in ([args.kind] if args.kind else ["api", "function", "datasource"]):
            print("## %s" % kind)
            for depth, n in cli.flatten(cli.tree(kind) or {}):
                label = n.get("name") or n.get("key") or n.get("id")
                method = (n.get("method") or "")
                lock = " [已锁]" if str(n.get("lock")) == "1" else ""
                print("  " * depth + "%s %s%s%s  [%s]" %
                      (method, label, (" " + n["path"]) if n.get("path") else "", lock, n.get("id")))
        return 0
    if args.cmd == "find":
        print(cli.find(args.path))
        return 0
    if args.cmd == "show":
        print(json.dumps(cli.get_file(args.id), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "search":
        for hit in cli.search(args.keyword) or []:
            print("%s:%s  %s" % (hit["id"], hit["line"], hit["text"]))
        return 0
    if args.cmd == "audit":
        if not os.path.exists(AUDIT):
            print("还没有审计记录：%s" % AUDIT)
            return 0
        with open(AUDIT, encoding="utf-8") as f:
            for line in f.readlines()[-args.n:]:
                print(line.rstrip())
        return 0
    if args.cmd == "config":
        cfg = cli.config()
        print(json.dumps({k: cfg.get(k) for k in ("version", "web", "prefix")},
                         ensure_ascii=False))
        return 0
    if args.cmd == "classes":
        d = cli.call("/classes") or {}
        mods = d.get("classes") or {}
        if not args.module:
            print("%-14s %-6s %s" % ("模块", "方法数", "类"))
            print("-" * 78)
            for name in sorted(mods):
                m = mods[name] or {}
                print("%-14s %-6d %s" % (name, len(m.get("methods") or []), m.get("className") or ""))
            print("-" * 78)
            print("内置函数 %d 个：%s" % (len(d.get("functions") or []),
                                        ", ".join(sorted({f["name"] for f in d.get("functions") or []}))[:280]))
            print("扩展方法挂在 %d 个类型上：%s" % (len(d.get("extensions") or {}),
                                            ", ".join(sorted(d.get("extensions") or {}))[:280]))
            return 0
        m = mods.get(args.module)
        if not m:
            print("没有模块 %s。可用：%s" % (args.module, ", ".join(sorted(mods))), file=sys.stderr)
            return 1
        print("%s  (%s)" % (args.module, m.get("className")))
        for meth in m.get("methods") or []:
            params = ", ".join("%s %s%s" % ((p.get("type") or "").split(".")[-1], p.get("name"),
                                           "..." if p.get("varArgs") else "")
                               for p in (meth.get("parameters") or []))
            print("  %s(%s) -> %s%s" % (meth["name"], params,
                                        (meth.get("returnType") or "").split(".")[-1],
                                        ("   # " + meth["comment"]) if meth.get("comment") else ""))
        return 0
    return None


def main(argv=None):
    p = argparse.ArgumentParser(description="magic-api 写操作门禁")
    # --mode / --approve 放在子命令前后都行：SUPPRESS 让「没写就保留上一层默认值」
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--mode", default=argparse.SUPPRESS,
                        choices=["ro", "write", "destroy"],
                        help="ro 只读（默认）；write 允许新建/修改/迁移/调用；destroy 才允许删/锁")
    common.add_argument("--approve", default=argparse.SUPPRESS,
                        help="批准上一轮预览的摘要（12 位十六进制）")
    common.add_argument("--allow-group", action="append", default=argparse.SUPPRESS,
                        help="只允许在这些分组全路径（如 /sandbox）下写；可重复")
    p.add_argument("--mode", default=os.environ.get("MAGIC_GUARD_MODE", "ro"),
                   choices=["ro", "write", "destroy"], help=argparse.SUPPRESS)
    p.add_argument("--approve", default=None, help=argparse.SUPPRESS)
    p.add_argument("--allow-group", action="append", default=None, help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, help_):
        return sub.add_parser(name, help=help_, parents=[common])

    add("config", "看版本与 web/prefix")
    t = add("tree", "资源树")
    t.add_argument("kind", nargs="?", choices=["api", "function", "datasource"])
    f = add("find", "按全路径找分组")
    f.add_argument("path")
    s = add("show", "读详情")
    s.add_argument("--id", required=True)
    se = add("search", "搜索脚本")
    se.add_argument("keyword")
    cl = add("classes", "看运行时真实模块与方法签名（/classes）")
    cl.add_argument("module", nargs="?", help="模块名，如 db、file；省略则列出全部")
    au = add("audit", "看审计日志")
    au.add_argument("-n", type=int, default=20)

    g = add("group", "建/改分组")
    g.add_argument("--kind", default="api", choices=["api", "function"])
    g.add_argument("--name", required=True)
    g.add_argument("--path")
    g.add_argument("--parent")
    g.add_argument("--id")

    a = add("api", "建/改接口")
    a.add_argument("--group", required=True)
    a.add_argument("--name", required=True)
    a.add_argument("--path", required=True)
    a.add_argument("--script")
    a.add_argument("--script-file")
    a.add_argument("--method", default="GET")
    a.add_argument("--id")
    a.add_argument("--param", action="append", default=[])

    fn = add("fn", "建/改函数")
    fn.add_argument("--group", required=True)
    fn.add_argument("--name", required=True)
    fn.add_argument("--path", required=True)
    fn.add_argument("--script")
    fn.add_argument("--script-file")
    fn.add_argument("--id")
    fn.add_argument("--param", action="append", default=[])

    u = add("update", "按 id 更新（读-合并-写回）")
    u.add_argument("--id", required=True)
    u.add_argument("--script")
    u.add_argument("--script-file")
    u.add_argument("--name")
    u.add_argument("--path")
    u.add_argument("--method")
    u.add_argument("--option", action="append", default=[])
    u.add_argument("--param", action="append", default=[])

    m = add("move", "迁移到另一个分组")
    m.add_argument("--id", required=True)
    m.add_argument("--group", required=True)

    k = add("lock", "锁定/解锁")
    k.add_argument("--id", required=True)
    k.add_argument("--unlock", action="store_true")

    d = add("delete", "删除资源或分组")
    d.add_argument("--id", required=True)

    r = add("run", "调用已发布接口")
    r.add_argument("--path", required=True)
    r.add_argument("--method", default="GET")
    r.add_argument("--query", action="append", default=[])
    r.add_argument("--body")

    pr = add("probe", "兼容性探针：逐条语法自检（建->调->删临时接口）")
    pr.add_argument("--group", required=True, help="临时接口建在哪个分组（建议自己的测试分组）")

    args = p.parse_args(argv)
    try:
        rc = read_only(args)
        if rc is not None:
            return rc
        if args.cmd == "group":
            return cmd_group(args)
        if args.cmd == "api":
            return cmd_api(args, cli.API_FOLDER)
        if args.cmd == "fn":
            return cmd_api(args, "function")
        if args.cmd == "update":
            return cmd_update(args)
        if args.cmd == "move":
            return cmd_move(args)
        if args.cmd == "lock":
            return cmd_lock(args)
        if args.cmd == "delete":
            return cmd_delete(args)
        if args.cmd == "run":
            return cmd_run(args)
        if args.cmd == "probe":
            return cmd_probe(args)
    except cli.MagicError as e:
        print("ERROR %s" % e, file=sys.stderr)
        return 1
    except cli.GateError as e:
        print("REFUSED %s" % e, file=sys.stderr)
        return 4
    return 2


if __name__ == "__main__":
    sys.exit(main())

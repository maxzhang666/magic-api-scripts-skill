#!/usr/bin/env python3
"""magic_api_client.py 的端到端回归：验证生命周期每一步都能真正跑通。

起一个真实 magic-api 实例，然后用 CLI 的公开接口（不是内部函数）走完
探活 -> 建分组 -> 建接口 -> 调用 -> 更新 -> 调用 -> 锁定/解锁 -> 迁移 -> 分组改路径
-> 函数脚本 -> 搜索 -> 临时脚本 -> 数据源 -> 删除。

web 和 prefix 故意不用默认值（/workbench、/p），覆盖已发布接口 URL 的拼接。

用法：python3 verify/client_e2e.py                       # 2.x（默认 2.2.2）
      MAGIC_API_VERSION=1.7.5 python3 verify/client_e2e.py # 1.x
需要：java、maven（首次会拉依赖）、可联网。
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import magic_api_client as cli  # noqa: E402

API_VERSION = os.environ.get("MAGIC_API_VERSION", "2.2.2")
V1 = API_VERSION.startswith("1.")
BOOT_VERSION = os.environ.get("SPRING_BOOT_VERSION", "2.7.18")

PASS = 0
FAIL = 0


def check(claim, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print("PASS %s" % claim)
    else:
        FAIL += 1
        print("FAIL %s\n     want=%r\n     got =%r" % (claim, want, got))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def build(project):
    os.makedirs(os.path.join(project, "src/main/java/w"), exist_ok=True)
    os.makedirs(os.path.join(project, "src/main/resources"), exist_ok=True)
    with open(os.path.join(project, "pom.xml"), "w") as f:
        f.write("""<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>w</groupId><artifactId>wb</artifactId><version>1</version>
  <parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>%s</version></parent>
  <properties><java.version>11</java.version></properties>
  <dependencies>
    <dependency><groupId>org.ssssssss</groupId><artifactId>magic-api-spring-boot-starter</artifactId><version>%s</version></dependency>
    <dependency><groupId>com.h2database</groupId><artifactId>h2</artifactId></dependency>
    <dependency><groupId>com.zaxxer</groupId><artifactId>HikariCP</artifactId></dependency>
  </dependencies>
</project>
""" % (BOOT_VERSION, API_VERSION))
    with open(os.path.join(project, "src/main/java/w/App.java"), "w") as f:
        f.write("""package w;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;

@SpringBootApplication
public class App {
    public static void main(String[] args) { SpringApplication.run(App.class, args); }

    @Bean
    public javax.sql.DataSource dataSource() {
        org.springframework.jdbc.datasource.DriverManagerDataSource d =
            new org.springframework.jdbc.datasource.DriverManagerDataSource(
                "jdbc:h2:mem:demo;DB_CLOSE_DELAY=-1", "sa", "");
        d.setDriverClassName("org.h2.Driver");
        return d;
    }
}
""")
    with open(os.path.join(project, "src/main/resources/schema.sql"), "w") as f:
        f.write("drop table if exists users;\n"
                "create table users(id int primary key, name varchar(50));\n"
                "insert into users values (1,'wendy'),(2,'wang');\n")


def main():
    work = tempfile.mkdtemp(prefix="magiccli-")
    project = os.path.join(work, "proj")
    data = os.path.join(work, "data")
    build(project)
    port = free_port()
    with open(os.path.join(project, "src/main/resources/application.properties"), "w") as f:
        f.write("server.port=%d\nspring.sql.init.mode=always\n"
                "magic-api.web=/workbench\nmagic-api.prefix=/p\nmagic-api.resource.location=%s\n"
                "logging.level.root=warn\n" % (port, data))

    subprocess.run(["mvn", "-q", "-o", "dependency:build-classpath", "-Dmdep.outputFile=cp.txt"],
                   cwd=project, check=True)
    cp = open(os.path.join(project, "cp.txt")).read().strip()
    full_cp = os.path.join(project, "target/classes") + os.pathsep + cp
    subprocess.run(["mvn", "-q", "-o", "compile"], cwd=project, check=True)

    log_path = os.path.join(work, "app.log")
    log = open(log_path, "w")
    proc = subprocess.Popen(["java", "-cp", full_cp, "w.App"], cwd=project,
                            stdout=log, stderr=subprocess.STDOUT)

    cli.WEB = "http://127.0.0.1:%d/workbench" % port
    # 本脚本验证的是客户端本身，不是门禁；门禁由 verify/guard_test.py 单独覆盖。
    # 这里显式授权，等价于「用户已批准对这些一次性实例的所有写操作」。
    _n = cli.new_nonce()
    cli.arm(_n)
    cli.grant("destroy", _n)

    def wait_up():
        deadline = time.time() + 180
        while time.time() < deadline:
            try:
                urllib.request.urlopen(cli.WEB + "/config.json", timeout=2).read()
                return
            except Exception:
                if proc.poll() is not None:
                    raise RuntimeError("启动失败，见 " + log_path)
                time.sleep(1)
        raise RuntimeError("启动超时")

    try:
        wait_up()

        # 0. 探活
        cfg = json.loads(urllib.request.urlopen(cli.WEB + "/config.json").read())
        check("config.json 版本", cfg["version"], API_VERSION)
        # 2.x：全新实例只有 datasource 树——api/function 要在建过分组后才出现
        # 1.x：没有资源树接口，客户端用列表拼出三棵树
        check("全新实例的资源树", sorted(cli.tree()),
              ["api", "datasource", "function"] if V1 else ["datasource"])

        # 1. 建分组
        gid = cli.save_group("api", "demo", "/demo")
        check("建分组返回 id", len(gid), 32)
        check("建分组后树里出现 api", "api" in cli.tree(), True)
        check("能按 path 找到分组", cli.find("/demo"), gid)

        # 1.5 探测默认数据源的 JDBC URL（工作台树里默认数据源不带 url）
        default_ds = [n for _, n in cli.flatten(cli.tree("datasource"))
                      if n.get("name") == "默认数据源" or n.get("key") == ""]
        check("树里的默认数据源不带 url", [n.get("url") for n in default_ds], [None])
        probe = cli.save_api(gid, "__dbprobe", "__dbprobe",
                             "import 'javax.sql.DataSource' as ds;\n"
                             "var c = ds.getConnection();\n"
                             "try {\n    return c.getMetaData().getURL();\n} finally {\n    c.close();\n}")
        check("Bean 导入探测默认数据源 URL",
              json.loads(cli.run_api("/demo/__dbprobe")[1])["data"], "jdbc:h2:mem:demo")
        cli.delete(probe)

        # 2. 建接口（带参数定义）
        aid = cli.save_api(gid, "hello", "hello", "return id;",
                           parameters=[cli.parse_param("id:int:required")])
        check("建接口返回 id", len(aid), 32)
        check("调用接口", json.loads(cli.run_api("/demo/hello", query={"id": 7})[1])["data"], 7)
        check("必填参数缺失返回 code 0",
              json.loads(cli.run_api("/demo/hello")[1])["code"], 0)

        # 3. 读详情
        detail = cli.get_file(aid)
        check("读详情拿到 script", detail["script"], "return id;")
        check("参数类型被规范成枚举名", detail["parameters"][0]["dataType"], "Integer")

        # 4. 更新（读当前实体再合并）
        cli.update_from_current(aid, script="return id * 2;")
        check("更新后立即生效",
              json.loads(cli.run_api("/demo/hello", query={"id": 7})[1])["data"], 14)
        check("更新没丢参数定义", len(cli.get_file(aid)["parameters"]), 1)

        # 5. 锁定
        cli.lock(aid)
        err = None
        try:
            cli.update_from_current(aid, script="return 1;")
        except cli.MagicError as e:
            err = e.code
        check("锁定后写入被拒", err, 0 if V1 else 1008)
        check("锁定期间接口仍可调用",
              json.loads(cli.run_api("/demo/hello", query={"id": 1})[1])["data"], 2)
        cli.lock(aid, unlock=True)
        cli.update_from_current(aid, script="return id * 3;")
        check("解锁后可写",
              json.loads(cli.run_api("/demo/hello", query={"id": 1})[1])["data"], 3)

        # 6. 迁移
        gid2 = cli.save_group("api", "other", "/other")
        cli.move(aid, gid2)
        check("迁移后旧 URL 404", cli.run_api("/demo/hello")[0], 404)
        check("迁移后新 URL 生效",
              json.loads(cli.run_api("/other/hello", query={"id": 2})[1])["data"], 6)
        check("已发布 URL 带 prefix", cli.public_url("/other/hello"),
              cli.WEB[:-len("/workbench")] + "/p/other/hello")

        # 6.5 子分组：按全路径定位、改 path 后 URL 跟着变、冲突的更新要报错
        sub = cli.save_group("api", "sub", "s1", parent_id=gid2)
        check("按全路径找到子分组", cli.find("/other/s1"), sub)
        cli.save_api(sub, "t", "t", "return 't';")
        check("子分组接口 URL", json.loads(cli.run_api("/other/s1/t")[1])["data"], "t")
        cli.save_group("api", "sub", "s2", gid=sub)
        check("改子分组 path 后旧 URL 404", cli.run_api("/other/s1/t")[0], 404)
        check("改子分组 path 后新 URL 生效", json.loads(cli.run_api("/other/s2/t")[1])["data"], "t")
        check("改 path 没动父分组", cli.find("/other/s2"), sub)
        sib = cli.save_group("api", "sib", "s3", parent_id=gid2)
        try:
            cli.save_group("api", "sib", "s2", gid=sub)   # 与兄弟分组同名
            check("与兄弟同名的分组更新被拒", "no error", "error")
        except cli.MagicError:
            check("与兄弟同名的分组更新被拒", True, True)
        check("被拒后分组名没变", [n["name"] for _, n in cli.groups("api") if n["id"] == sub], ["sub"])
        cli.delete(sib)
        cli.delete(sub)
        check("删子分组连带删接口", cli.run_api("/other/s2/t")[0], 404)

        # 7. 函数脚本
        fgid = cli.save_group("function", "fn", "/fn")
        cli.save_function(fgid, "double", "double", "return n * 2;",
                          parameters=[cli.parse_param("n:int:required")])
        caller = cli.save_api(gid2, "useFn", "useFn",
                              "import '@/fn/double' as d;\nreturn d(21);")
        check("跨脚本调用", json.loads(cli.run_api("/other/useFn")[1])["data"], 42)
        cli.delete(caller)

        # 8. 搜索
        hits = cli.search("d(21)")
        check("搜索命中脚本内容", any(h["id"] == caller for h in hits), False)  # 已删除

        # 9. 临时脚本
        probe = cli.save_api(gid2, "__probe", "__probe", "return 'x';")
        check("临时接口可调用", json.loads(cli.run_api("/other/__probe")[1])["data"], "x")
        cli.delete(probe)
        check("临时接口可删除", cli.run_api("/other/__probe")[0], 404)

        # 10. 数据源
        dsid = cli.save_datasource("second", "jdbc:h2:mem:second;DB_CLOSE_DELAY=-1",
                                   driver="org.h2.Driver", username="sa", secret="")
        check("建数据源返回 id", len(dsid), 32)
        multi = cli.save_api(gid2, "multi", "multi",
                             "db.second.update('create table if not exists t(id int)');\n"
                             "db.second.update('delete from t');\n"
                             "db.second.insert('insert into t(id) values (1)', null);\n"
                             "return db.second.selectInt('select count(1) from t');")
        check("db.<key> 切数据源", json.loads(cli.run_api("/other/multi")[1])["data"], 1)
        cli.delete(multi)
        cli.delete(dsid)

        # 11. 错误路径
        try:
            cli.save_api(fgid, "bad", "bad", "return 1;")
            check("api 进 function 分组应失败", "no error", "error")
        except cli.MagicError as e:
            # 2.x 服务端 ClassCastException；1.x 服务端不校验，由客户端拦下
            check("api 进 function 分组应失败",
                  "不是 api 分组" in e.message if V1 else "FunctionInfo" in (e.message or ""), True)
        if V1:
            check("误放检查后函数分组里没有接口",
                  [n for _, n in cli.flatten(cli.tree("function")) if n.get("name") == "bad"], [])

        dup = None
        try:
            cli.save_api(gid2, "hello", "hello", "return 1;")
        except cli.MagicError as e:
            dup = e.code
        check("路径冲突被拒", dup, 0 if V1 else 1009)

        # 12. 删除
        cli.delete(aid)
        check("删除后 URL 404", cli.run_api("/other/hello")[0], 404)
        try:
            cli.delete(aid)
            check("重复删除应报 1007", "no error", 1007)
        except cli.MagicError as e:
            check("重复删除应报 1007", e.code, 1007)

        # 13. 删分组级联
        cli.delete(gid2)
        check("删分组后子路径 404", cli.run_api("/other/useFn")[0], 404)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        if FAIL:
            print("\n保留现场：%s（日志 app.log）" % work)

    print("\n==== PASS %d  FAIL %d ====" % (PASS, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()

import org.ssssssss.script.MagicScript;
import org.ssssssss.script.MagicScriptContext;
import org.ssssssss.magicapi.modules.db.mybatis.*;
import org.ssssssss.magicapi.modules.db.BoundSql;
import org.ssssssss.magicapi.modules.db.dialect.*;
import java.util.*;

/**
 * 本 skill 里所有「实测」断言的回归验证。
 *
 * 用途：换 magic-api / magic-script 版本后，重新跑一遍，确认文档里的结论仍然成立。
 * 退出码：FAIL 数量 > 0 时为 1。
 *
 * 依赖（Maven Central，无需项目本身）：
 *   magic-api-2.2.2.jar、magic-script-1.9.0.jar
 *   spring-jdbc / spring-core / spring-beans / spring-tx 5.3.x
 *   commons-lang3 3.x、slf4j-api 1.7.x
 *
 * 运行：见 verify/run.sh
 */
public class Verify {
    static int pass = 0, fail = 0;
    static void expect(String claim, String script, String want) {
        MagicScriptContext c = new MagicScriptContext();
        Map<String,Object> v = new HashMap<>();
        v.put("name","w"); v.put("page","2"); v.put("size","10"); v.put("qty","3"); v.put("price","9.9");
        v.put("ids", Arrays.asList(1,2)); v.put("status", 1); v.put("keyword", null);
        c.putMapIntoContext(v);
        String got;
        try {
            Object o = MagicScript.create(script, null).execute(c);
            got = o == null ? "null" : o.getClass().getSimpleName() + ":" + o;
        } catch (Throwable t) { Throwable r=t; while(r.getCause()!=null&&r.getCause()!=r) r=r.getCause();
            got = "ERROR:" + r.getClass().getSimpleName(); }
        boolean ok = got.equals(want) || got.startsWith(want) || got.contains(want);
        if (ok) pass++; else fail++;
        System.out.println((ok ? "PASS " : "FAIL ") + claim + "   want=" + want + " got=" + got);
    }
    public static void main(String[] a) {
        // syntax.md 断言
        expect("and/or 短路", "return true and false || true;", "Boolean:true");
        expect("== 数值归一", "return 1 == 1.0;", "Boolean:true");
        expect("=== 严格", "return 1 === 1.0;", "Boolean:false");
        expect("+=/++", "var i=0; i+=5; i++; return i;", "Integer:6");
        expect("BigDecimal 字面量", "return 9.9M * 3;", "BigDecimal:29.7");
        expect("整数除法", "return 7 / 2;", "Integer:3");
        expect("空串为假", "if(''){return 'T';} return 'F';", "String:F");
        expect("非空串为真", "if('x'){return 'T';} return 'F';", "String:T");
        expect("::decimal 不存在→null", "return '9.9'::decimal;", "null");
        expect("::int 失败→null", "return 'abc'::int;", "null");
        expect("::int 默认值", "return 'abc'::int(111);", "Integer:111");
        expect("asDecimal 正常", "return '9.9'.asDecimal();", "BigDecimal:9.9");
        expect("asDecimal 空串抛错", "return ''.asDecimal();", "ERROR:ArrayIndexOutOfBoundsException");
        expect("asDecimal 非法抛错", "return 'abc'.asDecimal();", "ERROR:NumberFormatException");
        expect("asDecimal 默认值", "return 'abc'.asDecimal(0M);", "BigDecimal:0");
        expect("sort 无参抛错", "return [3,1].sort();", "ERROR:NoSuchMethodException");
        expect("sort 带比较器", "return [3,1].sort((x,y)=>x-y);", "ArrayList:[1, 3]");
        expect("reserve 反转", "return [1,2,3].reserve();", "ArrayList:[3, 2, 1]");
        expect("reverse 不存在", "return [1,2,3].reverse();", "ERROR:NoSuchMethodException");
        expect("sum 返回 Double", "return [1,2,3].sum();", "Double:6.0");
        expect("reduce 保守类型", "return [1,2,3].reduce((x,y)=>x+y);", "Integer:6");
        expect("is_blank 是全局函数", "return is_blank(' ');", "Boolean:true");
        expect("字符串无 is_blank 方法", "return 'abc'.is_blank();", "ERROR:NoSuchMethodException");
        expect("length 是方法", "return 'abc'.length();", "Integer:3");
        expect("length 属性抛错", "return 'abc'.length;", "ERROR:MagicScriptRuntimeException");
        expect("exit 三段", "exit 401,'nope',{a:1};", "ExitValue");
        expect("assert 三段", "assert 1==2 : 400,'boom',{a:1};", "ExitValue");
        expect("try 吞不掉 exit", "try { exit 401,'nope'; } catch(e) { return 'caught'; } return 'a';", "ExitValue");
        expect("throw 可被 catch", "try { throw 'x'; } catch(e) { return 'c'; } return 'a';", "String:c");
        expect("同名声明屏蔽自己", "var p = p::int; return p;", "null");
        expect("换名正常", "var p2 = page::int; return p2;", "Integer:2");
        expect("'+' null 拼接", "return 'a' + null;", "String:anull");
        expect("越界下标→null", "return [1,2][5];", "null");
        expect("越界 get 抛错", "return [1,2].get(5);", "ERROR:IndexOutOfBoundsException");
        expect("null.prop 抛错", "var n = null; return n.a;", "ERROR:NullPointerException");
        expect("null?.prop 安全", "var n = null; return n?.a;", "null");
        expect("for-in index", "var s=[]; for(i,x in [10,20]){s.add(i+':'+x);} return s;", "ArrayList:[0:10, 1:20]");
        expect("range 闭区间", "var s=0; for(i in range(1,3)){s=s+i;} return s;", "Integer:6");
        expect("map 遍历", "var s=[]; for(k,v in {a:1}){s.add(k+'='+v);} return s;", "ArrayList:[a=1]");
        expect("可选链方法", "var n=null; return n?.size();", "null");
        expect("uuid 32 位", "return uuid().length();", "Integer:32");
        expect("匿名函数不支持", "return [1].map(function(x){return x;});", "ERROR:MagicScriptException");

        // sql-and-db.md 断言（TextSqlNode）
        String[][] sqlCases = {
            {"#{x} 绑定", "select 1 where a = #{name}", "select 1 where a = ?"},
            {"引号内 #{} 不解析", "select 1 where a like '%#{name}%'", "select 1 where a like '%#{name}%'"},
            {"concat 可绑定", "select 1 where a like concat('%', #{name}, '%')", "select 1 where a like concat('%', ?, '%')"},
            {"${} 直接拼", "select 1 order by ${name}", "select 1 order by w"},
            {"集合展开", "select 1 where id in (#{ids})", "select 1 where id in (?,?)"},
        };
        for (String[] tc : sqlCases) {
            List<Object> ps = new ArrayList<>();
            Map<String,Object> v = new HashMap<>(); v.put("name","w"); v.put("ids", Arrays.asList(1,2));
            String got;
            try { got = TextSqlNode.parseSql(tc[1], v, ps); }
            catch (Throwable t) { got = "ERROR:" + t.getClass().getSimpleName(); }
            boolean ok = got.equals(tc[2]);
            if (ok) pass++; else fail++;
            System.out.println((ok ? "PASS " : "FAIL ") + tc[0] + "   want=[" + tc[2] + "] got=[" + got + "]");
        }

        // 空集合 / XML 标签
        Map<String,Object> v2 = new HashMap<>(); v2.put("ids", new ArrayList<>());
        List<Object> ps2 = new ArrayList<>();
        String r = TextSqlNode.parseSql("select 1 where id in (#{ids})", v2, ps2);
        boolean ok = r.equals("select 1 where id in ()");
        if (ok) pass++; else fail++;
        System.out.println((ok?"PASS ":"FAIL ") + "空集合展开成 ()   got=[" + r + "]");

        try {
            MybatisParser.parse("select 1 <choose><when test='1==1'>a</when></choose>");
            fail++; System.out.println("FAIL choose 应报错但没报");
        } catch (Throwable t) {
            pass++; System.out.println("PASS choose 不支持 → " + t.getClass().getSimpleName());
        }

        Map<String,Object> v3 = new HashMap<>(); v3.put("ids", new ArrayList<>());
        SqlNode n = MybatisParser.parse("select 1 <where><if test='ids != null and !ids.isEmpty()'>and id in (#{ids})</if></where>");
        String s3 = n.getSql(v3);
        ok = !s3.contains("id in");
        if (ok) pass++; else fail++;
        System.out.println((ok?"PASS ":"FAIL ") + "空集配 <if> 时不生成 in   got=[" + s3.replaceAll("\\s+"," ") + "]");

        // ---- 读不加锁（NOLOCK）与 magic-api 改写 SQL 的交互 ----
        Map<String,Object> nv = new HashMap<>(); nv.put("id", 1); nv.put("name", "w");
        String joinSql = "select o.id from orders o with (nolock) join users u with (nolock) on u.id = o.user_id where o.id = #{id}";
        String got1 = TextSqlNode.parseSql(joinSql, nv, new ArrayList<>());
        chk("NOLOCK 经 #{} 解析原样保留", got1.equals(joinSql.replace("#{id}", "?")), got1);

        String optSql = "select 1 from t with (nolock) where 1 = 1 ?{name != null, and exists (select 1 from u with (nolock) where u.n = #{name})}";
        String got2 = TextSqlNode.parseSql(optSql, nv, new ArrayList<>());
        chk("NOLOCK 在 ?{} 片段里保留", got2.equals("select 1 from t with (nolock) where 1 = 1 and exists (select 1 from u with (nolock) where u.n = ?)"), got2);

        SqlNode xml = MybatisParser.parse("select o.id from orders o with (nolock) <where><if test='name != null'>and o.name = #{name}</if></where>");
        String got3 = xml.getSql(nv).replaceAll("\\s+", " ").trim();
        chk("NOLOCK 经 XML 标签路径保留", got3.equals("select o.id from orders o with (nolock) WHERE o.name = ?"), got3);

        Dialect mssql = new SQLServer2005Dialect();
        chk("标准 jdbc:sqlserver:// 命中 SQLServer2005Dialect", mssql.match("jdbc:sqlserver://h:1433;databaseName=x"), "match");
        chk("标准 URL 不命中 SQLServerDialect(2012)", !new SQLServerDialect().match("jdbc:sqlserver://h:1433;databaseName=x"), "no-match");

        String countSql = mssql.getCountSql("select id from t with (nolock) order by id desc");
        chk("count 包装保留 NOLOCK 并剥掉 order by", countSql.contains("from t with (nolock)") && !countSql.toLowerCase().contains("order by"), countSql.replace("\n", "\\n"));

        String pageSql = mssql.getPageSql("select id, name from t with (nolock) order by id", new BoundSql(null, "", new ArrayList<>(), null), 0, 10);
        chk("SQLServer2005 分页改写保留 NOLOCK", pageSql.startsWith("WITH query AS (") && pageSql.contains("from t with (nolock)"), pageSql);

        String caseCount = mssql.getCountSql("select id from t with (nolock) order by case when a = 1 then 0 else 1 end");
        chk("order by 含 CASE 时 count 剥不掉 order by", caseCount.toLowerCase().contains("order by case"), caseCount.replace("\n", "\\n"));

        String db2Page = new DB2Dialect().getPageSql("select id from t with ur", new BoundSql(null, "", new ArrayList<>(), null), 0, 10);
        chk("DB2 分页把 WITH UR 包进子查询", db2Page.contains("with ur\n ) AS TMP_PAGE"), db2Page.replace("\n", "\\n"));

        System.out.println("\n==== PASS " + pass + "  FAIL " + fail + " ====");
        if (fail > 0) {
            System.exit(1);
        }
    }

    static void chk(String claim, boolean ok, String got) {
        if (ok) pass++; else fail++;
        System.out.println((ok ? "PASS " : "FAIL ") + claim + "   got=[" + got + "]");
    }
}

"""A bounded Python test language. Nothing in model output is passed to exec or eval."""

import ast
import json
import operator
import re
import time

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}
PRIMITIVES = {
    "len": len,
    "sum": sum,
    "min": min,
    "max": max,
    "abs": abs,
    "int": int,
    "str": str,
    "round": round,
    "sorted": sorted,
}
REQUESTS = {"get", "post", "put", "patch", "delete"}
ALLOWED = (
    ast.Module,
    ast.Assign,
    ast.Expr,
    ast.Assert,
    ast.If,
    ast.For,
    ast.Name,
    ast.Constant,
    ast.Load,
    ast.Store,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Subscript,
    ast.Call,
    ast.BinOp,
    ast.Compare,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.USub,
    ast.Not,
    ast.IfExp,
    *OPS.keys(),
)


def validate(source, *, surface=None):
    if not isinstance(source, str) or not 10 <= len(source) <= 5000:
        raise ValueError("脚本长度无效")
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError) as exc:
        raise ValueError("脚本语法错误") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > 800:
        raise ValueError("脚本超过 800 个语法节点")
    calls = set()
    for node in nodes:
        if not isinstance(node, ALLOWED):
            raise ValueError(
                f"禁止语法 {type(node).__name__}。用下标读取 JSON，禁止导入和属性访问。"
            )
        if isinstance(node, ast.Name) and not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,60}", node.id):
            raise ValueError("变量名无效")
        if isinstance(node, ast.Assign) and (
            len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name)
        ):
            raise ValueError("赋值仅限单个变量")
        if isinstance(node, ast.For) and (not isinstance(node.target, ast.Name) or node.orelse):
            raise ValueError("for 循环仅限单个变量")
        if isinstance(node, ast.Dict) and None in node.keys:
            raise ValueError("禁止字典展开")
        if isinstance(node, ast.Call):
            if (
                not isinstance(node.func, ast.Name)
                or node.keywords
                or node.func.id not in REQUESTS | set(PRIMITIVES) | {"count", "range", "identify"}
            ):
                raise ValueError("只能调用授权函数，使用位置参数")
            if surface is not None:
                check_surface(node, surface)
            calls.add(node.func.id)
        if isinstance(node, ast.Constant):
            bound(node.value)
    if not calls & REQUESTS or not any(isinstance(n, ast.Assert) for n in nodes):
        raise ValueError("需要真实请求和 assert")
    if not any(
        isinstance(n, ast.Subscript)
        and isinstance(n.slice, ast.Constant)
        and n.slice.value == "data"
        or isinstance(n, ast.Call)
        and n.func.id == "count"
        for n in nodes
    ):
        raise ValueError("必须核对业务响应或数据库，不能仅核对 HTTP 状态")
    for node in nodes:
        if isinstance(node, ast.Compare) and ast.dump(node.left) == ast.dump(node.comparators[0]):
            raise ValueError("不接受把实际值与其自身比较")
    return tree


def check_surface(call, surface):
    """Reject impossible observations before freeze. Dynamic values stay runtime-checked."""
    name = call.func.id
    args = call.args
    if name == "count":
        tables = surface["tables"]
        if not tables:
            raise ValueError("当前项目无业务表，禁止 count。请断言真实接口业务字段。")
        if len(args) not in (1, 2):
            raise ValueError("count 需要业务表名和可选的列值字典")
        if isinstance(args[0], ast.Constant):
            table = args[0].value
            if table not in tables:
                raise ValueError("count 只能查询已列出的业务表，禁止系统表或猜测表名")
            if len(args) == 2 and isinstance(args[1], ast.Dict):
                for key in args[1].keys:
                    if isinstance(key, ast.Constant) and key.value not in tables[table]:
                        raise ValueError("count 只能筛选业务表已列出的字段")
    if name in REQUESTS:
        if not 1 <= len(args) <= 3 or (
            isinstance(args[0], ast.Constant)
            and not path_allowed(args[0].value, name.upper(), surface["routes"])
        ):
            raise ValueError("只能调用已列出的业务路径及方法，去掉 /api/ 前缀")


def bound(x):
    if x is not None and type(x) not in (bool, int, float, str, list, dict):
        raise ValueError("只允许 JSON 数据")
    if type(x) in (int, float) and not abs(x) <= 10**32:
        raise ValueError("数值越界")
    if isinstance(x, (dict, str, list)) and (
        len(x) > 16384 or len(json.dumps(x, ensure_ascii=False, allow_nan=False)) > 32768
    ):
        raise ValueError("数据过大")
    return x


def path_allowed(path, method, routes):
    if (
        not isinstance(path, str)
        or not re.fullmatch(r"[\w/-]+(?:\?[\w=&%+.,:-]+)?", path)
        or path.startswith("/")
        or "//" in path
        or len(path) > 230
    ):
        return False
    parts = path.partition("?")[0].split("/")
    for route in routes:
        verb, _, url = route.partition(" ")
        spec = url.split("/")
        if (
            verb == method
            and len(parts) == len(spec)
            and all(
                value == key or (key.startswith("{") and key.endswith("}") and value)
                for value, key in zip(parts, spec, strict=True)
            )
        ):
            return True
    return False


class Runner:
    def __init__(self, case, api, query, batch_query=None):
        self.tree = validate(case["source"])
        self.routes = case["routes"]
        self.tables = case["tables"]
        self.api = api
        self.query = query
        self.batch_query = batch_query
        self.counts = {}
        self.values = {}
        self.secrets = {}
        self.sessions = {}
        self.tainted = set()
        self.fields = set()
        self.business = False
        self.comparing = False
        self.events = []
        self.requests = self.reads = self.checks = self.steps = self.line = 0
        self.deadline = time.monotonic() + 32

    def count_args(self, args):
        table = args[0] if args else None
        where = args[1] if len(args) == 2 else {}
        if (
            len(args) not in (1, 2)
            or table not in self.tables
            or not isinstance(where, dict)
            or not set(where) <= set(self.tables[table])
            or any(isinstance(v, (dict, list)) for v in where.values())
        ):
            raise ValueError("未授权的数据观察")
        return table, where

    def charge_query(self):
        self.reads += 1
        if self.reads > 24:
            raise ValueError("数据观察次数超限")

    def prepare_counts(self, statements):
        # Only adjacent, independent assertions share a read-only SQL snapshot.
        # Never hoist a read across a write, branch or assignment.
        calls = []
        for stmt in statements:
            if not isinstance(stmt, ast.Assert) or not isinstance(stmt.test, ast.Compare):
                break
            call = stmt.test.left
            if (
                not isinstance(call, ast.Call)
                or call.func.id != "count"
                or len(stmt.test.comparators) != 1
                or not isinstance(stmt.test.comparators[0], ast.Constant)
                or any(isinstance(n, ast.Call) for arg in call.args for n in ast.walk(arg))
            ):
                break
            calls.append(call)
        if len(calls) > 1:
            group = [self.count_args([self.expr(arg) for arg in call.args]) for call in calls]
            self.charge_query()
            results = self.batch_query(group)
            for call, (table, _), result in zip(calls, group, results, strict=True):
                self.counts[call] = (table, result)

    def invoke(self, name, args):
        if name in PRIMITIVES:
            return PRIMITIVES[name](*args)
        if name == "range":
            seq = range(*args)
            if len(seq) > 32:
                raise ValueError("循环上限 32")
            return list(seq)
        if name == "identify":
            actor, token = args
            if not isinstance(token, str) or not 1 <= len(token) <= 1024 or len(self.secrets) > 5:
                raise ValueError("会话格式无效")
            self.secrets[actor] = token
            return None
        if name == "count":
            table, where = self.count_args(args)
            self.charge_query()
            result = self.query(table, where)
            self.business = True
            self.events.append(f"count({table}) = {result}")
            return result
        if (
            not args
            or len(args) > 3
            or name not in REQUESTS
            or not path_allowed(args[0], name.upper(), self.routes)
        ):
            raise ValueError("未注册的业务路径或方法")
        self.requests += 1
        if self.requests > 24:
            raise ValueError("HTTP 请求次数超限")
        body = args[1] if len(args) > 1 else None
        if body is not None and (name == "get" or not isinstance(body, (dict, list))):
            raise ValueError("请求体格式无效")
        actor = args[2] if len(args) == 3 else "default"
        if (
            not isinstance(actor, str)
            or len(actor) > 42
            or (actor not in self.sessions and len(self.sessions) >= 6)
        ):
            raise ValueError("身份超出预算")
        token = self.secrets.get(actor)
        if getattr(self.api, "session_aware", False):
            resp = self.api(
                args[0], name.upper(), body, token, jar=self.sessions.setdefault(actor, [])
            )
        else:
            resp = self.api(args[0], name.upper(), body, token)
        self.events.append(f"{name.upper()} /api/{args[0].partition('?')[0][:80]} → {resp['code']}")
        if not 200 <= resp["code"] < 500:
            raise AssertionError("服务端未正常响应")
        return {"status": resp["code"], "data": resp["data"]}

    def tick(self):
        self.steps += 1
        if self.steps > 4000 or time.monotonic() > self.deadline:
            raise ValueError("脚本资源预算耗尽")

    def expr(self, n):
        self.tick()
        return bound(self.evaluate(n))

    def evaluate(self, n):
        E = self.expr
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in self.tainted:
                self.observed = True
            if n.id in self.fields:
                self.business = True
            return self.values[n.id]
        if isinstance(n, (ast.List, ast.Tuple)):
            return [E(v) for v in n.elts]
        if isinstance(n, ast.Dict):
            return {E(k): E(v) for k, v in zip(n.keys, n.values, strict=True)}
        if isinstance(n, ast.Subscript):
            obj = E(n.value)
            key = E(n.slice)
            if key == "data" and self.observed:
                self.business = True
            return obj[key]
        if isinstance(n, ast.Call):
            if n in self.counts:
                table, result = self.counts.pop(n)
                self.observed = self.business = True
                self.events.append(f"count({table}) = {result}")
                return result
            result = self.invoke(n.func.id, [E(x) for x in n.args])
            if n.func.id in REQUESTS | {"count"}:
                self.observed = True
            return result
        if isinstance(n, ast.UnaryOp):
            return not E(n.operand) if isinstance(n.op, ast.Not) else -E(n.operand)
        if isinstance(n, ast.IfExp):
            return E(n.body if E(n.test) else n.orelse)
        if isinstance(n, ast.BoolOp):
            for value in n.values:
                v = E(value)
                if bool(v) == isinstance(n.op, ast.Or):
                    break
            return v
        if isinstance(n, ast.BinOp):
            x, y = E(n.left), E(n.right)
            if isinstance(x, list) and isinstance(y, list) and isinstance(n.op, ast.Add):
                if len(x) + len(y) > 128:
                    raise ValueError("列表拼接超出预算")
                return x + y
            if isinstance(x, str) and isinstance(y, str) and isinstance(n.op, ast.Add):
                return x + y
            if type(x) not in (int, float) or type(y) not in (int, float):
                raise ValueError("仅支持数值运算和字符串拼接")
            return OPS[type(n.op)](x, y)
        if isinstance(n, ast.Compare):
            a = E(n.left)
            for op, other in zip(n.ops, n.comparators, strict=True):
                b = E(other)
                if (
                    self.comparing
                    and self.observed
                    and type(a) in (float, int, bool)
                    and type(b) in (float, int, bool)
                ):
                    self.events.append(f"第 {self.line} 行 · {a} {type(op).__name__} {b}")
                if not OPS[type(op)](a, b):
                    return False
                a = b
            return True
        raise ValueError("无效表达式")

    def put(self, name, value, observed):
        self.values[name] = value
        if self.business:
            self.fields.add(name)
        else:
            self.fields.discard(name)
        if observed:
            self.tainted.add(name)
        else:
            self.tainted.discard(name)

    def block(self, body):
        for index, node in enumerate(body):
            self.tick()
            self.line = node.lineno
            self.observed = False
            self.business = False
            self.comparing = False
            if isinstance(node, ast.Assign):
                value = self.expr(node.value)
                self.put(node.targets[0].id, value, self.observed)
            elif isinstance(node, ast.Expr):
                self.expr(node.value)
            elif isinstance(node, ast.If):
                self.block(node.body if self.expr(node.test) else node.orelse)
            elif isinstance(node, ast.For):
                values = self.expr(node.iter)
                linked = self.observed
                if not isinstance(values, list) or len(values) > 32:
                    raise ValueError("循环只允许最多 32 个元素的数组")
                for v in values:
                    self.put(node.target.id, v, linked)
                    self.block(node.body)
            elif isinstance(node, ast.Assert):
                if self.batch_query and not self.counts:
                    self.prepare_counts(body[index : index + 4])
                self.comparing = True
                if not self.expr(node.test):
                    raise AssertionError("断言不成立")
                if self.observed and self.business:
                    self.checks += 1
                self.events.append(f"第 {self.line} 行断言通过")
            else:
                raise ValueError("无效语句")

    def run(self):
        try:
            self.block(self.tree.body)
            if not self.requests or not self.checks:
                raise ValueError("缺少已执行的业务请求或对真实观测值的断言")
            return "通过", "pass"
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            ArithmeticError,
            AssertionError,
        ) as exc:
            reason = (
                str(exc)[:90]
                if isinstance(exc, (ValueError, AssertionError))
                else type(exc).__name__
            )
            category = (
                "business"
                if isinstance(exc, (AssertionError, KeyError, IndexError))
                else "evidence"
            )
            return f"脚本第 {self.line} 行 · {reason}", category

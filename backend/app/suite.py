"""The service, never Engineer, owns these contract tests."""

import json


def contract(files):
    modules = json.loads(files["project.json"])["modules"]
    cases = [dict(kind="health", title="FastAPI 与项目数据库", expected="ok")]
    cases.extend(
        dict(kind="preview", width=width, title=f"{device}预览与页内导航", expected="ok")
        for width, device in ((1280, "桌面"), (390, "手机"))
    )
    if "collection" in modules:
        cases.append(
            dict(kind="collection", title="新增、查询、更新、删除及数据库一致性", expected="ok")
        )
    if "sales" in modules:
        cases.append(
            dict(
                kind="commerce",
                title="商品权限、幂等下单、库存并发、事务回滚与销售额",
                expected="16/16",
            )
        )
    if "console" in modules:

        def step(target, value=None, action=None):
            return dict(
                action=action or ("click" if value is None else "fill"),
                target=target,
                value=value or "",
            )

        def login(name):
            return [step("name", name), step("password", "fixture-" + name), step("enter")]

        steps = [
            step("gate", "创建管理员账号", "wait"),
            *login("Owner"),
            step("new"),
            step("title", "茶杯"),
            step("sku", "TEA"),
            step("price", "12.99"),
            step("initial", "4"),
            step("save"),
            step("stock-0", "库存 4", "wait"),
            step("logout"),
            step("gate", "登录工作台", "wait"),
            step("switch"),
            *login("Buyer"),
            step("plus-0"),
            step("plus-0"),
            step("checkout"),
            step("status-0", "已下单", "wait"),
            step("cancel-0"),
            step("status-0", "已取消", "wait"),
            step("tab-0"),
        ]
        cases.extend(
            [
                dict(
                    title="桌面双角色下单与取消后库存",
                    width=1240,
                    target="stock-0",
                    steps=steps,
                    expected="库存 4",
                ),
                dict(
                    title="手机端管理员复核净销售",
                    width=390,
                    target="total",
                    steps=[step("gate", "登录工作台", "wait"), *login("Owner"), step("tab-2")],
                    expected="¥0.00",
                ),
            ]
        )
    return cases

"""Generate static TypeScript contracts from FastAPI's own published document."""

import json


def literal(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def render(node, schemas, depth=0):
    if depth > 16 or not isinstance(node, dict):
        return "unknown"

    def child(item):
        return render(item, schemas, depth + 1)

    if "$ref" in node:
        name = node["$ref"].split("/")[-1]
        return "Models[" + literal(name) + "]" if name in schemas else "unknown"
    if "const" in node:
        return literal(node["const"])
    if node.get("enum"):
        return " | ".join(literal(x) for x in node["enum"])
    for key, op in (("anyOf", " | "), ("oneOf", " | "), ("allOf", " & ")):
        if node.get(key):
            return "(" + op.join(child(x) for x in node[key]) + ")"
    kind = node.get("type")
    if isinstance(kind, list):
        return " | ".join(child({"type": k}) for k in kind)
    if kind == "array":
        return "Array<" + child(node.get("items")) + ">"
    if kind == "object" or "properties" in node:
        props = node.get("properties", {})
        req = set(node.get("required", []))
        if not props:
            return "Record<string," + child(node.get("additionalProperties")) + ">"
        return (
            "{ "
            + (
                "; ".join(
                    literal(k) + (": " if k in req else "?: ") + child(v)
                    for k, v in sorted(props.items())
                )
            )
            + " }"
        )
    return {
        "boolean": "boolean",
        "integer": "number",
        "number": "number",
        "null": "null",
        "string": "string",
    }.get(kind, "unknown")


def generate(spec):
    schemas = spec.get("components", {}).get("schemas", {})
    out = [
        "// Generated from FastAPI OpenAPI. Do not edit.",
        "import { api } from './http'",
        "export interface Models {",
    ]
    for name, model in sorted(schemas.items()):
        out.append("  " + literal(name) + ": " + render(model, schemas))
    out += ["}", "export interface Routes {"]
    for url, routes in sorted(spec["paths"].items()):
        if not url.startswith("/api/"):
            continue
        for method, route in sorted(routes.items()):
            if method not in ("get", "post", "put", "delete", "patch"):
                continue

            def schema(obj):
                return obj.get("content", {}).get("application/json", {}).get("schema")

            body = route.get("requestBody", {})
            params = {
                k["name"]: k["schema"]
                for k in route.get("parameters", [])
                if "schema" in k and k.get("in") in ("path", "query")
            }
            required = [k["name"] for k in route.get("parameters", []) if k.get("required")]
            args = (
                render(dict(type="object", properties=params, required=required), schemas)
                if params
                else "Record<string, never>"
            )
            payload = render(schema(body), schemas) if body else "undefined"
            results = [
                render(schema(v), schemas) if schema(v) is not None else "null"
                for k, v in route.get("responses", {}).items()
                if k.startswith("2")
            ]
            name = literal(method.upper() + " " + url[5:])
            out.append(
                f"  {name}: {{ params: {args}; body: {payload}; result: {' | '.join(results) or 'unknown'} }}"
            )
    out += [
        "}",
        """export function request<K extends keyof Routes>(key: K, params: Routes[K]['params'], body: Routes[K]['body']): Promise<Routes[K]['result']> {
  const [method, raw] = key.split(' ')
  let path = raw
  const query = new URLSearchParams()
  for (const [k,v] of Object.entries(params)) {
    if (path.includes('{'+k+'}')) path = path.replace('{'+k+'}',encodeURIComponent(String(v)))
    else if(v != null) query.append(k,String(v))
  }
  if (query.size) path += '?' + query.toString()
  return api(path,body,method)
}""",
    ]
    result = {
        "frontend/src/service.generated.ts": "\n".join(out) + "\n",
        "frontend/src/openapi.json": literal(spec) + "\n",
    }
    if sum(len(s.encode()) for s in result.values()) > 300000:
        raise ValueError("API contract exceeds code generation budget")
    return result

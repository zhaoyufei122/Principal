"""Per-role stdio MCP server, launched by Codex. Standard library only, run with python -I.

The launcher supplies the caller and data directory. Tool arguments can never choose a
URL, a credential, a caller, a call chain or an arbitrary lab subcommand.
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))
SERVER = "principal_lab"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def access(key, permission):
    if key == "secretary":
        return "secretary"
    if permission == "read":
        return "reviewer"
    return "pi" if key.endswith(":pi") else "worker"


def tools_for(role):
    """The schema doubles as an allowlist. Only the secretary can address another lab."""
    tools = {}

    def add(name, description, **fields):
        props = {k.rstrip("?"): {"type": "string", "description": desc, "minLength": 1, "maxLength": 32000}
                 for k, desc in fields.items()}
        schema = {"type": "object", "properties": props, "additionalProperties": False,
                  "required": [k for k in fields if not k.endswith("?")]}
        tools[name] = {"name": name, "description": description, "inputSchema": schema,
                       "annotations": {"readOnlyHint": name == "lab_status", "destructiveHint": False,
                                       "openWorldHint": False}}

    add("lab_status", "查看 Principal 登记的真实岗位、模型、任务和最近进展。派单前先确认岗位 ID。")
    if role == "reviewer":
        return tools
    sec = role == "secretary"
    target = "实验室ID/岗位ID，例如 demo/m1" if sec else "本实验室岗位 ID，例如 m1 或 m2"
    task = "实验室ID/任务编号，例如 demo/3" if sec else "任务编号字符串，例如 3"
    add("lab_ask", "请指定岗位在其独立会话中回复。用于讨论方案或独立复核，超时用 lab_result 继续取同一回执。",
        target=target, text="问题与需要核对的材料")
    add("lab_result", "获取 lab_ask 返回的待取回执，不要重新提问。", ticket="原回执号")
    add("lab_tell", "给正式岗位留言并唤起它，不等待回复。需要交付时使用 lab_assign。", target=target, text="留言")
    if not sec:
        add("lab_report", "向秘书上报需要用户决定的问题，等待用户答复后再行动。", text="请示内容和备选方案")
    if sec or role == "pi":
        add("lab_assign", "向正式成员异步派单。返回任务号仅表示已派单，结果会自动交回。填写 check 可逐项验收。",
            target=target, text="任务目标、范围和交付物", **{"check?": "验收标准"})
        add("lab_accept", "核对真实回执后通过验收。", target=task, text="验收依据")
        add("lab_reject", "将有回执的任务退回原成员修正，修正后重新交回。", target=task, text="退回原因与要求")
    return tools


def validate(tools, name, args):
    if not isinstance(name, str) or name not in tools or not isinstance(args, dict):
        raise ValueError("此岗位没有这个协作工具。")
    schema = tools[name]["inputSchema"]
    if not args.keys() <= schema["properties"].keys() or not args.keys() >= set(schema["required"]):
        raise ValueError("请按工具定义填写参数，不能指定其他身份或额外字段。")
    for key, value in args.items():
        if not isinstance(value, str) or not value.strip() or len(value) > schema["properties"][key]["maxLength"]:
            raise ValueError(f"参数 {key} 应为非空文本，最多 32000 个字符。")


def request_core(info_path, caller, name, args):
    info = json.loads(info_path.read_text(encoding="utf-8"))
    req = urllib.request.Request(
        f"http://127.0.0.1:{int(info['port'])}/api/codex/lab",
        data=json.dumps({"caller": caller, "tool": name, "arguments": args}).encode(),
        headers={"Content-Type": "application/json", "X-Lab-Token": info["token"]})
    try:
        with LOCAL.open(req, timeout=60) as response:
            result = json.load(response)
    except urllib.error.HTTPError as e:
        with e:
            if e.code == 400:
                raise ValueError(json.load(e).get("detail") or "协作请求未成功。") from None
            raise ValueError(f"Principal 服务返回 {e.code}，请核对岗位和后台版本。") from None
    return result["text"]


def handle(message, tools, call):
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in message:
        return None
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    method, params = message.get("method"), message.get("params", {})
    if not isinstance(params, dict):
        return {**reply, "error": {"code": -32602, "message": "Invalid params"}}
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {"protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
                  "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER, "version": "1.0.0"},
                  "instructions": "Principal 的正式实验室岗位只能通过这些工具协作。不要用同名内部子代理代替。"}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": list(tools.values())}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        error = False
        try:
            validate(tools, name, args)
            text = call(name, args)
        except (OSError, KeyError, TypeError, json.JSONDecodeError):
            text, error = "无法确认 Principal 回执，请检查后台和 lab_status。不要重复派单或手写任务板。", True
        except ValueError as exc:
            text, error = str(exc), True
        result = {"content": [{"type": "text", "text": text}], "isError": error}
    else:
        return {**reply, "error": {"code": -32601, "message": "Method not found"}}
    return {**reply, "result": result}


def main():
    path, caller, role = sys.argv[1:]
    tools = tools_for(role)
    for line in sys.stdin.buffer:
        try:
            response = handle(json.loads(line), tools, lambda name, args: request_core(Path(path), caller, name, args))
        except (ValueError, RecursionError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

from pytest_bdd import given, scenarios, then, when

scenarios("../features/mcp_session.feature")


@given("только что запущенный сервер")
def fresh(s):
    assert not s.calls


@when("клиент отправляет initialize с версией протокола «2025-11-25»")
def initialize(s):
    s.rpc("initialize", protocolVersion="2025-11-25")


@then("сервер соглашается на эту версию и представляется как «Verify»")
def identity(s):
    assert (
        s.result["serverInfo"]["name"] == "Verify" and s.result["protocolVersion"] == "2025-11-25"
    )


@then("объявляет свои возможности")
def capabilities(s):
    assert "tools" in s.result["capabilities"]


@when("клиент запрашивает список инструментов")
def listing(s):
    s.rpc("tools/list")
    s.tools = s.result["tools"]


@then("в нём ровно «review_answer» и «get_review»")
def names(s):
    assert [t["name"] for t in s.tools] == ["review_answer", "get_review"]


@then("каждая схема закрыта для лишних свойств")
def closed(s):
    assert all(t["inputSchema"]["additionalProperties"] is False for t in s.tools)


@then(
    "review_answer требует «question» и «answer» и не помечен как только для чтения, потому что он платный"
)
def paid(s):
    t = s.tools[0]
    assert (
        t["inputSchema"]["required"] == ["question", "answer"]
        and t["annotations"]["readOnlyHint"] is False
    )


@then("get_review требует «job_id» и помечен как только для чтения, потому что он бесплатный")
def free(s):
    t = s.tools[1]
    assert t["inputSchema"]["required"] == ["job_id"] and t["annotations"]["readOnlyHint"] is True


@when("клиент протокола «2026-07-28» вызывает server/discover")
def discover(s):
    s.rpc("server/discover", _meta={"io.modelcontextprotocol/protocolVersion": "2026-07-28"})


@then("он узнаёт версии «2026-07-28», «2025-11-25», «2025-06-18» и «2025-03-26»")
def versions(s):
    assert s.result["supportedVersions"] == ["2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26"]


@then("результат содержит resultType «complete»")
def complete(s):
    assert s.result["resultType"] == "complete"


@when("клиент отправляет уведомление notifications/initialized")
def notify(s):
    s.rpc("notifications/initialized")


@then("ничего не отправляется в ответ")
def silent(s):
    assert s.reply is None


@when("клиент вызывает несуществующий инструмент «delete_all»")
def unknown(s):
    s.rpc("tools/call", name="delete_all")


@then("он получает ошибку JSON-RPC -32602 «Unknown tool», а не результат инструмента")
def error(s):
    assert s.reply["error"] == {"code": -32602, "message": "Unknown tool"}


@then("сессия по-прежнему отвечает на ping")
def ping(s):
    s.rpc("ping")
    assert s.reply["result"] == {}

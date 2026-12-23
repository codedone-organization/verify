import json
import os
import subprocess
import sys

# Smoke-тест STDIO-сервера: проверяет, что сервер отвечает на корректные
# JSON-RPC запросы, корректно обрабатывает ошибки и падает при неверной конфигурации.
# Тест не делает обращений к реальным провайдерам (все ключи — заглушки).

# Версии протокола MCP: старая и современная, чтобы проверить обе ветки обработки.
LEGACY_VERSION = "2025-11-25"
MODERN_VERSION = "2026-07-28"
PROTOCOL_META = {"io.modelcontextprotocol/protocolVersion": MODERN_VERSION}
SERVER_INFO = {"name": "Verify", "version": "3.1.0"}
CONFIG_PREFIXES = ("ANTHROPIC_", "CLAUDE_", "DEEPSEEK_", "GEMINI_", "LUNA_", "OPENAI_", "VERIFY_")


def request(request_id, method, **params):
    # Собирает JSON-RPC сообщение: только id/method обязательны, params добавляется при наличии.
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params:
        message["params"] = params
    return message


def run(binary, env, requests):
    # Запускает сервер как подпроцесс и пишет запросы в stdin по одному JSON-объекту на строку.
    wire = "".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in requests)
    return subprocess.run(
        [binary, "-m", "verify_app"],
        input=wire,
        check=False,
        text=True,
        capture_output=True,
        env=env,
        timeout=90,
    )


def check_tools(result):
    # Проверяет набор инструментов и описание: должны быть оба инструмента,
    # перечисленные критики и упоминание параллельности и итогового ответа.
    tools = result["tools"]
    assert [tool["name"] for tool in tools] == ["review_answer", "get_review"]
    description = tools[0]["description"]
    assert all(critic in description for critic in ("DeepSeek", "Gemini", "Astra")), description
    assert "parallel" in description, description
    assert "final answer" in description, description


def check_mcp(binary, env):
    # Сценарий проверки основного MCP-поведения: от некорректного JSON до discovery.
    requests = [
        "{invalid json",  # невалидный JSON — проверяем ошибку разбора
        request(1, "initialize", protocolVersion=LEGACY_VERSION),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},  # уведомление без id
        request(2, "tools/list"),  # список инструментов без метаданных
        request(3, "tools/call", name="review_answer", arguments={"question": "", "answer": "bad"}),  # невалидный вход -> ошибка
        request(4, "tools/call", name="get_review", arguments={"job_id": "invalid"}),  # несуществующий job_id -> ошибка
        request(5, "server/discover", _meta=PROTOCOL_META),  # discovery с современной версией протокола
        request(6, "ping"),  # ping — должен ответить пустым результатом
        request(7, "tools/list", _meta=PROTOCOL_META),  # tools/list с _meta — полный ответ
    ]
    process = run(binary, env, requests)
    assert process.returncode == 0, process.stderr
    assert not process.stderr, process.stderr
    replies = [json.loads(line) for line in process.stdout.splitlines()]
    replies.sort(key=lambda reply: reply["id"] or 0)  # ошибка парсинга без id уходит первым
    assert [reply["id"] for reply in replies] == [None, 1, 2, 3, 4, 5, 6, 7]
    assert replies[0]["error"]["code"] == -32700  # JSON parse error
    assert replies[1]["result"]["protocolVersion"] == LEGACY_VERSION  # сервер подтверждает запрошенную версию
    assert replies[1]["result"]["serverInfo"] == SERVER_INFO
    check_tools(replies[2]["result"])
    assert replies[3]["result"]["isError"] and replies[4]["result"]["isError"]  # оба вызова должны вернуть ошибку
    discover = replies[5]["result"]
    assert discover["resultType"] == "complete"
    assert discover["_meta"]["io.modelcontextprotocol/serverInfo"] == SERVER_INFO
    assert MODERN_VERSION in discover["supportedVersions"]  # современная версия поддерживается
    assert replies[6]["result"] == {}
    assert replies[7]["result"]["resultType"] == "complete"  # tools/list с _meta возвращает полный ответ
    check_tools(replies[7]["result"])


def check_startup_failure(binary, env, variable, rejected_value, private_values):
    # Проверяет, что неверное значение переменной окружения роняет сервер на старте
    # и что ошибка не раскрывает конфиденциальные значения.
    process = run(binary, dict(env, **{variable: rejected_value}), [request(1, "ping")])
    assert process.returncode == 1, f"{variable} should fail at startup"
    assert not process.stdout, f"{variable} failure wrote to stdout"
    assert variable in process.stderr, f"startup error should name {variable}"
    for value in private_values:
        assert value not in process.stderr, f"{variable} failure disclosed configuration"


def main(binary):
    # Точка входа: собирает окружение без реальных секретов и запускает все проверки.
    # Удаляем реальные конфигурационные переменные из окружения процесса.
    env = {key: value for key, value in os.environ.items() if not key.startswith(CONFIG_PREFIXES)}
    # Заглушки для ключей провайдеров: тест не должен нести реальные секреты.
    dummy_keys = {
        "ANTHROPIC_API_KEY": "anthropic-smoke-placeholder",
        "OPENAI_API_KEY": "openai-smoke-placeholder",
        "DEEPSEEK_API_KEY": "deepseek-smoke-placeholder",
        "GEMINI_API_KEY": "gemini-smoke-placeholder",
    }
    env.update(dummy_keys, DEEPSEEK_MODEL="deepseek-v4-pro", DEEPSEEK_WEB_SEARCH="true")
    check_mcp(binary, env)  # основной сценарий: MCP-обмен в STDIO

    check_startup_failure(binary, env, "DEEPSEEK_WEB_SEARCH", "false", dummy_keys.values())  # неверный boolean
    invalid_search = "invalid-search-smoke-value"  # мусорное значение вместо boolean
    check_startup_failure(
        binary, env, "DEEPSEEK_WEB_SEARCH", invalid_search, (*dummy_keys.values(), invalid_search)
    )
    check_startup_failure(binary, env, "ANTHROPIC_API_KEY", "", dummy_keys.values())  # пустой ключ
    check_startup_failure(binary, env, "DEEPSEEK_API_KEY", "", dummy_keys.values())  # пустой ключ
    check_startup_failure(binary, env, "GEMINI_API_KEY", "", dummy_keys.values())  # пустой ключ
    invalid_model = "models/gemini-custom?setting=secret"  # невалидное имя модели с секретом в query
    check_startup_failure(
        binary, env, "GEMINI_MODEL", invalid_model, (*dummy_keys.values(), invalid_model)
    )
    print("STDIO smoke test passed; no upstream requests")  # все проверки пройдены


if __name__ == "__main__":
    main(sys.executable)

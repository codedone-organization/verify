from pytest_bdd import given, parsers, scenarios, then, when

DEFECTS = {
    "пустой вопрос из пробелов": {"question": " "},
    "пустой ответ": {"answer": ""},
    "вопрос, который не является строкой": {"question": 2},
    "неизвестный аргумент": {"extra": True},
    "сообщение контекста с ролью «tool»": {"context": [{"role": "tool", "content": "a"}]},
    "сообщение контекста, повторяющее ответ": {
        "context": [{"role": "assistant", "content": "private-answer"}]
    },
    "ответ размером 200001 байт": {"answer": "x" * 200001},
    "request_id длиной 129 символов": {"request_id": "x" * 129},
}
scenarios("../features/input_validation.feature")


@given("сервер, в котором любой вызов провайдера провалил бы сценарий")
def fresh(s):
    assert not s.calls


@when(parsers.parse("ChatGPT отправляет запрос на проверку с дефектом: {value}"))
def defect(s, value):
    s.start(**DEFECTS[value])


@then(parsers.parse("пользователь получает ошибку инструмента с текстом «{value}»"))
def error(s, value):
    assert s.result["isError"] and value in s.text


@then("ни один провайдер не вызывался")
def free(s):
    assert not s.calls


@then("задача не создана")
def no_job(s):
    assert not s.store.jobs


@given("все провайдеры работают исправно")
def healthy(s):
    assert not s.wire.errors


@when("ChatGPT отправляет вопрос ровно в 200000 байт")
def limit(s):
    s.start(question="я" * 100000, answer="x" * 200000)


@then("проверка завершена")
def complete(s):
    assert s.status["status"] == "completed"


@then("критики получили вопрос без усечения")
def full(s):
    assert all(
        s.inputs[n]["question"] == "я" * 100000 and s.inputs[n]["answer"] == "x" * 200000
        for n in ("DeepSeek", "Gemini", "Claude")
    )

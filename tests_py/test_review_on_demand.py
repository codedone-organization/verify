from datetime import UTC, datetime

from pytest_bdd import given, scenarios, then, when
from wire import EXPECTED

HISTORY = [{"role": "user", "content": "one"}, {"role": "assistant", "content": "two"}]
scenarios("../features/review_on_demand.feature")


@given("все провайдеры работают исправно")
def healthy(s):
    assert not s.wire.errors


@when("ChatGPT просит проверить вопрос и ответ на него")
@when("ChatGPT не передаёт ни context_complete, ни контекст")
@when("ChatGPT просит проверку и не передаёт никакой даты")
@when("ChatGPT просит проверку")
def start(s):
    s.start()


@then("проверка завершена и не является ошибкой")
def done(s):
    assert s.status["status"] == "completed" and not s.result["isError"]


@then(
    "текст содержит критики DeepSeek, Gemini и Claude в этом порядке, затем итоговый ответ Astra без изменений"
)
def order(s):
    assert s.text == EXPECTED


@then("структурированное содержимое хранит тот же текст в поле final_answer")
def same(s):
    assert s.text == s.status["final_answer"]


@then("проверка стоила ровно шесть вызовов провайдеров: три критика с поиском и один синтез")
def count(s):
    assert sorted(s.calls) == sorted(
        ["DeepSeek", "Gemini", "Search", "Grounded", "Claude", "Astra"]
    )


@when("ChatGPT передаёт вопрос, ответ, предыдущую часть диалога и context_complete равный false")
def context(s):
    s.start(context=HISTORY, context_complete=False)


@then("DeepSeek, Gemini и Claude получили один и тот же вход")
def shared(s):
    assert s.inputs["DeepSeek"] == s.inputs["Gemini"] == s.inputs["Claude"]


@then("этот вход содержит вопрос, ответ и контекст в хронологическом порядке")
def chronology(s):
    assert s.inputs["Gemini"] == s.args | {
        "context": HISTORY,
        "context_complete": False,
        "as_of": s.inputs["Gemini"]["as_of"],
    }


@then("критикам сказано, что контекст неполный")
def incomplete(s):
    assert s.inputs["Claude"]["context_complete"] is False


@then("критикам сказано, что контекст полный")
def default(s):
    assert s.inputs["Claude"]["context_complete"] is True


@then("контекст, который они получили, пуст")
def empty(s):
    assert s.inputs["Claude"]["context"] == []


@then("критики получили момент as_of, записанный сервером")
def stamp(s):
    assert all(s.inputs[n]["as_of"] for n in ("Claude", "DeepSeek", "Gemini"))


@then("as_of — это время в формате ISO-8601 в UTC")
def utc(s):
    assert datetime.fromisoformat(s.inputs["Claude"]["as_of"]).tzinfo == UTC


@then("последний вызов провайдера — синтез Astra, после всех критиков")
def last(s):
    assert s.calls[-1] == "Astra" and len(s.calls) == 6


@then("она получила вопрос и ответ")
def original(s):
    assert s.args.items() <= s.inputs["Astra"].items()


@then("она получила критики DeepSeek, Gemini и Claude, каждую под именем критика")
def critiques(s):
    assert all(
        s.inputs["Astra"][n.lower() + "_critique"] == n + " text"
        and s.inputs["Astra"][n.lower() + "_sources"]
        for n in ("Claude", "Gemini", "DeepSeek")
    )


@when("ChatGPT просит проверку и передаёт request_id")
def operation(s):
    s.start(request_id="never-forward")


@then("ни один запрос к провайдеру не содержит этот request_id")
def private(s):
    assert "never-forward" not in str(s.inputs) and len(s.inputs) == 6

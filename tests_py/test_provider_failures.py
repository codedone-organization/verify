from pytest_bdd import given, parsers, scenarios, then, when
from wire import EXPECTED

scenarios("../features/provider_failures.feature")


@given(
    parsers.parse("провайдер {value} один раз отвечает лимитом запросов, затем восстанавливается")
)
def recover(s, value):
    s.wire.errors[value] = [429]


@given("остальные провайдеры работают исправно")
@given("все критики работают")
def healthy(s):
    assert len(s.wire.errors) == 1


@when("ChatGPT просит проверку")
def start(s):
    s.start()


@then("проверка завершена")
@then("проверка завершена и не является ошибкой")
@then("проверка завершена и содержит критики")
def done(s):
    assert s.status["status"] == "completed" and not s.result["isError"] and "Критика" in s.text


@then("результат совпадает с результатом безупречной проверки")
def same(s):
    assert s.text == EXPECTED


@then(parsers.parse("провайдер {value} вызван дважды"))
@then(parsers.parse("критик {value} вызван ровно два раза"))
def twice(s, value):
    assert s.calls.count(value) == 2


@then("всего проверка сделала семь вызовов провайдеров")
def seven(s):
    assert len(s.calls) == 7


@given(parsers.parse("критик {value} уходит в таймаут и снова уходит в таймаут при повторе"))
def timeout(s, value):
    s.wire.errors[value] = ["timeout"] * 2


@then(parsers.parse("в результате нет критики {value}"))
def missing(s, value):
    assert value not in s.text


@then("в результате есть критики двух других критиков")
def others(s):
    assert s.text.count("## Критика") == 2


@then("в результате есть итоговый ответ Astra")
def synthesis(s):
    assert "Astra text" in s.text


@given("все критики работают, но Astra падает дважды")
def unavailable(s):
    s.wire.errors["Astra"] = [503] * 2


@then("в результате есть критики DeepSeek, Gemini и Claude")
def critics(s):
    assert all(n + " text" in s.text for n in ("DeepSeek", "Gemini", "Claude"))


@then("в результате нет заголовка итогового ответа Astra")
def no_final(s):
    assert "Astra" not in s.text and "partial" not in s.text and s.calls.count("Astra") == 2


@then("Astra вызвана ровно два раза, и никакая другая модель её не заменила")
def no_fallback(s):
    assert s.calls.count("Astra") == 2 and len(s.calls) == 7


@given("каждый критик падает дважды")
def all_fail(s):
    s.fail_all()


@then("результат — ошибка со статусом «failed»")
def failed(s):
    assert s.result["isError"] and s.status["status"] == "failed"


@then("ошибка называет этап «fable_critique» и код «ALL_CRITIQUES_FAILED»")
def reason(s):
    assert (
        s.status["error"]["stage"] == "fable_critique"
        and s.status["error"]["code"] == "ALL_CRITIQUES_FAILED"
    )


@then("в результате нет final_answer")
def absent(s):
    assert "final_answer" not in s.status


@then("Astra не вызывалась")
def skipped(s):
    assert "Astra" not in s.calls


@then("сделано только шесть вызовов провайдеров: по два на критика")
def six(s):
    assert sorted(s.calls) == sorted(["DeepSeek", "Gemini", "Claude"] * 2)


@given("проверка, которая упала, потому что все критики вернули HTTP_401")
def prior(s):
    s.fail_all()
    s.start()
    s.save()


@when("ChatGPT опрашивает задачу через get_review")
def poll(s):
    s.poll()


@then("сообщается тот же сбой: статус «failed», код «ALL_CRITIQUES_FAILED»")
def cached(s):
    assert (
        s.status == s.saved
        and s.status["status"] == "failed"
        and s.status["error"]["code"] == "ALL_CRITIQUES_FAILED"
    )


@then("ни один провайдер не вызывался")
def free(s):
    assert len(s.calls) == s.before


@given("ответы Astra обрываются, не закончившись, дважды")
def cut(s):
    s.wire.errors["Astra"] = ["cut"] * 2

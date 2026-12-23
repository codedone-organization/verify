from pytest_bdd import given, scenarios, then, when

scenarios("../features/repeat_delivery.feature")


@given("завершённая проверка, которую ChatGPT запросил с request_id «operation-1»")
@given("завершённая проверка, запрошенная с request_id «operation-1»")
def initial(s):
    s.args["request_id"] = "operation-1"
    s.start()
    s.save()


@when("платформа доставляет тот же вызов ещё раз")
@when("ChatGPT отправляет точно такие же вопрос и ответ ещё раз")
def again(s):
    s.start()


@then("пользователь получает ту же задачу и тот же текст")
def same(s):
    assert s.status == s.saved and s.status["status"] == "completed"


@then("повторная доставка ничего не стоила: всего одна оплаченная проверка")
def one(s):
    assert len(s.calls) == 6


@given("проверка, которая всё ещё выполняется")
def slow(s):
    s.slow()
    s.start()
    s.save()


@then("это та же задача, всё ещё «pending»")
def pending(s):
    assert s.status["status"] == "pending" and s.job == s.saved["job_id"]


@then("за новое ничего не заплачено")
def free(s):
    s.wire.release.set()
    s.store.poll(s.job, 10)
    assert len(s.calls) == 6


@when("ChatGPT отправляет тот же request_id с другим ответом")
def conflict(s):
    s.start(answer="different")


@then("это ошибка с текстом «request_id already used for different input»")
def error(s):
    assert s.result["isError"] and "request_id already used for different input" in s.text


@then("для неё не вызывался ни один провайдер")
def unchanged(s):
    assert len(s.calls) == s.before

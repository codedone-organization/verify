from pytest_bdd import given, scenarios, then, when

scenarios("../features/long_running_review.feature")


@given("проверка, в которой один критик ещё работает, когда первый вызов закончил ожидание")
def slow(s):
    s.slow()


@when("ChatGPT просит эту проверку")
def start(s):
    s.start()


@then("статус «pending», и это не ошибка")
def pending(s):
    assert not s.result["isError"] and s.status["status"] == "pending"


@then("в результате есть идентификатор задачи")
def identifier(s):
    assert s.job


@then("этап — «fable_critique»")
def stage(s):
    assert s.status["stage"] == "fable_critique"


@then("retry_after_seconds равен 0, то есть клиент опрашивает сразу")
def retry(s):
    assert s.status["retry_after_seconds"] == 0


@then("сообщение отправляет клиента к get_review")
def message(s):
    assert "get_review" in s.status["message"]


@given("медленная проверка, которую ChatGPT запустил и получил для неё идентификатор задачи")
@given("проверка, которая всё ещё выполняется")
def started(s):
    s.slow()
    s.start()
    s.save()


@when("ChatGPT опрашивает задачу, пока критики ещё работают")
def poll(s):
    s.poll()


@then("задача «pending» и сохраняет свой идентификатор")
def same(s):
    assert s.status["status"] == "pending" and s.job == s.saved["job_id"]


@when("медленный критик закончил, и ChatGPT опрашивает задачу снова")
def release(s):
    s.wire.release.set()
    s.store.poll_wait = 10
    s.poll()


@then("проверка «completed» и содержит итоговый ответ Astra")
def complete(s):
    assert s.status["status"] == "completed" and "Astra text" in s.text


@then("опрос не вызывал ни одного провайдера")
def free(s):
    assert len(s.calls) == 6


@then("готовую задачу можно прочитать повторно с тем же текстом")
def reread(s):
    s.save()
    s.poll()
    assert s.saved == s.status and len(s.calls) == 6


@given("сервер, который никогда не видел этот идентификатор задачи")
def unknown(s):
    s.job = "never-seen"


@when("ChatGPT опрашивает задачу с этим идентификатором")
def lookup(s):
    s.poll()


@then(
    "это ошибка с текстом «Unknown or expired job ID; do not start a new paid review automatically»"
)
def expired(s):
    assert (
        s.result["isError"]
        and "Unknown or expired job ID; do not start a new paid review automatically" in s.text
    )


@then("ни один провайдер не вызывался")
def zero(s):
    assert not s.calls


@when("ChatGPT просит проверку другого вопроса")
def other(s):
    s.start(question="unrelated")


@then("это ошибка с текстом «A review is already running. Do not start another paid review.»")
def busy(s):
    assert (
        s.result["isError"]
        and "A review is already running. Do not start another paid review." in s.text
    )


@then("новая задача не создана")
def single(s):
    assert len(s.store.jobs) == 1


@then("для неё не вызывался ни один провайдер")
def no_extra(s):
    assert all(data.get("question") != "unrelated" for data in s.inputs.values())

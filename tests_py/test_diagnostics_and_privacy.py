from pytest_bdd import given, scenarios, then, when

scenarios("../features/diagnostics_and_privacy.feature")


@given("проверка вопроса и ответа, содержащих узнаваемый текст")
def sensitive(s):
    assert s.args["question"] and s.args["answer"]


@when("проверка выполняется")
@when("ChatGPT просит проверку вопроса с узнаваемым текстом")
def log_start(s, capfd):
    s.start()
    s.logs = capfd.readouterr().err


@then("проверка завершена")
def complete(s):
    assert s.status["status"] == "completed"


@then(
    "stderr сообщает, что выполнялись этапы deepseek_critique, gemini_critique, fable_critique и luna"
)
def stages(s):
    assert all(
        "stage=" + n in s.logs
        for n in ("deepseek_critique", "gemini_critique", "fable_critique", "luna")
    )


@then("stderr не содержит ни вопроса, ни ответа")
@then("stderr не содержит вопроса")
def private(s):
    assert all(v not in s.logs + s.log.read_text() for v in s.args.values())


@then("stderr не содержит ни одного API-ключа")
def keys(s):
    assert all(k not in s.logs + s.log.read_text() for k in s.keys.values())


@given("каждый критик дважды падает с ошибкой авторизации")
def auth(s):
    s.fail_all()


@then("проверка получает статус «failed»")
def failed(s):
    assert s.status["status"] == "failed"


@then("stderr называет упавший этап и код, например «stage=deepseek_critique code=HTTP_401»")
def reason(s):
    assert "stage=deepseek_critique code=HTTP_401" in s.logs


@then("stderr показывает, что этапы повторялись")
def retries(s):
    assert s.logs.count("retry=1") == 3

# Установка на Debian

Установите Python 3.11+, uv, curl, util-linux, logrotate и tunnel-client в системный PATH. Проверьте SSH-ключ сервера и добавьте его в known_hosts. Создайте системного пользователя verify с домашним каталогом /var/lib/verify. Создайте /opt/verify от root и /var/lib/verify, /var/log/verify от verify. Разместите verify.env и tunnel.env в /opt/verify с владельцем verify и режимом 600.

Выполните upload, build, test. Проверьте доступ пользователя verify к интерпретатору .venv/bin/python, включая цель символической ссылки. Используйте системный Python для uv. В каталоге /opt/verify/candidate от имени verify выполните ./tunnel.sh init, затем ./tunnel.sh doctor. Для уже существующего профиля проверьте, что команда запуска указывает на /opt/verify/current/run-verify.sh.

Установите assets/verify-tunnel.service в /etc/systemd/system/ и assets/verify-logrotate.conf в /etc/logrotate.d/verify. Выполните systemctl daemon-reload и systemctl enable verify-tunnel. Активируйте релиз командой deploy.sh restart и проверьте deploy.sh status. Для перехода со старого сервиса дождитесь завершения его активной проверки до первого переключения.

## Обновление

Перед первым переключением обновите unit из assets и выполните systemctl daemon-reload. Новая версия использует VERIFY_JOB_LOCK=/opt/verify/.review.lock и VERIFY_READY_FILE=/var/lib/verify/mcp.ready. Скрипт переключения создаёт файл блокировки. Переменные задаёт systemd, поэтому не переопределяйте их в verify.env.

Последовательность обновления — upload, build, test, restart, check. Перед запуском проверяются контрольная сумма и соответствие виртуального окружения uv.lock. Команда check сверяет PID, каталог процесса, версию после обнаружения инструментов и готовность туннеля. На проверку запуска отводится 60 попыток. Если переключение не удалось, скрипт пытается вернуть старый релиз. При первой установке предыдущего релиза нет. После успеха удаляются только созданные этим скриптом релизы с маркером .managed-by-verify, кроме current, previous и candidate.

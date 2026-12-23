---
name: server-deploy
description: Управление Python-сервером Verify за Secure MCP Tunnel.
---

Для первичной установки см. reference/bootstrap.md. Скрипт scripts/deploy.sh использует SSH с проверкой ключа сервера и DEPLOY_HOST. Пароль вводится интерактивно в SSH, не записывается в проект.

Используйте open, status, check, upload, build, test, busy, restart, autostart, logs, rollback, reboot и close. Команда restart активирует проверенную версию candidate. Для возврата к предыдущей проверенной версии используйте rollback. Перед переключением проверяется блокировка активной задачи. Состояние задач теряется при остановке. Не вызывайте платные модели для проверки запуска.

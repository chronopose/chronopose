# ChronoPose

ChronoPose определяет позу человека на видео и помогает проверить возможное падение по данным датчика движения. Проект объединяет приложение для Windows, сервер с веб-пультом и стенд с ESP32.

**[Скачать для Windows x64](https://github.com/chronopose/chronopose/releases/tag/v3.1)** · [Сайт](https://chronopose.github.io/chronopose/) · [Презентация](https://chronopose.github.io/chronopose/slides/light/) · [Статьи](https://chronopose.github.io/chronopose/articles/)

## Два сценария

**Разобрать видео.** Распакуйте ZIP из релиза v3.1 и откройте `ChronoPose.exe`. Выберите файл, камеру, область экрана или ссылку на поток. Приложение различает четыре состояния — стоит, сидит, идёт и лежит. Анализ выполняется на компьютере. Для сетевого видео и уведомлений Telegram нужен интернет. [Источники и ускорители](desktop/README.md)

**Проверить оповещение.** На серверном стенде камера и датчик телефона дают два сигнала. Система сопоставляет их по времени, записывает событие и передаёт оповещение на веб-пульт и ESP32. Для знакомства запустите симуляцию в отдельном окружении Python 3.11 из корня проекта.

```bash
python -m pip install -r requirements.txt
python -m src.app --synthetic --host 127.0.0.1 --port 8077
```

Откройте [локальный пульт](http://127.0.0.1:8077). Примерно на шестой секунде синтетической сцены ожидается тревога. Для подключения оборудования см. [инструкцию стенда](docs/run.md).

## Что проверено

| Проверка | Результат | Граница вывода |
| --- | --- | --- |
| [Четыре состояния, real_diagnostic](artifacts/four-actions/report.json) | 3 503 из 3 686 кадров верно · 95,04% | На реальных записях при видимой позе. Максимальная доля ложноположительных ответов по отдельному классу — 4,12% |
| [Валидация, real_val](artifacts/four-actions/report.json) | 92,90% на 5 676 кадрах | Другая выборка той же модели |
| [События, пять синтетических записей](eval/manifest.json) | 4 из 4 падений обнаружены, 0 ложных тревог, задержка до 1,5 с | Повторный прогон через `python scripts/eval_gate.py` |

Цель MVP по классификации на диагностической выборке достигнута. Положение «лежит» само по себе не подтверждает падение. Для [приёмки стенда](docs/status/mvp-acceptance.md) остаются проверка физического сигнала ESP32 и прогоны на реальных записях.

## Работа команды

[Доска задач](https://chronopose.github.io/chronopose/board/) · [Осталось для MVP](https://chronopose.github.io/chronopose/board/?stage=pending) · [Приоритеты и приёмка](docs/management.md) · [Роли](ROLES.md) · [Сводка недели](https://github.com/chronopose/chronopose/actions/workflows/team-metrics.yml) · [Правила разработки](docs/process.md)

| Задача | С чего начать |
| --- | --- |
| Подготовить защиту | [План демонстрации](docs/demo-rehearsal.md) · [Протокол эксперимента](docs/experiment_protocol.md) · [Шаблон отчёта](docs/status/FORTNIGHTLY.md) |
| Проверить модель | [Обучение](training/) · [Результаты](eval/) · [Пороги качества](config/model-policy.json) |
| Изменить продукт | [Windows](desktop/) · [Сервер](src/) · [Пульт](web/) · [Прошивка](firmware/) |
| Собрать и выпустить | [GitHub Actions](https://github.com/chronopose/chronopose/actions/workflows/ci.yml) · [CI/CD и MLOps](docs/operations.md) · [Мониторинг](docs/observability.md) |

Для разработки установите `requirements-dev.txt` и CPU-версию PyTorch из [настроек CI](.github/workflows/ci.yml). Перед PR выполните `ruff check .`, `python -m pytest -q` и `node --test tests/test_panel.mjs`. Не добавляйте в Git токены, персональные данные и исходные видео участников.

## Лицензия

Исходный код ChronoPose распространяется по [GNU Affero General Public License версии 3](LICENSE) (`AGPL-3.0-only`). Для сторонних библиотек, моделей и шрифтов действуют их собственные лицензии.

# ChronoPose

[Скачать для Windows](https://github.com/chronopose/chronopose/releases/latest) · [Сборки](https://github.com/chronopose/chronopose/actions/workflows/ci.yml) · [CI/CD и MLOps](docs/operations.md)

Студенческий НИП: детекция ключевых точек и классификация поведения человека в киберфизической системе.

- **Статус:** [MVP реализован](docs/mvp.md). Проверки приложения и моделей запускаются в GitHub Actions.
- **Сайт проекта:** [chronopose.github.io/chronopose](https://chronopose.github.io/chronopose/) — методы, команда, результаты и запуск демо.
- **Задачи:** SCRUM на chronopose.atlassian.net. Публичная копия доски — [chronopose.github.io/chronopose/board](https://chronopose.github.io/chronopose/board/) (снимок, файлы в `docs/board/`).
- **Презентация:** [chronopose.github.io/chronopose/slides](https://chronopose.github.io/chronopose/slides/) — светлая и неоновая версии, исходники в `docs/slides/`.
- **Роли:** [ROLES.md](ROLES.md) — заполняется автоматически.
- **Железо:** только то, что есть — Android-смартфоны и одна ESP32.
- **Как работаем:** [docs/process.md](docs/process.md) — PR, ревью, гейт качества, релизы. Цели — [docs/okr.md](docs/okr.md), решения — [docs/adr/](docs/adr/).

## Быстрый старт

```bash
pip install -r requirements-dev.txt
python -m src.app --synthetic
```

Реальная система с телефонами и ESP32 — [docs/run.md](docs/run.md).
Диагностика, readiness, метрики и лимиты — [docs/observability.md](docs/observability.md).

## Как работать в команде

Все пять ролей закреплены. Актуальный состав и зоны ответственности — в [ROLES.md](ROLES.md). Если инженерная роль освободится, её получает тот, кто первым закроет задачу этой роли.
Задачи других ролей брать можно — это засчитывается как помощь.

## Структура

```
src/          код системы (events, alerts, iot, replay)
firmware/     скетч ESP32
training/     вход в контур обучения, признаки, модели и эксперименты
site/         вход в контур сайта, демо-панель и публикация Pages
eval/         записи для прогона и база метрик
scripts/      роли, гейт качества, метрики команды
docs/         MVP, процесс, OKR, ADR, шаблоны (дизайн, статус, постмортем, карточка модели)
tests/        pytest
.github/      CI и захват ролей
```

## Локально

```bash
pip install -r requirements-dev.txt
pre-commit install               # проверки перед каждым коммитом
ruff check .
pytest -q
python scripts/eval_gate.py      # качество на записях: полнота, ложные тревоги, задержка
python -m src.replay eval/recordings/fall_with_imu.jsonl   # прогон «падение → оповещение» без железа
```

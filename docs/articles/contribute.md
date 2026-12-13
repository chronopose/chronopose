---
layout: research-article
title: Добавить статью
permalink: /articles/contribute/
---

1. Скопируйте содержимое [шаблона статьи](https://github.com/chronopose/chronopose/blob/main/docs/_articles/template.md).
2. [Создайте файл на GitHub](https://github.com/chronopose/chronopose/new/main/docs/_articles). Назовите его, например, `pose-benchmark.md`. Используйте латинские буквы, цифры и дефисы. Имя файла станет частью адреса статьи.
3. Вставьте шаблон, укажите название, дату в формате `ГГГГ-ММ-ДД` и краткое описание. Поля `track` и `author` можно опустить. Замените текст под заголовком «Постановка задачи» и удалите строку `published: false`, когда статья будет готова к публикации.
4. Сохраните изменения в отдельной ветке и откройте pull request. После слияния в `main` GitHub Pages автоматически создаст страницу и добавит статью в каталог.

Файл можно подготовить и локально в каталоге `docs/_articles/`.

### PDF и иллюстрации

Поместите PDF в `docs/articles/downloads/` и добавьте в заголовок статьи поле `pdf: /articles/downloads/pose-benchmark.pdf`.

Поместите иллюстрации в `docs/articles/figures/`. В тексте статьи укажите путь относительно её страницы, например `![Покрытие скелета](../../figures/pose-coverage.png)`.

# tl;dr

[Читать](https://ilia-barynkin.github.io/mathematics-in-lean-ru/)

# Математика в Lean

Неофициальный русский перевод [Mathematics in Lean](https://github.com/leanprover-community/mathematics_in_lean/tree/cff01285931648054c4fe6817baed0ccd45c0372) для Lean 4 и Mathlib 4.34.0.

# Дисклеймер

Этот перевод выполнен ChatGPT, редактирование не проводилось, но читать можно.

# Мотивация

Даже если вы хорошо знаете английский, математический английский - это отдельный навык. Если вы не профессиональный математик, от словосочетаний в духе `in lowest terms` появляется хроническая усталость (сужу по себе). Русский перевод позволяет не лезть в Google Translate на каждой второй фразе и сосредоточиться на контексте.

# Статический Infoview

Редактировать код внутри блоков нельзя, но наблюдать за выполнением кода можно, просто кликните по строке, откроется боковая панель с Infoview.

## Сборка

```sh
cd $REPOS_FOLDER
git clone https://github.com/ilia-barynkin/mathematics-in-lean-ru.git
cd mathematics-in-lean-ru
lake exe cache get
lake build MIL.Common
```

После этого среда будет готова. можно выполнять упражнения.

## Авторы и лицензии

Текст © 2020–2025 Jeremy Avigad, Patrick Massot, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). [Исходное издание](https://leanprover-community.github.io/mathematics_in_lean/). Неофициальный перевод с помощью ИИ. Изменены оформление и язык пояснений, уточнены отдельные названия и обозначения в русском тексте, добавлены словарь, поиск и Infoview. В файлах Lean переведены комментарии. Сам код сохранён. Готовые решения упражнений из отдельного каталога оригинала не включены. Формулы набраны с помощью KaTeX.

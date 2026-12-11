# Архитектура BabyDomikBot

Telegram-бот и сопутствующие сервисы для управления театральными мероприятиями: бронирование билетов, оплата через YooKassa, синхронизация с Google Sheets и рассылки.

---

### 1. Обзор слоёв и модулей (Layers & Modules)

```
baby_domik_bot/
│
+-- src/                        # ОСНОВНОЙ ИСХОДНЫЙ КОД
│   +-- api/                    # ВНЕШНИЕ ИНТЕГРАЦИИ И БРОКЕР
│   │   +-- web/                # FastAPI веб-сервис
│   │   │   +-- main.py         # Точка входа, инициализация приложения
│   │   │   +-- routes/         # Роутеры API и страниц
│   │   │   │   +-- api.py      # Вебхуки YooKassa и вспомогательные API
│   │   │   │   +-- auth.py     # Авторизация Telegram Login Widget
│   │   │   │   +-- booking.py  # Бронирование, оплата, страница «Мои билеты» (/tickets)
│   │   │   │   +-- pages.py    # HTML-страницы: /, /afisha, /event/{id}, /custom-events, /studio, /rules, /useful-information
│   │   │   +-- site_content.py # Статический контент сайта (глобал `site` в шаблонах)
│   │   │   +-- services/       # Бизнес-логика веб-сервиса
│   │   │   │   L-- booking_service.py  # Расчёт цен, промокоды, очистка просроченных броней
│   │   │   +-- config.py       # Конфигурация NATS и веб-настройки
│   │   │   +-- deps.py         # Зависимости FastAPI (сессия БД)
│   │   │   +-- logger.py       # Логирование веб-сервиса
│   │   │   L-- schemas.py      # Pydantic-модели для валидации API
│   │   +-- broker_nats.py      # Подписчики NATS бота (yookassa, gspread_failed, sales_report)
│   │   +-- googlesheets.py     # Низкоуровневое взаимодействие с Google Sheets API (v4)
│   │   +-- gspread_pub.py      # Издатель задач в Google Sheets через NATS
│   │   +-- gspread_worker.py   # Воркер записи в Google Sheets
│   │   +-- sales_pub.py        # Издатель задач рассылки через NATS
│   │   +-- sales_worker.py     # Воркер рассылки сообщений
│   │   +-- timeweb.py          # Интеграция с API Timeweb (баланс)
│   │   +-- yookassa_connect.py # Формирование параметров платежей YooKassa, чеки OFD
│   │   L-- receipt_service.py  # Сервис фискальных чеков (статус, данные, маппинг)
│   │
│   +-- db/                     # БАЗА ДАННЫХ
│   │   +-- models.py           # SQLAlchemy модели (User, Ticket, ScheduleEvent и др.)
│   │   +-- db_postgres.py      # CRUD-операции PostgreSQL (AsyncSession)
│   │   +-- enum.py             # Перечисления (TicketStatus, PriceType, TicketSource и др.)
│   │   L-- migrations/         # Миграции Alembic
│   │       +-- versions/       # Ревизии Alembic (схема БД)
│   │       L-- manual/         # Ручные SQL-скрипты (перенос исторических данных)
│   │
│   +-- handlers/               # ОБРАБОТЧИКИ TELEGRAM
│   │   +-- main_hl.py          # Стартовые команды (/start, /help)
│   │   +-- common_hl.py        # Общие обработчики
│   │   +-- afisha_hl.py        # Афиша спектаклей
│   │   +-- event_materials_hl.py # Материалы спектаклей: список, загрузка, удаление
│   │   +-- profile_hl.py       # Профиль пользователя (CRUD участников, ~400 строк; tickets-функции ре-экспортирует из tickets_user)
│   │   +-- tickets_user.py     # Клиентский просмотр билетов /tickets (список, детали, чек, ~370 строк)
│   │   +-- support_hl.py       # Админская панель: CRUD спектаклей, билетов, промо
│   │   +-- command_mgmt_hl.py  # UI управления доступом к командам (/settings → База данных)
│   │   +-- tickets_admin/          # Бизнес-логика /tickets_admin (админское меню управления билетом)
│   │   │   +-- constants.py        # Состояния и константы
│   │   │   +-- keyboards.py        # Клавиатуры
│   │   │   +-- display.py          # Форматирование и показ карточки билета
│   │   │   +-- status.py           # Смена статуса с синхронизацией мест
│   │   │   +-- ticket_list.py      # Компактный список с пагинацией и фильтром
│   │   │   +-- buyer.py            # Карточка покупателя и билеты покупателя
│   │   │   +-- inputs.py           # Обработчики текстового ввода
│   │   │   L-- callbacks.py        # Callback-обработчики и диспетчер
│   │   +-- command_mgmt/       # Подмодули управления доступом
│   │   │   +-- keyboards.py    # Рендереры экранов и клавиатуры
│   │   │   L-- parsers.py      # Парсеры callback-данных
│   │   +-- auto_sending_hl.py  # CRUD авторассылок (выделено из support_hl)
│   │   +-- schedule_hl.py      # CRUD сеансов расписания
│   │   +-- place_hl.py         # CRUD мест (площадки)
│   │   +-- promotion_hl.py     # CRUD промокодов
│   │   +-- sub_hl.py           # Подхендлеры обновления данных из Google Sheets
│   │   +-- reserve_hl.py       # Бронирование билетов (входные точки)
│   │   +-- reserve_admin_hl.py # Админские действия с бронями
│   │   +-- birthday_hl.py      # Заявки на дни рождения (входные точки)
│   │   +-- sales_hl.py         # Массовые рассылки
│   │   +-- ticket_hl.py        # Работа с билетами
│   │   +-- timeweb_hl.py       # Баланс Timeweb
│   │   +-- email_hl.py         # Валидация и сохранение email покупателя
│   │   +-- offer_hl.py         # Офферы
│   │   +-- list_wait_hl.py     # Лист ожидания
│   │   +-- migration_admin_hl.py # Общая логика переноса из tickets_admin
│   │   +-- error_hl.py         # Обработка ошибок
│   │   +-- receipt_hl.py       # Админская команда /receipt, отправка чека клиенту
│   │   +-- schedule_sync_hl.py # Результаты выгрузки расписания (бот)
│   │   +-- birthday/           # Дни рождения: диалог выбора даты, места, формата
│   │   │   +-- choice.py       # Выбор параметров (дата, адрес, шоу, возраст)
│   │   │   +-- details.py      # Детали (имя, телефон, заметка)
│   │   │   L-- finalize.py     # Подтверждение, оплата, фото
│   │   │
│   │   +-- reserve/            # Бронирование: диалог выбора сеанса, билетов, оплаты
│   │   │   +-- choice.py       # Выбор сеанса, билетов, мест
│   │   │   +-- input.py        # Ввод данных пользователя
│   │   │   +-- payment.py      # Оплата через YooKassa
│   │   │   L-- common.py       # Общие утилиты бронирования
│   │   │
│   │   L-- hooks/              # Обработчики событий из NATS
│   │       +-- yookassa_hl.py  # Обработка платежей YooKassa
│   │       +-- gspred_hl.py    # Уведомления об ошибках Google Sheets
│   │       +-- sales_hl.py     # Отчёты о рассылках
│   │       L-- schedule_sync_hl.py  # Результаты выгрузки расписания
│   │
│   +-- conv_hl/                # ДИАЛОГИ (ConversationHandlers)
│   │   +-- common_conv_hl.py   # Общие обработчики (cancel, fallback)
│   │   +-- profile_conv_hl.py  # Диалог /profile (включая вложенный просмотр билетов)
│   │   +-- tickets_conv_hl.py  # Диалог /tickets (клиентский, список билетов)
│   │   +-- tickets_admin_conv_hl.py # Диалог /tickets_admin (админский, импортирует логику из handlers/tickets_admin/)
│   │   +-- event_materials_conv_hl.py # Диалог загрузки и форматированного текста материалов
│   │   +-- reserve_common_hl.py  # Общие состояния бронирования
│   │   L-- *_conv_hl.py        # Состояния и переходы для сложных диалогов
│   │
│   +-- middleware/             # ПРОМЕЖУТОЧНОЕ ПО
│   │   +-- db_handlers.py      # Прокидывание сессии БД
│   │   +-- command_permission.py # Проверка прав на команды и разделы /settings (can)
│   │   L-- reserve_check.py    # Проверка возможности бронирования
│   │
│   +-- settings/               # НАСТРОЙКИ
│   │   +-- config_loader.py    # Загрузка settings.yml
│   │   L-- settings.py         # Константы, ID чатов, настройки NATS
│   │
│   +-- utilities/              # ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
│   │   +-- utl_kbd.py          # Создание клавиатур Telegram
│   │   +-- utl_func.py         # Форматирование текста, даты
│   │   +-- utl_ticket.py       # Форматирование контактов билета (format_ticket_contacts)
│   │   L-- utl_db.py           # Утилиты для сессий БД
│   │
│   +-- custom_filters/         # ПОЛЬЗОВАТЕЛЬСКИЕ ФИЛЬТРЫ
│   │
│   +-- log/                    # ЛОГИРОВАНИЕ
│   │   L-- logging_conf.py     # Конфигурация именованных логгеров
│   │
│   +-- setup_bot_handlers.py   # Регистрация всех хендлеров, мидлварей и хуков
│
│   +-- schedule/               # РАСПИСАНИЕ И АВТОРАССЫЛКИ
│       +-- scheduler_jobs.py   # Фоновые задачи (очистка просроченных броней и др.)
│       L-- auto_sending.py     # Ядро авторассылок: тик, рендер текста, селекторы получателей, SHOW_LIST
│
+-- templates/                  # WEB-ШАБЛОНЫ (JINJA2)
│   +-- home.html               # Главная страница
│   +-- custom_events.html      # Заказные мероприятия
│   +-- studio.html             # Студия
│   +-- rules.html              # Правила и договорные условия
│   +-- useful_information.html # Информация о посещении и FAQ
│   L-- ...                     # Афиша, события и др.
│
+-- static/                     # СТАТИЧЕСКИЕ ФАЙЛЫ
│   +-- css/
│   │   L-- site.css            # Стили веб-интерфейса
│   L-- img/
│       L-- event-materials/    # Загруженные изображения материалов спектаклей
│
+-- test/                       # ТЕСТЫ (pytest, 905 собранных тестов, 51 Python-файл)
│   +-- conftest.py             # Общие фикстуры: DB, Telegram, FastAPI моки
│   +-- test_schedule/          # Расписание и авторассылки (8 файлов)
│   +-- test_handlers/          # Обработчики Telegram (20 файлов)
│   +-- test_api/               # FastAPI веб-сервис (7 файлов)
│   +-- test_db/                # БД и миграции (1 файл)
│   +-- test_permissions/       # Права доступа (1 файл)
│   +-- test_tickets/           # Билеты и чеки (5 файлов)
│   +-- test_events/            # События и площадки (2 файла)
│   +-- test_sales_*.py         # Тесты рассылок и продаж (5 файлов в корне test/)
│   L-- test_utl_tg.py          # Утилиты Telegram
│
+-- config/                     # КОНФИГУРАЦИЯ (игнорируется в Git)
│   +-- alembic.ini             # Конфигурация Alembic
│   +-- settings.yml            # Токены, пароли, пути
│   L-- credentials.json        # Google Sheets credentials
│
L-- docker-compose*.yaml        # Оркестрация контейнеров (профили: migration, bot, all)
```

---

### 2. Потоки данных (Data Flow)

#### 2.1 Бронирование билета

```
Пользователь → Telegram → python-telegram-bot
  → ConversationHandler (conv_hl/)
  → reserve_hl.py (выбор сеанса, билетов)
  → yookassa_connect.py (создание платежа)
  → YooKassa (перенаправление на оплату)
```

#### 2.2 Обработка платежа

```
YooKassa → POST /yookassa (FastAPI)
  → NATS (тема yookassa)
  → broker_nats.py (бот)
  → yookassa_hl.py (обновление статуса билета в БД)
  → gspread_pub.py → NATS (тема gspread)
  → gspread_worker.py → Google Sheets
```

#### 2.3 Синхронизация расписания

```
Админ → /sync_schedule (Telegram)
  → Срез изменений расписания (ScheduleChange)
  → NATS (тема gspread, sync_schedule)
  → gspread_worker.py → Google Sheets
  → NATS (тема schedule_sync_result)
  → schedule_sync_hl.py → Отчёт в топик «Изменения расписания»
```

#### 2.4 Рассылка сообщений

```
Админ → Команда рассылки (Telegram)
  → sales_pub.py → NATS (тема sales)
  → sales_worker.py (рассылка сообщений)
  → NATS (тема sales_report)
  → sales_hl.py → Отчёт админам
```

#### 2.5 Материалы спектакля

```
Админ → /settings → База данных → Репертуар → спектакль → Материалы
  → event_materials_hl.py / event_materials_conv_hl.py
  → PostgreSQL (theater_event_materials, theater_events.materials_footer_text)
  → static/img/event-materials/

Посетитель → GET /event/{id} → pages.py → Jinja2 event_details.html
  → карусель, окно полного описания и полноэкранный просмотр изображения
```

Подробности управления и формата текста: [`docs/EVENT_MATERIALS.md`](EVENT_MATERIALS.md).

---

### 3. Правила изоляции слоёв

1. **FastAPI веб-сервис** (`src/api/web/`) не импортирует `python-telegram-bot` или `gspread`.
2. **Telegram-бот** (`src/handlers/`, `src/conv_hl/`) не зависит от FastAPI напрямую — связь через NATS.
3. **Воркеры** (`gspread_worker.py`, `sales_worker.py`) независимы от бота и FastAPI.
4. **Общие утилиты** (`src/utilities/`) не зависят от внешних сервисов.
5. **Модели БД** (`src/db/models.py`) и CRUD (`src/db/db_postgres.py`) доступны всем слоям.

---

### 4. NATS: темы и подписчики

| Тема | Издатель | Подписчик | Назначение |
|------|----------|-----------|------------|
| `yookassa` | FastAPI | Бот (broker_nats.py) | Вебхуки YooKassa |
| `gspread` | Бот | gspread_worker.py | Запись в Google Sheets |
| `gspread_failed` | gspread_worker.py | Бот (gspred_hl.py) | Ошибки записи |
| `schedule_sync_result` | gspread_worker.py | Бот (schedule_sync_hl.py) | Результаты выгрузки |
| `sales` | Бот | sales_worker.py | Рассылка сообщений |
| `sales_report` | sales_worker.py | Бот (sales_hl.py) | Отчёты о рассылках |

---

### 5. Развёртывание

- **Docker Compose профили:**
  - `migration` — только миграции Alembic
  - `bot` — Telegram-бот + NATS подписки
  - `all` — полный стек: бот, FastAPI, NATS, PostgreSQL, воркеры, nginx
- **nginx** — reverse proxy для FastAPI (порт 8443)
- **Хостинг:** Timeweb

> В профиле `all` обязательно поднимаются `gspread_worker` и `sales_worker` — без них NATS-задачи не будут обработаны.

---

### 6. Соглашения по разработке

#### 6.1. Работа с БД
- Всегда использовать `AsyncSession`.
- Новые методы доступа к данным добавлять в `src\db\db_postgres.py`.
- Модели описывать в `src\db\models.py` с использованием SQLAlchemy 2.0 style.
- Используй `lazy='raise'` для явной загрузки связанных сущностей (`joinedload`/`selectinload`).

#### 6.2. Обработка диалогов
- Использовать `ConversationHandler` из `python-telegram-bot`.
- Состояния (states) определять в модулях внутри `src\conv_hl\`.
- Бизнес-логику (обработку ввода) выносить в `src\handlers\`.

#### 6.3. Клавиатуры
- Для создания Inline-клавиатур использовать функции из `src\utilities\utl_kbd.py`.
- При добавлении кнопок "Назад" и "Отмена" использовать `add_btn_back_and_cancel`.

#### 6.3.1. Паттерн кнопки «Назад»

Кнопка «Назад» реализована как единый паттерн из четырёх компонентов. Каждый handler, возвращающий состояние с клавиатурой, обязан следовать этому паттерну.

**1. Создание кнопки** (`src\utilities\utl_kbd.py`):
- `add_btn_back_and_cancel(add_cancel_btn=True, postfix_for_cancel=None, add_back_btn=True, postfix_for_back=None)` создаёт кнопки «Назад» и «Отменить».
- Кнопка «Назад» имеет `callback_data='Назад-POSTFIX'` (например, `Назад-MONTH`, `Назад-MODE`).
- **Важно:** функция возвращает **плоский список** `List[InlineKeyboardButton]`. При добавлении в клавиатуру результат нужно добавить через `keyboard.append(add_btn_back_and_cancel(...))` — тогда список кнопок станет последним рядом `InlineKeyboardMarkup`.

**2. Сохранение контекста** (`src\utilities\utl_func.py`):
- `set_back_context(context, state, text, reply_markup, del_message_ids=None)` сохраняет в `context.user_data['reserve_user_data']['back'][state]` три элемента: текст, клавиатуру и список ID сообщений для удаления при возврате.
- **Обязательно** вызывать в конце каждого handler'а после формирования текста и клавиатуры:
  ```python
  await set_back_context(context, state, text, reply_markup)
  ```

**3. Регистрация обработчика** (`src\conv_hl\common_conv_hl.py`):
- `back_callback_handler = CallbackQueryHandler(main_hl.back, '^Назад')` — универсальный обработчик для всех состояний.
- Добавляется в список handler'ов состояния:
  ```python
  'STATE_NAME': [
      cancel_callback_handler,
      back_callback_handler,
      # ... остальные handler'ы
  ]
  ```

**4. Обработчик нажатия** (`src\handlers\main_hl.py` — `back()`):
- Парсит состояние из `callback_data`: `state = query.data.split('-')[1]` → `MONTH`, `MODE`, `DATE` и т.д.
- Восстанавливает контекст через `get_back_context(context, state)`.
- Удаляет сообщения из `del_message_ids`, если есть.
- В зависимости от состояния выбирает способ отображения:
  - `MONTH`, `MODE` — удаляет текущее сообщение и отправляет новое (может быть фото).
  - `SHOW` — редактирует caption (фото с подписью).
  - `DATE` — удаляет и отправляет новое с фото афиши месяца.
  - `TIME`, `TICKET` и остальные — редактирует текст текущего сообщения.
- Обновляет `context.user_data['STATE'] = state`.
- Сохраняет ID нового сообщения через `append_message_ids_back_context()` для последующего удаления при возврате.

**Ключевой принцип:** каждый handler сохраняет свой контекст через `set_back_context()`, а единый обработчик `back()` его восстанавливает и адаптирует способ отображения под тип состояния (фото/текст/caption).

**Исключение — рассылки (`src\handlers\sales\`):** модуль рассылок намеренно использует собственные обработчики «Назад» вместо стандартного `back()`. Причина: «Назад» с превью и меню действий кампании возвращает не к предыдущему шагу мастера, а к **списку кампаний** — это принципиально другой экран, а не предыдущий шаг линейного мастера. Реализация:
- Кнопки создаются через `add_btn_back_and_cancel(postfix_for_back='preview_back')` и `postfix_for_back='campaign_action_back'`.
- Специфичные `CallbackQueryHandler` с паттернами `^Назад-preview_back` и `^Назад-campaign_action_back` зарегистрированы **перед** общим `back_callback_handler` в `sales_conv_hl.py`, чтобы перехватывать нажатия.
- `set_back_context()` для `CAMPAIGN_ACTION_MENU` и `PREVIEW` **не вызывается** (`skip_back_context=True`), так как стандартный `back()` не может корректно обработать возврат к списку кампаний.
- Обработчики `preview_action` и `handle_campaign_action` напрямую вызывают `show_pick_existing_campaign()` при нажатии «Назад».

#### 6.4. Логирование
- Использовать именованные логгеры (например, `bot.reserve`, `bot.webhook`).
- Конфигурация логов находится в `src\log\logging_conf.py`.
- Стартовые middleware: `add_db_handlers_middleware`, `add_user_status_middleware`, `add_command_permission_middleware`, `add_glob_on_off_middleware`, `add_reserve_check_middleware`, `add_tg_update_logging_middleware`.
- Права доступа: единая точка — `can(user_id, key, session)` в `src/permissions.py`. Ключи нормализуются через `normalize_key()` (ключ COMMAND_DICT маппится в `entry[0]`, `settings:*` без изменений). root/super_admin (`ADMIN_ID` + `SUPERADMIN_CHAT_ID` из `settings.py`) проходят всегда; остальным непубличные команды и разделы доступны по записям таблицы `user_command_access`. При ошибке БД `can()` бросает `PermissionBackendError`; middleware показывает пользователю «Временная ошибка, попробуйте позже.» Хелперы `can_or_false()` и `get_user_access_or_empty()` ловят исключение с fallback. Выдача/снятие прав — через UI `command_mgmt_hl.py` (`/settings` → База данных → Доступ к командам; callback-и с intent_id `acc` защищены ключом `settings:database`), без деплоя.

#### 6.5. Перечисления (Enum)
- Все enum определены в `src\db\enum.py` как `python.enum.Enum`.
- **Значения enum** должны совпадать с типом `PostgreSQL ENUM` в БД. SQLAlchemy сопоставляет значения по `.value`, а не по имени.
- **Существующие enum** используют три стиля значений (исторически сложилось):

  | Enum | Стиль значений | Примеры |
  |------|----------------|---------|
  | `TicketStatus` | Кириллица | `'Создан'`, `'Оплачен'` |
  | `PriceType` | Кириллица + None | `'Базовая стоимость'`, `None` |
  | `TicketPriceType` | Lowercase кириллица | `'будни'`, `'выходные'` |
  | `AgeType` | Lowercase кириллица | `'взрослый'`, `'ребенок'` |
  | `GroupOfPeopleByDiscountType` | Int | `0`, `1`, `2` |
  | `PromotionDiscountType` | Lowercase ASCII | `'percentage'`, `'fixed'` |
  | `CustomMadeStatus` | Кириллица | `'Создан'`, `'Подтвержден'` |
  | `UserRole` | Кириллица | `'Пользователь'`, `'Администратор'` |
  | `AutoSendingTrigger` | Uppercase ASCII | `'EVENT'`, `'PAYMENT'`, `'SHOW_LIST'` |
  | `TicketSource` | Uppercase ASCII | `'WEBSITE'`, `'BOT'` |

- **Новые enum:** если значения не привязаны к историческим данным или внешнему API, использовать **uppercase ASCII** (как `TicketSource`, `AutoSendingTrigger`) — это совместимо с SQLAlchemy по умолчанию и не требует дополнительных настроек.
- **Миграции enum:** при создании нового PostgreSQL enum через Alembic используйте `sa.Enum("VALUE1", "VALUE2", name="enum_name")` — значения в миграции должны точно совпадать с `.value` в Python-enum.

#### 6.6. Работа с Google Sheets
- Все операции записи должны быть асинхронными через NATS (`gspread_worker.py`).
- Чтение данных (синхронизация) выполняется через `/update_*` команды.
- Путь к credentials: из `settings.sheets.credentials_path` или собирается из `CONFIG_PATH`. Scope: `https://www.googleapis.com/auth/spreadsheets`.
- Sheet IDs в `settings.yml`: `sheets.sheet_id_domik`, `sheets.sheet_id_cme`.
- Маппинг `RANGE_NAME` задаёт именованные вкладки/диапазоны: «Расписание», «Репертуар», «Клиентская база», «Заказные мероприятия», «Форматы ЗакМероп», «Лист ожидания», «Индив стоимости».
- Хелперы: `get_values`, `write_data_reserve`, `write_client_reserve`, `update_ticket_in_gspread`, `write_client_cme`, `write_client_list_waiting`, `update_cme_in_gspread`.

#### 6.7. YooKassa
- `create_param_payment(...)` (`src\api\yookassa_connect.py`) формирует запрос платежа; `payment_method_type` по умолчанию — `sbp`, тип подтверждения — `redirect` с `return_url=URL_BOT`.
- В Telegram-бронировании (`src\handlers\sub_hl.py`) до первого `Payment.create` сохраняется контекст попытки: `ticket_ids`, payload и idempotency key. Идентичный повтор после неопределённого сетевого результата использует прежние билеты и ключ; локальная ошибка email повторяет запрос в рамках той же попытки после обновления email билетов. Подтверждённый HTTP 400 с отказом email начинает новую попытку с новым ключом и свежими билетами, оставляя прежние билеты `CREATED` до автоматической отмены через 30 минут. Маршрут recovery в `src\conv_hl\reserve_conv_hl.py` включается только для помеченной попытки и не меняет обычный сбор email.
- `fetch_payment_receipts(payment_id, timeout)` (`src\api\yookassa_connect.py`) — асинхронная обёртка `Receipt.list` через `asyncio.to_thread` + `wait_for(10s)`.
- `build_ofd_url(fn, fp, i)` (`src\api\yookassa_connect.py`) — формирует публичную ссылку OFD по фискальным данным.
- Обработка вебхука (`src\handlers\hooks\yookassa_hl.py`):
  - status `succeeded`: обновляет билеты в Google Sheets и PostgreSQL, удаляет inline-кнопки оплаты, уведомляет пользователя и постит в админский топик в зависимости от `metadata.command` (`reserve` или `studio`).
  - Админские уведомления формируются через `get_booking_admin_text` (`src\handlers\sub_hl.py`), которая использует единый хелпер `format_ticket_contacts` (`src\utilities\utl_ticket.py`) для вывода контактов (`Ticket.phone`, `Ticket.email`) и источника (`Ticket.source`). Строки: `Источник: …`, `Покупатель: …`, `Телефон: …`, `Email: …`. Если у билета нет Telegram-пользователя (`ticket.user is None`), выводится `Покупатель: Неизвестен`.
  - После успешной оплаты для спектаклей (`reserve`) однократно проверяет готовность чека через `get_ticket_receipt` по первому билету платежа: при `READY` добавляет ссылку «Открыть чек» в сообщение; при отсутствии — пояснение, что чек формируется. Ошибки сервиса не прерывают обработку платежа.
  - Предоплаченные счета определяются по `metadata.dashboardInvoiceOriginalNumber` и маршрутизируются в топик «Выездные мероприятия».
  - Используемые поля `metadata`: `message_id`, `chat_id`, `ticket_ids` (через `|`), `choose_schedule_event_ids` (через `|`), `command`.

#### 6.8. Handlers и команды
- Регистрация всех обработчиков централизована в `src\setup_bot_handlers.py` (функция `setup_handlers`).
- Доступ к командам проверяет middleware `command_permission` через `can()`. Старые ID-фильтры (`filter_admin` и др.) удалены — middleware единственный гейт. Технические команды (`group='tech'`) — `root_only`, доступны только root (`ADMIN_ID`), super_admin их не получает. Неизвестные команды (нет в `COMMAND_DICT`) закрыты всем, кроме root (fail-closed). Команда `settings` выдаётся автоматически с первым `settings:*` и снимается с последним.
- Middleware `glob_usage_users` (режим техработ) и `reserve_check` (актуальность бронирования) также используют только `can()` для проверки прав — `has_any_grant` и `is_privileged` больше не применяются. `reserve_check` проверяет всех пользователей, включая имеющих гранты.
- При старте бота `set_menu()` настраивает меню Telegram: role-based scopes (admin group, sub_admin, admin, superadmin, default) строятся из `COMMAND_DICT` по `in_menu=True`. Для пользователей с грантами устанавливается per-user меню. Администраторы групп получают объединённое меню (admin_group + гранты).
- Команды синхронизации данных из Google Sheets: `/update_places` (остальные команды `/update_*` из COMMAND_DICT больше не зарегистрированы, см. `reports/2026-10-11_command-dict-audit.md`).
- `COMMAND_DICT` маппит имена команд на telegram-команды и подписи; при изменении — обновлять консистентно.
- Админские форумные топики: «Списки на показы», «Лист ожидания», «Выездные мероприятия», «Бронирования спектаклей», «Бронирования студия», «Изменения расписания».
- Команда выгрузки расписания: `/sync_schedule [event_id]` (только админы). Фиксирует срез накопленных правок, запрашивает подтверждение и публикует задачу в NATS `gspread`.
- При выгрузке проверяются конфликты со значениями в Google Таблице: конфликтующие сеансы не перезаписываются и требуют ручного разрешения.
- Обратный импорт `/update_schedule_event_data` защищает сеансы с несинхронизированными/конфликтными правками в боте от затирания.
- Пользователь может посмотреть свои билеты через `/tickets` (открыта всем, отдельный диалог `tickets_conv_hl.py`, логика `handlers/tickets_user.py::show_tickets`). При входе по самой команде `show_tickets` инициализирует диалог до использования сохранённого маркера workflow, поэтому устаревший `command='reserve'` заменяется на `tickets`; последующий callback выбора билета не запускает проверку бронирования из-за старого маркера.
- Конкурирующие диалоги зарегистрированы в разных группах: публичный `/reserve` — в группе `0`, административный `/tickets_admin` — в группе `1` (`src\setup_bot_handlers.py`). `guard_message_handlers` в `src\conv_hl\common_conv_hl.py` оборачивает текстовые `MessageHandler` с общим фильтром: известная команда другого workflow завершает старый callback через `ConversationHandler.END`, не очищая контекст нового workflow, после чего обновление может обработать следующая группа.
- Guard маршрутизации применяется только к текстовым `MessageHandler`; пересекающиеся `CallbackQueryHandler` этим механизмом не защищены и могут совпасть в нескольких активных workflow.
- Администратор управляет билетами через `/tickets_admin` (`tickets_admin_conv_hl.py`): поиск по пользователю/билету, карточка с действиями, создание и перенос. Создание требует grants `tickets_admin` + `reserve_admin`, перенос — `tickets_admin` + `migration_admin`; последние два — grants операций, а `/reserve_admin` и `/migration_admin` не зарегистрированы как команды. Кнопка «Отменить» обрабатывается в общем `main_hl.cancel` веткой `tickets_admin`.
- Создание билета из `/tickets_admin` переиспользует шаги оплаты бронирования, включая продолжение онлайн-оплаты, промокод и обработку подтверждающих файлов; callbacks и ввод этого пути обрабатываются самим админским диалогом. Активный ввод `tickets_admin` пропускается общим feedback-handler, а публичный `/reserve` не принимает его payment-callback-и. После успешного создания сообщение прогресса обновляется, и открывается карточка нового билета.
- Публичный `get_email` принимает только точные режимы `reserve` и `studio`. Известный маркер другого workflow завершает callback без очистки контекста; отсутствующий или неподдерживаемый режим сообщает о необходимости начать сценарий заново, очищает контекст и завершает диалог до обновления email и запросов билета/сеанса.

#### 6.9. Timeweb
- Запрос: `GET https://api.timeweb.cloud/api/v1/account/finances` с `Authorization: Bearer <timeweb.token>`.
- Тесты (`test\test_timeweb.py`) ожидают: инстанс `Response`, `status_code == 200`, `finances.hours_left` — `int`. Требуется валидный токен в `settings.yml`. Интеграционные тесты гейтятся переменной окружения `TIMEWEB_TOKEN`.

#### 6.10. Правила именования
- Функции-обработчики: `choice_date`, `get_phone`, `handle_payment`.
- Функции утилиты: `utl_*`.
- Файлы диалогов: `*_conv_hl.py`.
- Файлы логики: `*_hl.py`.

#### 6.11. Конфигурация
- Настройки загружаются из `config\settings.yml` через `src\settings\config_loader.parse_settings()`. Можно переопределить через переменную окружения `CONFIG_PATH`.
- Обязательные ключи (pydantic-модели):
  - `bot`: `token`, `admin_group`, `developer_chat_id`
  - `timeweb`: `token`
  - `postgres`: `db_url` (SQLAlchemy DSN)
  - `sheets`: `credentials_path`, `sheet_id_domik`, `sheet_id_cme`
  - `yookassa`: `account_id`, `secret_key`, `payment_method_type`
- Runtime-константы — в `src\settings\settings.py` (ID чатов/админов, `COMMAND_DICT`, `RANGE_NAME` mapping, `nats_url`).

#### 6.12. Фискальные чеки
- `get_ticket_receipt(session, ticket_id)` (`src\api\receipt_service.py`) — получает статус и данные чека по билету: маппинг статусов платежа (succeeded→READY, pending→PENDING, canceled→CANCELED) и обработка ошибок (NO_PAYMENT, NOT_FOUND, API_ERROR).
- `ReceiptStatus` (StrEnum): READY, PENDING, CANCELED, NO_PAYMENT, NOT_FOUND, API_ERROR.
- `ReceiptInfo` (dataclass): статус, фискальные данные (FN, FP, номер, дата, сумма), ссылка OFD, `client_chat_id`.
- Команда `/receipt` (`src\handlers\receipt_hl.py`) — админская, отправляет карточку чека с фискальными данными и кнопкой OFD.
- Кнопка «🧾 Чек» добавлена в уведомление о платеже (webhook) и сохраняется после confirm/reject.
- Кнопка «📤 Отправить клиенту» — отправляет ссылку на чек клиенту с обработкой `Forbidden`.
- `create_approve_and_replay` (`src\utilities\utl_func.py`) поддерживает `extra_rows` для добавления дополнительных строк клавиатуры (например, кнопки чека).
- **Автоматическая проверка чека после оплаты:**
  - **Бот** (`src\handlers\hooks\yookassa_hl.py`): после успешной оплаты спектакля однократно вызывает `get_ticket_receipt` по первому билету; при `READY` показывает ссылку «Открыть чек», иначе — пояснение о формировании. Ошибки изолированы от обработки платежа.
  - **Сайт** (`src\api\web\routes\booking.py`): при создании платежа `ticket_id` сохраняется в сессии (`web_ticket_id`); `show_payment_result` проверяет сессию, надёжность `WEB_SESSION_SECRET` и подтверждённую оплату, затем однократно получает чек. Ссылка показывается только при `READY` с `ofd_url`.
  - **Текст о входе**: до и после оплаты покупатель видит, что чек для входа не нужен; вход — по спискам (номер билета или данные человека).
- **Страница «Мои билеты»** (`src\api\web\routes\booking.py`):
  - `GET /tickets` — форма поиска билетов; `POST /tickets` — обработка поиска. Заголовок `Cache-Control: no-store`.
  - Поиск по номеру: находит билет любого статуса и даты через `get_ticket()`.
  - Поиск по контактам (email + phone): только будущие сеансы, только статусы PAID/APPROVED/RESERVED, до 50 билетов. Реализован через `get_tickets_by_contacts()` в `src\db\db_postgres.py`. Активные статусы определены в `ACTIVE_TICKET_STATUSES`.
  - Шаблон `templates/my_tickets.html`: карточки без конфиденциальных данных (нет email, телефона, цены, ссылок на чек, обращений к YooKassa). Клиентская валидация формы поиска по контактам — оба поля обязательны, ошибка подсвечивается красной рамкой и сообщением.
  - Ссылка «Мои билеты» добавлена в навигацию (`templates/layout.html`) и на страницу результата оплаты (`templates/payment_result.html`).
  - Логирование контактов в новых эндпоинтах запрещено: телефон, email и результаты поиска не пишутся в логи.

#### 6.13. Авто-публикация списков на показы (SHOW_LIST)
- `AutoSendingTrigger.SHOW_LIST` — триггер авто-публикации списка посетителей в тему «Списки на показы» за 30 минут до начала показа.
- `build_show_list_text(session, schedule_event)` (`src\utilities\utl_func.py`) — общая функция формирования HTML-текста списка: название, дата/время, место, количество посетителей, данные клиентов. Используется и в `send_clients_data` (callback-кнопка), и в `publish_show_list_to_topic` (авто-публикация).
- `publish_show_list_to_topic(context, session, schedule_event)` (`src\schedule\auto_sending.py`) — публикует сообщение с `#Мероприятие <code>{event_id}</code>` префиксом в тему. Если тема не настроена (`dict_topics_name` нет «Списки на показы»), публикует в общий чат (fallback).
- Dedup через `AutoSendingDelivery` с `dedup_key='se:{schedule_event_id}'` и `user_id=developer_chat_id` из config.
- Интегрировано в `auto_sending_tick`: после EVENT рассылок обрабатывает SHOW_LIST, использует `offset_minutes` из `auto_sendings` для расчёта окна поиска событий.
- Активация: запись в `auto_sendings` с `trigger=SHOW_LIST`, `offset_minutes=-30`, `is_active=true`.

---

### 7. Команды разработки

#### Сборка и запуск через Docker Compose
- Запуск с профилем миграций:
  ```powershell
  docker compose --profile migration up -d --build
  ```
- Запуск всего стека с env-файлом:
  ```powershell
  docker compose --env-file config\.env --profile all up -d --build
  ```
- Запуск/остановка только бота:
  ```powershell
  docker compose --env-file config\.env --profile bot up -d
  docker compose --env-file config\.env --profile bot stop
  ```

#### Миграции Alembic
- Создание авто-миграции:
  ```powershell
  alembic -c "config\alembic.ini" revision --autogenerate -m "init"
  ```
- Применение миграций через compose:
  ```powershell
  docker compose --profile migration up -d
  ```
- Локально:
  ```powershell
  alembic -c "config\alembic.ini" upgrade head
  alembic -c "config\alembic.ini" downgrade base
  ```

**Правило:** схема БД — только ревизиями Alembic (`src/db/migrations/versions/`), перенос исторических данных — отдельными SQL-скриптами вне цепочки (`src/db/migrations/manual/`). Подробнее — раздел «Миграции» в README.md.

#### Ручные миграции данных
- Ручные SQL-скрипты лежат в `src/db/migrations/manual/` и не влияют на цепочку Alembic.
- Порядок для рабочей БД: `alembic upgrade head` → ручной SQL → проверка.
- Проверка применённых ручных миграций:
  — вручную проверить таблицу `manual_migrations` в БД.

#### Тесты
- Из корня проекта:
  ```powershell
  python -m pytest -q
  ```

#### Деплой
- `src/settings/settings.py` находится в `.gitignore` (`**/settings.py`). Изменения `COMMAND_DICT` (новые команды, `root_only`, `in_menu`) и `SETTINGS_SECTIONS` не попадут в git-коммит. **Обязательно** вручную перенести `settings.py` на прод (и все окружения) вместе с этим релизом. После старта проверить, что бот запускается и `/help` для root показывает `/receipt`.
- Режим техработ (`global_on_off`): после этого релиза `raise ApplicationHandlerStop` наконец выполняется, и клиенты реально блокируются. Перед деплоем убедитесь, что `global_on_off` включён, если блокировка не нужна.
- После деплоя зайдите как root в «Доступ к командам» и выдайте Кочетковой `settings:schedule_event`, иначе она потеряет «Расписание».

#### NATS миграция
- Для автоматической синхронизации стрима и создания всех недостающих тем/консьюмеров:
  ```bash
  docker compose exec bot python -m api.nats_migrate
  ```

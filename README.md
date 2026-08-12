# ЭКОБИТ — Telegram lead-бот (`@ecobit_pwbot`)

Telegram-бот-воронка для **ЭКОБИТ** (маркетплейс ICO): собирает контакты, интерес пользователя, выдаёт купон на [Progon](https://progon.pro) после подписки на канал и сохраняет лиды в SQLite + CSV.

| | |
|---|---|
| Бот | [@ecobit_pwbot](https://t.me/ecobit_pwbot) |
| Канал (подписка) | [@ecobit_pw](https://t.me/ecobit_pw) |
| Стек | Python 3.10+, [aiogram 3.x](https://docs.aiogram.dev/), SQLite |
| Репозиторий | https://github.com/ralandas/ecobit_bot |

---

## Оглавление

1. [Как работает воронка](#как-работает-воронка)
2. [Команды](#команды)
3. [Структура проекта](#структура-проекта)
4. [Конфигурация](#конфигурация)
5. [База данных](#база-данных)
6. [Логи для админов](#логи-для-админов)
7. [Установка и запуск](#установка-и-запуск)
8. [Деплой 24/7](#деплой-247)
9. [Как развивать бота](#как-развивать-бота)
10. [Типичные проблемы](#типичные-проблемы)
11. [Юридическое](#юридическое)

---

## Как работает воронка

FSM-состояния (`Funnel` в `bot.py`):

```
/start
  → waiting_consent     # согласие на обработку ПДн
  → waiting_phone       # contact-кнопка Telegram
  → waiting_interest    # inline-кнопки из config.INTERESTS
  → waiting_subscribe   # подписка на канал + check_sub
  → купон + clear state
```

### Пошагово (UX)

1. **`/start`** — приветствие ЭКОБИТ, просьба о согласии. Пользователь создаётся/обновляется в БД (`upsert_user`). Админам/лог-каналу уходит `#reg`.
2. **Согласие** — callback `consent_ok` → `mark_consent(True)` → кнопка «Поделиться номером».
3. **Телефон** — только `Message.contact` **своего** `user_id` (чужой контакт отклоняется). Пишется в БД, в логе `#reg` дописывается `phone:`.
4. **Интерес** — callback `interest:<key>` → текст из `config.INTERESTS` в БД.
5. **Подписка** — кнопки «Перейти в канал» + «Я подписался». Купон **не** выдаётся до успешной проверки.
6. **Проверка** — `get_chat_member` по `CHANNEL_ID`. Статусы `member` / `administrator` / `creator` = ок. Затем `mark_subscribed`, `export_csv()`, выдача `PROGON_COUPON_CODE`, лог `#sub`.

Если `CHANNEL_ID` пустой — проверка подписки **всегда успешна** (удобно для локальной отладки).

### Диаграмма

```text
User                    Bot                         DB / Admin
 |-- /start ----------->| upsert_user
 |                      |-- #reg ------------------> LOG / ADMIN
 |<- consent KB --------|
 |-- consent_ok ------->| mark_consent
 |<- share phone KB ----|
 |-- contact ---------->| update_phone (+ edit #reg)
 |<- interests KB ------|
 |-- interest:X ------->| update_interest
 |<- subscribe KB ------|
 |-- check_sub -------->| is_subscribed?
 |                      | mark_subscribed, export_csv
 |<- coupon ------------|-- #sub -------------------> LOG / ADMIN
```

---

## Команды

### Пользовательские

| Команда / действие | Кто | Что делает |
|---|---|---|
| `/start` | все | Старт воронки, сброс FSM, регистрация в БД |
| «✅ Я согласен» | в FSM `waiting_consent` | Фиксирует согласие, просит телефон |
| «📱 Поделиться номером» | в FSM `waiting_phone` | Сохраняет phone (только свой contact) |
| Кнопки интереса | в FSM `waiting_interest` | Сохраняет интерес, просит подписаться |
| «📢 Перейти в канал» | URL | Открывает `CHANNEL_URL` |
| «✅ Я подписался» | в FSM `waiting_subscribe` | Проверка подписки → купон или alert |

Любой **текст** в состоянии «ждём телефон» не принимается — бот снова показывает contact-кнопку.

### Служебные / админские

| Команда | Кто | Что делает |
|---|---|---|
| `/stats` | только `ADMIN_IDS` | Счётчики: всего / с телефоном / подписаны |
| `/export` | только `ADMIN_IDS` | Присылает актуальный `leads.csv` документом |
| `/chatid` | любой (в чате/канале) | Печатает `chat_id` текущего чата (настройка логов) |

При добавлении бота в группу/канал срабатывает `my_chat_member` (JOIN): в **консоль** пишется `id` чата — удобно для `LOG_CHANNEL_ID`.

> Команды `/stats` и `/export` для не-админов **молча игнорируются** (без ответа).

---

## Структура проекта

```text
ecobit_bot/
├── bot.py              # Точка входа, хендлеры, FSM, клавиатуры, админ-команды
├── config.py           # Токен, канал, админы, купон, INTERESTS
├── db.py               # SQLite + export CSV
├── requirements.txt    # aiogram, aiohttp-socks
├── .env.example        # Пример переменных окружения
├── .gitignore
├── README.md
├── leads.db            # (runtime, в git не коммитится) SQLite
└── leads.csv           # (runtime, в git не коммитится) выгрузка
```

| Файл | Ответственность |
|---|---|
| `bot.py` | Dispatcher, FSM, UI, проверка подписки, логи, polling |
| `config.py` | Все «кнопки настроек» без правки логики |
| `db.py` | CRUD лидов, миграция колонки `consent`, CSV |

Зависимости:

- `aiogram==3.13.1` — Telegram Bot API
- `aiohttp-socks==0.11.0` — если задан `HTTPS_PROXY` / `HTTP_PROXY`, сессия ходит через прокси

---

## Конфигурация

Значения читаются из **переменных окружения**, иначе — дефолты в `config.py`.

| Параметр | Env | Описание |
|---|---|---|
| `BOT_TOKEN` | `BOT_TOKEN` | Токен от [@BotFather](https://t.me/BotFather) |
| `CHANNEL_ID` | `CHANNEL_ID` | `@username` или `-100…` — канал для **проверки** подписки |
| `CHANNEL_URL` | `CHANNEL_URL` | URL кнопки «Перейти в канал» |
| `ADMIN_IDS` | — (только в `config.py`) | list[int] Telegram user id: `/stats`, `/export`, копии логов |
| `LOG_CHANNEL_ID` | `LOG_CHANNEL_ID` | Чат/канал для логов `#reg` / `#sub` (числовой id) |
| `PRIVACY_POLICY_URL` | `PRIVACY_POLICY_URL` | Опциональная URL-кнопка к политике ПДн |
| `PROGON_COUPON_CODE` | `PROGON_COUPON` | Текст промокода |
| `PROGON_COUPON_DESC` | — | Описание купона в сообщении |
| `PROGON_URL` | — | Ссылка на активацию |
| `INTERESTS` | — | dict `key → подпись кнопки` |

### Обязательно для продакшена

1. Вписать реальный `BOT_TOKEN` (лучше через env, не в git).
2. Добавить свой numeric id в `ADMIN_IDS` ([@userinfobot](https://t.me/userinfobot)).
3. Бот — **админ** канала `CHANNEL_ID` (иначе `get_chat_member` не работает).
4. При необходимости — `LOG_CHANNEL_ID` (бот админ в лог-чате) + `/chatid` или лог при JOIN.

### Смена интересов

В `config.py`:

```python
INTERESTS = {
    "invest":   "💰 Инвестиции в токены",
    "projects": "🚀 Новые ICO-проекты",
    "news":     "📰 Новости крипторынка",
    "progon":   "🏠 Progon (недвижимость + AI)",
    "other":    "🤔 Просто изучаю",
}
```

Ключ уходит в callback `interest:<key>`, в БД пишется **человекочитаемый title**.

---

## База данных

**Файл:** `leads.db` (рядом с `db.py`).  
**Таблица:** `leads` — одна строка на `user_id`.

| Колонка | Тип | Смысл |
|---|---|---|
| `user_id` | INTEGER PK | Telegram user id |
| `username` | TEXT | @username (может быть пустым) |
| `full_name` | TEXT | Имя из Telegram |
| `phone` | TEXT | Номер из contact |
| `interest` | TEXT | Выбранный интерес (title) |
| `subscribed` | INTEGER 0/1 | Прошёл проверку подписки |
| `consent` | INTEGER 0/1 | Согласие на обработку ПДн |
| `created_at` | TEXT | Первая запись |
| `updated_at` | TEXT | Последнее обновление |

`init_db()` создаёт таблицу и при необходимости мигрирует колонку `consent` через `PRAGMA table_info`.

### CSV

`export_csv()` пишет `leads.csv`:

- кодировка `utf-8-sig` (Excel-friendly)
- разделитель `;`
- колонки: ID, Имя, Username, Телефон, Интерес, Подписан, Согласие, Дата

Вызывается:

- автоматически после успешной подписки;
- вручную командой `/export` (файл уходит в чат админу).

**`leads.db` и `leads.csv` содержат ПДн — в git не коммитятся (см. `.gitignore`).**

### API `db.py` (для расширения)

| Функция | Назначение |
|---|---|
| `init_db()` | Создать/мигрировать схему |
| `upsert_user(id, username, full_name)` | Создать или обновить профиль |
| `mark_consent(id, bool)` | Согласие |
| `update_phone(id, phone)` | Телефон |
| `update_interest(id, interest)` | Интерес |
| `mark_subscribed(id, bool)` | Флаг подписки |
| `get_user(id)` | dict или None |
| `stats()` | `(total, with_phone, subscribed)` |
| `export_csv()` | Путь к CSV |

---

## Логи для админов

Отправка: `send_admin_log(text)` → сначала `LOG_CHANNEL_ID` (если задан), затем все `ADMIN_IDS`.

| Тег | Когда | Содержимое |
|---|---|---|
| `#reg` | `/start` | user id, username, name, lang; после телефона сообщение **редактируется** (`edit_admin_log`) и добавляется `phone:` |
| `#sub` | успешная подписка + купон | user id, username, name, lang |

`edit_admin_log` правит только сообщение в **лог-канале** (первый target). Личные копии админам не правятся.

Формат удобен для фильтров/бота-агрегатора по хештегам `#reg` / `#sub`.

---

## Установка и запуск

Требования: **Python 3.10+**.

```bash
git clone https://github.com/ralandas/ecobit_bot.git
cd ecobit_bot

python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

Настройте `config.py` и/или env:

```bash
# Windows PowerShell (пример)
$env:BOT_TOKEN="ваш_токен"
$env:CHANNEL_ID="@ecobit_pw"
$env:LOG_CHANNEL_ID="-100..."

python bot.py
```

Бот стартует long polling (`delete_webhook` + `start_polling`). Остановка: `Ctrl+C`.

### Прокси

Если `api.telegram.org` недоступен напрямую:

```bash
$env:HTTPS_PROXY="http://127.0.0.1:7890"
python bot.py
```

`bot.py` подхватывает `HTTPS_PROXY` / `HTTP_PROXY` (и lowercase-варианты) и создаёт `AiohttpSession(proxy=...)`.

---

## Деплой 24/7

### systemd (Linux VPS)

```ini
# /etc/systemd/system/ecobit-bot.service
[Unit]
Description=Ecobit Telegram Bot (@ecobit_pwbot)
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/ecobit_bot
ExecStart=/opt/ecobit_bot/.venv/bin/python bot.py
Restart=always
RestartSec=5
Environment=BOT_TOKEN=your_token_here
Environment=CHANNEL_ID=@ecobit_pw
Environment=CHANNEL_URL=https://t.me/ecobit_pw
# Environment=LOG_CHANNEL_ID=-100xxxxxxxxxx
# Environment=HTTPS_PROXY=http://...

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ecobit-bot
sudo journalctl -u ecobit-bot -f
```

Бэкапьте `leads.db` (и при желании `leads.csv`) — это вся база лидов.

---

## Как развивать бота

### Добавить шаг воронки

1. Новое состояние в `class Funnel(StatesGroup)`.
2. Клавиатура + хендлер с фильтром состояния.
3. При необходимости — колонка в `db.init_db()` + миграция как у `consent`.
4. Обновить CSV-заголовки в `export_csv`.
5. Не забыть `state.set_state(...)` / `state.clear()` в конце.

### Добавить админ-команду

```python
@dp.message(Command("broadcast"))
async def cmd_broadcast(message: Message):
    if message.from_user.id not in config.ADMIN_IDS:
        return
    # ...
```

Всегда проверяйте `ADMIN_IDS` — как в `/stats` и `/export`.

### Рассылка по базе

Сейчас рассылки **нет**. Опорная точка: `SELECT user_id, phone, interest FROM leads WHERE ...` в `db.py` + `bot.send_message`. Учитывайте лимиты Telegram и право на связь (consent).

### Смена текста / брендинга

Почти все user-facing строки — в `bot.py` (хендлеры `/start`, consent, coupon). Настройки «продукта» — `config.py` (купон, интересы, ссылки).

### Тестирование без канала

```python
CHANNEL_ID = ""  # is_subscribed() → True
```

### FSM storage

Сейчас `MemoryStorage()` — состояния **сбрасываются при рестарте** процесса. Для нескольких воркеров / переживания рестарта замените на Redis storage (aiogram FSM). Лиды в SQLite при этом сохраняются.

### Что сознательно не сделано (идеи для PR)

- Webhook-режим (только polling)
- Админ-панель / рассылки
- Мультиязычность
- Rate limit / антиспам
- Хранение токена только в secret manager
- Unit-тесты на `db.py`

---

## Типичные проблемы

| Симптом | Причина | Что сделать |
|---|---|---|
| «Пока не вижу подписки» | Бот не админ канала / неверный `CHANNEL_ID` | Добавить бота админом, сверить `@` или `-100…` |
| Нет `/stats` ответа | User id не в `ADMIN_IDS` | Узнать id у @userinfobot, дописать в list |
| Нет логов `#reg` | Пустые `LOG_CHANNEL_ID` и `ADMIN_IDS` | Заполнить хотя бы одно |
| Не достучаться до Telegram | Сеть / блокировка | `HTTPS_PROXY` |
| Купон без подписки | `CHANNEL_ID = ""` | Ожидаемо: проверка отключена |
| CSV кракозябры в Excel | Открыли не через UTF-8 | Файл уже `utf-8-sig`; в Excel «Данные → из текста» с UTF-8 |

Логи процесса: stdout, формат `время | LEVEL | сообщение`, logger name `ecobit_bot`.

---

## Юридическое

- Бот явно запрашивает **согласие** на обработку контактов (имя, телефон).
- Опционально: `PRIVACY_POLICY_URL` — кнопка с политикой.
- Купон выдаётся **после** подтверждённой подписки.
- При рассылках из собранной базы: цель связи, возможность отписки, соответствие локальному законодательству о ПДн/маркетинге (для крипто-тематики — особенно осторожно).

---

## Быстрый чеклист для нового разработчика

1. `git clone` → venv → `pip install -r requirements.txt`
2. Токен в `BOT_TOKEN`, свой id в `ADMIN_IDS`
3. Канал: бот админ, `CHANNEL_ID` / `CHANNEL_URL` верны
4. `python bot.py` → `/start` в [@ecobit_pwbot](https://t.me/ecobit_pwbot) (или своём боте)
5. Пройти воронку → `/stats` → `/export`
6. Не коммитить `.env`, `leads.db`, `leads.csv`, реальный токен

---

## Лицензия / контакты

Внутренний проект ЭКОБИТ. Репозиторий: [ralandas/ecobit_bot](https://github.com/ralandas/ecobit_bot).  
Прод-бот: [@ecobit_pwbot](https://t.me/ecobit_pwbot).

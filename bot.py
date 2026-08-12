"""
ЭКОБИТ — Telegram-бот-воронка для сбора лидов.

Механика:
  /start → приветствие → сбор номера телефона → выбор интереса →
  выдача купона на Progon → просьба подписаться на канал → проверка подписки → лид сохранён.

Стек: Python 3.10+ / aiogram 3.x
Хранение лидов: SQLite (leads.db) + дублирование в leads.csv для выгрузки.

Перед запуском заполните config.py (или переменные окружения).
"""

import asyncio
import logging
import csv
import os
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode, ChatMemberStatus
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message, CallbackQuery,
    ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove,
    InlineKeyboardMarkup, InlineKeyboardButton,
)

import config
import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("ecobit_bot")

# Если в системе задан прокси (HTTPS_PROXY/HTTP_PROXY) — используем его,
# иначе aiogram ходит напрямую и может не достучаться до api.telegram.org.
_proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy") \
    or os.getenv("HTTP_PROXY") or os.getenv("http_proxy")
_session = AiohttpSession(proxy=_proxy) if _proxy else None

bot = Bot(
    token=config.BOT_TOKEN,
    session=_session,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher(storage=MemoryStorage())


# ---------- Состояния воронки ----------
class Funnel(StatesGroup):
    waiting_consent = State()    # ждём согласие на обработку данных
    waiting_phone = State()      # ждём номер телефона
    waiting_interest = State()   # ждём выбор интереса
    waiting_subscribe = State()  # ждём подписку на канал


# ---------- Клавиатуры ----------
def kb_share_phone() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Поделиться номером", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
        input_field_placeholder="Нажмите кнопку ниже, чтобы поделиться номером",
    )


def kb_consent() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="✅ Я согласен", callback_data="consent_ok")]]
    # Если задана ссылка на политику — добавляем кнопку с ней.
    if getattr(config, "PRIVACY_POLICY_URL", ""):
        rows.insert(0, [InlineKeyboardButton(text="📄 Политика обработки данных",
                                             url=config.PRIVACY_POLICY_URL)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_interests() -> InlineKeyboardMarkup:
    # Варианты интереса лида. Можно менять в config.INTERESTS.
    rows = [[InlineKeyboardButton(text=title, callback_data=f"interest:{key}")]
            for key, title in config.INTERESTS.items()]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_subscribe() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Перейти в канал", url=config.CHANNEL_URL)],
        [InlineKeyboardButton(text="✅ Я подписался", callback_data="check_sub")],
    ])


# ---------- /start ----------
@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    user = message.from_user
    db.upsert_user(user.id, user.username or "", user.full_name or "")

    # Лог о регистрации (пока без номера) — запоминаем его, чтобы дополнить телефоном.
    reg_text = (
        "#reg 🆕 new user\n"
        f"user: {user.id} ({'@' + user.username if user.username else '—'})\n"
        f"name: {user.full_name or '—'}\n"
        f"lang: {user.language_code or '—'}"
    )
    reg_msg_id = await send_admin_log(reg_text)
    await state.update_data(reg_msg_id=reg_msg_id, reg_text=reg_text)

    text = (
        f"👋 <b>Добро пожаловать в ЭКОБИТ!</b>\n\n"
        f"ЭКОБИТ — первый российский маркетплейс ICO. Здесь можно изучать "
        f"верифицированные крипто-проекты и следить за новостями рынка.\n\n"
        f"Оставьте контакт — и мы отправим вам <b>купон на Progon</b> "
        f"(AI-инструмент для недвижимости), а также доступ к нашим материалам и новостям.\n\n"
        f"Продолжая, вы <b>соглашаетесь на обработку своих контактных данных</b> "
        f"(имя, номер телефона) для связи и отправки материалов. "
        f"Согласие можно отозвать в любой момент.\n\n"
        f"Нажмите «✅ Я согласен», чтобы продолжить 👇"
    )
    await message.answer(text, reply_markup=kb_consent())
    await state.set_state(Funnel.waiting_consent)


# ---------- Согласие на обработку данных ----------
@dp.callback_query(Funnel.waiting_consent, F.data == "consent_ok")
async def got_consent(callback: CallbackQuery, state: FSMContext):
    db.mark_consent(callback.from_user.id, True)
    await callback.message.edit_text(
        "Спасибо! Согласие получено ✅\n\n"
        "Теперь поделитесь номером телефона через кнопку ниже 👇"
    )
    await callback.message.answer(
        "Это безопасно — номер нужен только для отправки купона и материалов.",
        reply_markup=kb_share_phone(),
    )
    await state.set_state(Funnel.waiting_phone)
    await callback.answer()


# ---------- Приём номера телефона ----------
@dp.message(Funnel.waiting_phone, F.contact)
async def got_contact(message: Message, state: FSMContext):
    contact = message.contact
    # Защита: принимаем только собственный контакт пользователя
    if contact.user_id != message.from_user.id:
        await message.answer("Пожалуйста, поделитесь <b>своим</b> номером через кнопку ниже.",
                             reply_markup=kb_share_phone())
        return

    await state.update_data(phone=contact.phone_number)
    db.update_phone(message.from_user.id, contact.phone_number)

    # Дополняем лог о регистрации номером: редактируем то же сообщение,
    # вставляя строку phone: перед строкой lang:.
    data = await state.get_data()
    reg_msg_id = data.get("reg_msg_id")
    reg_text = data.get("reg_text", "")
    if reg_msg_id and reg_text:
        new_text = reg_text.replace(
            "\nlang:", f"\nphone: {contact.phone_number}\nlang:", 1
        )
        await edit_admin_log(reg_msg_id, new_text)
    else:
        # запасной вариант, если по какой-то причине лога нет — шлём новый
        u = message.from_user
        await send_admin_log(
            "#reg 🆕 new user\n"
            f"user: {u.id} ({'@' + u.username if u.username else '—'})\n"
            f"name: {u.full_name or '—'}\n"
            f"phone: {contact.phone_number}\n"
            f"lang: {u.language_code or '—'}"
        )

    await message.answer(
        "Спасибо! Номер получен ✅",
        reply_markup=ReplyKeyboardRemove(),
    )
    await message.answer(
        "Подскажите, что вам интереснее всего? Выберите вариант 👇",
        reply_markup=kb_interests(),
    )
    await state.set_state(Funnel.waiting_interest)


# Если в состоянии ждём номер, а пользователь пишет текст
@dp.message(Funnel.waiting_phone)
async def waiting_phone_fallback(message: Message):
    await message.answer(
        "Чтобы продолжить, поделитесь номером через кнопку ниже 👇\n"
        "Это безопасно — номер нужен только для отправки купона и материалов.",
        reply_markup=kb_share_phone(),
    )


# ---------- Приём интереса ----------
@dp.callback_query(Funnel.waiting_interest, F.data.startswith("interest:"))
async def got_interest(callback: CallbackQuery, state: FSMContext):
    key = callback.data.split(":", 1)[1]
    title = config.INTERESTS.get(key, key)

    await state.update_data(interest=title)
    db.update_interest(callback.from_user.id, title)

    await callback.message.edit_text(f"Отлично! Вас интересует: <b>{title}</b>")

    # Купон НЕ выдаём сразу — сначала просим подписаться на канал.
    await callback.message.answer(
        f"🎁 Ваш <b>купон на Progon</b> уже готов!\n\n"
        f"Чтобы его получить — подпишитесь на наш канал и нажмите "
        f"«✅ Я подписался». После этого бот сразу пришлёт промокод 👇",
        reply_markup=kb_subscribe(),
    )
    await state.set_state(Funnel.waiting_subscribe)
    await callback.answer()


# ---------- Проверка подписки ----------
@dp.callback_query(Funnel.waiting_subscribe, F.data == "check_sub")
async def check_subscription(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    subscribed = await is_subscribed(user_id)

    if subscribed:
        db.mark_subscribed(user_id, True)
        db.export_csv()  # обновляем выгрузку

        # Подписка подтверждена — только теперь выдаём купон на Progon.
        coupon = config.PROGON_COUPON_CODE
        await callback.message.edit_text(
            "🎉 <b>Подписка подтверждена! Держите купон:</b>\n\n"
            f"🎁 <b>Ваш купон на Progon:</b>\n"
            f"<code>{coupon}</code>\n\n"
            f"{config.PROGON_COUPON_DESC}\n"
            f"Активировать: {config.PROGON_URL}\n\n"
            "Спасибо, что с нами! Будем присылать новости проверенных проектов "
            "и полезные материалы. До связи! 🚀"
        )
        await state.clear()
        # Лог о подписке (получил бесплатный купон) админам.
        u = callback.from_user
        await send_admin_log(
            "#sub ✅ subscribed (got coupon)\n"
            f"user: {u.id} ({'@' + u.username if u.username else '—'})\n"
            f"name: {u.full_name or '—'}\n"
            f"lang: {u.language_code or '—'}"
        )
    else:
        await callback.answer("Пока не вижу подписки — подпишитесь и нажмите снова.", show_alert=True)


async def is_subscribed(user_id: int) -> bool:
    """Проверяет, подписан ли пользователь на канал config.CHANNEL_ID."""
    if not config.CHANNEL_ID:
        # если канал не задан — пропускаем проверку
        return True
    try:
        member = await bot.get_chat_member(config.CHANNEL_ID, user_id)
        return member.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.CREATOR,
        )
    except Exception as e:
        logger.warning(f"Не удалось проверить подписку: {e}")
        # Важно: бот должен быть админом канала, иначе проверка не сработает
        return False


def _log_targets():
    targets = []
    if config.LOG_CHANNEL_ID:
        targets.append(config.LOG_CHANNEL_ID)
    targets.extend(config.ADMIN_IDS)
    return targets


async def send_admin_log(text: str) -> int | None:
    """Отправляет лог в канал логов (LOG_CHANNEL_ID) и всем админам (ADMIN_IDS).

    Возвращает message_id сообщения в КАНАЛЕ логов (первый получатель),
    чтобы потом это сообщение можно было отредактировать. None — если не вышло.
    """
    targets = _log_targets()
    if not targets:
        logger.info(f"[лог не отправлен — не задан LOG_CHANNEL_ID/ADMIN_IDS]\n{text}")
        return None

    first_id = None
    for i, target in enumerate(targets):
        try:
            sent = await bot.send_message(target, text)
            if i == 0:
                first_id = sent.message_id
        except Exception as e:
            logger.warning(f"Не удалось отправить лог в {target}: {e}")
    return first_id


async def edit_admin_log(message_id: int, text: str):
    """Редактирует ранее отправленный лог в КАНАЛЕ логов (по его message_id)."""
    if not config.LOG_CHANNEL_ID or not message_id:
        return
    try:
        await bot.edit_message_text(text=text, chat_id=config.LOG_CHANNEL_ID,
                                    message_id=message_id)
    except Exception as e:
        logger.warning(f"Не удалось отредактировать лог {message_id}: {e}")


# ---------- Служебное: узнать ID чата/канала для логов ----------
from aiogram.types import ChatMemberUpdated
from aiogram.filters import ChatMemberUpdatedFilter, JOIN_TRANSITION


@dp.my_chat_member(ChatMemberUpdatedFilter(member_status_changed=JOIN_TRANSITION))
async def on_added_to_chat(event: ChatMemberUpdated):
    """Когда бота добавляют в канал/группу — выводим ID этого чата в консоль."""
    chat = event.chat
    logger.info(f"➕ Бот добавлен в чат: id={chat.id} type={chat.type} title={chat.title!r}. "
                f"Впишите этот id в config.LOG_CHANNEL_ID для логов.")


@dp.channel_post(Command("chatid"))
@dp.message(Command("chatid"))
async def cmd_chatid(message: Message):
    """Показывает ID текущего чата (для настройки канала логов)."""
    await message.answer(f"chat_id: <code>{message.chat.id}</code>")


# ---------- Админ-команды ----------
@dp.message(Command("stats"))
async def cmd_stats(message: Message):
    if message.from_user.id not in config.ADMIN_IDS:
        return
    total, with_phone, subscribed = db.stats()
    await message.answer(
        f"📊 <b>Статистика лидов</b>\n\n"
        f"Всего запустили бота: {total}\n"
        f"Оставили номер: {with_phone}\n"
        f"Подписаны на канал: {subscribed}"
    )


@dp.message(Command("export"))
async def cmd_export(message: Message):
    if message.from_user.id not in config.ADMIN_IDS:
        return
    path = db.export_csv()
    from aiogram.types import FSInputFile
    await message.answer_document(FSInputFile(path), caption="📥 Выгрузка лидов (CSV)")


# ---------- Запуск ----------
async def main():
    db.init_db()
    logger.info("База инициализирована. Бот запускается...")
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен.")

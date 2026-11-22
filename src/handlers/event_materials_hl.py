import logging
import os
import re
import uuid
from pathlib import Path

from telegram.ext import ContextTypes, ConversationHandler
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.error import BadRequest

from db import db_postgres
from utilities.utl_kbd import add_btn_back_and_cancel

event_materials_hl_logger = logging.getLogger('bot.event_materials_hl')

BASE_DIR = Path(__file__).resolve().parent.parent.parent
STATIC_EVENT_MATERIALS_DIR = BASE_DIR / 'static' / 'img' / 'event-materials'

PHOTO = 1
TITLE = 2
DESCRIPTION = 3


async def _safe_edit_message_text(query, text: str, reply_markup=None):
    """Try to edit message text, fall back to delete + send new message."""
    try:
        if reply_markup is not None:
            await query.edit_message_text(text, reply_markup=reply_markup)
        else:
            await query.edit_message_text(text)
    except BadRequest:
        try:
            await query.delete_message()
        except BadRequest:
            pass
        chat = query.message.chat if query.message else None
        if chat is not None:
            if reply_markup is not None:
                await chat.send_message(text=text, reply_markup=reply_markup)
            else:
                await chat.send_message(text=text)


def _safe_delete_file(file_path: Path, base_dir: Path):
    """Safely delete a file only if it resides within base_dir."""
    try:
        resolved = file_path.resolve()
        base_resolved = base_dir.resolve()
        if not str(resolved).startswith(str(base_resolved)):
            event_materials_hl_logger.warning(f"Путь выходит за пределы директории: {file_path}")
            return
    except (OSError, ValueError):
        event_materials_hl_logger.warning(f"Невозможно проверить путь: {file_path}")
        return
    if file_path.exists():
        try:
            os.remove(file_path)
        except OSError:
            event_materials_hl_logger.warning(f"Не удалось удалить файл: {file_path}")


def _build_materials_keyboard(theater_event_id: int, materials: list) -> InlineKeyboardMarkup:
    """Build inline keyboard for event materials list."""
    keyboard = [
        [InlineKeyboardButton(text="➕ Добавить", callback_data=f"event_materials_add_{theater_event_id}")],
    ]
    if materials:
        delete_buttons = [
            InlineKeyboardButton(
                text=f"🗑 #{m.id}",
                callback_data=f"event_materials_delete_{m.id}"
            )
            for m in materials
        ]
        for i in range(0, len(delete_buttons), 2):
            pair = delete_buttons[i:i+2]
            keyboard.insert(1, pair)
    keyboard.append(
        add_btn_back_and_cancel(postfix_for_cancel='settings', add_back_btn=True, postfix_for_back='3'),
    )
    return InlineKeyboardMarkup(keyboard)


def _build_materials_text(event, materials: list) -> str:
    """Build text for event materials list."""
    text = f"<b>Материалы: {event.name}</b><br><br>"
    if materials:
        for m in materials:
            text += f"• <code>#{m.id}</code> {m.title or 'Без заголовка'}<br>"
    else:
        text += "Материалов пока нет.<br><br>"
    return text


async def theater_event_materials_list(update: Update, context: 'ContextTypes.DEFAULT_TYPE'):
    query = update.callback_query
    try:
        await query.answer()
    except BadRequest:
        pass

    data = query.data or ""
    match = re.search(r'^event_materials_list_(\d+)$', data)
    if not match:
        return 3
    theater_event_id = int(match.group(1))

    event = await db_postgres.get_theater_event(context.session, theater_event_id)
    if event is None:
        await query.edit_message_text("Спектакль не найден.")
        return 3

    materials = await db_postgres.get_event_materials(context.session, theater_event_id)

    text = _build_materials_text(event, materials)
    reply_markup = _build_materials_keyboard(theater_event_id, materials)
    await _safe_edit_message_text(query, text, reply_markup=reply_markup)
    return 3


async def add_material_start(update: Update, context: 'ContextTypes.DEFAULT_TYPE'):
    query = update.callback_query
    try:
        await query.answer()
    except BadRequest:
        pass

    data = query.data or ""
    match = re.search(r'^event_materials_add_(\d+)$', data)
    if not match:
        return 3
    theater_event_id = int(match.group(1))
    context.user_data['event_materials_theater_event_id'] = theater_event_id

    text = "Отправьте фото для материала:<br><br>📷 Картинка обязательна."
    keyboard = [
        add_btn_back_and_cancel(postfix_for_cancel='settings', add_back_btn=True,
                                postfix_for_back=f"event_materials_list_{theater_event_id}"),
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await _safe_edit_message_text(query, text, reply_markup=reply_markup)

    state = PHOTO
    context.user_data['STATE'] = state
    return state


async def delete_material(update: Update, context: 'ContextTypes.DEFAULT_TYPE'):
    query = update.callback_query
    try:
        await query.answer()
    except BadRequest:
        pass

    data = query.data or ""
    match = re.search(r'^event_materials_delete_(\d+)$', data)
    if not match:
        return 3
    material_id = int(match.group(1))

    material = await db_postgres.delete_event_material(context.session, material_id)
    if material:
        # Delete file from disk with path validation
        image_path = BASE_DIR / material.image_url
        _safe_delete_file(image_path, STATIC_EVENT_MATERIALS_DIR)
        text = f"Материал <code>#{material_id}</code> удалён."
    else:
        text = "Материал не найден."

    await _safe_edit_message_text(query, text)

    return 3


# ---- Conversation handler states ----

async def receive_photo(update: Update, context: 'ContextTypes.DEFAULT_TYPE'):
    if not update.effective_message.photo:
        await update.effective_chat.send_message(
            text="Пожалуйста, отправьте фото."
        )
        return PHOTO
    photo = update.effective_message.photo[-1]
    file_id = photo.file_id

    new_file = await context.bot.get_file(file_id)
    theater_event_id = context.user_data['event_materials_theater_event_id']
    file_ext = '.jpg'
    file_name = f'{theater_event_id}_{uuid.uuid4().hex}{file_ext}'
    file_path = STATIC_EVENT_MATERIALS_DIR / file_name
    await new_file.download_to_drive(custom_path=str(file_path))

    context.user_data['event_materials_file_path'] = f'static/img/event-materials/{file_name}'
    context.user_data['event_materials_file_id'] = file_id

    keyboard = [
        ['Пропустить'],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.effective_chat.send_message(
        text="Отправьте заголовок (или «Пропустить»):",
        reply_markup=reply_markup,
    )

    state = PHOTO
    context.user_data['STATE'] = state
    return state


async def receive_title(update: Update, context: 'ContextTypes.DEFAULT_TYPE'):
    text = update.effective_message.text.strip()

    if text == 'Пропустить':
        context.user_data['event_materials_title'] = None
    else:
        if len(text) > 255:
            await update.effective_chat.send_message(
                text="Заголовок слишком длинный (максимум 255 символов). Сократите и отправьте ещё раз:"
            )
            return TITLE
        context.user_data['event_materials_title'] = text

    keyboard = [
        ['Пропустить'],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.effective_chat.send_message(
        text="Отправьте описание (или «Пропустить»):",
        reply_markup=reply_markup,
    )

    state = DESCRIPTION
    context.user_data['STATE'] = state
    return state


async def _save_material_to_db(update: Update, context: 'ContextTypes.DEFAULT_TYPE'):
    """Save event material to database with rollback on error."""
    theater_event_id = context.user_data['event_materials_theater_event_id']
    image_url = context.user_data['event_materials_file_path']
    title = context.user_data.get('event_materials_title')
    description = context.user_data.get('event_materials_description')

    try:
        await db_postgres.create_event_material(
            context.session,
            theater_event_id=theater_event_id,
            image_url=image_url,
            title=title,
            description=description,
        )
        await update.effective_chat.send_message(
            text="✅ Материал успешно сохранён.",
        )
    except Exception as e:
        file_path = BASE_DIR / image_url
        _safe_delete_file(file_path, STATIC_EVENT_MATERIALS_DIR)
        await update.effective_chat.send_message(
            text=f"❌ Ошибка сохранения: {e}",
        )


def _cleanup_user_data(context: 'ContextTypes.DEFAULT_TYPE'):
    """Clean up event materials user data."""
    context.user_data.pop('event_materials_theater_event_id', None)
    context.user_data.pop('event_materials_file_path', None)
    context.user_data.pop('event_materials_file_id', None)
    context.user_data.pop('event_materials_title', None)
    context.user_data.pop('event_materials_description', None)


async def receive_description(update: Update, context: 'ContextTypes.DEFAULT_TYPE'):
    text = update.effective_message.text.strip()

    if text == 'Пропустить':
        context.user_data['event_materials_description'] = None
    else:
        if len(text) > 1000:
            await update.effective_chat.send_message(
                text="Описание слишком длинное (максимум 1000 символов). Сократите и отправьте ещё раз:"
            )
            return DESCRIPTION
        context.user_data['event_materials_description'] = text

    await _save_material_to_db(update, context)
    _cleanup_user_data(context)

    state = ConversationHandler.END
    context.user_data['STATE'] = state
    return state

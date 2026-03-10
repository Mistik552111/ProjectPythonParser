import asyncio
import os
import logging
import sqlite3
import pandas as pd
from datetime import datetime
from random import uniform
from urllib.parse import quote

from aiogram import html
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery, FSInputFile

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium_stealth import stealth
from webdriver_manager.chrome import ChromeDriverManager
from gigachat import GigaChat

question_cache = {}
TOKEN = "8381567773:AAF5S8TLpsjEdSMAQSjS7JDk5KXUB4wph54"
GIGACHAT_KEY = "MDE5YzU2YTMtZmQzZS03MzY2LWI2NWYtYjAyMTA0ZWZjMTlmOmU3ZTJlY2YwLWUxZTAtNDUwZi05YmQ2LWJkYWY3ODRjMmNkOQ=="


bot = Bot(token=TOKEN)
dp = Dispatcher()
logging.basicConfig(level=logging.INFO)

search_cache = {}

class SearchStates(StatesGroup):
    choosing_shop = State()
    entering_query = State()
    asking_specs = State()
    ai_question_1 = State()  # Первый вопрос ИИ
    ai_question_2 = State()  # Второй вопрос ИИ
    ai_question_3 = State()  # Третий вопрос ИИ


EXCEL_FILE = "watchlist.xlsx"

def setup_excel():
    if not os.path.exists(EXCEL_FILE):
        # Создаем пустой файл с колонками, если его нет
        df = pd.DataFrame(columns=["User_ID", "Название", "Цена", "Ссылка", "Дата"])
        df.to_excel(EXCEL_FILE, index=False)
        print("✅ Файл базы Excel создан")


def save_to_excel(user_id, title, price, url):
    # Проверяем, существует ли файл, если нет - создаем
    if os.path.exists(EXCEL_FILE):
        df = pd.read_excel(EXCEL_FILE)
    else:
        df = pd.DataFrame(columns=["User_ID", "Название", "Цена", "Ссылка", "Дата"])

    new_data = {
        "User_ID": [str(user_id)],
        "Название": [title],
        "Цена": [price],
        "Ссылка": [url],
        "Дата": [datetime.now().strftime("%d.%m.%Y %H:%M")]
    }



    df = pd.concat([df, pd.DataFrame(new_data)], ignore_index=True)
    df.to_excel(EXCEL_FILE, index=False)
    print(f"✅ Данные сохранены в Excel для пользователя {user_id}")

def get_user_watchlist(user_id):
    if not os.path.exists(EXCEL_FILE):
        return []
    df = pd.read_excel(EXCEL_FILE)
    # Фильтруем товары конкретного пользователя
    user_items = df[df["User_ID"] == str(user_id)]
    return user_items.to_dict('records')

def delete_from_excel(user_id, title):
    if os.path.exists(EXCEL_FILE):
        df = pd.read_excel(EXCEL_FILE)
        # Удаляем строку по ID пользователя и названию товара
        df = df[~((df["User_ID"] == str(user_id)) & (df["Название"] == title))]
        df.to_excel(EXCEL_FILE, index=False)


async def get_ai_questions(product_name, previous_questions=None):
    # Добавляем кэширование для ускорения
    cache_key = f"{product_name}_{str(previous_questions)}"

    # Проверяем кэш (глобальный словарь в начале файла)
    if cache_key in question_cache:
        logging.info(f"Использую кэшированный вопрос для {product_name}")
        return question_cache[cache_key]

    try:
        async with GigaChat(credentials=GIGACHAT_KEY, verify_ssl_certs=False) as giga:
            # Формируем контекст
            context = ""
            if previous_questions:
                context = f"Ранее вы уже спросили: {', '.join(previous_questions)}. "
                context += "Не повторяйте эти вопросы. "

            prompt = (
                f"{context}Пользователь ищет: '{product_name}'. "
                f"Твоя задача — задать ОДИН уточняющий вопрос о характеристиках товара "
                f"(размер, цвет, модель, объем памяти, материал, тип, интерфейс, и т.д.). "
                f"ЗАПРЕЩЕНО спрашивать про цену или бюджет. "
                f"Вопрос должен быть уникальным и не повторять предыдущие вопросы. "
                f"Формат ответа строго: ВОПРОС|ВАРИАНТ1,ВАРИАНТ2,ВАРИАНТ3,ВАРИАНТ4\n\n"
                f"Правильные примеры:\n"
                f"Какой объем памяти?|128 ГБ,256 ГБ,512 ГБ,1 ТБ\n"
                f"Какой цвет?|Черный,Белый,Синий,Красный\n"
                f"Какая модель?|iPhone 15,iPhone 15 Pro,iPhone 15 Pro Max,iPhone 15 Plus\n"
                f"Какой размер?|S,M,L,XL\n"
                f"Какой тип подключения?|USB-C,Lightning,Bluetooth,AUX\n\n"
                f"НЕПРАВИЛЬНЫЕ примеры (так делать нельзя):\n"
                f"❌ Какая модель?|iPhone 15, iPhone 15 Pro, Какой размер?|6.1,6.7\n"
                f"❌ Вопрос 1: Какая модель? Вопрос 2: Какой цвет?\n\n"
                f"ВАЖНО: Только ОДИН вопрос и только ОДНА строка в ответе. "
                f"Никаких дополнительных вопросов, пояснений или текста."
            )

            response = await giga.achat(prompt)
            content = response.choices[0].message.content.strip()

            # Сохраняем в кэш
            question_cache[cache_key] = content

            # Ограничиваем размер кэша
            if len(question_cache) > 100:
                # Удаляем первый элемент
                question_cache.pop(next(iter(question_cache)))

            return content

    except Exception as e:
        logging.error(f"Ошибка GigaChat: {e}")
        return get_default_question(product_name, previous_questions)


def get_default_question(product_name, previous_questions=None):
    """Возвращает вопрос по умолчанию, избегая повторений"""
    product_lower = product_name.lower()

    # Список возможных вопросов
    default_questions = [
        ("Какая модель?", ["Стандартная", "Улучшенная", "Премиум", "Максимальная"]),
        ("Какой объем памяти?", ["64 ГБ", "128 ГБ", "256 ГБ", "512 ГБ"]),
        ("Какой цвет?", ["Черный", "Белый", "Синий", "Красный"]),
        ("Какой размер?", ["S", "M", "L", "XL"]),
        ("Какая диагональ?", ['43″', '50″', '55″', '65″']),
        ("Какой тип?", ["Проводные", "Беспроводные", "Bluetooth", "USB"]),
        ("Какая мощность?", ["100 Вт", "200 Вт", "300 Вт", "500 Вт"]),
        ("Какой материал?", ["Пластик", "Металл", "Стекло", "Кожа"])
    ]

    # Фильтруем вопросы, которых еще не было
    if previous_questions:
        available_questions = [(q, o) for q, o in default_questions
                               if q not in previous_questions]
        if available_questions:
            return f"{available_questions[0][0]}|{','.join(available_questions[0][1])}"

    # Если все вопросы уже использованы или предыдущих нет
    return f"{default_questions[0][0]}|{','.join(default_questions[0][1])}"


def get_default_question(product_name):
    """Возвращает вопрос по умолчанию в зависимости от типа товара"""
    product_lower = product_name.lower()

    if any(word in product_lower for word in ['телефон', 'смартфон', 'iphone', 'android']):
        return "Какая модель?|iPhone 15,iPhone 15 Pro,iPhone 15 Pro Max"
    elif any(word in product_lower for word in ['ноутбук', 'компьютер', 'пк', 'macbook']):
        return "Какой объем памяти?|8 ГБ,16 ГБ,32 ГБ"
    elif any(word in product_lower for word in ['наушники', 'гарнитура', 'airpods']):
        return "Какой тип?|Проводные,Беспроводные,Bluetooth"
    elif any(word in product_lower for word in ['часы', 'watch', 'smartwatch']):
        return "Какой цвет?|Черный,Серебристый,Золотистый"
    elif any(word in product_lower for word in ['телевизор', 'tv']):
        return "Какая диагональ?|43″,50″,55″,65″"
    else:
        return "Какая модель вас интересует?|Стандартная,Улучшенная,Премиум"



async def get_market_data(query, shop_choice, limit=3):
    options = Options()
    # options.add_argument("--headless") # Раскомментируйте для скрытого режима
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_argument(f"user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

    results = []
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)

    # Настройка скрытия автоматизации
    stealth(driver, languages=["ru-RU", "ru"], vendor="Google Inc.", platform="Win32", fix_webdriver=True)

    safe_query = quote(query)
    all_shops = {
        "ozon": {"name": "Ozon", "url": f"https://www.ozon.ru/search/?from_global=true&text={safe_query}"},
        "wb": {"name": "WB", "url": f"https://www.wildberries.ru/catalog/0/search.aspx?search={safe_query}"},
        "yandex": {"name": "Yandex", "url": f"https://market.yandex.ru/search?text={safe_query}"}
    }

    # Определяем, какие магазины парсить
    tasks = [all_shops[shop_choice]] if shop_choice in all_shops else list(all_shops.values())

    try:
        for task in tasks:
            driver.get(task['url'])
            await asyncio.sleep(uniform(3, 5))  # Имитация человека

            if task['name'] == "Ozon":
                cards = driver.find_elements(By.CSS_SELECTOR, 'div[data-component="productCard"]')[:limit]
                for card in cards:
                    try:
                        title = card.find_element(By.CSS_SELECTOR, 'font').text
                        price_raw = card.find_element(By.XPATH, ".//span[contains(text(), '₽')]").text
                        price = int(''.join(filter(str.isdigit, price_raw)))
                        link = card.find_element(By.TAG_NAME, 'a').get_attribute('href').split('?')[0]
                        results.append({"shop": "Ozon", "title": title[:50], "price": price, "url": link})
                    except:
                        continue

            elif task['name'] == "WB":
                cards = driver.find_elements(By.CLASS_NAME, "product-card")[:limit]
                for card in cards:
                    try:
                        title = card.find_element(By.CLASS_NAME, "product-card__name").text
                        price_raw = card.find_element(By.CLASS_NAME, "price__lower-price").text
                        price = int(''.join(filter(str.isdigit, price_raw)))
                        link = card.find_element(By.CLASS_NAME, "product-card__link").get_attribute("href")
                        results.append({"shop": "WB", "title": title[:50], "price": price, "url": link})
                    except:
                        continue


            elif task['name'] == "Yandex":
                cards = driver.find_elements(By.CSS_SELECTOR, 'div[data-index]')[:limit]  # Более универсальный селектор
                for card in cards:
                    try:
                        title = card.find_element(By.CSS_SELECTOR, 'h3').text
                        price_element = card.find_element(By.CSS_SELECTOR, 'span[data-auto="main-price"] span')
                        price = int(''.join(filter(str.isdigit, price_element.text)))
                        link = card.find_element(By.TAG_NAME, 'a').get_attribute('href')
                        results.append({"shop": "Yandex", "title": title[:50], "price": price, "url": link})
                    except:
                        continue
    finally:
        driver.quit()
    return results


def parse_ai_response(raw_data):
    """Парсит ответ ИИ и возвращает вопрос и список вариантов"""
    try:
        if not raw_data or '|' not in raw_data:
            return "Что именно уточнить?", ["Пропустить"]
        question, options = raw_data.split("|", 1)
        question = question.strip()
        if not question:
            question = "Что именно уточнить?"
        # Парсим варианты
        options_list = []
        for opt in options.split(','):
            clean_opt = opt.strip().replace('"', '').replace("'", "").rstrip('.')
            if clean_opt and len(clean_opt) > 0:
                options_list.append(clean_opt)

        if not options_list:
            options_list = ["Пропустить"]

        return question, options_list[:4]

    except Exception as e:
        logging.error(f"Ошибка парсинга: {e}")
        return "Что именно уточнить?", ["Пропустить"]


@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🛒 Ozon", callback_data="shop_ozon"),
            InlineKeyboardButton(text="🟣 WB", callback_data="shop_wb")
        ],
        [
            InlineKeyboardButton(text="💛 Yandex", callback_data="shop_yandex"),
            InlineKeyboardButton(text="🌍 Везде", callback_data="shop_all")
        ] ]
    )

    text = "👋 Привет! Я помогу найти лучшие цены.\nВыберите маркетплейс для поиска:"

    await message.answer(text, reply_markup=kb, parse_mode="HTML")
    await state.set_state(SearchStates.choosing_shop)


@dp.callback_query(SearchStates.choosing_shop)
async def shop_selected(callback: CallbackQuery, state: FSMContext):
    chosen_shop = callback.data.replace("shop_", "")
    await state.update_data(selected_shop=chosen_shop)
    try:
        await callback.message.edit_text(f"Выбран магазин: {chosen_shop.upper()}\n\n📝 Что именно ищем?")
    except Exception as e:
        # Если не получается отредактировать, отправляем новое сообщение
        await callback.message.answer(f"Выбран магазин: {chosen_shop.upper()}\n\n📝 Что именно ищем?")
    await state.set_state(SearchStates.entering_query)


@dp.message(SearchStates.entering_query)
async def ask_for_ai_help(message: types.Message, state: FSMContext):
    await state.update_data(base_query=message.text)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🤖 Уточнить у ИИ", callback_data="get_ai_advice"),
            InlineKeyboardButton(text="🚀 Искать сразу", callback_data="run_search")
        ],
        [
            InlineKeyboardButton(text="❓ Помощь", callback_data="show_help")
        ]
    ])

    await message.answer(
        f"🔍 <b>Поиск:</b> {message.text}\n\n"
        f"<b>Как продолжить?</b>\n"
        f"• 🤖 <b>Уточнить у ИИ</b> — поможет подобрать характеристики\n"
        f"• 🚀 <b>Искать сразу</b> — поиск без уточнений\n\n"
        f"<i>Совет: используйте уточнения для более точных результатов</i>",
        reply_markup=kb,
        parse_mode="HTML"
    )
    await state.set_state(SearchStates.asking_specs)


@dp.callback_query(F.data == "get_ai_advice", SearchStates.asking_specs)
async def show_ai_advice(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if data.get("processing_ai"):
        await callback.answer("⏳ ИИ уже обрабатывает запрос, подождите...", show_alert=False)
        return
    await state.update_data(processing_ai=True)
    try:
        base_query = data.get("base_query", "")
        await callback.answer("🤔 Запрашиваю рекомендации ИИ...")
        # Отправляем статусное сообщение
        status_msg = await callback.message.answer("⏳ ИИ подбирает важные параметры...")
        # Получаем первый вопрос
        raw_ai_data = await get_ai_questions(base_query)
        await status_msg.delete()
        # Парсим ответ
        question, options_list = parse_ai_response(raw_ai_data)
        # Сохраняем вопрос и создаем список заданных вопросов
        await state.update_data(
            ai_questions_asked=[question],
            ai_current_question=question,
            ai_current_options=options_list,
            ai_question_number=1  # Добавляем номер текущего вопроса
        )
        # Показываем первый вопрос и устанавливаем состояние
        await show_ai_question(callback, state, question, options_list, question_num=1)
    finally:
        await state.update_data(processing_ai=False)


async def show_ai_question(callback: CallbackQuery, state: FSMContext,
                           question: str, options_list: list, question_num: int):
    """Показывает вопрос ИИ с учетом номера вопроса"""

    # Очищаем старые опции
    data = await state.get_data()
    for key in list(data.keys()):
        if key.startswith("opt_"):
            await state.update_data({key: None})

    # Создаем клавиатуру
    kb_lines = []
    for i, opt in enumerate(options_list[:4]):
        if opt and opt.strip():
            clean_opt = opt.strip()
            callback_val = f"opt_{i}_{question_num}"  # Упрощенный формат
            kb_lines.append([InlineKeyboardButton(text=clean_opt, callback_data=callback_val)])
            await state.update_data({f"opt_{i}_{question_num}": clean_opt})

    # Добавляем кнопки навигации
    nav_buttons = []
    if question_num < 3:
        nav_buttons.append(InlineKeyboardButton(
            text="⏭ Пропустить вопрос",
            callback_data=f"skip_{question_num}"
        ))

    # Всегда добавляем кнопку перехода к поиску
    nav_buttons.append(InlineKeyboardButton(
        text="🚀 Перейти к поиску",
        callback_data="run_search_now"
    ))

    kb_lines.append(nav_buttons)

    # Формируем текст сообщения
    message_text = (f"💡 **Вопрос {question_num}/3 от ИИ:**\n\n"
                    f"{question}\n\n"
                    f"Выберите подходящий вариант:")

    try:
        await callback.message.edit_text(
            message_text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_lines),
            parse_mode="Markdown"
        )
    except Exception as e:
        logging.error(f"Ошибка при редактировании: {e}")
        await callback.message.answer(
            message_text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_lines),
            parse_mode="Markdown"
        )

    # Устанавливаем соответствующее состояние
    if question_num == 1:
        await state.set_state(SearchStates.ai_question_1)
    elif question_num == 2:
        await state.set_state(SearchStates.ai_question_2)
    elif question_num == 3:
        await state.set_state(SearchStates.ai_question_3)


@dp.callback_query(F.data.startswith("opt_"))
async def process_ai_option(callback: CallbackQuery, state: FSMContext):
    # Получаем текущее состояние
    current_state = await state.get_state()

    # Проверяем, что мы действительно в состоянии вопросов ИИ
    if current_state not in [SearchStates.ai_question_1.state,
                             SearchStates.ai_question_2.state,
                             SearchStates.ai_question_3.state]:
        return

    # Парсим callback_data
    try:
        parts = callback.data.split("_")
        option_index = parts[1]
        question_num = int(parts[2])
    except (IndexError, ValueError):
        await callback.answer("❌ Ошибка обработки", show_alert=True)
        return

    # Получаем данные
    data = await state.get_data()
    selected_option = data.get(f"opt_{option_index}_{question_num}", "")

    if not selected_option:
        selected_option = "Пропустить"

    current_query = data.get("base_query", "").strip()

    # Обновляем запрос
    stop_words = ["цена", "бюджет", "любой", "не важно", "пропустить", "х", "хз"]

    if selected_option.lower() not in stop_words:
        words_in_query = current_query.lower().split()
        words_in_option = selected_option.split()
        unique_words = [w for w in words_in_option if w.lower() not in words_in_query]

        if unique_words:
            new_query = f"{current_query} {' '.join(unique_words)}"
        else:
            new_query = current_query
    else:
        new_query = current_query

    await state.update_data(base_query=new_query)

    # Показываем следующй вопрос или завершаем
    if question_num < 3:
        # Сразу показываем следующий вопрос
        await callback.answer(f"⏳ Загружаю вопрос {question_num + 1}/3...")
        await ask_next_question(callback, state, data, question_num + 1)
    else:
        # Завершаем опрос
        await finish_ai_questions(callback, state, new_query)


async def ask_next_question(callback: CallbackQuery, state: FSMContext,
                            data: dict, question_num: int):
    """Задает следующий вопрос ИИ с оптимизацией скорости"""

    base_query = data.get("base_query", "")
    asked_questions = data.get("ai_questions_asked", [])

    # Отправляем статусное сообщение
    status_msg = await callback.message.answer(f"⏳ Загружаю вопрос {question_num}/3...")

    # Получаем следующий вопрос
    raw_ai_data = await get_ai_questions(base_query, asked_questions)

    # Удаляем статусное сообщение
    await status_msg.delete()
    question, options_list = parse_ai_response(raw_ai_data)
    asked_questions.append(question)
    await state.update_data(
        ai_questions_asked=asked_questions,
        ai_current_question=question,
        ai_current_options=options_list
    )
    await show_ai_question(callback, state, question, options_list, question_num)


@dp.callback_query(F.data.startswith("skip_"))
async def skip_question(callback: CallbackQuery, state: FSMContext):
    # Получаем текущее состояние
    current_state = await state.get_state()
    if current_state not in [SearchStates.ai_question_1.state,
                             SearchStates.ai_question_2.state,
                             SearchStates.ai_question_3.state]:
        return

    try:
        question_num = int(callback.data.replace("skip_", ""))
    except ValueError:
        await callback.answer("❌ Ошибка", show_alert=True)
        return

    data = await state.get_data()
    await callback.answer("⏭ Вопрос пропущен")
    if question_num < 3:
        await ask_next_question(callback, state, data, question_num + 1)
    else:
        current_query = data.get("base_query", "")
        await finish_ai_questions(callback, state, current_query)


async def finish_ai_questions(callback: CallbackQuery, state: FSMContext, final_query: str):
    """Завершает опрос ИИ и предлагает начать поиск"""

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Начать поиск", callback_data="run_search")],
        [InlineKeyboardButton(text="🔄 Изменить товар", callback_data="back_shop")]
    ])

    asked_questions = await state.get_value("ai_questions_asked", [])

    message_text = (f"✅ **Опрос завершен!**\n\n"
                    f"📝 **Итоговый запрос:**\n`{final_query}`\n\n"
                    f"💬 **Были заданы вопросы:**\n")

    for i, q in enumerate(asked_questions, 1):
        message_text += f"{i}. {q}\n"

    message_text += "\nНачинаем поиск?"

    try:
        await callback.message.edit_text(
            message_text,
            reply_markup=kb,
            parse_mode="Markdown"
        )
    except:
        await callback.message.answer(
            message_text,
            reply_markup=kb,
            parse_mode="Markdown"
        )

    await state.set_state(SearchStates.asking_specs)


async def show_stored_ai_question(callback: CallbackQuery, state: FSMContext, question: str, data: dict):
    """Показывает ранее сохраненный вопрос ИИ"""

    # Собираем опции из состояния
    options_list = []
    i = 0
    while f"opt_{i}" in data and data[f"opt_{i}"]:
        options_list.append(data[f"opt_{i}"])
        i += 1

    if not options_list:
        options_list = ["Пропустить"]

    await show_ai_question(callback, state, question, options_list)

@dp.callback_query(F.data.startswith("opt_"), SearchStates.asking_specs)
async def process_ai_option(callback: CallbackQuery, state: FSMContext):
    # Получаем индекс опции
    option_index = callback.data.replace("opt_", "")

    # Получаем сохраненную опцию из состояния
    data = await state.get_data()
    selected_option = data.get(f"opt_{option_index}", "")

    if not selected_option:
        selected_option = "Пропустить"

    current_query = data.get("base_query", "").strip()
    stop_words = ["цена", "бюджет", "любой", "не важно", "пропустить", "х", "хз"]

    if selected_option.lower() in stop_words:
        new_query = current_query
    else:
        words_in_query = current_query.lower().split()
        words_in_option = selected_option.split()
        unique_words = [w for w in words_in_option if w.lower() not in words_in_query]

        if unique_words:
            new_query = f"{current_query} {' '.join(unique_words)}"
        else:
            new_query = current_query

    await state.update_data(base_query=new_query)

    # Очищаем временные данные опций
    for key in list(data.keys()):
        if key.startswith("opt_"):
            await state.update_data({key: None})

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Начать поиск", callback_data="run_search")],
        [InlineKeyboardButton(text="🔄 Изменить товар", callback_data="back_shop")]
    ])

    try:
        await callback.message.edit_text(
            f"✅ Запрос обновлен!\n\n📝 Текущий запрос: **{new_query}**\n\nИщем этот вариант?",
            reply_markup=kb,
            parse_mode="Markdown"
        )
    except Exception as e:
        # Если не получается отредактировать, отправляем новое сообщение
        await callback.message.answer(
            f"✅ Запрос обновлен!\n\n📝 Текущий запрос: **{new_query}**\n\nИщем этот вариант?",
            reply_markup=kb,
            parse_mode="Markdown"
        )

@dp.message(Command("watchlist"))
async def show_watchlist(message: types.Message):
    user_id = str(message.from_user.id)

    # 1. Проверяем, существует ли файл вообще
    if not os.path.exists(EXCEL_FILE):
        return await message.answer("Ваш список пока пуст. Сначала добавьте товары! 📭")

    try:

        df = pd.read_excel(EXCEL_FILE)
        if df.empty:
            return await message.answer("В таблице пока нет данных. 📭")
        user_items = df[df["User_ID"].astype(str) == user_id]
        if user_items.empty:
            return await message.answer("В вашем списке отслеживания пока ничего нет. 🤷‍♂️")

        await message.answer("🔔 <b>Ваш список отслеживания :</b>", parse_mode="HTML")
        for _, row in user_items.iterrows():
            text = (f"📦 <b>{html.quote(str(row['Название']))}</b>\n"
                    f"💰 Цена: <b>{row['Цена']}₽</b>\n"
                    f"📅 Добавлено: {row['Дата']}")
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔗 Открыть товар", url=row['Ссылка'])],
                [InlineKeyboardButton(text="❌ Удалить", callback_data=f"del_{html.quote(str(row['Название'])[:20])}")]
            ])

            await message.answer(text, reply_markup=kb, parse_mode="HTML")

    except Exception as e:
        logging.error(f"Ошибка при чтении Excel: {e}")
        await message.answer("⚠️ Не удалось прочитать список.")


@dp.callback_query(F.data.startswith("del_"))
async def delete_from_watchlist(callback: CallbackQuery):
    try:
        item_title_short = callback.data.split("_")[1]
        user_id = str(callback.from_user.id)
        if not os.path.exists(EXCEL_FILE):
            return await callback.answer("Файл не найден", show_alert=True)
        df = pd.read_excel(EXCEL_FILE)
        mask = (df["User_ID"].astype(str) == user_id) & (df["Название"].str.contains(item_title_short, na=False))
        matching_items = df[mask]
        if len(matching_items) > 0:

            index_to_drop = matching_items.index[0]
            df = df.drop(index_to_drop)
            df.to_excel(EXCEL_FILE, index=False)
            await callback.message.delete()
            await callback.answer("✅ Товар удален из списка!")
        else:
            await callback.answer("❌ Товар не найден", show_alert=True)
    except Exception as e:
        logging.error(f"Ошибка удаления: {e}")
        await callback.answer("❌ Не удалось удалить товар", show_alert=True)


@dp.message(Command("export"))
async def export_excel(message: types.Message):
    if os.path.exists(EXCEL_FILE):

        df = pd.read_excel(EXCEL_FILE)
        user_df = df[df["User_ID"] == str(message.from_user.id)]

        if user_df.empty:
            return await message.answer("Ваш список пуст.")

        temp_file = f"temp_{message.from_user.id}.xlsx"
        user_df.to_excel(temp_file, index=False)

        await message.answer_document(
            FSInputFile(temp_file),
            caption="📊 Ваш список отслеживания в Excel"
        )
        os.remove(temp_file)
    else:
        await message.answer("Файл базы еще не создан.")


@dp.callback_query(F.data == "run_search", SearchStates.asking_specs)
async def run_final_search(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    base_query = data.get("base_query", "Товар")
    shop_choice = data.get("selected_shop", "all")

    # Очищаем данные ИИ перед поиском
    await state.update_data(
        ai_questions_asked=[],
        ai_current_question=None,
        ai_current_options=None
    )
    status_msg = await callback.message.answer(f"⏳ Начинаю поиск `{base_query}`...")

    try:
        await asyncio.sleep(1)
        await status_msg.edit_text(f"🔍 Захожу на {shop_choice.upper()}...")
        results = await get_market_data(base_query, shop_choice)

        search_cache[callback.from_user.id] = results

        await status_msg.delete()

        if not results:
            await callback.message.answer("😔 Ничего не нашлось. Попробуйте уточнить запрос.")
            return
        for i, item in enumerate(results):
            res_text = (
                f"🛒 *{item['shop']}*\n"
                f"📦 {item['title']}\n"
                f"💰 {item['price']} ₽\n"
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔗 Открыть", url=item['url'])],
                [InlineKeyboardButton(text="⭐ В избранное", callback_data=f"save_{i}")]
            ])
            await callback.message.answer(res_text, reply_markup=kb, parse_mode="Markdown")

    except Exception as e:
        logging.error(f"Ошибка поиска: {e}")
        await status_msg.edit_text("❌ Произошла ошибка при поиске. Попробуйте позже.")

@dp.callback_query(F.data == "run_search_now")
async def run_search_direct(callback: CallbackQuery, state: FSMContext):
    """Непосредственный переход к поиску без завершения опроса"""
    data = await state.get_data()
    current_query = data.get("base_query", "Товар")
    await finish_ai_questions(callback, state, current_query)

@dp.callback_query(F.data.startswith("watch_"))
async def add_to_watch(callback: CallbackQuery):
    price = callback.data.split("_")[1]
    # Здесь логика сохранения в таблицу Watchlist (user_id, url из сообщения)
    await callback.answer("Добавлено в отслеживание!")


@dp.callback_query(F.data.startswith("save_"))
async def handle_save_to_excel(callback: CallbackQuery):
    user_id = callback.from_user.id
    try:
        idx = int(callback.data.split("_")[1])

        # 2. Проверяем, есть ли данные в кэше
        if user_id not in search_cache:
            return await callback.answer("❌ Ошибка: данные поиска устарели. Попробуйте найти товар снова.",
                                         show_alert=True)
        item = search_cache[user_id][idx]
        save_to_excel(user_id, item['title'], item['price'], item['url'])
        await callback.answer("✅ Товар добавлен в watchlist.xlsx!", show_alert=True)
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception as e:
        logging.error(f"Ошибка при сохранении в Excel: {e}")
        await callback.answer("⚠️ Не удалось сохранить. Закройте файл Excel, если он открыт!", show_alert=True)

@dp.callback_query(F.data == "back_to_shop")
async def back_to_shop(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await cmd_start(callback.message, state)




async def main():
    setup_excel()
    print("🚀 Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот выключен")


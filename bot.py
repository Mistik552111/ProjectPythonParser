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


async def get_ai_questions(product_name):
    try:
        async with GigaChat(credentials=GIGACHAT_KEY, verify_ssl_certs=False) as giga:
            prompt = (
                f"Пользователь ищет: '{product_name}'. "
                "Твоя задача — помочь уточнить ХАРАКТЕРИСТИКИ товара (размер, цвет, модель, объем памяти). "
                "ЗАПРЕЩЕНО спрашивать про цену или бюджет. "
                "Формат ответа строго: ВОПРОС|ВАРИАНТ1,ВАРИАНТ2,ВАРИАНТ3. "
                "Пример: Объем памяти?|128 ГБ,256 ГБ,512 ГБ. "
                "Если вариантов нет, ответь: Какая модель вас интересует?"
            )
            response = await giga.achat(prompt)
            return response.choices[0].message.content
    except Exception as e:
        return "Уточните модель:|Стандартная,Улучшенная"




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
    # Сохраняем под ключом selected_shop
    chosen_shop = callback.data.replace("shop_", "")
    await state.update_data(selected_shop=chosen_shop)

    await callback.message.edit_text(f"Выбран магазин: {chosen_shop.upper()}\n\n📝 Что именно ищем?")
    await state.set_state(SearchStates.entering_query)


@dp.message(SearchStates.entering_query)
async def ask_for_ai_help(message: types.Message, state: FSMContext):
    await state.update_data(base_query=message.text)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🤖 Нужны уточнения", callback_data="get_ai_advice"),
            InlineKeyboardButton(text="🚀 Искать сразу", callback_data="run_search")
        ]
    ])
    await message.answer(
        f"Вы ищете: **{message.text}**\n\nНужны ли уточнения по этому товару для более точного поиска?",
        reply_markup=kb,
        parse_mode="Markdown"
    )
    await state.set_state(SearchStates.asking_specs)


@dp.callback_query(F.data == "get_ai_advice", SearchStates.asking_specs)
async def show_ai_advice(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await callback.message.edit_text("🤖 ИИ подбирает важные параметры...")

    raw_ai_data = await get_ai_questions(data.get("base_query"))

    try:
        question, options = raw_ai_data.split("|")
        options_list = options.split(",")
    except:
        question, options_list = "Что именно уточнить?", ["Пропустить"]

    kb_lines = []
    for opt in options_list[:6]:
        clean_opt = opt.strip()
        # Telegram ограничивает callback_data до 64 байт.
        # Мы обрезаем технический ID, но текст кнопки оставляем полным.
        callback_val = f"opt_{clean_opt}"[:60]

        kb_lines.append([InlineKeyboardButton(text=clean_opt, callback_data=callback_val)])

    kb_lines.append([InlineKeyboardButton(text="🚀 Перейти к поиску", callback_data="run_search")])

    await callback.message.edit_text(
        f"💡 **Вопрос от ИИ:** {question}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_lines),
        parse_mode="Markdown"
    )


@dp.callback_query(F.data.startswith("opt_"), SearchStates.asking_specs)
async def process_ai_option(callback: CallbackQuery, state: FSMContext):

    selected_option = callback.data.replace("opt_", "").strip()
    data = await state.get_data()
    current_query = data.get("base_query", "").strip()
    stop_words = ["цена", "бюджет", "любой", "не важно", "пропустить", "х", "хз"]
    if selected_option.lower() in stop_words:
        new_query = current_query  # Ничего не добавляем
    else:
        words_in_query = current_query.lower().split()
        words_in_option = selected_option.split()
        unique_words = [w for w in words_in_option if w.lower() not in words_in_query]

        if unique_words:
            new_query = f"{current_query} {' '.join(unique_words)}"
        else:
            new_query = current_query

    await state.update_data(base_query=new_query)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Начать поиск", callback_data="run_search")],
        [InlineKeyboardButton(text="🔄 Изменить товар", callback_data="back_shop")]
    ])



    await callback.message.edit_text(
    f"Запрос сформирован: **{new_query}**\n\nИщем этот вариант?",
    reply_markup = kb,
    parse_mode = "Markdown"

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
    item_id = callback.data.split("_")[1]

    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM Watchlist WHERE id = ?", (item_id,))
        conn.commit()
        conn.close()


        await callback.message.delete()
        await callback.answer("Товар удален из списка! ✅")
    except Exception as e:
        logging.error(f"Ошибка удаления: {e}")
        await callback.answer("Не удалось удалить товар.", show_alert=True)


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
    # 1. Достаем всё, что сохранили в процессе диалога
    data = await state.get_data()
    base_query = data.get("base_query", "Товар")
    shop_choice = data.get("selected_shop", "all")


    status_msg = await callback.message.answer(f"⏳ Начинаю поиск `{base_query}`...")
    try:
        await asyncio.sleep(1)
        await status_msg.edit_text(f"🔍 Захожу на {shop_choice.upper()}...")

        results = await get_market_data(base_query, shop_choice)
        await status_msg.delete()  # Удаляем статус после парсинга
        if not results:
            await callback.message.answer("😔 Ничего не нашлось. Попробуйте уточнить запрос.")
            return

        for item in results:
            res_text = (
                f"🛒 *{item['shop']}*\n"
                f"📦 {item['title']}\n"
                f"💰 {item['price']} ₽\n"
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔗 Открыть", url=item['url'])],
                [InlineKeyboardButton(text="⭐ В избранное", callback_data=f"save_{results.index(item)}")]
            ])
            await callback.message.answer(res_text, reply_markup=kb, parse_mode="Markdown")
    except Exception as e:
        logging.error(f"Ошибка поиска: {e}")
        await status_msg.edit_text("❌ Произошла ошибка при поиске. Попробуйте позже.")


@dp.callback_query(F.data.startswith("watch_"))
async def add_to_watch(callback: CallbackQuery):
    price = callback.data.split("_")[1]
    # Здесь логика сохранения в таблицу Watchlist (user_id, url из сообщения)
    await callback.answer("Добавлено в отслеживание!")


@dp.callback_query(F.data.startswith("save_"))
async def handle_save_to_excel(callback: CallbackQuery):
    user_id = callback.from_user.id
    try:
        # 1. Извлекаем индекс товара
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


async def main():
    setup_excel()
    print("🚀 Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот выключен")


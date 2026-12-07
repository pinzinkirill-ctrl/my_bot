import telebot
import pandas as pd
import sqlite3
import os
import html
import io
import requests
import re
import time
import logging
import openpyxl

# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

TOKEN = os.environ["8067866743:AAFAIz5BAIgggcNNGanSmDDNpansAi4o554"]
bot = telebot.TeleBot(TOKEN)

ADMIN_ID = 5042506907

_df_cache = None
_df_cache_time = 0

def get_df():
    global _df_cache, _df_cache_time
    now = time.time()
    if _df_cache is None or now - _df_cache_time > 60:
        try:
            _df_cache = pd.read_excel('database.xlsx', sheet_name=0)
            _df_cache_time = now
            logger.info(f"Excel загружен, строк: {len(_df_cache)}")
        except Exception as e:
            logger.error(f"Ошибка загрузки Excel: {e}")
            raise
    return _df_cache

def normalize_text(text):
    if pd.isna(text):
        return ""
    return str(text).lower().strip().replace('ё', 'е')

def init_stats():
    try:
        with sqlite3.connect("statistics.db") as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS statistics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER, user_name TEXT, query TEXT NOT NULL)"""
            )
    except Exception as e:
        logger.error(f"Ошибка базы логов: {e}")

def save_stat(user_id, user_name, query):
    try:
        with sqlite3.connect("statistics.db", timeout=10) as connection:
            connection.execute(
                "INSERT INTO statistics (user_id, user_name, query) VALUES (?, ?, ?)",
                (user_id, user_name, query)
            )
    except Exception as e:
        logger.error(f"Не удалось сохранить статистику: {e}")

def get_main_menu():
    markup = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add(telebot.types.KeyboardButton("🎲 Случайный термин"))
    markup.add(telebot.types.KeyboardButton("📚 Весь список слов"))
    return markup

def send_long_message(chat_id, text, reply_markup=None):
    try:
        if len(text) <= 4096:
            bot.send_message(chat_id, text, parse_mode='HTML', reply_markup=reply_markup)
        else:
            for i in range(0, len(text), 4096):
                part = text[i:i + 4096]
                current_markup = reply_markup if (i + 4096 >= len(text)) else None
                bot.send_message(chat_id, part, parse_mode='HTML', reply_markup=current_markup)
    except Exception as e:
        logger.error(f"Ошибка отправки сообщения: {e}")

# --- БЕЗОПАСНОЕ СКАЧИВАНИЕ ФОТО ---
def make_thumb(url, width=1024):
    try:
        if "/thumb/" in url:
            return re.sub(r"/\d+px-", f"/{width}px-", url)
        m = re.match(r"(https://upload\.wikimedia\.org/wikipedia/(?:commons|ru)/)(.+)$", url)
        if m:
            rest = m.group(2)
            fname = rest.split("/")[-1]
            return f"{m.group(1)}thumb/{rest}/{width}px-{fname}"
    except Exception as e:
        logger.error(f"Ошибка make_thumb: {e}")
    return url

def fetch_photo(url):
    """Скачивает фото с таймаутом и обработкой всех ошибок."""
    try:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) StrategyBot/1.0"}
        
        # Пробуем сначала превью, потом оригинал
        for u in (make_thumb(url), url):
            try:
                logger.info(f"Скачиваем фото: {u}")
                r = requests.get(u, timeout=10, headers=headers)  # Уменьшен таймаут до 10 сек
                
                if r.status_code == 200 and r.headers.get("Content-Type", "").startswith("image"):
                    # Проверяем размер файла (не больше 5 МБ)
                    if len(r.content) > 5 * 1024 * 1024:
                        logger.warning(f"Фото слишком большое: {len(r.content)} байт")
                        continue
                    
                    b = io.BytesIO(r.content)
                    b.name = "photo.jpg"
                    logger.info(f"Фото скачано успешно: {len(r.content)} байт")
                    return b
                else:
                    logger.warning(f"Не удалось скачать: статус {r.status_code}")
            except requests.exceptions.Timeout:
                logger.warning(f"Таймаут при скачивании: {u}")
                continue
            except requests.exceptions.RequestException as e:
                logger.warning(f"Ошибка запроса: {u} -> {e}")
                continue
            except Exception as e:
                logger.error(f"Неизвестная ошибка скачивания: {u} -> {e}")
                continue
                
    except Exception as e:
        logger.error(f"Критическая ошибка fetch_photo: {e}")
    
    return None

# --- ОБРАБОТЧИКИ ---

@bot.message_handler(commands=['start'])
def start_command(message):
    try:
        init_stats()
        bot.send_message(message.chat.id, "Привет! Я твой бот-стратег по книгам В. Квинта. Введи термин или выбери действие ниже:", reply_markup=get_main_menu())
    except Exception as e:
        logger.error(f"Ошибка /start: {e}")

@bot.message_handler(commands=['test'])
def test_command(message):
    try:
        df = get_df()
        first_term = str(df.iloc[0]['Термин'])
        has_col = 'Картинка' in df.columns
        bot.send_message(message.chat.id, 
            f"✅ Бот жив!\n"
            f"📊 Excel прочитан. Строк: {len(df)}\n"
            f"🖼 Столбец 'Картинка' найден: {has_col}\n"
            f"📝 Первый термин: {first_term}")
    except Exception as e:
        logger.error(f"Ошибка /test: {e}")
        bot.send_message(message.chat.id, f"❌ Ошибка: {e}")

@bot.message_handler(commands=['stats'])
def admin_stats(message):
    try:
        if message.from_user.id != ADMIN_ID and message.from_user.username != "kirya52142":
            bot.send_message(message.chat.id, "У вас нет прав.")
            return
        with sqlite3.connect("statistics.db") as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*), COUNT(DISTINCT user_id) FROM statistics")
            total_req, total_users = cursor.fetchone()
            cursor.execute("SELECT query, COUNT(*) FROM statistics WHERE query NOT LIKE '%кнопка:%' GROUP BY query ORDER BY COUNT(*) DESC LIMIT 5")
            top_queries = cursor.fetchall()
        report = f"📊 <b>Аналитика:</b>\n• Пользователей: <code>{total_users}</code>\n• Запросов: <code>{total_req}</code>\n\n"
        for q, count in top_queries:
            report += f"— {html.escape(q)} ({count})\n"
        bot.send_message(message.chat.id, report, parse_mode='HTML')
    except Exception as e:
        logger.error(f"Ошибка /stats: {e}")
        bot.send_message(message.chat.id, "Ошибка сбора статистики.")

@bot.message_handler(content_types=['text'])
def handle_messages(message):
    try:
        user_query = message.text.strip()
        user_name = message.from_user.username or message.from_user.first_name

        df = get_df()
        normalized_query = normalize_text(user_query)

        if user_query == "📚 Весь список слов":
            save_stat(message.from_user.id, user_name, "Кнопка: Весь список")
            all_terms = df['Термин'].dropna().astype(str).tolist()
            clean_list = [html.escape(str(t).split(',')[0].strip()) for t in all_terms]
            sorted_list = sorted(list(set(clean_list)))
            send_long_message(message.chat.id, f"<b>Доступные термины:</b>\n\n• " + "\n• ".join(sorted_list), reply_markup=get_main_menu())
            return

        elif user_query == "🎲 Случайный термин":
            save_stat(message.from_user.id, user_name, "Кнопка: Случайный термин")
            valid_df = df.dropna(subset=['Термин', 'Определение'])
            if not valid_df.empty:
                show_result(message.chat.id, valid_df.sample(n=1).iloc[0], df)
            else:
                bot.send_message(message.chat.id, "База данных пуста!", reply_markup=get_main_menu())
            return

        else:
            matched_indices = []
            
            for index, row in df.iterrows():
                if pd.isna(row['Термин']) or pd.isna(row['Определение']):
                    continue
                
                keywords = [normalize_text(k) for k in str(row['Термин']).split(',')]
                
                if normalized_query in keywords or any(normalized_query in kw for kw in keywords if len(normalized_query) >= 4):
                    matched_indices.append(index)
                    continue
                
                query_words = normalized_query.split()
                if len(query_words) > 1:
                    for kw in keywords:
                        kw_words = kw.split()
                        if all(qw in kw_words for qw in query_words):
                            matched_indices.append(index)
                            break

            if len(matched_indices) == 0:
                save_stat(message.from_user.id, user_name, f"Не найдено:{user_query}")
                bot.send_message(message.chat.id, "К сожалению, такой термин не найден. Проверь написание!", reply_markup=get_main_menu())
                
            elif len(matched_indices) == 1:
                save_stat(message.from_user.id, user_name, user_query)
                show_result(message.chat.id, df.iloc[matched_indices[0]], df)
                
            else:
                save_stat(message.from_user.id, user_name, user_query)
                markup = telebot.types.InlineKeyboardMarkup()
                for idx in matched_indices[:30]:
                    term_name = str(df.iloc[idx]['Термин']).split(',')[0].strip()
                    markup.add(telebot.types.InlineKeyboardButton(text=term_name, callback_data=f"row_{idx}"))
                    
                bot.send_message(message.chat.id, f"По запросу '{message.text}' найдено несколько похожих терминов. Выбери нужный:", reply_markup=markup)
                
    except Exception as e:
        logger.error(f"Ошибка в handle_messages: {e}")
        try:
            bot.send_message(message.chat.id, "Произошла внутренняя ошибка базы данных.", reply_markup=get_main_menu())
        except:
            pass

@bot.callback_query_handler(func=lambda call: call.data.startswith('row_'))
def callback_inline(call):
    try:
        idx = int(call.data.split('_')[1])
        df = get_df()
        bot.answer_callback_query(call.id)
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
        show_result(call.message.chat.id, df.iloc[idx], df)
    except Exception as e:
        logger.error(f"Ошибка в callback: {e}")
        try:
            bot.send_message(call.message.chat.id, "Не удалось загрузить выбранный термин.", reply_markup=get_main_menu())
        except:
            pass

def show_result(chat_id, row, df):
    try:
        main_term = html.escape(str(row['Термин']).split(',')[0].strip())
        raw_definition = html.escape(str(row['Определение']).strip())
        definition = f"<b>{main_term}</b> — {raw_definition}"
        
        has_photo = False
        photo_url = ""
        if 'Картинка' in df.columns and not pd.isna(row['Картинка']):
            photo_url = str(row['Картинка']).strip()
            if photo_url.startswith('http'):
                has_photo = True
                
        if has_photo:
            photo = fetch_photo(photo_url)
            if photo is not None:
                try:
                    if len(definition) <= 1024:
                        bot.send_photo(chat_id, photo, caption=definition, parse_mode='HTML', reply_markup=get_main_menu())
                    else:
                        bot.send_photo(chat_id, photo)
                        send_long_message(chat_id, definition, reply_markup=get_main_menu())
                    return
                except Exception as e:
                    logger.error(f"Ошибка send_photo: {e}")
                    
        send_long_message(chat_id, definition, reply_markup=get_main_menu())
    except Exception as e:
        logger.error(f"Ошибка show_result: {e}")

# --- ЗАПУСК С АВТОМАТИЧЕСКИМ ПЕРЕЗАПУСКОМ ---
def run_bot():
    """Запускает бота с автоматическим перезапуском при падении."""
    while True:
        try:
            logger.info("Бот запускается...")
            bot.infinity_polling(timeout=60, long_polling_timeout=60)
        except Exception as e:
            logger.error(f"Бот упал: {e}")
            logger.info("Перезапуск через 5 секунд...")
            time.sleep(5)

if __name__ == "__main__":
    init_stats()
    run_bot()

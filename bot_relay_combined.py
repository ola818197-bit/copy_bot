import asyncio
import os
import logging
import re
from datetime import datetime

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession
from dotenv import load_dotenv
from openai import OpenAI

# تحميل متغيرات البيئة
load_dotenv()

# ---------------- الإعدادات ----------------
API_ID = int(os.getenv("API_ID"))
API_HASH = os.getenv("API_HASH")

# نستخدم الـ StringSession بدل ملف الجلسة
SESSION_STRING = os.getenv("SESSION_STRING")
client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

SOURCE = os.getenv("SOURCE_CHANNEL")
TARGET = os.getenv("TARGET_CHANNEL")
TARGET_LANG = os.getenv("TARGET_LANG", "ar")  # اللغة الهدف
SIGNATURE = os.getenv("SIGNATURE", "\n\n— تمت الترجمة بواسطة البوت")

SECOND_SOURCE = os.getenv("SECOND_SOURCE_CHANNEL")
SECOND_TARGET = os.getenv("SECOND_TARGET_CHANNEL")
SECOND_SIGNATURE = os.getenv("SECOND_SIGNATURE", "\n\n— هذا توقيع المهمة الثانية")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", 900))
STATE_FILE = "last_post_id.txt"

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("bot_activity.log", "a", encoding="utf-8")
    ]
)

# OpenAI client
openai_client = OpenAI(api_key=OPENAI_API_KEY)


# ---------------- أدوات المساعدة ----------------
def log_activity(task: str, message_id: int, target_channel: str):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_msg = f"[{now}] ({task}) -> نشر رسالة ID={message_id} إلى {target_channel}"
    logging.info(log_msg)


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'http\S+|www\.\S+', '', text)  # حذف الروابط
    text = re.sub(r'(\.{3,}|…+)$', '', text)     # حذف النقاط في النهاية
    return text.strip()


# ---------------- الترجمة باستخدام OpenAI ----------------
async def translate_text(text: str, target_lang: str) -> str:
    if not text:
        return ""
    try:
        response = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": f"Translate the following text into {target_lang} language."},
                {"role": "user", "content": text}
            ],
            temperature=0.3
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logging.error(f"❌ OpenAI Translation failed: {e}")
        return text


# ---------------- إرسال الرسائل ----------------
async def forward_or_send(message, caption, target_channel, task_name=""):
    try:
        await client.send_message(target_channel, caption)
        log_activity(task_name, message.id, target_channel)
    except FloodWaitError as fe:
        logging.warning(f"Flood wait: sleeping {fe.seconds} seconds")
        await asyncio.sleep(fe.seconds + 1)
        await forward_or_send(message, caption, target_channel, task_name)
    except Exception:
        logging.exception("Error while sending message")


# ---------------- المهمة الأولى ----------------
@client.on(events.NewMessage(chats=SOURCE))
async def handler(event: events.NewMessage.Event):
    message = event.message
    if message.action:
        return

    caption = clean_text(message.message or "")
    translated = await translate_text(caption, TARGET_LANG)
    final_text = f"{translated}\n\n{SIGNATURE}" if translated.strip() else SIGNATURE

    await forward_or_send(message, final_text, TARGET, "ترجمة")


# ---------------- المهمة الثانية ----------------
def get_last_post_id():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    return 0


def save_last_post_id(post_id):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        f.write(str(post_id))


async def copy_last_post():
    try:
        async for message in client.iter_messages(SECOND_SOURCE, limit=1):
            if not message:
                logging.info("⚠️ لا يوجد رسائل في القناة المصدر (المهمة الثانية)")
                return

            last_post_id = get_last_post_id()
            if message.id <= last_post_id:
                logging.info("⏭️ آخر منشور تم نشره مسبقًا")
                return

            caption = (message.text or "") + "\n\n" + SECOND_SIGNATURE
            await forward_or_send(message, caption, SECOND_TARGET, "نسخ")
            save_last_post_id(message.id)
    except Exception as e:
        logging.error(f"❌ خطأ أثناء نسخ آخر منشور: {e}")


async def scheduler():
    while True:
        await copy_last_post()
        await asyncio.sleep(CHECK_INTERVAL)


# ---------------- تشغيل البوت ----------------
async def main():
    await client.start()
    me = await client.get_me()
    logging.info(f"✅ Logged in as {me.username or me.first_name}")
    logging.info("📡 البوت يعمل الآن على المهمتين معًا...")

    await asyncio.gather(
        scheduler(),
        client.run_until_disconnected()
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("🛑 تم إيقاف البوت يدوياً.")

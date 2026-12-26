import asyncio
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, KeyboardButton, Message,
                           ReplyKeyboardMarkup)
from dotenv import load_dotenv

PAPKA = Path(__file__).parent
load_dotenv(PAPKA / ".env")
BAZA = PAPKA / "dokon.db"
dp = Dispatcher()

# nomi, toifa, narx, qoldiq
KITOBLAR = [
    ("Xamsa", "Alisher Navoiy", 120000, 10),
    ("Farhod va Shirin", "Alisher Navoiy", 55000, 15),
    ("Layli va Majnun", "Alisher Navoiy", 50000, 12),
    ("Lison ut-tayr", "Alisher Navoiy", 45000, 8),
    ("Mahbub ul-qulub", "Alisher Navoiy", 40000, 9),
    ("Boburnoma", "Bobur", 95000, 10),
    ("Bobur g‘azal va ruboiylari", "Bobur", 35000, 20),
    ("Yulduzli tunlar (P. Qodirov)", "Bobur", 75000, 14),
    ("O‘tkan kunlar (A. Qodiriy)", "Jadidlar", 65000, 25),
    ("Mehrobdan chayon (A. Qodiriy)", "Jadidlar", 55000, 10),
    ("Kecha va kunduz (Cho‘lpon)", "Jadidlar", 60000, 12),
    ("Padarkush (Behbudiy)", "Jadidlar", 25000, 0),
    ("Turkiy guliston (A. Avloniy)", "Jadidlar", 30000, 11),
    ("Abulfayzxon (Fitrat)", "Jadidlar", 28000, 7),
    ("Dunyoning ishlari (O‘. Hoshimov)", "Adabiyot durdonalari", 45000, 30),
    ("Shum bola (G‘. G‘ulom)", "Adabiyot durdonalari", 35000, 18),
    ("Ulug‘bek xazinasi (O. Yoqubov)", "Adabiyot durdonalari", 70000, 9),
    ("Navoiy (Oybek)", "Adabiyot durdonalari", 80000, 6),
    ("Sariq devni minib (X. To‘xtaboyev)", "Adabiyot durdonalari", 40000, 16),
    ("Otamdan qolgan dalalar (T. Murod)", "Adabiyot durdonalari", 48000, 8),
]


# ---------- BAZA ----------
def sorov(sql, qiymatlar=()):
    with closing(sqlite3.connect(BAZA)) as conn, conn:
        return conn.execute(sql, qiymatlar).fetchall()


def baza_tayyorla():
    sorov("""CREATE TABLE IF NOT EXISTS mahsulotlar (
        id INTEGER PRIMARY KEY, nomi TEXT, toifa TEXT, narx INTEGER, qoldiq INTEGER)""")
    sorov("""CREATE TABLE IF NOT EXISTS savat (
        user_id INTEGER, mahsulot_id INTEGER, soni INTEGER,
        PRIMARY KEY (user_id, mahsulot_id))""")
    sorov("""CREATE TABLE IF NOT EXISTS buyurtmalar (
        id INTEGER PRIMARY KEY, user_id INTEGER, ism TEXT, telefon TEXT,
        manzil TEXT, jami INTEGER, vaqt TEXT, holat TEXT)""")
    sorov("""CREATE TABLE IF NOT EXISTS buyurtma_mahsulotlari (
        buyurtma_id INTEGER, mahsulot_id INTEGER, soni INTEGER, narx INTEGER)""")
    if sorov("SELECT COUNT(*) FROM mahsulotlar")[0][0] == 0:
        with closing(sqlite3.connect(BAZA)) as conn, conn:
            conn.executemany(
                "INSERT INTO mahsulotlar (nomi, toifa, narx, qoldiq) VALUES (?, ?, ?, ?)",
                KITOBLAR)


def savat_ol(user_id):
    return sorov("""SELECT m.id, m.nomi, m.narx, s.soni FROM savat s
        JOIN mahsulotlar m ON m.id = s.mahsulot_id WHERE s.user_id = ?""", (user_id,))


def buyurtma_saqla(user_id, ism, telefon, manzil):
    with closing(sqlite3.connect(BAZA)) as conn, conn:
        qatorlar = conn.execute("""SELECT m.id, m.nomi, m.narx, s.soni, m.qoldiq
            FROM savat s JOIN mahsulotlar m ON m.id = s.mahsulot_id
            WHERE s.user_id = ?""", (user_id,)).fetchall()
        if not qatorlar or any(soni > qoldiq for _, _, _, soni, qoldiq in qatorlar):
            return None
        jami = sum(narx * soni for _, _, narx, soni, _ in qatorlar)
        cursor = conn.execute(
            """INSERT INTO buyurtmalar (user_id, ism, telefon, manzil, jami, vaqt, holat)
               VALUES (?, ?, ?, ?, ?, ?, 'yangi')""",
            (user_id, ism, telefon, manzil, jami,
             datetime.now().strftime("%d.%m.%Y %H:%M")))
        raqam = cursor.lastrowid
        for mid, _, narx, soni, _ in qatorlar:
            conn.execute("INSERT INTO buyurtma_mahsulotlari VALUES (?, ?, ?, ?)",
                         (raqam, mid, soni, narx))
            conn.execute("UPDATE mahsulotlar SET qoldiq = qoldiq - ? WHERE id = ?",
                         (soni, mid))
        conn.execute("DELETE FROM savat WHERE user_id = ?", (user_id,))
        return raqam, jami


# ---------- YORDAMCHI ----------
def som(son):
    return f"{son:,}".replace(",", " ") + " so‘m"


def tugma(matn, data):
    return InlineKeyboardButton(text=matn, callback_data=data)


def inline(qatorlar):
    return InlineKeyboardMarkup(inline_keyboard=qatorlar)


MENYU = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="🛍 Katalog"), KeyboardButton(text="🛒 Savat")],
              [KeyboardButton(text="📦 Buyurtmalarim")]],
    resize_keyboard=True)


class Buyurtma(StatesGroup):
    telefon = State()
    manzil = State()


def toifalar_tugmalari():
    return inline([[tugma(t, f"toifa_{t}")]
                   for (t,) in sorov("SELECT DISTINCT toifa FROM mahsulotlar")])


def savat_korinishi(user_id):
    qatorlar = savat_ol(user_id)
    if not qatorlar:
        return "🛒 Savat bo‘sh.", None
    matn = "🛒 Savatingiz:\n\n"
    tugmalar = []
    jami = 0
    for mid, nomi, narx, soni in qatorlar:
        matn += f"• {nomi}: {soni} × {som(narx)} = {som(narx * soni)}\n"
        jami += narx * soni
        tugmalar.append([tugma(f"➖ {nomi}", f"kamaytir_{mid}")])
    matn += f"\nJami: {som(jami)}"
    tugmalar.append([tugma("✅ Buyurtma berish", "buyurtma")])
    tugmalar.append([tugma("🗑 Savatni tozalash", "tozalash")])
    return matn, inline(tugmalar)


# ---------- MENYU ----------
@dp.message(Command("start"))
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Assalomu alaykum! 📚 Kitoblar do‘koniga xush kelibsiz.",
                         reply_markup=MENYU)


@dp.message(Command("bekor"))
async def bekor(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=MENYU)


@dp.message(F.text == "🛍 Katalog")
async def katalog(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Toifani tanlang:", reply_markup=toifalar_tugmalari())


@dp.message(F.text == "🛒 Savat")
async def savat(message: Message, state: FSMContext):
    await state.clear()
    matn, tugmalar = savat_korinishi(message.from_user.id)
    await message.answer(matn, reply_markup=tugmalar or MENYU)


@dp.message(F.text == "📦 Buyurtmalarim")
async def buyurtmalarim(message: Message, state: FSMContext):
    await state.clear()
    qatorlar = sorov("""SELECT id, vaqt, jami, holat FROM buyurtmalar
        WHERE user_id = ? ORDER BY id DESC LIMIT 5""", (message.from_user.id,))
    if not qatorlar:
        await message.answer("Sizda hali buyurtma yo‘q.", reply_markup=MENYU)
        return
    matn = "📦 Buyurtmalaringiz:\n\n"
    for raqam, vaqt, jami, holat in qatorlar:
        matn += f"№{raqam} | {vaqt} | {som(jami)} | {holat}\n"
    await message.answer(matn, reply_markup=MENYU)


# ---------- KATALOG ----------
@dp.callback_query(F.data == "toifalar")
async def toifalarga(callback: CallbackQuery):
    await callback.message.edit_text("Toifani tanlang:",
                                     reply_markup=toifalar_tugmalari())
    await callback.answer()


@dp.callback_query(F.data.startswith("toifa_"))
async def toifa_tanlandi(callback: CallbackQuery):
    toifa = callback.data.split("_", 1)[1]
    qatorlar = sorov("SELECT id, nomi, narx FROM mahsulotlar WHERE toifa = ?", (toifa,))
    tugmalar = [[tugma(f"{nomi} — {som(narx)}", f"mahsulot_{mid}")]
                for mid, nomi, narx in qatorlar]
    tugmalar.append([tugma("⬅️ Orqaga", "toifalar")])
    await callback.message.edit_text(f"📚 {toifa}:", reply_markup=inline(tugmalar))
    await callback.answer()


@dp.callback_query(F.data.startswith("mahsulot_"))
async def mahsulot_tanlandi(callback: CallbackQuery):
    mid = int(callback.data.split("_")[1])
    nomi, toifa, narx, qoldiq = sorov(
        "SELECT nomi, toifa, narx, qoldiq FROM mahsulotlar WHERE id = ?", (mid,))[0]
    matn = f"📖 {nomi}\nToifa: {toifa}\nNarx: {som(narx)}\nOmborda: {qoldiq} ta"
    tugmalar = []
    if qoldiq > 0:
        tugmalar.append([tugma("➕ Savatga", f"qosh_{mid}")])
    else:
        matn += "\n❌ Sotuvda yo‘q"
    tugmalar.append([tugma("⬅️ Orqaga", f"toifa_{toifa}")])
    await callback.message.edit_text(matn, reply_markup=inline(tugmalar))
    await callback.answer()


# ---------- SAVAT ----------
@dp.callback_query(F.data.startswith("qosh_"))
async def savatga_qosh(callback: CallbackQuery):
    mid = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    qoldiq = sorov("SELECT qoldiq FROM mahsulotlar WHERE id = ?", (mid,))[0][0]
    bor = sorov("SELECT soni FROM savat WHERE user_id = ? AND mahsulot_id = ?",
                (user_id, mid))
    if (bor[0][0] if bor else 0) >= qoldiq:
        await callback.answer("Omborda boshqa yo‘q")
        return
    sorov("""INSERT INTO savat (user_id, mahsulot_id, soni) VALUES (?, ?, 1)
        ON CONFLICT (user_id, mahsulot_id) DO UPDATE SET soni = soni + 1""",
          (user_id, mid))
    await callback.answer("Savatga qo‘shildi ✅")


@dp.callback_query(F.data.startswith("kamaytir_"))
async def kamaytir(callback: CallbackQuery):
    mid = int(callback.data.split("_")[1])
    user_id = callback.from_user.id
    sorov("UPDATE savat SET soni = soni - 1 WHERE user_id = ? AND mahsulot_id = ?",
          (user_id, mid))
    sorov("DELETE FROM savat WHERE user_id = ? AND soni <= 0", (user_id,))
    matn, tugmalar = savat_korinishi(user_id)
    await callback.message.edit_text(matn, reply_markup=tugmalar)
    await callback.answer()


@dp.callback_query(F.data == "tozalash")
async def tozalash(callback: CallbackQuery):
    sorov("DELETE FROM savat WHERE user_id = ?", (callback.from_user.id,))
    await callback.message.edit_text("🗑 Savat tozalandi.")
    await callback.answer()


# ---------- BUYURTMA ----------
@dp.callback_query(F.data == "buyurtma")
async def buyurtma_boshla(callback: CallbackQuery, state: FSMContext):
    if not savat_ol(callback.from_user.id):
        await callback.answer("Savat bo‘sh")
        return
    await state.set_state(Buyurtma.telefon)
    klaviatura = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Raqamni yuborish", request_contact=True)]],
        resize_keyboard=True)
    await callback.message.answer("Telefon raqamingizni yuboring (/bekor):",
                                  reply_markup=klaviatura)
    await callback.answer()


@dp.message(Buyurtma.telefon)
async def telefon_oldi(message: Message, state: FSMContext):
    if message.contact:
        telefon = message.contact.phone_number
    else:
        telefon = (message.text or "").replace(" ", "")
        if not (telefon.lstrip("+").isdigit() and 9 <= len(telefon.lstrip("+")) <= 15):
            await message.answer("Raqam noto‘g‘ri. Masalan: +998900000000")
            return
    await state.update_data(telefon=telefon)
    await state.set_state(Buyurtma.manzil)
    await message.answer("Yetkazib berish manzilini yozing:", reply_markup=MENYU)


@dp.message(Buyurtma.manzil)
async def manzil_oldi(message: Message, state: FSMContext):
    manzil = (message.text or "").strip()
    if len(manzil) < 5:
        await message.answer("Manzil kamida 5 ta belgi bo‘lsin. Qayta yozing:")
        return
    malumot = await state.get_data()
    natija = buyurtma_saqla(message.from_user.id, message.from_user.full_name,
                            malumot["telefon"], manzil)
    await state.clear()
    if natija is None:
        await message.answer("Savat bo‘sh yoki omborda yetarli kitob yo‘q.",
                             reply_markup=MENYU)
        return
    raqam, jami = natija
    await message.answer(f"✅ Buyurtma №{raqam} qabul qilindi! Rahmat!\nJami: {som(jami)}",
                         reply_markup=MENYU)


async def main():
    baza_tayyorla()
    bot = Bot(token=os.getenv("BOT_TOKEN"))
    print("Bot ishga tushdi")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
import asyncio
import os
import uuid
import requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# بيانات البوت والأدمن و One Store API
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9139323450:AAG5P7mtfQ8SZZd4ZrclYaltJxD3D0cM5bg").strip()
ADMIN_ID = int(os.environ.get("ADMIN_ID", "7383417915").strip())
API_TOKEN = os.environ.get("ONE1_API_TOKEN", "6315cd3e0be65d5093b01b8a4f1f482e1266fae0b92f954f").strip()
BASE = os.environ.get("ONE1_BASE_URL", "https://api.one1store.com").strip().rstrip("/")
HEAD = {"api-token": API_TOKEN, "Accept": "application/json"}

# قاموس ترجمة المصطلحات الشائعة إلى العربية
TRANSLATIONS = {
    "PUBG MOBILE": "ببجي موبايل",
    "PUBG": "ببجي",
    "CODE": "كود",
    "UC": "شدات",
    "STEAM": "ستيم",
    "TURKEY": "تركيا",
    "PLAYSTATION": "بلايستيشن",
    "MINECRAFT": "ماين كرافت",
    "ARENA BREAKOUT": "أرينا بريك أوت",
    "REVENGE OF SULTANS": "انتقام السلاطين",
    "AMAZON": "أمازون",
    "SHAHID": "شاهد",
    "VIP": "في آي بي",
    "MONTH": "شهر",
    "YEAR": "سنة",
    "FULL GUARANTEED": "ضمان كامل",
    "BOOSTER": "مسرّع",
    "COINS": "عملات",
    "GOLD": "ذهب",
}

STATUS_AR = {
    "wait": "قيد الانتظار",
    "pending": "قيد المعالجة",
    "processing": "قيد التنفيذ",
    "accept": "مقبول ومنفّذ",
    "completed": "مكتمل",
    "reject": "مرفوض",
    "rejected": "مرفوض",
    "error": "خطأ",
    "failed": "فاشل",
}


def translate_ar(text: str) -> str:
    if not text:
        return ""
    result = str(text)
    # ترتيب الكلمات من الأطول للأقصر لتجنب الاستبدال الجزئي غير الدقيق
    for eng in sorted(TRANSLATIONS.keys(), key=len, reverse=True):
        ar = TRANSLATIONS[eng]
        result = result.replace(eng, f"{ar} ({eng})")
    return result


def format_price(price) -> str:
    if price is None or price == "":
        return "غير محدد"
    try:
        return f"${float(price):.2f}"
    except (ValueError, TypeError):
        return f"${price}"


def translate_status(status: str) -> str:
    if not status:
        return "غير معروف"
    return STATUS_AR.get(str(status).lower(), str(status))


def api_get(path: str, **params):
    r = requests.get(f"{BASE}{path}", headers=HEAD, params=params, timeout=20)
    r.raise_for_status()
    return r.json()


def extract_products_list(raw) -> list:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        for key in ("data", "products", "items"):
            if isinstance(raw.get(key), list):
                return raw[key]
    return []


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        raw = await asyncio.to_thread(api_get, "/client/api/products")
        products = extract_products_list(raw)
    except Exception as e:
        await update.message.reply_text(f"❌ تعذر جلب المنتجات من المتجر: {e}")
        return

    available = {}
    for p in products:
        if isinstance(p, dict) and p.get("available", True) and "id" in p:
            available[int(p["id"])] = p

    ctx.bot_data["products"] = available
    if not available:
        await update.message.reply_text("⚠️ لا توجد منتجات متاحة حالياً.")
        return

    kb = []
    for pid, p in list(available.items())[:30]:
        name_ar = translate_ar(p.get("name", "منتج"))
        cat_ar = translate_ar(p.get("category_name", ""))
        price_fmt = format_price(p.get("price"))
        label = f"{name_ar}"
        if cat_ar:
            label += f" | {cat_ar}"
        label += f" ({price_fmt})"
        kb.append([InlineKeyboardButton(label, callback_data=f"p:{pid}")])

    await update.message.reply_text(
        "🛒 اختر المنتج المطلوب من القائمة:",
        reply_markup=InlineKeyboardMarkup(kb),
    )


async def pick(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    pid = int(q.data.split(":")[1])
    products = ctx.bot_data.get("products", {})
    p = products.get(pid)
    if not p:
        await q.edit_message_text("⚠️ انتهت صلاحية القائمة، أرسل /start من جديد.")
        return

    ctx.user_data["pid"] = pid
    qv = p.get("qty_values")
    if qv is None:
        ctx.user_data["qty"] = 1
        ctx.user_data["step"] = "player"
        await q.edit_message_text("🆔 أرسل ID اللاعب أو الحساب المطلوب الشحن له:")
    else:
        ctx.user_data["step"] = "qty"
        await q.edit_message_text(f"🔢 أرسل الكمية المطلوبة (القيم المسموحة: {qv}):")


def valid_qty(qv, n: int) -> bool:
    if qv is None:
        return n == 1
    if isinstance(qv, list):
        return str(n) in {str(x) for x in qv}
    if isinstance(qv, dict) and "min" in qv and "max" in qv:
        return int(qv["min"]) <= n <= int(qv["max"])
    return False


async def text_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    step = ctx.user_data.get("step")
    msg = (update.message.text or "").strip()

    if step == "qty":
        pid = ctx.user_data.get("pid")
        p = ctx.bot_data.get("products", {}).get(pid)
        if not p:
            ctx.user_data.clear()
            return await update.message.reply_text("⚠️ أرسل /start لبدء طلب جديد.")
        if not msg.isdigit() or not valid_qty(p.get("qty_values"), int(msg)):
            return await update.message.reply_text("⚠️ الكمية غير صالحة، أرسل رقماً صحيحاً ضمن المسموح.")
        ctx.user_data["qty"] = int(msg)
        ctx.user_data["step"] = "player"
        await update.message.reply_text("🆔 أرسل ID اللاعب أو الحساب المطلوب الشحن له:")

    elif step == "player":
        pid = ctx.user_data.get("pid")
        qty = ctx.user_data.get("qty", 1)
        order_uuid = str(uuid.uuid4())
        try:
            res = await asyncio.to_thread(
                api_get,
                f"/client/api/newOrder/{pid}/params",
                qty=qty,
                playerId=msg,
                order_uuid=order_uuid,
            )
        except requests.HTTPError as e:
            ctx.user_data.clear()
            err_body = e.response.text[:300] if e.response is not None else str(e)
            return await update.message.reply_text(f"❌ فشل إرسال الطلب (خطأ اتصال HTTP): {err_body}")
        except Exception as e:
            ctx.user_data.clear()
            return await update.message.reply_text(f"❌ فشل إرسال الطلب: {e}")

        if not isinstance(res, dict):
            ctx.user_data.clear()
            return await update.message.reply_text(f"❌ رد غير متوقع من الموقع: {res}")

        data = res.get("data", {}) if isinstance(res.get("data"), dict) else {}
        oid = data.get("order_id") or res.get("order_id")
        raw_status = data.get("status") or res.get("status") or "unknown"
        status_label = translate_status(raw_status)

        if res.get("success") is False or str(raw_status).lower() in ("error", "failed", "reject", "rejected"):
            msg_err = res.get("message") or data.get("message") or str(res)[:300]
            ctx.user_data.clear()
            return await update.message.reply_text(f"❌ تعذر تنفيذ الطلب: {msg_err}")

        await update.message.reply_text(f"✅ تم إرسال الطلب بنجاح.\n📌 الحالة الحالية: {status_label}")
        if oid and str(raw_status).lower() in ("wait", "pending", "processing"):
            asyncio.create_task(track(ctx.bot, update.effective_chat.id, oid))
        ctx.user_data.clear()


async def track(bot, chat_id: int, order_id):
    for _ in range(60):
        await asyncio.sleep(30)
        try:
            res = await asyncio.to_thread(api_get, "/client/api/check", orders=f"[{order_id}]")
            status = str(res["data"][0]["status"]).lower()
        except Exception:
            continue
        if status in ("accept", "completed"):
            return await bot.send_message(chat_id, f"✅ تم تنفيذ طلبك رقم ({order_id}) بنجاح.")
        if status in ("reject", "rejected", "failed"):
            return await bot.send_message(chat_id, f"❌ تم رفض طلبك رقم ({order_id}).")


async def balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        p = await asyncio.to_thread(api_get, "/client/api/profile")
        bal = p.get("balance", p.get("data", {}).get("balance", "غير متوفر"))
        await update.message.reply_text(f"💰 رصيد حسابك في الموقع: {bal}")
    except Exception as e:
        await update.message.reply_text(f"❌ تعذر جلب الرصيد: {e}")


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("balance", balance))
    app.add_handler(CallbackQueryHandler(pick, pattern=r"^p:\d+$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()

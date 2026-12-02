import os, uuid, asyncio, requests
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler,
                          MessageHandler, ContextTypes, filters)

# ===== الإعدادات (بتنقرأ من متغيرات البيئة) =====
BOT_TOKEN = os.environ["BOT_TOKEN"]            # توكن بوت تلجرام
API_TOKEN = os.environ["ONE1_API_TOKEN"]       # توكن موقع الشحن
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))  # رقم حسابك بتلجرام
BASE = "https://api.one1store.com"             # عدّله إذا الـ Base URL مختلف
HEAD = {"api-token": API_TOKEN}


def api_get(path, **params):
    """طلب GET عام للموقع"""
    r = requests.get(BASE + path, headers=HEAD, params=params, timeout=20)
    r.raise_for_status()
    return r.json()


# ===== /start: عرض المنتجات =====
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        products = await asyncio.to_thread(api_get, "/client/api/products")
    except Exception:
        return await update.message.reply_text("❌ تعذر جلب المنتجات، جرب لاحقاً.")

    ctx.bot_data["products"] = {p["id"]: p for p in products if p.get("available")}
    kb = [
        [InlineKeyboardButton(
            f'{p["name"]} - {p.get("category_name", "")} (${p["price"]})',
            callback_data=f'p:{p["id"]}')]
        for p in list(ctx.bot_data["products"].values())[:30]
    ]
    await update.message.reply_text(
        "👋 أهلاً فيك! اختار المنتج اللي بدك تشحنه:",
        reply_markup=InlineKeyboardMarkup(kb),
    )


# ===== اختيار المنتج =====
async def pick(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    pid = int(q.data.split(":")[1])
    p = ctx.bot_data["products"][pid]
    ctx.user_data["pid"] = pid

    qv = p.get("qty_values")
    if qv is None:
        ctx.user_data["qty"] = 1
        ctx.user_data["step"] = "player"
        await q.edit_message_text("✍️ ابعت الـ ID تبع حسابك بالعبة:")
    else:
        ctx.user_data["step"] = "qty"
        await q.edit_message_text(f"🔢 ابعت الكمية المطلوبة (المسموح: {qv}):")


def valid_qty(qv, n):
    """التحقق من الكمية حسب قواعد الموقع"""
    if qv is None:
        return n == 1
    if isinstance(qv, list):
        return str(n) in map(str, qv)
    if isinstance(qv, dict):
        return int(qv["min"]) <= n <= int(qv["max"])
    return False


# ===== استقبال النصوص (الكمية ثم ID اللاعب) =====
async def text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    step = ctx.user_data.get("step")
    msg = update.message.text.strip()

    if step == "qty":
        p = ctx.bot_data["products"][ctx.user_data["pid"]]
        if not msg.isdigit() or not valid_qty(p.get("qty_values"), int(msg)):
            return await update.message.reply_text("⚠️ كمية غير صالحة، جرب مرة تانية.")
        ctx.user_data["qty"] = int(msg)
        ctx.user_data["step"] = "player"
        await update.message.reply_text("✍️ ابعت الـ ID تبع حسابك بالعبة:")

    elif step == "player":
        order_uuid = str(uuid.uuid4())  # معرّف جديد لكل محاولة
        try:
            res = await asyncio.to_thread(
                api_get,
                f'/client/api/newOrder/{ctx.user_data["pid"]}/params',
                qty=ctx.user_data["qty"], playerId=msg, order_uuid=order_uuid,
            )
        except Exception:
            ctx.user_data.clear()
            return await update.message.reply_text("❌ فشل إرسال الطلب.")

        data = res.get("data", {})
        oid = data.get("order_id")
        status = data.get("status")
        await update.message.reply_text(f"✅ تم استلام طلبك. الحالة: {status}")

        if oid and status == "wait":
            asyncio.create_task(track(ctx.bot, update.effective_chat.id, oid))
        elif status == "accept":
            await update.message.reply_text("🎉 تم تنفيذ طلبك.")
        ctx.user_data.clear()


# ===== متابعة حالة الطلب =====
async def track(bot, chat_id, order_id):
    for _ in range(60):  # حتى حوالي 30 دقيقة
        await asyncio.sleep(30)
        try:
            res = await asyncio.to_thread(
                api_get, "/client/api/check", orders=f"[{order_id}]")
            status = res["data"][0]["status"]
        except Exception:
            continue
        if status == "accept":
            return await bot.send_message(chat_id, "✅ تم تنفيذ طلبك بنجاح.")
        if status == "reject":
            return await bot.send_message(chat_id, "❌ تم رفض طلبك.")


# ===== /balance: للأدمن فقط =====
async def balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    p = await asyncio.to_thread(api_get, "/client/api/profile")
    await update.message.reply_text(f'💰 رصيد الموقع: {p["balance"]}')


# ===== تشغيل البوت =====
app = Application.builder().token(BOT_TOKEN).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("balance", balance))
app.add_handler(CallbackQueryHandler(pick, pattern="^p:"))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text))
app.run_polling()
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

# توكن بوت تيليجرام ومعرف الأدمن
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9139323450:AAG5P7mtfQ8SZZd4ZrclYaltJxD3D0cM5bg")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "7383417915"))

# بيانات One Store API وإعدادات Render
API_TOKEN = os.environ.get("ONE1_API_TOKEN", "6315cd3e0be65d5093b01b8a4f1f482e1266fae0b92f954f")
BASE = os.environ.get("ONE1_BASE_URL", "https://api.one1store.com").rstrip("/")
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "https://texas4win-1.onrender.com").rstrip("/")
PORT = int(os.environ.get("PORT", "10000"))
HEAD = {"api-token": API_TOKEN, "Accept": "application/json"}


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
        await update.message.reply_text(f"❌ تعذر جلب المنتجات: {e}")
        return

    available = {}
    for p in products:
        if isinstance(p, dict) and p.get("available", True) and "id" in p:
            available[int(p["id"])] = p

    ctx.bot_data["products"] = available
    if not available:
        await update.message.reply_text("⚠️ لا توجد منتجات متاحة حالياً.")
        return

    kb = [
        [
            InlineKeyboardButton(
                f'{p.get("name", "منتج")} - {p.get("category_name", "")} (${p.get("price", "")})',
                callback_data=f"p:{pid}",
            )
        ]
        for pid, p in list(available.items())[:30]
    ]
    await update.message.reply_text("اختار المنتج:", reply_markup=InlineKeyboardMarkup(kb))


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
        await q.edit_message_text("ابعت ID اللاعب:")
    else:
        ctx.user_data["step"] = "qty"
        await q.edit_message_text(f"ابعت الكمية المطلوبة (المسموح: {qv}):")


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
            return await update.message.reply_text("كمية غير صالحة، جرب مرة تانية.")
        ctx.user_data["qty"] = int(msg)
        ctx.user_data["step"] = "player"
        await update.message.reply_text("ابعت ID اللاعب:")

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
        except Exception:
            ctx.user_data.clear()
            return await update.message.reply_text("❌ فشل إرسال الطلب.")

        data = res.get("data", {}) if isinstance(res, dict) else {}
        oid = data.get("order_id")
        status = data.get("status", "غير معروف")
        await update.message.reply_text(f"✅ تم الطلب. الحالة: {status}")
        if oid and status == "wait":
            asyncio.create_task(track(ctx.bot, update.effective_chat.id, oid))
        ctx.user_data.clear()


async def track(bot, chat_id: int, order_id):
    for _ in range(60):
        await asyncio.sleep(30)
        try:
            res = await asyncio.to_thread(api_get, "/client/api/check", orders=f"[{order_id}]")
            status = res["data"][0]["status"]
        except Exception:
            continue
        if status == "accept":
            return await bot.send_message(chat_id, "✅ تم تنفيذ طلبك.")
        if status == "reject":
            return await bot.send_message(chat_id, "❌ تم رفض الطلب.")


async def balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        p = await asyncio.to_thread(api_get, "/client/api/profile")
        bal = p.get("balance", p.get("data", {}).get("balance", "غير متوفر"))
        await update.message.reply_text(f"رصيد الموقع: {bal}")
    except Exception as e:
        await update.message.reply_text(f"❌ تعذر جلب الرصيد: {e}")


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("balance", balance))
    app.add_handler(CallbackQueryHandler(pick, pattern=r"^p:\d+$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))

    url_path = BOT_TOKEN
    full_webhook_url = f"{WEBHOOK_URL}/{url_path}"

    app.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=url_path,
        webhook_url=full_webhook_url,
    )


if __name__ == "__main__":
    main()

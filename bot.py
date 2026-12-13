from telegram.ext import Application, CommandHandler, CallbackQueryHandler
from core import BOT_TOKEN, AUTO_MIN
from server import post_init
from handlers import start, signal_cmd, positions, bal_cmd, reset, buttons
from panel import panel_cmd, auto_cmd, auto_cycle, monitor


def main():
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("signal", signal_cmd))
    app.add_handler(CommandHandler("pozitsiya", positions))
    app.add_handler(CommandHandler("balans", bal_cmd))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("avto", auto_cmd))
    app.add_handler(CommandHandler("panel", panel_cmd))
    app.add_handler(CallbackQueryHandler(buttons))
    app.job_queue.run_repeating(monitor, interval=30, first=15)
    app.job_queue.run_repeating(auto_cycle, interval=AUTO_MIN * 60, first=20)
    app.run_polling()


if __name__ == "__main__":
    main()
  

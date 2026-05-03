import os
import asyncio
import logging
import re
import time
import subprocess
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import ApplicationBuilder, MessageHandler, filters, ContextTypes

from brain import ai_call, process, SYSTEM_PROMPT, get_context, is_coding_task, coding_ai_call

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.ERROR)

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USER_ID = os.getenv("ALLOWED_TELEGRAM_USER_ID", "")

telegram_chat_history = [{"role": "system", "content": SYSTEM_PROMPT}]

def ask_assistant_sync(prompt: str) -> str:
    """
    Synchronous wrapper for the assistant pipeline.
    This calls your existing assistant function from brain.py.
    """
    global telegram_chat_history
    
    ctx = get_context(include_clipboard=False)
    if ctx and len(ctx) > 15000:
        ctx = ctx[:15000] + "\n...(context truncated for rate limits)..."
        
    msg_content = f"{prompt}\n\n[Context]\n{ctx}" if ctx else prompt
    msg_content += "\n\n[SYSTEM: You are chatting via Telegram. If the user asks you to send or upload a file, IMMEDIATELY output [SEND_FILE: filename.ext] anywhere in your response to upload it to them. DO NOT use the Terminal or Python tools to search for the file first. Just output the marker with the file's name. \n\nIf the user asks 'what files are in X folder', write a ```python block using os.listdir(os.path.expanduser('~/<folder>')) to list files so you can reliably see all files present, and then list ALL of them back to the user.]"
        
    telegram_chat_history.append({"role": "user", "content": msg_content})
    
    # Strongly enforce moving window history (System + last 4 exchanges) to stop 413 rate limits
    if len(telegram_chat_history) > 9:
        telegram_chat_history = [telegram_chat_history[0]] + telegram_chat_history[-8:]
    
    max_retries = 3
    for attempt in range(max_retries):
        try:
            use_coding = is_coding_task(prompt)
            reply = ""
            
            if use_coding:
                stream = coding_ai_call(telegram_chat_history)
                for chunk in stream:
                    if getattr(chunk, "choices", None) and chunk.choices[0].delta.content:
                        reply += chunk.choices[0].delta.content
            else:
                resp = ai_call(telegram_chat_history, max_tokens=4000)
                reply = resp.choices[0].message.content or ""
                
            telegram_chat_history.append({"role": "assistant", "content": reply})
            
            final_text, _ = process(reply, telegram_chat_history, silent=True)
            
            raw_files = re.findall(r"\[SEND_FILE:\s*(.*?)\]", reply + "\n" + final_text)
            
            seen = set()
            files_to_send = []
            for f in raw_files:
                if f not in seen:
                    seen.add(f)
                    files_to_send.append(f)
                    
            clean_text = re.sub(r"\[SEND_FILE:\s*.*?\]", "", final_text).strip()
            
            return clean_text, files_to_send
            
        except Exception as e:
            error_str = str(e)
            if "429" in error_str and attempt < max_retries - 1:
                logging.warning(f"Rate limited (429). Retrying in {2 * (attempt + 1)} seconds...")
                time.sleep(2 * (attempt + 1))
                continue
            return f"Error connecting to assistant: {error_str}", []


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handles incoming Telegram messages securely and asynchronously.
    """
    if not update.message or not update.message.text:
        return

    user_id = str(update.effective_user.id)
    if ALLOWED_USER_ID and ALLOWED_USER_ID != "YOUR_TELEGRAM_USER_ID_HERE" and user_id != ALLOWED_USER_ID:
        logging.warning(f"Unauthorized access attempt from user ID: {user_id}")
        await update.message.reply_text("Unauthorized user.")
        return

    user_message = update.message.text

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action='typing')

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    response, files_to_send = await loop.run_in_executor(None, ask_assistant_sync, user_message)

    if response:
        if len(response) > 4000:
            for i in range(0, len(response), 4000):
                await update.message.reply_text(response[i:i+4000])
        else:
            await update.message.reply_text(response)

    for file_path in files_to_send:
        clean_path = file_path.replace('\u202f', ' ').replace('\xa0', ' ').strip()
        abs_path = os.path.expanduser(clean_path)
        
        if not os.path.exists(abs_path):
            filename = os.path.basename(abs_path)
            try:
                search_result = subprocess.run(["mdfind", "-name", filename], capture_output=True, text=True)
                lines = [p.strip() for p in search_result.stdout.splitlines() if p.strip()]
                home_dir = os.path.expanduser("~")
                home_matches = [p for p in lines if p.startswith(home_dir)]
                if home_matches:
                    abs_path = home_matches[0]
                elif lines:
                    abs_path = lines[0]
            except Exception as e:
                logging.error(f"Spotlight search failed: {e}")

        if os.path.exists(abs_path):
            try:
                await update.message.reply_document(
                    document=open(abs_path, 'rb'), 
                    read_timeout=100, 
                    write_timeout=100,
                    connect_timeout=100
                )
            except Exception as e:
                await update.message.reply_text(f"Failed to send file {os.path.basename(abs_path)}: {e}")
        else:
            await update.message.reply_text(f"Could not find file to send: {clean_path}")


def _build_app():
    """Build and configure the Telegram bot application."""
    app = ApplicationBuilder().token(TOKEN).read_timeout(100).write_timeout(100).connect_timeout(100).pool_timeout(100).build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    return app


def start_telegram_bot():
    """Start the Telegram bot (blocking). Safe to call from a background thread.
    Returns silently if TOKEN is not configured."""
    if not TOKEN:
        return

    if not ALLOWED_USER_ID or ALLOWED_USER_ID == "YOUR_TELEGRAM_USER_ID_HERE":
        logging.warning("ALLOWED_TELEGRAM_USER_ID not set — anyone can message the bot!")

    logging.info("Telegram bridge running!")

    async def _run():
        app = _build_app()
        await app.initialize()
        await app.updater.start_polling()
        await app.start()
        stop_event = asyncio.Event()
        await stop_event.wait()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(_run())


def main():
    if not TOKEN:
        print("Error: TELEGRAM_BOT_TOKEN not found in environment (.env).")
        return

    if not ALLOWED_USER_ID or ALLOWED_USER_ID == "YOUR_TELEGRAM_USER_ID_HERE":
        print("\nWARNING: ALLOWED_TELEGRAM_USER_ID is not set securely in .env.")
        print("For security, please set it to your Telegram user ID so strangers can't control your desktop.")
        print("You can find your ID by sending a message and looking at the terminal logs.")
        print("-" * 60)

    print("\nStarting Telegram Bridge for AI Assistant...")
    print("Bot is listening! You can now control your assistant from Telegram.\n")

    app = _build_app()
    app.run_polling()


if __name__ == "__main__":
    main()
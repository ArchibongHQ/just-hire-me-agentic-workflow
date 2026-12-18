# Telegram alerts setup

Submission alerts can go to a Telegram bot you own, instead of agent
chat or a webhook. Agent chat stays the default. One alert per
submission, exact text, never batched. Quiet hours and suppression
rules work the same on every channel.

## Steps

1. Open Telegram and search for BotFather. Open the verified account
   with the blue tick, username @BotFather.
2. Send /newbot. Give a display name, for example Just Hire Me
   Alerts.
3. Give a username ending in bot, for example
   justhireme_alerts_bot. It must be unique. BotFather replies with
   a token.
4. Do not paste the token in chat, in Settings, or in any file you
   share. Store it through the secure vault step your agent offers,
   or in the locked jaw.env file as JAW_TELEGRAM_BOT_TOKEN. The host
   injects it at send time. That is the only place it is stored.
5. Choose Telegram as the alert channel in Settings, then link. On
   the board, press Link Telegram. From the command line, run
   `python3 tools/notifications.py telegram-link`.
6. Open your new bot in Telegram and send the exact message shown,
   in the form /start followed by the one-time code.
7. Press Find my chat on the board, or run
   `python3 tools/notifications.py telegram-find-chat`. Only the
   chat that sent your code can link, so nobody else can attach
   your bot to their chat.
8. Press Send test message, or run
   `python3 tools/notifications.py telegram-test`. It should arrive
   in the bot chat within a few seconds.
9. To stop alerts, press Unlink in Settings, or run
   `python3 tools/notifications.py telegram-unlink`. Sends stop at
   once. To kill the token itself, send /revoke to BotFather and
   pick the bot.

## How it behaves

- The token is read from secure storage at send time and never
  saved in the database, link state, logs, or error messages.
  Errors are scrubbed of anything token-shaped before they show.
- Link state holds only the chat id, bot username, and link time,
  in telegram-link.json beside the database, locked to your user.
- Sends are spaced at least 1.1 seconds apart per chat. If Telegram
  answers 429, the sender waits the retry_after time it names, up
  to three retries, then reports the failure and leaves the alert
  pending for the normal retry path.
- Long messages split at Telegram's 4096 character limit.
- If Telegram is chosen but not linked, alerts stay pending and
  Settings shows the unlinked warning. Nothing falls back to
  another channel silently.
- A 401 means the token is dead: revoke in BotFather, store a
  fresh token, link again. A 403 means the bot was blocked or
  never started: open the bot chat, send /start, link again.

Drain due alerts from the command line with
`python3 tools/notifications.py send-telegram`. Each alert is
marked sent only after Telegram accepts it.

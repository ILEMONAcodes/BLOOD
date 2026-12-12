import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mi.bot.wallet_views import monitored_wallets, top_wallets
from mi.core.config import Settings
from mi.db.breaker import breaker_state, kill_buys
from mi.db.models import TelegramCommand
from mi.providers.telegram import (
    BotIdentity,
    TelegramClient,
    TelegramError,
    Update,
    telegram_id,
)

_LOG = logging.getLogger(__name__)
_HELP = (
    "/start — welcome\n/help — commands\n/status — bot and buy breaker status\n/kill — stop new buys"
    "\n/wallets — monitored wallets\n/topwallets — latest wallet research scores"
)
_COMMANDS = frozenset(("/start", "/help", "/status", "/kill", "/wallets", "/topwallets"))


@dataclass(frozen=True, slots=True)
class Command:
    name: str
    user_id: int
    chat_id: int


def allowed_command(update: Update, identity: BotIdentity, allowlist: frozenset[int]) -> Command | None:
    message = update.message
    if not isinstance(message, dict) or "forward_origin" in message or "sender_chat" in message:
        return None
    sender, chat, text = message.get("from"), message.get("chat"), message.get("text")
    if not isinstance(sender, dict) or not isinstance(chat, dict) or not isinstance(text, str):
        return None
    user_id, chat_id = sender.get("id"), chat.get("id")
    if (
        chat.get("type") != "private" or sender.get("is_bot") is not False
        or not telegram_id(user_id) or user_id not in allowlist
        or not telegram_id(chat_id) or chat_id != user_id
    ):
        return None
    token, *arguments = text.split(maxsplit=1) if text.strip() else ("",)
    name, separator, recipient = token.partition("@")
    if (separator and recipient.casefold() != identity.username.casefold()) or name not in _COMMANDS:
        return None
    if arguments and name != "/start":
        return None
    return Command(name, user_id, chat_id)


async def handle_update(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    identity: BotIdentity,
    update: Update,
) -> tuple[int, str] | None:
    command = allowed_command(update, identity, settings.telegram_allowed_user_ids)
    if command is None:
        return None

    async with sessions.begin() as session:
        receipt = (
            insert(TelegramCommand)
            .values(bot_id=identity.id, update_id=update.id, user_id=command.user_id, command=command.name)
            .on_conflict_do_nothing(index_elements=[TelegramCommand.bot_id, TelegramCommand.update_id])
            .returning(TelegramCommand.update_id)
        )
        if (await session.execute(receipt)).scalar_one_or_none() is None:
            return None

        match command.name:
            case "/status":
                state = await breaker_state(session)
                message = f"Telegram bot responding. PostgreSQL reachable. Buy breaker {state}."
            case "/kill":
                state = await kill_buys(session, user_id=command.user_id)
                message = f"Buy breaker {state}. New buys blocked."
            case "/wallets":
                message = await monitored_wallets(session, settings.wallet_monitor_addresses)
            case "/topwallets":
                message = await top_wallets(session)
            case "/start":
                message = f"Meme Intelligence\n{_HELP}"
            case _:
                message = _HELP

    _LOG.info("Handled Telegram command %s for user %d (update %d)", command.name, command.user_id, update.id)
    return command.chat_id, f"{settings.trading_mode.upper()}\n{message}"


async def poll(
    telegram: TelegramClient,
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    identity = await telegram.identity()
    offset = None
    while True:
        try:
            updates = await telegram.updates(offset)
        except TelegramError as error:
            if error.retry_after is None:
                raise
            _LOG.warning("%s. Retrying in %d seconds", error, error.retry_after)
            await asyncio.sleep(error.retry_after)
            continue

        if not updates:
            # The preceding request acknowledged the batch. A future ID can restart
            # at a random value after a week without updates.
            offset = None
            continue

        for update in updates:
            reply = await handle_update(sessions, settings, identity, update)
            if reply is not None:
                try:
                    await telegram.reply(*reply)
                except TelegramError as error:
                    _LOG.warning("Telegram reply for update %d failed. %s", update.id, error)
            offset = update.id + 1

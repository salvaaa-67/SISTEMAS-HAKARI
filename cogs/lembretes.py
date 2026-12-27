from __future__ import annotations

import re
import unicodedata
from datetime import datetime, time, timedelta, timezone

import asyncpg
import discord
from discord import app_commands
from discord.ext import commands, tasks

from .database import (
    DatabaseUnavailable,
    Pool,
    create_pool,
    respond_database_unavailable,
)


BRASILIA_TIMEZONE = timezone(timedelta(hours=-3), "America/Sao_Paulo")
MONTHS = {
    "janeiro": 1,
    "fevereiro": 2,
    "marco": 3,
    "abril": 4,
    "maio": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "setembro": 9,
    "outubro": 10,
    "novembro": 11,
    "dezembro": 12,
}


def _normalize_phrase(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return "".join(
        character
        for character in normalized
        if not unicodedata.combining(character)
    ).strip()


def _parse_time(value: str) -> time:
    phrase = _normalize_phrase(value)
    phrase = re.sub(r"^as\s+", "", phrase)
    period = None
    period_match = re.search(r"\s+(?:da|de)\s+(manha|tarde|noite)$", phrase)
    if period_match:
        period = period_match.group(1)
        phrase = phrase[: period_match.start()].strip()

    hour: int
    minute = 0
    second = 0
    match = re.fullmatch(
        r"(\d{1,2})h(?:(\d{1,2})(?:min)?(?:(\d{1,2})s)?)?",
        phrase,
    )
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        second = int(match.group(3) or 0)
    else:
        match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", phrase)
        if match:
            hour = int(match.group(1))
            minute = int(match.group(2))
            second = int(match.group(3) or 0)
        else:
            match = re.fullmatch(
                r"(\d{1,2})\s+horas?(?:\s+e\s+meia)?",
                phrase,
            )
            if not match:
                raise ValueError(
                    "Não consegui interpretar o horário. Use, por exemplo, "
                    "`15h30min`, `15:30:00` ou `3 horas e meia da tarde`."
                )
            hour = int(match.group(1))
            if "e meia" in phrase:
                minute = 30

    if period:
        if not 1 <= hour <= 12:
            raise ValueError("Com manhã, tarde ou noite, use um horário de 1 a 12.")
        if period == "manha":
            hour = 0 if hour == 12 else hour
        elif period == "tarde":
            hour = 12 if hour == 12 else hour + 12
        else:
            hour = 0 if hour == 12 else hour + 12

    try:
        return time(hour, minute, second)
    except ValueError as error:
        raise ValueError("O horário informado não é válido.") from error


def parse_reminder_datetime(
    value: str, *, now: datetime | None = None
) -> tuple[datetime, bool]:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError("Informe uma data e horário válidos.")

    current = now or datetime.now(BRASILIA_TIMEZONE)
    if current.tzinfo is None:
        current = current.replace(tzinfo=BRASILIA_TIMEZONE)
    else:
        current = current.astimezone(BRASILIA_TIMEZONE)

    phrase = _normalize_phrase(value)
    relative_match = re.fullmatch(r"daqui a (\d+) dias?", phrase)
    if relative_match:
        days = int(relative_match.group(1))
        target_date = current.date() + timedelta(days=days)
        target = datetime.combine(
            target_date, time.min, tzinfo=BRASILIA_TIMEZONE
        )
        time_specified = False
    else:
        date_match = re.fullmatch(
            r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s*,?\s+(.+)",
            phrase,
        )
        if date_match:
            day = int(date_match.group(1))
            month = int(date_match.group(2))
            year = int(date_match.group(3) or current.year)
            time_text = date_match.group(4)
        else:
            date_match = re.fullmatch(
                r"(\d{1,2})\s+de\s+([a-z]+)(?:\s+de\s+(\d{4}))?"
                r"\s*,?\s+(.+)",
                phrase,
            )
            if not date_match:
                raise ValueError(
                    "Não consegui interpretar a data. Exemplos: `20/12 15h30min`, "
                    "`20/12/2026 15:30:00`, `20 de dezembro, 3 horas e meia "
                    "da tarde` ou `daqui a 14 dias`."
                )
            day = int(date_match.group(1))
            month_name = date_match.group(2)
            month = MONTHS.get(month_name, 0)
            year = int(date_match.group(3) or current.year)
            time_text = date_match.group(4)

        parsed_time = _parse_time(time_text)
        try:
            target = datetime(
                year,
                month,
                day,
                parsed_time.hour,
                parsed_time.minute,
                parsed_time.second,
                tzinfo=BRASILIA_TIMEZONE,
            )
        except ValueError as error:
            raise ValueError("A data informada não é válida.") from error
        time_specified = True

    if target <= current:
        raise ValueError("A data e o horário precisam estar no futuro.")
    return target, time_specified


class Reminders(commands.Cog):
    definir = app_commands.Group(
        name="definir",
        description="Configure lembretes pessoais",
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.pool: Pool | None = None

    async def cog_load(self) -> None:
        self.pool = await create_pool()
        try:
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS hakari_reminders (
                    id BIGSERIAL PRIMARY KEY,
                    user_id BIGINT NOT NULL,
                    guild_id BIGINT,
                    channel_id BIGINT NOT NULL,
                    reminder TEXT NOT NULL,
                    remind_at TIMESTAMPTZ NOT NULL,
                    time_specified BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            await self.pool.execute(
                """
                CREATE INDEX IF NOT EXISTS hakari_reminders_due_idx
                ON hakari_reminders (remind_at)
                """
            )
        except DatabaseUnavailable:
            print("[LEMBRETES] PostgreSQL indisponível durante a inicialização.", flush=True)
        self.dispatch_due_reminders.start()

    async def cog_unload(self) -> None:
        if self.dispatch_due_reminders.is_running():
            self.dispatch_due_reminders.cancel()

    @definir.command(
        name="lembrete",
        description="Define um lembrete para uma data e horário",
    )
    @app_commands.describe(
        nome="Texto do lembrete",
        data_hora=(
            "Ex.: 20/12 15h30min, 20/12/2026 15:30:00 ou daqui a 14 dias"
        ),
    )
    async def define_reminder(
        self,
        interaction: discord.Interaction,
        nome: str,
        data_hora: str,
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)

        reminder = nome.strip()
        if not reminder or len(reminder) > 1000:
            return await interaction.followup.send(
                "O nome do lembrete precisa ter de 1 a 1.000 caracteres.",
                ephemeral=True,
            )
        channel_id = interaction.channel_id
        if channel_id is None:
            return await interaction.followup.send(
                "Não consegui identificar o chat onde o lembrete foi definido.",
                ephemeral=True,
            )
        try:
            remind_at, time_specified = parse_reminder_datetime(data_hora)
        except ValueError as error:
            return await interaction.followup.send(str(error), ephemeral=True)
        if self.pool is None:
            return await interaction.followup.send(
                "O serviço de lembretes ainda não está disponível.",
                ephemeral=True,
            )

        try:
            await self.pool.execute(
                """
                INSERT INTO hakari_reminders (
                    user_id, guild_id, channel_id, reminder,
                    remind_at, time_specified
                )
                VALUES ($1, $2, $3, $4, $5, $6)
                """,
                interaction.user.id,
                interaction.guild_id,
                channel_id,
                reminder,
                remind_at,
                time_specified,
            )
        except (
            DatabaseUnavailable,
            asyncpg.PostgresError,
            asyncpg.InterfaceError,
            OSError,
            TimeoutError,
        ) as error:
            print(
                f"Não foi possível salvar lembrete "
                f"(user={interaction.user.id}): {type(error).__name__}: {error}",
                flush=True,
            )
            if isinstance(error, DatabaseUnavailable):
                return await respond_database_unavailable(interaction)
            return await interaction.followup.send(
                "Não consegui salvar o lembrete. Tente novamente.",
                ephemeral=True,
            )

        await interaction.followup.send(
            f"Lembrete salvo para <t:{int(remind_at.timestamp())}:F> "
            f"(horário de Brasília, UTC-03:00).",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @tasks.loop(seconds=30)
    async def dispatch_due_reminders(self) -> None:
        if self.pool is None:
            return
        try:
            reminders = await self.pool.fetch(
                """
                SELECT id, user_id, channel_id, reminder, remind_at,
                       time_specified
                FROM hakari_reminders
                WHERE remind_at <= $1
                ORDER BY remind_at
                LIMIT 100
                """,
                datetime.now(timezone.utc),
            )
        except (
            DatabaseUnavailable,
            asyncpg.PostgresError,
            asyncpg.InterfaceError,
            OSError,
            TimeoutError,
        ) as error:
            print(
                f"Não foi possível consultar lembretes vencidos: "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            return

        for reminder in reminders:
            if not await self._send_reminder(reminder):
                continue
            try:
                await self.pool.execute(
                    "DELETE FROM hakari_reminders WHERE id = $1",
                    reminder["id"],
                )
            except (
                DatabaseUnavailable,
                asyncpg.PostgresError,
                asyncpg.InterfaceError,
                OSError,
                TimeoutError,
            ) as error:
                print(
                    f"O lembrete {reminder['id']} foi enviado, mas não foi "
                    f"possível apagá-lo do banco: {type(error).__name__}: {error}",
                    flush=True,
                )

    @dispatch_due_reminders.before_loop
    async def before_dispatch_due_reminders(self) -> None:
        await self.bot.wait_until_ready()

    async def _send_reminder(self, reminder: asyncpg.Record) -> bool:
        user = self.bot.get_user(int(reminder["user_id"]))
        if user is None:
            try:
                user = await self.bot.fetch_user(int(reminder["user_id"]))
            except discord.HTTPException:
                user = None

        message = f"⏰ Lembrete: {reminder['reminder']}"
        if not reminder["time_specified"]:
            message += "\nHorário não especificado; enviado à meia-noite."

        if user is not None:
            try:
                await user.send(
                    message,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return True
            except discord.HTTPException:
                pass

        channel = self.bot.get_channel(int(reminder["channel_id"]))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(
                    int(reminder["channel_id"])
                )
            except discord.HTTPException as error:
                print(
                    f"Não foi possível entregar lembrete "
                    f"{reminder['id']} por DM nem localizar o chat de origem: "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )
                return False

        if not isinstance(channel, discord.abc.Messageable):
            print(
                f"Não foi possível entregar lembrete {reminder['id']}: "
                "o chat de origem não aceita mensagens.",
                flush=True,
            )
            return False

        try:
            await channel.send(
                f"<@{reminder['user_id']}> {message}",
                allowed_mentions=discord.AllowedMentions(
                    users=[discord.Object(id=int(reminder["user_id"]))]
                ),
            )
        except discord.HTTPException as error:
            print(
                f"Não foi possível entregar lembrete {reminder['id']} "
                f"no chat de origem: {type(error).__name__}: {error}",
                flush=True,
            )
            return False
        return True


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Reminders(bot))

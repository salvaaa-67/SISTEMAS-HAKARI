import datetime
import logging

import discord
from discord.ext import commands

from .components_v2 import components_v2

log = logging.getLogger(__name__)


class Armadilha(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def update_trap_notice(
        self,
        guild: discord.Guild | None,
        channel_id: int | None,
        previous_channel_id: int | str | None,
    ) -> bool:
        if guild is None:
            log.error("Não foi possível publicar o aviso da armadilha sem servidor.")
            return False
        menu = self.bot.get_cog("Menu")
        if menu is None:
            log.error("Não foi possível publicar o aviso: cog Menu indisponível.")
            return False

        old_channel_id = (
            int(previous_channel_id)
            if previous_channel_id and str(previous_channel_id).isdigit()
            else None
        )
        old_message_id = menu.get_value(guild.id, "trap_notice_message_id")
        if old_message_id and not str(old_message_id).isdigit():
            log.error(
                "ID do aviso da armadilha inválido (guild=%s, message=%r).",
                guild.id,
                old_message_id,
            )
            old_message_id = None
        if channel_id is None:
            await self._remove_trap_notice(guild, old_channel_id, old_message_id)
            await menu.set_value(guild.id, "trap_notice_message_id", None)
            return True

        channel = guild.get_channel(int(channel_id))
        if not isinstance(channel, discord.TextChannel):
            log.error(
                "Canal da armadilha inválido (guild=%s, channel=%s).",
                guild.id,
                channel_id,
            )
            return False

        embed = discord.Embed(
            title="# NÃOOOOOOOOOOOOOOOOOOOOO ENVIE MENSAGENS NESTE CANAL.",
            description=(
                "- Este é um canal de armadilha para spammers ou raiders. Qualquer membro que enviar uma "
                "mensagem será **punido imediatamente**.\n"
                "-# Configurado pela administração do servidor, a punição pode variar entre **Expulsão**, **Castigo** e **Ban**"
            ),
            color=discord.Color.red(),
        )
        message = None
        if old_channel_id == channel.id and old_message_id:
            try:
                message = await channel.fetch_message(int(old_message_id))
                await message.edit(
                    embeds=[],
                    view=components_v2(embed),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.NotFound:
                message = None
            except (discord.Forbidden, discord.HTTPException):
                log.exception(
                    "Não foi possível atualizar o aviso da armadilha "
                    "(guild=%s, channel=%s).",
                    guild.id,
                    channel.id,
                )
                return False
        elif old_message_id:
            await self._remove_trap_notice(guild, old_channel_id, old_message_id)

        if message is None:
            try:
                message = await channel.send(
                    view=components_v2(embed),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except (discord.Forbidden, discord.HTTPException):
                log.exception(
                    "Não foi possível publicar o aviso da armadilha "
                    "(guild=%s, channel=%s).",
                    guild.id,
                    channel.id,
                )
                return False
        await menu.set_value(guild.id, "trap_notice_message_id", message.id)
        return True

    async def _remove_trap_notice(
        self,
        guild: discord.Guild,
        channel_id: int | None,
        message_id: int | str | None,
    ) -> None:
        if channel_id is None or not message_id:
            return
        if not str(message_id).isdigit():
            log.error(
                "ID do aviso antigo da armadilha inválido (guild=%s, message=%r).",
                guild.id,
                message_id,
            )
            return
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return
        try:
            message = await channel.fetch_message(int(message_id))
            await message.delete()
        except discord.NotFound:
            return
        except (discord.Forbidden, discord.HTTPException):
            log.exception(
                "Não foi possível remover o aviso antigo da armadilha "
                "(guild=%s, channel=%s).",
                guild.id,
                channel.id,
            )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if (
            message.guild is None
            or not isinstance(message.author, discord.Member)
            or message.author.bot
        ):
            return
        menu = self.bot.get_cog("Menu")
        channel_id = (
            menu.get_value(message.guild.id, "trap_channel")
            if menu is not None
            else None
        )
        if not channel_id or str(channel_id) != str(message.channel.id):
            return

        try:
            await message.delete()
        except (discord.Forbidden, discord.HTTPException):
            log.exception(
                "Não foi possível apagar mensagem no canal-armadilha "
                "(guild=%s, channel=%s, message=%s).",
                message.guild.id,
                message.channel.id,
                message.id,
            )

        punishment = menu.get_value(message.guild.id, "trap_punishment", "mute")
        reason = "Mensagem enviada no canal-armadilha"
        try:
            if punishment == "mute":
                minutes = int(
                    menu.get_value(message.guild.id, "trap_timeout_minutes", 60)
                )
                if not 1 <= minutes <= 40320:
                    raise ValueError("duração fora do intervalo permitido")
                await message.author.timeout(
                    discord.utils.utcnow() + datetime.timedelta(minutes=minutes),
                    reason=reason,
                )
            elif punishment == "kick":
                await message.author.kick(reason=reason)
            elif punishment == "ban":
                await message.author.ban(reason=reason)
            else:
                log.error(
                    "Punição inválida configurada para armadilha "
                    "(guild=%s, punishment=%r).",
                    message.guild.id,
                    punishment,
                )
                return
        except (ValueError, TypeError):
            log.exception(
                "Duração da punição da armadilha inválida (guild=%s).",
                message.guild.id,
            )
        except (discord.Forbidden, discord.HTTPException):
            log.exception(
                "Não foi possível aplicar punição no canal-armadilha "
                "(guild=%s, member=%s, punishment=%s).",
                message.guild.id,
                message.author.id,
                punishment,
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Armadilha(bot))

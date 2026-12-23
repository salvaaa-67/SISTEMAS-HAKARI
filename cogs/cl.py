import logging
from datetime import timedelta

import discord
from discord.ext import commands


log = logging.getLogger(__name__)
MESSAGES_TO_DELETE = 250
BULK_DELETE_LIMIT = 100
BULK_DELETE_MAX_AGE = timedelta(days=14)


def _role_ids(value: object) -> set[int]:
    if not isinstance(value, (list, tuple, set)):
        return set()
    return {int(role_id) for role_id in value if str(role_id).isdigit()}


class Cl(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _notify(self, message: discord.Message, content: str) -> None:
        try:
            await message.channel.send(
                content,
                delete_after=10,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.Forbidden, discord.HTTPException):
            pass

    async def _collect_recent_messages(
        self, channel: discord.TextChannel | discord.Thread, author_id: int
    ) -> list[discord.Message]:
        matches = []
        async for item in channel.history(limit=None):
            if item.author.id == author_id:
                matches.append(item)
                if len(matches) == MESSAGES_TO_DELETE:
                    break
        return matches

    async def _delete_individually(
        self, messages: list[discord.Message], reason: str
    ) -> int:
        deleted = 0
        for item in messages:
            try:
                await item.delete(reason=reason)
                deleted += 1
            except discord.NotFound:
                deleted += 1
            except discord.HTTPException as error:
                log.warning(
                    "Falha ao apagar mensagem %s pelo comando cl: %s",
                    item.id,
                    error,
                )
        return deleted

    async def _delete_messages(
        self,
        channel: discord.TextChannel | discord.Thread,
        messages: list[discord.Message],
    ) -> int:
        cutoff = discord.utils.utcnow() - BULK_DELETE_MAX_AGE
        recent = [item for item in messages if item.created_at > cutoff]
        older = [item for item in messages if item.created_at <= cutoff]
        deleted = 0
        reason = "Comando cl: limpeza das mensagens do autor"

        for start in range(0, len(recent), BULK_DELETE_LIMIT):
            batch = recent[start : start + BULK_DELETE_LIMIT]
            if len(batch) == 1 or isinstance(channel, discord.Thread):
                deleted += await self._delete_individually(batch, reason)
                continue
            try:
                await channel.delete_messages(batch, reason=reason)
                deleted += len(batch)
            except discord.HTTPException as error:
                log.warning(
                    "Falha ao apagar lote do comando cl no canal %s: %s",
                    channel.id,
                    error,
                )
                deleted += await self._delete_individually(batch, reason)

        deleted += await self._delete_individually(
            older, "Comando cl: mensagem antiga do autor"
        )

        return deleted

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if (
            message.guild is None
            or not isinstance(message.author, discord.Member)
            or message.author.bot
            or message.content.strip().casefold() != "cl"
            or not isinstance(message.channel, (discord.TextChannel, discord.Thread))
        ):
            return

        menu = self.bot.get_cog("Menu")
        if menu is None:
            await self._notify(message, "A configuração do `/menu` está indisponível.")
            return

        allowed_ids = _role_ids(
            menu.get_value(message.guild.id, "cl_allowed_roles", [])
        )
        denied_ids = _role_ids(
            menu.get_value(message.guild.id, "cl_denied_roles", [])
        )
        member_role_ids = {role.id for role in message.author.roles}

        if member_role_ids & denied_ids:
            await self._notify(message, "Um dos seus cargos não pode usar o comando `cl`.")
            return
        if allowed_ids and not member_role_ids & allowed_ids:
            await self._notify(message, "Você não tem um cargo liberado para usar o comando `cl`.")
            return

        bot_member = message.guild.me
        if bot_member is None:
            await self._notify(message, "Não consegui verificar minhas permissões neste servidor.")
            return
        permissions = message.channel.permissions_for(bot_member)
        if not permissions.read_message_history or not permissions.manage_messages:
            await self._notify(
                message,
                "Preciso das permissões `Ver histórico de mensagens` e `Gerenciar mensagens` neste canal.",
            )
            return

        try:
            recent_messages = await self._collect_recent_messages(
                message.channel, message.author.id
            )
            await self._delete_messages(message.channel, recent_messages)
        except discord.Forbidden:
            await self._notify(message, "Não tenho permissão para consultar ou apagar mensagens neste canal.")
            return
        except discord.HTTPException as error:
            log.warning(
                "Falha no comando cl (guild=%s, channel=%s, author=%s): %s",
                message.guild.id,
                message.channel.id,
                message.author.id,
                error,
            )
            await self._notify(message, "O Discord não permitiu concluir a limpeza. Tente novamente.")
            return


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Cl(bot))

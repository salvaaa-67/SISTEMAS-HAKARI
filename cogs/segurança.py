from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from datetime import timedelta
from urllib.parse import urlparse

import discord
from discord.ext import commands

from .components_v2 import components_v2

MAX_TIMEOUT_SECONDS = 28 * 24 * 60 * 60


class Seguranca(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._spam_messages: dict[tuple[int, int], deque[float]] = defaultdict(deque)
        self._flood_messages: dict[tuple[int, int], deque[float]] = defaultdict(deque)
        self._last_punishment: dict[tuple[int, int], float] = {}
        self._punishment_locks: dict[tuple[int, int], asyncio.Lock] = defaultdict(
            asyncio.Lock
        )

    def setting(self, guild_id: int, key: str, default=None):
        menu = self.bot.get_cog("Menu")
        if menu is None:
            return default
        return menu.get_value(guild_id, key, default)

    async def send_security_log(
        self, guild: discord.Guild, embed: discord.Embed
    ) -> None:
        channel_id = self.setting(guild.id, "security_alert_channel")
        channel = guild.get_channel(int(channel_id)) if channel_id else None
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            print(
                f"Canal de alertas de segurança não configurado ou inválido "
                f"(guild={guild.id}).",
                flush=True,
            )
            return
        try:
            await channel.send(
                view=components_v2(embed),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Não foi possível enviar alerta de segurança "
                f"(guild={guild.id}, channel={channel.id}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )

    async def send_channel_notice(
        self,
        channel: discord.abc.Messageable,
        content: str,
        *,
        allowed_mentions: discord.AllowedMentions | None = None,
    ) -> None:
        try:
            await channel.send(
                content,
                allowed_mentions=allowed_mentions or discord.AllowedMentions.none(),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Não foi possível enviar aviso de segurança "
                f"(channel={getattr(channel, 'id', 'desconhecido')}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if not member.bot or not self.setting(
            member.guild.id, "security_anti_bot", False
        ):
            return
        trusted_ids = self.setting(
            member.guild.id, "security_trusted_bot_ids", []
        )
        if isinstance(trusted_ids, list) and member.id in {
            int(value) for value in trusted_ids if str(value).isdigit()
        }:
            return

        try:
            await member.ban(reason="Anti-bot: bot não confirmado como confiável.")
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Não foi possível banir bot não confiável "
                f"(guild={member.guild.id}, bot={member.id}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            result = f"Não consegui banir o bot {member} (`{member.id}`): {error}"
        else:
            result = f"Bot não confiável banido: {member} (`{member.id}`)."

        embed = discord.Embed(
            title="Anti-bot",
            description=result,
            color=discord.Color.red(),
            timestamp=discord.utils.utcnow(),
        )
        await self.send_security_log(member.guild, embed)

    @staticmethod
    def record_message(
        messages: deque[float], now: float, window: int, threshold: int
    ) -> bool:
        while messages and now - messages[0] > window:
            messages.popleft()
        messages.append(now)
        if len(messages) < threshold:
            return False
        messages.clear()
        return True

    @staticmethod
    def is_flood_message(message: discord.Message, length_limit: int) -> bool:
        if message.attachments or len(message.content) >= length_limit:
            return True
        media_suffixes = (".gif", ".mp4", ".webm", ".mov", ".m4v")
        for embed in message.embeds:
            if embed.type in {"gifv", "video"}:
                return True
            media_urls = [
                embed.url,
                embed.image.url if embed.image else None,
                embed.video.url if embed.video else None,
            ]
            if any(
                url
                and urlparse(url).path.lower().endswith(media_suffixes)
                for url in media_urls
            ):
                return True
        return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if (
            message.guild is None
            or not isinstance(message.author, discord.Member)
            or message.author.bot
        ):
            return
        guild = message.guild
        member = message.author

        if self.setting(guild.id, "security_anti_everyone", False):
            permitted_roles = self.setting(
                guild.id, "security_everyone_allowed_roles", []
            )
            if not isinstance(permitted_roles, list):
                permitted_roles = []
            permitted_ids = {
                int(role_id)
                for role_id in permitted_roles
                if str(role_id).isdigit()
            }
            if message.mention_everyone and not any(
                role.id in permitted_ids for role in member.roles
            ):
                try:
                    await message.delete()
                except (discord.Forbidden, discord.HTTPException) as error:
                    print(
                        f"Não foi possível apagar menção a everyone "
                        f"(guild={guild.id}, message={message.id}): "
                        f"{type(error).__name__}: {error}",
                        flush=True,
                    )
                    return

                punished = await self.apply_punishment(
                    member,
                    "mute",
                    1800,
                    "Menção não autorizada a @everyone/@here",
                    bypass_cooldown=True,
                )
                if punished:
                    content = (
                        f"A pessoa que mencionou everyone foi {member.mention} "
                        f"(ID {member.id}), e eu já puni ela por isso. Que tal "
                        f"marcar um cargo específico, {member.mention}?"
                    )
                    await self.send_channel_notice(
                        message.channel,
                        content,
                        allowed_mentions=discord.AllowedMentions(
                            users=[member], roles=False, everyone=False
                        ),
                    )
                else:
                    await self.send_channel_notice(
                        message.channel,
                        "Não mencione everyone sem permissão. Pode ser @here, "
                        "ou um cargo específico?",
                    )
                return

        now = time.monotonic()
        key = (guild.id, member.id)
        if self.setting(guild.id, "security_anti_spam", False):
            threshold = int(
                self.setting(guild.id, "security_spam_threshold", 5)
            )
            window = int(self.setting(guild.id, "security_spam_window", 5))
            if self.record_message(
                self._spam_messages[key], now, window, threshold
            ):
                action = str(
                    self.setting(guild.id, "security_spam_action", "mute")
                )
                duration = self.setting(
                    guild.id, "security_spam_mute_seconds"
                )
                if action == "mute" and not isinstance(duration, int):
                    print(
                        f"Duração do mute anti-spam não configurada "
                        f"(guild={guild.id}).",
                        flush=True,
                    )
                elif await self.apply_punishment(
                    member,
                    action,
                    duration if action == "mute" else 0,
                    f"Anti-spam: {threshold} mensagens em {window} segundos",
                ):
                    await self.log_punishment(
                        guild,
                        member,
                        "Anti-spam",
                        threshold,
                        window,
                    )

        if self.setting(guild.id, "security_anti_flood", False):
            length_limit = int(
                self.setting(guild.id, "security_flood_message_length", 1000)
            )
            if self.is_flood_message(message, length_limit):
                threshold = int(
                    self.setting(guild.id, "security_flood_threshold", 3)
                )
                window = int(
                    self.setting(guild.id, "security_flood_window", 5)
                )
                if self.record_message(
                    self._flood_messages[key], now, window, threshold
                ):
                    action = str(
                        self.setting(guild.id, "security_flood_action", "mute")
                    )
                    duration = self.setting(
                        guild.id, "security_flood_mute_seconds"
                    )
                    if action == "mute" and not isinstance(duration, int):
                        print(
                            f"Duração do mute anti-flood não configurada "
                            f"(guild={guild.id}).",
                            flush=True,
                        )
                    elif await self.apply_punishment(
                        member,
                        action,
                        duration if action == "mute" else 0,
                        f"Anti-flood: {threshold} mensagens relevantes em "
                        f"{window} segundos",
                    ):
                        await self.log_punishment(
                            guild,
                            member,
                            "Anti-flood",
                            threshold,
                            window,
                        )

    async def apply_punishment(
        self,
        member: discord.Member,
        action: str,
        mute_seconds: int,
        reason: str,
        *,
        bypass_cooldown: bool = False,
    ) -> bool:
        if action not in {"mute", "kick", "ban"}:
            print(
                f"Punição de segurança inválida (guild={member.guild.id}, "
                f"user={member.id}, action={action!r}).",
                flush=True,
            )
            return False
        if action == "mute" and not 1 <= mute_seconds <= MAX_TIMEOUT_SECONDS:
            print(
                f"Duração de mute inválida (guild={member.guild.id}, "
                f"user={member.id}, seconds={mute_seconds}).",
                flush=True,
            )
            return False

        key = (member.guild.id, member.id)
        async with self._punishment_locks[key]:
            now = time.monotonic()
            previous = self._last_punishment.get(key)
            if (
                not bypass_cooldown
                and previous is not None
                and now - previous < 30
            ):
                return False

            bot_member = member.guild.me
            required_permission = {
                "mute": "moderate_members",
                "kick": "kick_members",
                "ban": "ban_members",
            }[action]
            if (
                bot_member is None
                or not getattr(bot_member.guild_permissions, required_permission)
                or member.id == member.guild.owner_id
                or member.top_role >= bot_member.top_role
            ):
                print(
                    f"Permissões ou hierarquia insuficientes para punição de "
                    f"segurança (guild={member.guild.id}, user={member.id}, "
                    f"action={action}).",
                    flush=True,
                )
                return False

            try:
                if action == "mute":
                    await member.timeout(
                        discord.utils.utcnow() + timedelta(seconds=mute_seconds),
                        reason=reason,
                    )
                elif action == "kick":
                    await member.kick(reason=reason)
                else:
                    await member.ban(reason=reason)
            except (discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"Falha ao aplicar punição de segurança "
                    f"(guild={member.guild.id}, user={member.id}, action={action}): "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )
                return False

            self._last_punishment[key] = now
            return True

    async def log_punishment(
        self,
        guild: discord.Guild,
        member: discord.Member,
        rule: str,
        threshold: int,
        window: int,
    ) -> None:
        embed = discord.Embed(
            title=f"{rule}: punição aplicada",
            description=(
                f"Pessoa: {member.mention} (`{member.id}`)\n"
                f"Regra: {threshold} mensagens em {window} segundos."
            ),
            color=discord.Color.orange(),
            timestamp=discord.utils.utcnow(),
        )
        await self.send_security_log(guild, embed)

    @commands.Cog.listener()
    async def on_guild_role_update(
        self, before: discord.Role, after: discord.Role
    ) -> None:
        if (
            before.permissions.administrator
            or not after.permissions.administrator
            or not self.setting(
                after.guild.id, "security_admin_role_alerts", False
            )
        ):
            return

        actor = None
        bot_member = after.guild.me
        if bot_member is not None and bot_member.guild_permissions.view_audit_log:
            await asyncio.sleep(1)
            try:
                async for entry in after.guild.audit_logs(
                    limit=10,
                    action=discord.AuditLogAction.role_update,
                ):
                    target = entry.target
                    if (
                        getattr(target, "id", None) == after.id
                        and (discord.utils.utcnow() - entry.created_at).total_seconds()
                        <= 60
                    ):
                        actor = entry.user
                        break
            except (discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"Não foi possível consultar auditoria do cargo "
                    f"(guild={after.guild.id}, role={after.id}): "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )

        actor_member = (
            actor
            if isinstance(actor, discord.Member)
            else after.guild.get_member(actor.id)
            if actor is not None
            else None
        )
        if actor is None:
            actor_text = "Não identificado"
            actor_id = "Não identificado"
            joined_at = "Não disponível"
            created_at = "Não disponível"
            permissions = "Não disponíveis"
            highest_role = "Não disponível"
        else:
            actor_text = f"{actor} (`{actor.id}`)"
            actor_id = str(actor.id)
            joined_at = (
                f"<t:{int(actor_member.joined_at.timestamp())}:F>"
                if actor_member is not None and actor_member.joined_at
                else "Não disponível"
            )
            created_at = f"<t:{int(actor.created_at.timestamp())}:F>"
            permissions = (
                ", ".join(
                    name.replace("_", " ").title()
                    for name, enabled in actor_member.guild_permissions
                    if enabled
                )[:1000]
                if actor_member is not None
                else "Não disponíveis"
            )
            highest_role = (
                actor_member.top_role.mention
                if actor_member is not None
                else "Não disponível"
            )

        embed = discord.Embed(
            title="Permissão Administrator concedida a um cargo",
            description=(
                f"Cargo: {after.mention} (`{after.id}`)\n"
                f"Alteração feita por: {actor_text}"
            ),
            color=discord.Color.red(),
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Entrada no servidor", value=joined_at, inline=False)
        embed.add_field(name="Entrada no Discord", value=created_at, inline=False)
        embed.add_field(name="Permissões atuais", value=permissions or "Nenhuma", inline=False)
        embed.add_field(name="Cargo mais alto", value=highest_role, inline=True)
        embed.add_field(name="ID da pessoa", value=actor_id, inline=True)
        embed.add_field(name="ID do cargo", value=str(after.id), inline=True)
        embed.add_field(
            name="Atenção",
            value=(
                "A permissão Administrator é MUITO FORTE e pode ser prejudicial "
                "se concedida a pessoas não confiáveis."
            ),
            inline=False,
        )
        await self.send_security_log(after.guild, embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Seguranca(bot))

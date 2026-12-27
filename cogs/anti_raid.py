from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import aiohttp
import asyncpg
import discord
from discord import app_commands
from discord.ext import commands

from .database import DatabaseUnavailable, Pool, create_pool


CHANNEL_CREATE_THRESHOLD = 5
CHANNEL_CREATE_WINDOW = 10
BOT_EVERYONE_WINDOW = 15 * 60
AUDIT_LOG_MAX_AGE = 30


def _emoji_snapshot(emoji: Any) -> dict[str, Any] | None:
    if emoji is None:
        return None
    return {
        "id": emoji.id,
        "name": emoji.name,
        "animated": bool(getattr(emoji, "animated", False)),
    }


def _partial_emoji(data: dict[str, Any] | None) -> discord.PartialEmoji | None:
    if not data:
        return None
    return discord.PartialEmoji(
        name=data.get("name"),
        id=data.get("id"),
        animated=data.get("animated", False),
    )


def _channel_snapshot(channel: discord.abc.GuildChannel) -> dict[str, Any]:
    overwrites = []
    for target, overwrite in channel.overwrites.items():
        allow, deny = overwrite.pair()
        overwrites.append(
            {
                "id": target.id,
                "type": "role" if isinstance(target, discord.Role) else "member",
                "allow": allow.value,
                "deny": deny.value,
            }
        )

    snapshot: dict[str, Any] = {
        "id": channel.id,
        "name": channel.name,
        "type": channel.type.value,
        "position": channel.position,
        "category_id": channel.category_id,
        "overwrites": overwrites,
    }
    if hasattr(channel, "permissions_synced"):
        snapshot["permissions_synced"] = channel.permissions_synced

    if isinstance(channel, discord.TextChannel):
        snapshot.update(
            {
                "topic": channel.topic,
                "nsfw": channel.nsfw,
                "slowmode_delay": channel.slowmode_delay,
                "default_auto_archive_duration": channel.default_auto_archive_duration,
                "default_thread_slowmode_delay": channel.default_thread_slowmode_delay,
                "news": channel.is_news(),
            }
        )
    elif isinstance(channel, discord.ForumChannel):
        snapshot.update(
            {
                "topic": channel.topic,
                "nsfw": channel.nsfw,
                "slowmode_delay": channel.slowmode_delay,
                "default_auto_archive_duration": channel.default_auto_archive_duration,
                "default_thread_slowmode_delay": channel.default_thread_slowmode_delay,
                "default_sort_order": (
                    channel.default_sort_order.value
                    if channel.default_sort_order is not None
                    else None
                ),
                "default_layout": (
                    channel.default_layout.value
                    if channel.default_layout is not None
                    else None
                ),
                "default_reaction_emoji": _emoji_snapshot(
                    channel.default_reaction_emoji
                ),
                "available_tags": [
                    {
                        "name": tag.name,
                        "moderated": tag.moderated,
                        "emoji": _emoji_snapshot(tag.emoji),
                    }
                    for tag in channel.available_tags
                ],
            }
        )
    elif isinstance(channel, discord.StageChannel):
        snapshot.update(
            {
                "bitrate": channel.bitrate,
                "user_limit": channel.user_limit,
                "rtc_region": channel.rtc_region,
                "video_quality_mode": channel.video_quality_mode.value,
                "nsfw": channel.nsfw,
            }
        )
    elif isinstance(channel, discord.VoiceChannel):
        snapshot.update(
            {
                "bitrate": channel.bitrate,
                "user_limit": channel.user_limit,
                "rtc_region": channel.rtc_region,
                "video_quality_mode": channel.video_quality_mode.value,
                "nsfw": channel.nsfw,
            }
        )
    return snapshot


def _decode_snapshot(value: str | dict[str, Any]) -> dict[str, Any]:
    return json.loads(value) if isinstance(value, str) else value


def _guild_metadata(
    guild: discord.Guild,
) -> tuple[str, str | None, str | None, str | None]:
    icon_url = str(guild.icon.url) if guild.icon is not None else None
    banner_url = str(guild.banner.url) if guild.banner is not None else None
    return guild.name, guild.description, icon_url, banner_url


async def _guild_image_data(
    guild: discord.Guild,
) -> tuple[bytes | None, bytes | None]:
    icon_data = await guild.icon.read() if guild.icon is not None else None
    banner_data = await guild.banner.read() if guild.banner is not None else None
    return icon_data, banner_data


async def _read_backup_image(
    data: bytes | None, url: str | None
) -> bytes | None:
    if data is not None:
        return bytes(data)
    if url is None:
        return None
    parsed_url = urlsplit(url)
    if parsed_url.scheme != "https" or parsed_url.hostname != "cdn.discordapp.com":
        raise ValueError("A URL da imagem de backup não é um CDN válido do Discord.")
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url) as response:
            response.raise_for_status()
            return await response.read()


class AntiRaid(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.pool: Pool | None = None
        self.enabled_guilds: set[int] = set()
        self.enabled_since: dict[int, datetime] = {}
        self.channel_creations: dict[tuple[int, int], deque[tuple[float, int]]] = (
            defaultdict(deque)
        )
        self.guild_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.last_response: dict[tuple[int, int], float] = {}

    async def cog_load(self) -> None:
        self.pool = await create_pool()
        try:
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS hakari_anti_raid_guilds (
                    guild_id BIGINT PRIMARY KEY,
                    enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    activated_by BIGINT NOT NULL,
                    activated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    server_name TEXT,
                    server_description TEXT,
                    server_icon_url TEXT,
                    server_banner_url TEXT,
                    server_icon_data BYTEA,
                    server_banner_data BYTEA
                )
                """
            )
            await self.pool.execute(
                """
                ALTER TABLE hakari_anti_raid_guilds
                    ADD COLUMN IF NOT EXISTS server_name TEXT,
                    ADD COLUMN IF NOT EXISTS server_description TEXT,
                    ADD COLUMN IF NOT EXISTS server_icon_url TEXT,
                    ADD COLUMN IF NOT EXISTS server_banner_url TEXT,
                    ADD COLUMN IF NOT EXISTS server_icon_data BYTEA,
                    ADD COLUMN IF NOT EXISTS server_banner_data BYTEA
                """
            )
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS hakari_anti_raid_channel_backups (
                    guild_id BIGINT NOT NULL,
                    channel_id BIGINT NOT NULL,
                    snapshot JSONB NOT NULL,
                    PRIMARY KEY (guild_id, channel_id)
                )
                """
            )
            rows = await self.pool.fetch(
                "SELECT guild_id, activated_at FROM hakari_anti_raid_guilds "
                "WHERE enabled = TRUE"
            )
            for row in rows:
                guild_id = int(row["guild_id"])
                self.enabled_guilds.add(guild_id)
                self.enabled_since[guild_id] = row["activated_at"]
        except DatabaseUnavailable:
            print("[ANTI-RAID] PostgreSQL indisponível durante a inicialização.", flush=True)

    def bot_permissions_missing(self, guild: discord.Guild) -> list[str]:
        bot_member = guild.me
        if bot_member is None:
            return ["membro do bot no servidor"]
        permissions = bot_member.guild_permissions
        required = {
            "view_audit_log": "Ver registro de auditoria",
            "manage_channels": "Gerenciar canais",
            "manage_guild": "Gerenciar servidor",
            "ban_members": "Banir membros",
            "manage_messages": "Gerenciar mensagens",
        }
        return [
            label
            for name, label in required.items()
            if not getattr(permissions, name)
        ]

    def is_trusted_actor(self, guild_id: int, user_id: int) -> bool:
        menu = self.bot.get_cog("Menu")
        if menu is None:
            return False
        trusted_ids = menu.get_value(guild_id, "anti_raid_trusted_users", [])
        if not isinstance(trusted_ids, list):
            return False
        for trusted_id in trusted_ids:
            try:
                if int(trusted_id) == user_id:
                    return True
            except (TypeError, ValueError):
                continue
        return False

    async def guild_update_entry_for_change(
        self,
        guild: discord.Guild,
        before: discord.Guild,
        after: discord.Guild,
    ) -> discord.AuditLogEntry | None:
        previous = _guild_metadata(before)
        current = _guild_metadata(after)
        changed_fields = (
            ("name", previous[0], current[0], False),
            ("description", previous[1], current[1], False),
            ("icon", previous[2], current[2], True),
            ("banner", previous[3], current[3], True),
        )

        def matches(field: str, value: Any, expected: Any, is_asset: bool) -> bool:
            if not is_asset:
                return value == expected
            if value is None:
                return expected is None
            value_url = str(value.url) if hasattr(value, "url") else str(value)
            expected_url = str(expected) if expected is not None else None
            if expected_url is None:
                return False
            return value_url.split("?", 1)[0] == expected_url.split("?", 1)[0]

        cutoff = discord.utils.utcnow() - timedelta(seconds=AUDIT_LOG_MAX_AGE)
        for attempt in range(6):
            try:
                async for entry in guild.audit_logs(
                    limit=30,
                    action=discord.AuditLogAction.guild_update,
                ):
                    if (
                        entry.created_at < cutoff
                        or getattr(entry.target, "id", None) != guild.id
                    ):
                        continue
                    changes = getattr(entry, "changes", None)
                    entry_before = getattr(changes, "before", None)
                    entry_after = getattr(changes, "after", None)
                    if entry_before is None or entry_after is None:
                        continue
                    for field, old_value, new_value, is_asset in changed_fields:
                        if old_value == new_value:
                            continue
                        if not hasattr(entry_after, field):
                            continue
                        if not matches(field, getattr(entry_after, field), new_value, is_asset):
                            continue
                        if hasattr(entry_before, field) and not matches(
                            field, getattr(entry_before, field), old_value, is_asset
                        ):
                            continue
                        return entry
            except (discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"[ANTI-RAID] Não foi possível consultar o Audit Log "
                    f"da alteraçãoo do servidor {guild.id}: {error}",
                    flush=True,
                )
                return None
            if attempt < 5:
                await asyncio.sleep(0.5)
        return None

    async def synchronize_channel_backups(
        self, guild: discord.Guild, deleted_channel_id: int | None = None
    ) -> None:
        if self.pool is None:
            raise RuntimeError("Pool do banco de dados indisponível.")
        channels = sorted(
            (
                channel
                for channel in guild.channels
                if channel.id != deleted_channel_id
            ),
            key=lambda channel: (
                not isinstance(channel, discord.CategoryChannel),
                channel.position,
            ),
        )
        snapshots = [
            (guild.id, channel.id, json.dumps(_channel_snapshot(channel)))
            for channel in channels
        ]
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                if deleted_channel_id is not None:
                    await connection.execute(
                        "DELETE FROM hakari_anti_raid_channel_backups "
                        "WHERE guild_id = $1 AND channel_id = $2",
                        guild.id,
                        deleted_channel_id,
                    )
                if snapshots:
                    await connection.executemany(
                        """
                        INSERT INTO hakari_anti_raid_channel_backups
                            (guild_id, channel_id, snapshot)
                        VALUES ($1, $2, $3::jsonb)
                        ON CONFLICT (guild_id, channel_id)
                        DO UPDATE SET snapshot = EXCLUDED.snapshot
                        WHERE hakari_anti_raid_channel_backups.snapshot
                            IS DISTINCT FROM EXCLUDED.snapshot
                        """,
                        snapshots,
                    )

    async def synchronize_guild_backup(self, guild: discord.Guild) -> None:
        if self.pool is None:
            raise RuntimeError("Pool do banco de dados indisponível.")
        image_data = await _guild_image_data(guild)
        await self.pool.execute(
            """
            UPDATE hakari_anti_raid_guilds
            SET server_name = $2,
                server_description = $3,
                server_icon_url = $4,
                server_banner_url = $5,
                server_icon_data = $6,
                server_banner_data = $7
            WHERE guild_id = $1
            """,
            guild.id,
            *_guild_metadata(guild),
            *image_data,
        )

    @app_commands.command(
        name="anti-raid",
        description="Ativa ou desativa o backup e a proteção contra raids",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(ativar="Ative ou desative a proteção anti-raid")
    async def anti_raid(
        self, interaction: discord.Interaction, ativar: bool = True
    ) -> None:
        guild = interaction.guild
        if guild is None or self.pool is None:
            await interaction.response.send_message(
                "Este comando só pode ser usado em um servidor com o banco de dados disponível.",
                ephemeral=True,
            )
            return

        if ativar:
            missing = self.bot_permissions_missing(guild)
            if missing:
                await interaction.response.send_message(
                    "Não consigo ativar o anti-raid. Preciso destas permissões: "
                    + ", ".join(missing)
                    + ".",
                    ephemeral=True,
                )
                return
            if guild.id in self.enabled_guilds:
                await interaction.response.send_message(
                    "O anti-raid já está ativo neste servidor. O backup atual foi mantido.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer(ephemeral=True, thinking=True)
            channels = sorted(
                guild.channels,
                key=lambda channel: (
                    not isinstance(channel, discord.CategoryChannel),
                    channel.position,
                ),
            )
            snapshots = [
                (guild.id, channel.id, json.dumps(_channel_snapshot(channel)))
                for channel in channels
            ]
            activated_at = discord.utils.utcnow()
            server_metadata = _guild_metadata(guild)
            try:
                server_image_data = await _guild_image_data(guild)
            except (
                aiohttp.ClientError,
                asyncio.TimeoutError,
                discord.HTTPException,
            ) as error:
                print(
                    f"[ANTI-RAID] Não foi possível baixar os ícones do servidor "
                    f"{guild.id} para o backup: {error}",
                    flush=True,
                )
                await interaction.followup.send(
                    "Não consegui salvar a imagem atual do servidor; o anti-raid "
                    "não foi ativado para evitar criar um backup incompleto.",
                    ephemeral=True,
                )
                return
            async with self.pool.acquire() as connection:
                async with connection.transaction():
                    await connection.execute(
                        "DELETE FROM hakari_anti_raid_channel_backups "
                        "WHERE guild_id = $1",
                        guild.id,
                    )
                    if snapshots:
                        await connection.executemany(
                            "INSERT INTO hakari_anti_raid_channel_backups "
                            "(guild_id, channel_id, snapshot) VALUES ($1, $2, $3::jsonb)",
                            snapshots,
                        )
                    await connection.execute(
                        """
                        INSERT INTO hakari_anti_raid_guilds
                            (
                                guild_id,
                                enabled,
                                activated_by,
                                activated_at,
                                server_name,
                                server_description,
                                server_icon_url,
                                server_banner_url,
                                server_icon_data,
                                server_banner_data
                            )
                        VALUES ($1, TRUE, $2, $3, $4, $5, $6, $7, $8, $9)
                        ON CONFLICT (guild_id) DO UPDATE SET
                            enabled = TRUE,
                            activated_by = EXCLUDED.activated_by,
                            activated_at = EXCLUDED.activated_at,
                            server_name = EXCLUDED.server_name,
                            server_description = EXCLUDED.server_description,
                            server_icon_url = EXCLUDED.server_icon_url,
                            server_banner_url = EXCLUDED.server_banner_url,
                            server_icon_data = EXCLUDED.server_icon_data,
                            server_banner_data = EXCLUDED.server_banner_data
                        """,
                        guild.id,
                        interaction.user.id,
                        activated_at,
                        *server_metadata,
                        *server_image_data,
                    )
            self.enabled_guilds.add(guild.id)
            self.enabled_since[guild.id] = activated_at
            await interaction.followup.send(
                f"Anti-raid ativado. Fiz backup de **{len(snapshots)} canais e categorias** "
                "com permissões e configurações, além do nome, descrição e URLs "
                "e arquivos originais do ícone/banner quando disponíveis; "
                "mensagens não são incluídas. "
                "A proteção restaura canais apagados, reage a 5+ criações em 10 segundos "
                "por um bot e bloqueia menções everyone de bots adicionados recentemente. "
                "Configure no `/menu` as pessoas autorizadas: alterações de canais "
                "e dados do servidor feitas por elas só atualizam o backup. "
                "Ao detectar uma raid, tenta banir permanentemente o responsável e o bot, "
                "pausar convites por 24 horas e avisar no canal de segurança configurado "
                "pelo `/menu`.",
                ephemeral=True,
            )
            return

        await self.pool.execute(
            "UPDATE hakari_anti_raid_guilds SET enabled = FALSE WHERE guild_id = $1",
            guild.id,
        )
        self.enabled_guilds.discard(guild.id)
        self.enabled_since.pop(guild.id, None)
        await interaction.response.send_message(
            "Anti-raid desativado. O backup foi mantido no banco de dados.",
            ephemeral=True,
        )

    @app_commands.command(
        name="antiraid_atualizar",
        description="Atualiza o backup de canais e dados do servidor sem duplicá-los",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.checks.has_permissions(manage_guild=True)
    async def anti_raid_update(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or self.pool is None:
            await interaction.response.send_message(
                "Este comando só pode ser usado em um servidor com o banco de dados disponível.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            configured = await self.pool.fetchval(
                "SELECT EXISTS(SELECT 1 FROM hakari_anti_raid_guilds "
                "WHERE guild_id = $1)",
                guild.id,
            )
        except (asyncpg.PostgresError, asyncio.TimeoutError) as error:
            print(
                f"[ANTI-RAID] Não foi possível consultar o backup do servidor "
                f"{guild.id}: {error}",
                flush=True,
            )
            await interaction.followup.send(
                "Não foi possível consultar o backup no banco de dados.",
                ephemeral=True,
            )
            return
        if not configured:
            await interaction.followup.send(
                "Ative o anti-raid com `/anti-raid` antes de atualizar o backup.",
                ephemeral=True,
            )
            return

        async with self.guild_locks[guild.id]:
            channels = sorted(
                guild.channels,
                key=lambda channel: (
                    not isinstance(channel, discord.CategoryChannel),
                    channel.position,
                ),
            )
            snapshots = [
                (guild.id, channel.id, json.dumps(_channel_snapshot(channel)))
                for channel in channels
            ]
            try:
                server_image_data = await _guild_image_data(guild)
            except (
                aiohttp.ClientError,
                asyncio.TimeoutError,
                discord.HTTPException,
            ) as error:
                print(
                    f"[ANTI-RAID] Não foi possível baixar as imagens do servidor "
                    f"{guild.id} para atualizar o backup: {error}",
                    flush=True,
                )
                await interaction.followup.send(
                    "Não consegui salvar as imagens atuais do servidor; o backup "
                    "não foi alterado.",
                    ephemeral=True,
                )
                return

            try:
                async with self.pool.acquire() as connection:
                    async with connection.transaction():
                        existing_rows = await connection.fetch(
                            "SELECT channel_id FROM hakari_anti_raid_channel_backups "
                            "WHERE guild_id = $1",
                            guild.id,
                        )
                        existing_ids = {
                            int(row["channel_id"]) for row in existing_rows
                        }
                        if snapshots:
                            await connection.executemany(
                                """
                                INSERT INTO hakari_anti_raid_channel_backups
                                    (guild_id, channel_id, snapshot)
                                VALUES ($1, $2, $3::jsonb)
                                ON CONFLICT (guild_id, channel_id) DO UPDATE
                                SET snapshot = EXCLUDED.snapshot
                                WHERE hakari_anti_raid_channel_backups.snapshot
                                    IS DISTINCT FROM EXCLUDED.snapshot
                                """,
                                snapshots,
                            )
                        await connection.execute(
                            """
                            UPDATE hakari_anti_raid_guilds
                            SET server_name = $2,
                                server_description = $3,
                                server_icon_url = $4,
                                server_banner_url = $5,
                                server_icon_data = $6,
                                server_banner_data = $7
                            WHERE guild_id = $1
                              AND ROW(
                                  server_name,
                                  server_description,
                                  server_icon_url,
                                  server_banner_url,
                                  server_icon_data,
                                  server_banner_data
                              ) IS DISTINCT FROM ROW($2, $3, $4, $5, $6, $7)
                            """,
                            guild.id,
                            *_guild_metadata(guild),
                            *server_image_data,
                        )
            except (asyncpg.PostgresError, asyncio.TimeoutError) as error:
                print(
                    f"[ANTI-RAID] Falha ao atualizar o backup do servidor "
                    f"{guild.id}: {error}",
                    flush=True,
                )
                await interaction.followup.send(
                    "O banco de dados não conseguiu atualizar o backup. "
                    "Nenhum registro duplicado foi criado.",
                    ephemeral=True,
                )
                return

        new_channels = sum(
            1 for _, channel_id, _ in snapshots if channel_id not in existing_ids
        )
        await interaction.followup.send(
            f"Backup atualizado: **{len(snapshots)} canais/categorias sincronizados**, "
            f"**{new_channels} novos**. Os existentes foram atualizados no mesmo "
            "registro, sem duplicação; nome, descrição e imagens do servidor também "
            "foram sincronizados.",
            ephemeral=True,
        )

    @commands.Cog.listener()
    async def on_guild_available(self, guild: discord.Guild) -> None:
        if guild.id not in self.enabled_guilds or self.pool is None:
            return
        await self.pool.execute(
            """
            UPDATE hakari_anti_raid_guilds
            SET server_name = $2,
                server_description = $3,
                server_icon_url = $4,
                server_banner_url = $5
            WHERE guild_id = $1 AND server_name IS NULL
            """,
            guild.id,
            *_guild_metadata(guild),
        )

    async def restore_guild_metadata(
        self, guild: discord.Guild, snapshot: asyncpg.Record
    ) -> None:
        backup_name = snapshot["server_name"]
        if backup_name is None:
            return

        text_edit: dict[str, Any] = {}
        if guild.name != backup_name:
            text_edit["name"] = backup_name
        if guild.description != snapshot["server_description"]:
            text_edit["description"] = snapshot["server_description"]
        if text_edit:
            await guild.edit(
                **text_edit,
                reason="Anti-raid: restaurando metadados do backup",
            )

        image_edit: dict[str, bytes | None] = {}
        current_icon_url = str(guild.icon.url) if guild.icon is not None else None
        backup_icon_url = snapshot["server_icon_url"]
        if current_icon_url != backup_icon_url:
            try:
                image_edit["icon"] = await _read_backup_image(
                    snapshot["server_icon_data"], backup_icon_url
                )
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
                print(
                    f"[ANTI-RAID] Não foi possível recuperar o ícone original "
                    f"do servidor {guild.id}: {error}",
                    flush=True,
                )

        current_banner_url = (
            str(guild.banner.url) if guild.banner is not None else None
        )
        backup_banner_url = snapshot["server_banner_url"]
        if current_banner_url != backup_banner_url:
            try:
                image_edit["banner"] = await _read_backup_image(
                    snapshot["server_banner_data"], backup_banner_url
                )
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
                print(
                    f"[ANTI-RAID] Não foi possível recuperar o banner original "
                    f"do servidor {guild.id}: {error}",
                    flush=True,
                )

        if image_edit:
            await guild.edit(
                **image_edit,
                reason="Anti-raid: restaurando metadados do backup",
            )

    @commands.Cog.listener()
    async def on_guild_update(
        self, before: discord.Guild, after: discord.Guild
    ) -> None:
        if (
            after.id not in self.enabled_guilds
            or self.pool is None
            or _guild_metadata(before) == _guild_metadata(after)
        ):
            return
        entry = await self.audit_entry_for_target(
            after,
            discord.AuditLogAction.guild_update,
            after.id,
        )
        if (
            entry is not None
            and entry.user is not None
            and self.is_trusted_actor(after.id, entry.user.id)
        ):
            async with self.guild_locks[after.id]:
                try:
                    await self.synchronize_guild_backup(after)
                except (
                    aiohttp.ClientError,
                    asyncio.TimeoutError,
                    asyncpg.PostgresError,
                    discord.HTTPException,
                ) as error:
                    print(
                        f"[ANTI-RAID] Não foi possível sincronizar os metadados "
                        f"autorizados do servidor {after.id}: {error}",
                        flush=True,
                    )
            return
        async with self.guild_locks[after.id]:
            snapshot = await self.pool.fetchrow(
                """
                SELECT server_name, server_description, server_icon_url,
                       server_banner_url, server_icon_data, server_banner_data
                FROM hakari_anti_raid_guilds
                WHERE guild_id = $1 AND enabled = TRUE
                """,
                after.id,
            )
            if snapshot is None:
                return
            try:
                await self.restore_guild_metadata(after, snapshot)
            except (
                aiohttp.ClientError,
                asyncio.TimeoutError,
                discord.Forbidden,
                discord.HTTPException,
                ValueError,
            ) as error:
                print(
                    f"[ANTI-RAID] Não foi possível restaurar os metadados "
                    f"do servidor {after.id}: {error}",
                    flush=True,
                )

    async def resolve_overwrites(
        self, guild: discord.Guild, snapshot: dict[str, Any]
    ) -> dict[discord.Role | discord.Member, discord.PermissionOverwrite]:
        overwrites: dict[
            discord.Role | discord.Member, discord.PermissionOverwrite
        ] = {}
        for data in snapshot.get("overwrites", []):
            target_id = int(data["id"])
            if data["type"] == "role":
                target = guild.get_role(target_id)
            else:
                target = guild.get_member(target_id)
                if target is None:
                    try:
                        target = await guild.fetch_member(target_id)
                    except (discord.NotFound, discord.Forbidden, discord.HTTPException) as error:
                        print(
                            f"[ANTI-RAID] Não foi possível recuperar a permissão "
                            f"do membro {target_id} no servidor {guild.id}: {error}",
                            flush=True,
                        )
                        continue
            if target is None:
                print(
                    f"[ANTI-RAID] Ignorando overwrite de alvo inexistente "
                    f"{target_id} no servidor {guild.id}.",
                    flush=True,
                )
                continue
            overwrites[target] = discord.PermissionOverwrite.from_pair(
                discord.Permissions(int(data["allow"])),
                discord.Permissions(int(data["deny"])),
            )
        return overwrites

    async def create_restored_channel(
        self,
        guild: discord.Guild,
        snapshot: dict[str, Any],
        category: discord.CategoryChannel | None,
    ) -> discord.abc.GuildChannel:
        overwrites = await self.resolve_overwrites(guild, snapshot)
        channel_type = int(snapshot["type"])
        name = snapshot["name"]
        position = int(snapshot.get("position", 0))
        reason = "Anti-raid: restaurando backup do canal"

        if channel_type == discord.ChannelType.category.value:
            return await guild.create_category(
                name,
                overwrites=overwrites,
                position=position,
                reason=reason,
            )
        if channel_type in {
            discord.ChannelType.text.value,
            discord.ChannelType.news.value,
        }:
            return await guild.create_text_channel(
                name,
                category=category,
                news=channel_type == discord.ChannelType.news.value,
                topic=snapshot.get("topic") or "",
                nsfw=bool(snapshot.get("nsfw", False)),
                slowmode_delay=int(snapshot.get("slowmode_delay", 0)),
                default_auto_archive_duration=int(
                    snapshot.get("default_auto_archive_duration", 1440)
                ),
                default_thread_slowmode_delay=int(
                    snapshot.get("default_thread_slowmode_delay", 0)
                ),
                overwrites=overwrites,
                position=position,
                reason=reason,
            )
        if channel_type == discord.ChannelType.voice.value:
            return await guild.create_voice_channel(
                name,
                category=category,
                bitrate=int(snapshot.get("bitrate", 64000)),
                user_limit=int(snapshot.get("user_limit", 0)),
                rtc_region=snapshot.get("rtc_region"),
                video_quality_mode=discord.VideoQualityMode(
                    int(snapshot.get("video_quality_mode", 1))
                ),
                nsfw=bool(snapshot.get("nsfw", False)),
                overwrites=overwrites,
                position=position,
                reason=reason,
            )
        if channel_type == discord.ChannelType.stage_voice.value:
            return await guild.create_stage_channel(
                name,
                category=category,
                bitrate=int(snapshot.get("bitrate", 64000)),
                user_limit=int(snapshot.get("user_limit", 0)),
                rtc_region=snapshot.get("rtc_region"),
                video_quality_mode=discord.VideoQualityMode(
                    int(snapshot.get("video_quality_mode", 1))
                ),
                nsfw=bool(snapshot.get("nsfw", False)),
                overwrites=overwrites,
                position=position,
                reason=reason,
            )
        if channel_type in {
            discord.ChannelType.forum.value,
            discord.ChannelType.media.value,
        }:
            tags = [
                discord.ForumTag(
                    name=tag["name"],
                    moderated=bool(tag.get("moderated", False)),
                    emoji=_partial_emoji(tag.get("emoji")),
                )
                for tag in snapshot.get("available_tags", [])
            ]
            options: dict[str, Any] = {
                "name": name,
                "category": category,
                "topic": snapshot.get("topic") or "",
                "nsfw": bool(snapshot.get("nsfw", False)),
                "slowmode_delay": int(snapshot.get("slowmode_delay", 0)),
                "default_auto_archive_duration": int(
                    snapshot.get("default_auto_archive_duration", 1440)
                ),
                "default_thread_slowmode_delay": int(
                    snapshot.get("default_thread_slowmode_delay", 0)
                ),
                "available_tags": tags,
                "overwrites": overwrites,
                "position": position,
                "media": channel_type == discord.ChannelType.media.value,
                "reason": reason,
            }
            if snapshot.get("default_sort_order") is not None:
                options["default_sort_order"] = discord.ForumOrderType(
                    int(snapshot["default_sort_order"])
                )
            if snapshot.get("default_layout") is not None:
                options["default_layout"] = discord.ForumLayoutType(
                    int(snapshot["default_layout"])
                )
            if snapshot.get("default_reaction_emoji"):
                options["default_reaction_emoji"] = _partial_emoji(
                    snapshot["default_reaction_emoji"]
                )
            return await guild.create_forum(**options)

        raise ValueError(
            f"Tipo de canal não suportado para restauração: {channel_type}."
        )

    async def replace_snapshot(
        self,
        guild_id: int,
        old_channel_id: int,
        channel: discord.abc.GuildChannel,
    ) -> None:
        if self.pool is None:
            raise RuntimeError("Pool do banco de dados indisponível.")
        new_snapshot = json.dumps(_channel_snapshot(channel))
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO hakari_anti_raid_channel_backups
                        (guild_id, channel_id, snapshot)
                    VALUES ($1, $2, $3::jsonb)
                    ON CONFLICT (guild_id, channel_id)
                    DO UPDATE SET snapshot = EXCLUDED.snapshot
                    """,
                    guild_id,
                    channel.id,
                    new_snapshot,
                )
                if channel.id != old_channel_id:
                    await connection.execute(
                        "DELETE FROM hakari_anti_raid_channel_backups "
                        "WHERE guild_id = $1 AND channel_id = $2",
                        guild_id,
                        old_channel_id,
                    )

    async def reparent_children(
        self,
        guild: discord.Guild,
        old_category_id: int,
        category: discord.CategoryChannel,
    ) -> None:
        if self.pool is None:
            return
        rows = await self.pool.fetch(
            "SELECT channel_id, snapshot FROM hakari_anti_raid_channel_backups "
            "WHERE guild_id = $1 AND snapshot->>'category_id' = $2",
            guild.id,
            str(old_category_id),
        )
        for row in rows:
            channel_id = int(row["channel_id"])
            snapshot = _decode_snapshot(row["snapshot"])
            channel = guild.get_channel(channel_id)
            if channel is not None:
                try:
                    await channel.edit(
                        category=category,
                        sync_permissions=bool(
                            snapshot.get("permissions_synced", False)
                        ),
                        reason="Anti-raid: restaurando categoria original",
                    )
                except (discord.Forbidden, discord.HTTPException) as error:
                    print(
                        f"[ANTI-RAID] Não foi possível restaurar a categoria "
                        f"do canal {channel_id}: {error}",
                        flush=True,
                    )
            snapshot["category_id"] = category.id
            await self.pool.execute(
                "UPDATE hakari_anti_raid_channel_backups SET snapshot = $3::jsonb "
                "WHERE guild_id = $1 AND channel_id = $2",
                guild.id,
                channel_id,
                json.dumps(snapshot),
            )

    async def ensure_category(
        self, guild: discord.Guild, category_id: int
    ) -> discord.CategoryChannel | None:
        category = guild.get_channel(category_id)
        if isinstance(category, discord.CategoryChannel):
            return category
        if self.pool is None:
            return None
        row = await self.pool.fetchrow(
            "SELECT snapshot FROM hakari_anti_raid_channel_backups "
            "WHERE guild_id = $1 AND channel_id = $2",
            guild.id,
            category_id,
        )
        if row is None:
            return None
        snapshot = _decode_snapshot(row["snapshot"])
        if snapshot.get("type") != discord.ChannelType.category.value:
            return None
        restored = await self.create_restored_channel(guild, snapshot, None)
        if not isinstance(restored, discord.CategoryChannel):
            raise RuntimeError("O backup de categoria gerou outro tipo de canal.")
        await self.reparent_children(guild, category_id, restored)
        await self.replace_snapshot(guild.id, category_id, restored)
        return restored

    async def restore_snapshot(
        self,
        guild: discord.Guild,
        old_channel_id: int,
        snapshot: dict[str, Any],
    ) -> discord.abc.GuildChannel:
        category = None
        category_id = snapshot.get("category_id")
        if category_id is not None:
            category = await self.ensure_category(guild, int(category_id))
        restored = await self.create_restored_channel(guild, snapshot, category)
        if category is not None and snapshot.get("permissions_synced", False):
            edited = await restored.edit(
                sync_permissions=True,
                reason="Anti-raid: restaurando permissões sincronizadas",
            )
            if edited is not None:
                restored = edited
        if isinstance(restored, discord.CategoryChannel):
            await self.reparent_children(guild, old_channel_id, restored)
        await self.replace_snapshot(guild.id, old_channel_id, restored)
        return restored

    async def audit_entry_for_target(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        target_id: int,
    ) -> discord.AuditLogEntry | None:
        cutoff = discord.utils.utcnow() - timedelta(seconds=AUDIT_LOG_MAX_AGE)
        for attempt in range(4):
            try:
                async for entry in guild.audit_logs(limit=30, action=action):
                    target = entry.target
                    if (
                        target is not None
                        and getattr(target, "id", None) == target_id
                        and entry.created_at >= cutoff
                    ):
                        return entry
            except (discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"[ANTI-RAID] Não foi possível consultar o Audit Log "
                    f"do servidor {guild.id}: {error}",
                    flush=True,
                )
                return None
            if attempt < 3:
                await asyncio.sleep(0.5)
        return None

    async def bot_inviter(
        self, guild: discord.Guild, bot_id: int
    ) -> discord.User | discord.Member | None:
        try:
            async for entry in guild.audit_logs(
                limit=100,
                action=discord.AuditLogAction.bot_add,
            ):
                if getattr(entry.target, "id", None) == bot_id:
                    return entry.user
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"[ANTI-RAID] Não foi possível identificar quem adicionou o bot "
                f"{bot_id} no servidor {guild.id}: {error}",
                flush=True,
            )
        return None

    async def ban_user(
        self, guild: discord.Guild, user: discord.User | discord.Member, reason: str
    ) -> bool:
        bot_user = self.bot.user
        if user.id == guild.owner_id or (
            bot_user is not None and user.id == bot_user.id
        ):
            print(
                f"[ANTI-RAID] Banimento impossível para conta protegida "
                f"{user.id} no servidor {guild.id}.",
                flush=True,
            )
            return False
        try:
            await guild.ban(
                user,
                delete_message_seconds=0,
                reason=f"Anti-raid: {reason}"[:500],
            )
            return True
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"[ANTI-RAID] Não foi possível banir {user.id} "
                f"do servidor {guild.id}: {error}",
                flush=True,
            )
            return False

    async def clean_created_channels(
        self, guild: discord.Guild, actor_id: int
    ) -> bool:
        success = True
        key = (guild.id, actor_id)
        tracked = self.channel_creations.get(key, deque())
        now = time.monotonic()
        cutoff = now - 10 * 60
        channel_ids = {
            channel_id
            for created_at, channel_id in tracked
            if created_at >= cutoff
        }
        audit_cutoff = discord.utils.utcnow() - timedelta(minutes=10)
        try:
            async for entry in guild.audit_logs(
                limit=100,
                action=discord.AuditLogAction.channel_create,
            ):
                if entry.created_at < audit_cutoff:
                    break
                if entry.user is not None and entry.user.id == actor_id:
                    target_id = getattr(entry.target, "id", None)
                    if target_id is not None:
                        channel_ids.add(target_id)
        except (discord.Forbidden, discord.HTTPException) as error:
            success = False
            print(
                f"[ANTI-RAID] Não foi possível consultar os canais recentes "
                f"criados por {actor_id} no servidor {guild.id}: {error}",
                flush=True,
            )
        if self.pool is None:
            return False
        try:
            backed_rows = await self.pool.fetch(
                "SELECT channel_id FROM hakari_anti_raid_channel_backups "
                "WHERE guild_id = $1 AND channel_id = ANY($2::BIGINT[])",
                guild.id,
                list(channel_ids),
            )
        except (asyncpg.PostgresError, asyncio.TimeoutError) as error:
            print(
                f"[ANTI-RAID] Não foi possível consultar os canais protegidos "
                f"do servidor {guild.id}: {error}",
                flush=True,
            )
            return False
        backed_channel_ids = {int(row["channel_id"]) for row in backed_rows}
        for channel_id in channel_ids:
            if channel_id in backed_channel_ids:
                continue
            channel = guild.get_channel(channel_id)
            if channel is None:
                continue
            try:
                await channel.delete(reason="Anti-raid: canal criado durante ataque")
            except (discord.Forbidden, discord.HTTPException) as error:
                success = False
                print(
                    f"[ANTI-RAID] Não foi possível remover canal de raid "
                    f"{channel_id} no servidor {guild.id}: {error}",
                    flush=True,
                )
        tracked.clear()
        return success

    async def send_raid_alert(
        self,
        guild: discord.Guild,
        actor: discord.User | discord.Member,
        reason: str,
        inviter: discord.User | discord.Member | None,
    ) -> discord.Message | None:
        menu = self.bot.get_cog("Menu")
        channel_id = (
            menu.get_value(guild.id, "anti_raid_alert_channel")
            if menu is not None and hasattr(menu, "get_value")
            else None
        )
        try:
            channel = (
                guild.get_channel(int(channel_id))
                if channel_id is not None
                else None
            )
        except (TypeError, ValueError) as error:
            print(
                f"[ANTI-RAID] O canal de alertas está inválido no servidor "
                f"{guild.id}: {error}",
                flush=True,
            )
            return None
        if channel is None or not hasattr(channel, "send"):
            print(
                f"[ANTI-RAID] Canal de alerta anti_raid_alert_channel não configurado "
                f"ou indisponível no servidor {guild.id}.",
                flush=True,
            )
            return None

        embed = discord.Embed(
            title="RAID DETECTADA - INICIANDO PROTOCOLO ANTI RAID",
            description=(
                "A atividade suspeita foi identificada. Estou cuidando dela, relaxe e agache."
            ),
            color=discord.Color.red(),
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Servidor", value=f"{guild.name} (`{guild.id}`)", inline=False)
        embed.add_field(name="Motivo", value=reason[:1024], inline=False)
        if actor.bot:
            embed.add_field(
                name="Autor que adicionou o bot",
                value=f"`{inviter.id}`" if inviter is not None else "Identificando...",
            )
            embed.add_field(name="Bot identificado", value=f"`{actor.id}`")
        else:
            embed.add_field(name="Autor identificado", value=f"`{actor.id}`")
        try:
            return await channel.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"[ANTI-RAID] Não foi possível publicar o alerta no canal "
                f"{channel.id} do servidor {guild.id}: {error}",
                flush=True,
            )
            return None

    async def finish_raid_alert(
        self,
        message: discord.Message | None,
        guild: discord.Guild,
        actor: discord.User | discord.Member,
        inviter: discord.User | discord.Member | None,
        actor_banned: bool,
        inviter_banned: bool,
        invites_paused: bool,
        cleanup_succeeded: bool,
    ) -> bool:
        if message is None:
            return False
        completed = (
            actor_banned
            and (not actor.bot or (inviter is not None and inviter_banned))
            and invites_paused
            and cleanup_succeeded
        )
        embed = discord.Embed(
            title=(
                "RAID NEUTRALIZADA."
                if completed
                else "NEUTRALIZAÇÃO INCOMPLETA"
            ),
            description=(
                "Raid neutralizada por Hakari. Da próxima vez, vê se cuida direito do servidor, hein!\n"
                "-# Protocolo Anti-Raid fornecido e **TESTADO COM RAID REAL** por Asta."
                if completed
                else "Uma ou mais ações não puderam ser concluídas; consulte o Asta.\n"
                "-# Protocolo Anti-Raid fornecido e **TESTADO COM RAID REAL** por Asta."
            ),
            color=discord.Color.green() if completed else discord.Color.orange(),
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Servidor", value=f"{guild.name} (`{guild.id}`)", inline=False)
        responsible = inviter if actor.bot else actor
        responsible_banned = inviter_banned if actor.bot else actor_banned
        embed.add_field(
            name="ID do autor banido",
            value=(
                f"`{responsible.id}` — "
                f"{'banido' if responsible_banned else 'banimento falhou'}"
                if responsible is not None
                else "Não identificado"
            ),
        )
        embed.add_field(
            name="ID do bot banido",
            value=(
                (
                    f"`{actor.id}` — "
                    f"{'banido' if actor_banned else 'banimento falhou'}"
                )
                if actor.bot
                else "Não se aplica"
            ),
        )
        embed.add_field(
            name="Pausa de convites (24 h)",
            value="Concluída" if invites_paused else "Falhou",
        )
        embed.add_field(
            name="Limpeza de canais da raid",
            value="Concluída" if cleanup_succeeded else "Incompleta",
        )
        try:
            await message.edit(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return completed
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"[ANTI-RAID] Não foi possível atualizar o aviso da raid "
                f"{message.id} no servidor {guild.id}: {error}",
                flush=True,
            )
            return False

    async def handle_raid(
        self,
        guild: discord.Guild,
        actor: discord.User | discord.Member,
        reason: str,
        inviter: discord.User | discord.Member | None = None,
    ) -> None:
        key = (guild.id, actor.id)
        async with self.guild_locks[guild.id]:
            now = time.monotonic()
            if now - self.last_response.get(key, 0) < 30:
                return
            self.last_response[key] = now
            if actor.bot and inviter is None:
                inviter = await self.bot_inviter(guild, actor.id)
            alert = await self.send_raid_alert(guild, actor, reason, inviter)

            invites_paused = False
            try:
                await guild.edit(
                    invites_disabled_until=discord.utils.utcnow()
                    + timedelta(hours=24),
                    reason="Anti-raid: pausando convites por 24 horas",
                )
                invites_paused = True
            except (discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"[ANTI-RAID] Não foi possível pausar convites do servidor "
                    f"{guild.id}: {error}",
                    flush=True,
                )

            cleanup_succeeded = await self.clean_created_channels(
                guild, actor.id
            )
            actor_banned = await self.ban_user(guild, actor, reason)
            inviter_banned = False
            if actor.bot:
                if inviter is not None and inviter.id != actor.id:
                    inviter_banned = await self.ban_user(
                        guild,
                        inviter,
                        f"adicionou o bot de raid {actor} ao servidor",
                    )
                else:
                    print(
                        f"[ANTI-RAID] Não foi possível identificar quem adicionou "
                        f"o bot {actor.id} no servidor {guild.id}.",
                        flush=True,
                    )
            cleanup_succeeded = (
                await self.clean_created_channels(guild, actor.id)
            ) and cleanup_succeeded
            completed = await self.finish_raid_alert(
                alert,
                guild,
                actor,
                inviter,
                actor_banned,
                inviter_banned,
                invites_paused,
                cleanup_succeeded,
            )
            print(
                f"[ANTI-RAID] Incidente {'neutralizado' if completed else 'incompleto'} "
                f"no servidor {guild.id}: "
                f"ator={actor.id}, ator_banido={actor_banned}, "
                f"autor_banido={inviter_banned if actor.bot else actor_banned}, "
                f"convites_pausados={invites_paused}, motivo={reason}",
                flush=True,
            )

    @commands.Cog.listener()
    async def on_guild_channel_delete(
        self, channel: discord.abc.GuildChannel
    ) -> None:
        guild = channel.guild
        if guild.id not in self.enabled_guilds or self.pool is None:
            return
        entry = await self.audit_entry_for_target(
            guild,
            discord.AuditLogAction.channel_delete,
            channel.id,
        )
        if (
            entry is not None
            and entry.user is not None
            and self.is_trusted_actor(guild.id, entry.user.id)
        ):
            async with self.guild_locks[guild.id]:
                try:
                    await self.synchronize_channel_backups(
                        guild, deleted_channel_id=channel.id
                    )
                except (asyncpg.PostgresError, asyncio.TimeoutError) as error:
                    print(
                        f"[ANTI-RAID] Não foi possível sincronizar os canais "
                        f"após uma exclusão autorizada no servidor {guild.id}: {error}",
                        flush=True,
                    )
            return

        async with self.guild_locks[guild.id]:
            row = await self.pool.fetchrow(
                "SELECT snapshot FROM hakari_anti_raid_channel_backups "
                "WHERE guild_id = $1 AND channel_id = $2",
                guild.id,
                channel.id,
            )
            if row is None:
                return
            snapshot = _decode_snapshot(row["snapshot"])
            try:
                restored = await self.restore_snapshot(
                    guild, channel.id, snapshot
                )
            except (
                discord.Forbidden,
                discord.HTTPException,
                ValueError,
                RuntimeError,
            ) as error:
                restored = None
                print(
                    f"[ANTI-RAID] Falha ao restaurar canal {channel.id} "
                    f"no servidor {guild.id}: {error}",
                    flush=True,
                )

        if entry is None or entry.user is None:
            result = (
                f"restaurado como {restored.id}"
                if restored is not None
                else "não pôde ser restaurado"
            )
            print(
                f"[ANTI-RAID] Canal {channel.id} {result}, mas não foi possível "
                "identificar o autor no Audit Log.",
                flush=True,
            )
            return
        await self.handle_raid(
            guild,
            entry.user,
            f"apagou o canal protegido {channel.name}",
        )

    @commands.Cog.listener()
    async def on_guild_channel_create(
        self, channel: discord.abc.GuildChannel
    ) -> None:
        guild = channel.guild
        if guild.id not in self.enabled_guilds:
            return
        entry = await self.audit_entry_for_target(
            guild,
            discord.AuditLogAction.channel_create,
            channel.id,
        )
        if entry is None or entry.user is None:
            return
        if self.bot.user is not None and entry.user.id == self.bot.user.id:
            return
        if self.is_trusted_actor(guild.id, entry.user.id):
            async with self.guild_locks[guild.id]:
                try:
                    await self.synchronize_channel_backups(guild)
                except (asyncpg.PostgresError, asyncio.TimeoutError) as error:
                    print(
                        f"[ANTI-RAID] Não foi possível sincronizar os canais "
                        f"após uma criação autorizada no servidor {guild.id}: {error}",
                        flush=True,
                    )
            return
        if not entry.user.bot:
            return

        now = time.monotonic()
        key = (guild.id, entry.user.id)
        created = self.channel_creations[key]
        created.append((now, channel.id))
        while created and now - created[0][0] > CHANNEL_CREATE_WINDOW:
            created.popleft()
        if len(created) >= CHANNEL_CREATE_THRESHOLD:
            await self.handle_raid(
                guild,
                entry.user,
                f"criou pelo menos {CHANNEL_CREATE_THRESHOLD} canais em "
                f"{CHANNEL_CREATE_WINDOW} segundos",
            )

    @commands.Cog.listener()
    async def on_guild_channel_update(
        self,
        before: discord.abc.GuildChannel,
        after: discord.abc.GuildChannel,
    ) -> None:
        guild = after.guild
        if guild.id not in self.enabled_guilds or self.pool is None:
            return
        entry = await self.audit_entry_for_target(
            guild,
            discord.AuditLogAction.channel_update,
            after.id,
        )
        if (
            entry is None
            or entry.user is None
            or not self.is_trusted_actor(guild.id, entry.user.id)
        ):
            return
        async with self.guild_locks[guild.id]:
            try:
                await self.synchronize_channel_backups(guild)
            except (asyncpg.PostgresError, asyncio.TimeoutError) as error:
                print(
                    f"[ANTI-RAID] Não foi possível sincronizar uma alteração "
                    f"autorizada de canal no servidor {guild.id}: {error}",
                    flush=True,
                )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if (
            message.guild is None
            or not message.author.bot
            or not message.mention_everyone
            or message.guild.id not in self.enabled_guilds
            or (self.bot.user is not None and message.author.id == self.bot.user.id)
        ):
            return
        guild = message.guild
        activated_at = self.enabled_since.get(guild.id)
        if activated_at is None:
            return
        recent_cutoff = discord.utils.utcnow() - timedelta(
            seconds=BOT_EVERYONE_WINDOW
        )
        bot_add_entry = await self.latest_bot_add(guild, message.author.id)
        if (
            bot_add_entry is None
            or bot_add_entry.user is None
            or bot_add_entry.created_at < activated_at
            or bot_add_entry.created_at < recent_cutoff
        ):
            return
        if self.is_trusted_actor(guild.id, bot_add_entry.user.id):
            return
        try:
            await message.delete()
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"[ANTI-RAID] Não foi possível apagar a menção a everyone "
                f"(guild={guild.id}, message={message.id}): {error}",
                flush=True,
            )
        key = (guild.id, message.author.id)
        tracked = self.channel_creations[key]
        if not any(channel_id == message.channel.id for _, channel_id in tracked):
            tracked.append((time.monotonic(), message.channel.id))
        await self.handle_raid(
            guild,
            message.author,
            "bot recém-adicionado mencionou @everyone/@here",
            inviter=bot_add_entry.user,
        )

    async def latest_bot_add(
        self, guild: discord.Guild, bot_id: int
    ) -> discord.AuditLogEntry | None:
        try:
            async for entry in guild.audit_logs(
                limit=100,
                action=discord.AuditLogAction.bot_add,
            ):
                if getattr(entry.target, "id", None) == bot_id:
                    return entry
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"[ANTI-RAID] Não foi possível consultar a entrada de bot_add "
                f"do bot {bot_id} no servidor {guild.id}: {error}",
                flush=True,
            )
        return None


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AntiRaid(bot))

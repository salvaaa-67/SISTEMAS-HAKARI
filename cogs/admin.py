import asyncio
import datetime
import io
import logging
from typing import Optional

import discord
from discord.ext import commands
from discord import app_commands
from discord.ext import tasks

from .components_v2 import (
    ComponentsV2View,
    HotReloadAwareModal,
    HotReloadAwareView,
    components_v2,
    hot_reload_interaction_check,
    hot_reload_interaction_check,
)
from .database import Pool, create_pool

from .menu import (
    DEVELOPER_ID,
    WARN_PUNISHMENT_CHOICES,
    format_duration,
    parse_duration,
)

log = logging.getLogger(__name__)


class AssetCreationModal(HotReloadAwareModal):
    def __init__(
        self,
        guild: discord.Guild,
        attachment: discord.Attachment,
        *,
        sticker: bool,
        initial_name: str | None = None,
    ) -> None:
        super().__init__(title="Criar sticker" if sticker else "Criar emoji")
        self.guild = guild
        self.attachment = attachment
        self.sticker = sticker
        self.asset_name = discord.ui.TextInput(
            label="Nome",
            min_length=2,
            max_length=30,
            placeholder="Escolha um nome para o arquivo",
            default=(
                initial_name[:30]
                if initial_name is not None and len(initial_name) >= 2
                else None
            ),
        )
        self.add_item(self.asset_name)
        self.asset_description: discord.ui.TextInput | None = None
        if sticker:
            self.asset_description = discord.ui.TextInput(
                label="Descrição",
                max_length=100,
                placeholder="Descreva o sticker",
                required=False,
                min_length=2,
            )
            self.add_item(self.asset_description)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            image_data = await self.attachment.read()
            if self.sticker:
                description = (
                    self.asset_description.value
                    if self.asset_description is not None
                    else ""
                )
                image_file = discord.File(
                    io.BytesIO(image_data),
                    filename=self.attachment.filename,
                )
                try:
                    await self.guild.create_sticker(
                        name=self.asset_name.value,
                        description=description or "Sticker do servidor",
                        emoji="🙂",
                        file=image_file,
                        reason=f"Criado por {interaction.user}",
                    )
                finally:
                    image_file.close()
            else:
                await self.guild.create_custom_emoji(
                    name=self.asset_name.value,
                    image=image_data,
                    reason=f"Criado por {interaction.user}",
                )
        except discord.Forbidden:
            await interaction.followup.send(
                "O Discord negou a criação. Verifique a permissão do bot e os limites do servidor.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            log.warning("Falha ao criar recurso do servidor: %s", error)
            await interaction.followup.send(
                f"Não foi possível criar o recurso: {error}",
                ephemeral=True,
            )
        else:
            label = "Sticker" if self.sticker else "Emoji"
            await interaction.followup.send(
                view=components_v2(
                    discord.Embed(
                        title=f"{label} criado",
                        description=f"`{self.asset_name.value}` foi adicionado ao servidor.",
                        color=discord.Color.green(),
                    )
                ),
                ephemeral=True,
            )


class NukeChannelView(HotReloadAwareView):
    def __init__(self, channel: discord.TextChannel, requester_id: int) -> None:
        super().__init__(timeout=60)
        self.channel = channel
        self.requester_id = requester_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await hot_reload_interaction_check(interaction):
            return False
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message(
                "Somente quem iniciou a confirmação pode usar estes botões.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.danger)
    async def confirm(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        del _button
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            replacement = await self.channel.clone(
                reason=f"Canal recriado por {interaction.user}"
            )
            await replacement.edit(position=self.channel.position)
            await self.channel.delete(reason=f"Canal recriado por {interaction.user}")
        except discord.Forbidden:
            await interaction.followup.send(
                "Não tenho permissão para clonar ou excluir este canal.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            log.warning("Falha ao recriar o canal %s: %s", self.channel.id, error)
            await interaction.followup.send(
                f"Não foi possível concluir a recriação do canal: {error}",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                f"Canal recriado: {replacement.mention}",
                ephemeral=True,
            )
        self.stop()

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancel(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        del _button
        await interaction.response.edit_message(
            content="Recriação cancelada.",
            view=None,
        )
        self.stop()


class StaffAbsenceModal(HotReloadAwareModal):
    def __init__(self, admin: "Admin"):
        super().__init__(title="Registrar ausência da equipe")
        self.admin = admin
        self.reason_input = discord.ui.TextInput(
            label="Motivo da ausência",
            placeholder="Informe o motivo",
            max_length=500,
            style=discord.TextStyle.paragraph,
        )
        self.duration_input = discord.ui.TextInput(
            label="Duração",
            placeholder="Ex.: 3h, 2 dias ou 1h 30min",
            max_length=100,
        )
        self.add_item(self.reason_input)
        self.add_item(self.duration_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if (
            guild is None
            or not isinstance(interaction.user, discord.Member)
            or not interaction.user.guild_permissions.manage_messages
        ):
            return await interaction.response.send_message(
                "Este registro está disponível somente para a equipe autorizada.",
                ephemeral=True,
            )
        try:
            duration_seconds = parse_duration(self.duration_input.value)
        except ValueError as error:
            return await interaction.response.send_message(
                str(error),
                ephemeral=True,
            )

        menu = self.admin.bot.get_cog("Menu")
        log_channel_id = (
            menu.get_value(guild.id, "staff_absence_log_channel")
            if menu is not None
            else None
        )
        log_channel = (
            guild.get_channel(int(log_channel_id)) if log_channel_id else None
        )
        if not isinstance(log_channel, (discord.TextChannel, discord.Thread)):
            return await interaction.response.send_message(
                "Configure um canal de registros de ausência na seção "
                "`Moderação` do `/menu`.",
                ephemeral=True,
            )
        if self.admin.pool is None:
            return await interaction.response.send_message(
                "O banco de dados não está disponível no momento.",
                ephemeral=True,
            )

        now = int(discord.utils.utcnow().timestamp())
        expires_at = now + duration_seconds
        await interaction.response.defer(ephemeral=True, thinking=True)
        absence = await self.admin.pool.fetchrow(
            """
            INSERT INTO hakari_staff_absences (
                guild_id, user_id, reason, expires_at, ended_at
            ) VALUES ($1, $2, $3, $4, NULL)
            ON CONFLICT (guild_id, user_id) DO UPDATE
            SET reason = EXCLUDED.reason,
                expires_at = EXCLUDED.expires_at,
                ended_at = NULL
            WHERE hakari_staff_absences.ended_at IS NOT NULL
               OR hakari_staff_absences.expires_at <= $5
            RETURNING user_id, reason, expires_at
            """,
            guild.id,
            interaction.user.id,
            self.reason_input.value.strip(),
            expires_at,
            now,
        )
        if absence is None:
            return await interaction.followup.send(
                "Você já tem uma ausência ativa registrada.",
                ephemeral=True,
            )

        embed = discord.Embed(
            title="Ausência da equipe registrada",
            description=(
                f"**Pessoa:** {interaction.user.mention}\n"
                f"**Motivo:** {self.reason_input.value.strip()}\n"
                f"**Duração:** {format_duration(duration_seconds)}\n"
                f"**Retorno previsto:** <t:{expires_at}:F>"
            ),
            color=discord.Color.gold(),
            timestamp=discord.utils.utcnow(),
        )
        logged = await self.admin._send_absence_log(guild, embed)
        await interaction.followup.send(
            f"Ausência registrada até <t:{expires_at}:F>."
            if logged
            else (
                f"Ausência registrada até <t:{expires_at}:F>, mas não consegui "
                "enviar o registro. Verifique o canal configurado e as permissões do bot."
            ),
            ephemeral=True,
        )


class StaffAbsencePanelView(ComponentsV2View):
    def __init__(self, admin: "Admin"):
        super().__init__(timeout=None)
        self.add_item(StaffAbsenceButton(admin))


class StaffAbsenceButton(discord.ui.Button):
    def __init__(self, admin: "Admin"):
        super().__init__(
            label="Registrar ausência",
            style=discord.ButtonStyle.primary,
            emoji="🕒",
            custom_id="staff_absence:register",
        )
        self.admin = admin

    async def callback(self, interaction: discord.Interaction) -> None:
        if (
            interaction.guild is None
            or not isinstance(interaction.user, discord.Member)
            or not interaction.user.guild_permissions.manage_messages
        ):
            return await interaction.response.send_message(
                "Este registro está disponível somente para a equipe autorizada.",
                ephemeral=True,
            )
        await interaction.response.send_modal(StaffAbsenceModal(self.admin))


class BoostAssignmentView(HotReloadAwareView):
    def __init__(self, admin: "Admin"):
        super().__init__(timeout=180)
        self.admin = admin

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await hot_reload_interaction_check(interaction):
            return False
        if interaction.user.id != DEVELOPER_ID:
            await interaction.response.send_message(
                "Somente o desenvolvedor pode usar este painel.", ephemeral=True
            )
            return False
        return True


class BoostAssignmentModeSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(
            placeholder="Escolha o tipo de cargo",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label="Setar cargo personalizado", value="personal"
                ),
                discord.SelectOption(label="Setar família", value="family"),
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: BoostAssignmentView = self.view
        details_view = BoostAssignmentDetailsView(view.admin, self.values[0])
        await interaction.response.edit_message(
            content=details_view.status_text(interaction.guild),
            view=details_view,
        )


class BoostAssignmentModePanel(BoostAssignmentView):
    def __init__(self, admin: "Admin"):
        super().__init__(admin)
        self.add_item(BoostAssignmentModeSelect())


class BoostAssignmentRoleSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(
            placeholder="Selecione o cargo",
            min_values=1,
            max_values=1,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: BoostAssignmentDetailsView = self.view
        view.role_id = self.values[0].id
        await interaction.response.edit_message(
            content=view.status_text(interaction.guild), view=view
        )


class BoostAssignmentMemberSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="Selecione a pessoa dona do cargo",
            min_values=1,
            max_values=1,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: BoostAssignmentDetailsView = self.view
        view.user_id = self.values[0].id
        await interaction.response.edit_message(
            content=view.status_text(interaction.guild), view=view
        )


class BoostAssignmentConfirmButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Confirmar associação",
            style=discord.ButtonStyle.success,
            row=2,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: BoostAssignmentDetailsView = self.view
        await view.confirm(interaction)


class BoostAssignmentDetailsView(BoostAssignmentView):
    def __init__(self, admin: "Admin", mode: str):
        super().__init__(admin)
        self.mode = mode
        self.role_id: int | None = None
        self.user_id: int | None = None
        self.add_item(BoostAssignmentRoleSelect())
        self.add_item(BoostAssignmentMemberSelect())
        self.add_item(BoostAssignmentConfirmButton())

    def status_text(self, guild: discord.Guild | None) -> str:
        mode_label = (
            "cargo personalizado" if self.mode == "personal" else "família"
        )
        role = guild.get_role(self.role_id) if guild and self.role_id else None
        role_text = role.mention if role else "não selecionado"
        user_text = f"<@{self.user_id}>" if self.user_id else "não selecionada"
        return (
            f"Tipo: **{mode_label}**\n"
            f"Cargo: {role_text}\n"
            f"Pessoa dona: {user_text}\n\n"
            "Selecione o cargo e a pessoa, depois confirme."
        )

    async def confirm(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or self.role_id is None or self.user_id is None:
            return await interaction.response.send_message(
                "Selecione um cargo e uma pessoa antes de confirmar.",
                ephemeral=True,
            )

        boost = self.admin.bot.get_cog("Boost")
        if boost is None or boost.pool is None:
            return await interaction.response.send_message(
                "O cog boost está sem conexão com o NeonDB.", ephemeral=True
            )

        role = guild.get_role(self.role_id)
        member = guild.get_member(self.user_id)
        bot_member = guild.me
        if role is None or member is None:
            return await interaction.response.send_message(
                "O cargo ou a pessoa selecionada não está mais neste servidor.",
                ephemeral=True,
            )
        if role.is_default() or role.managed:
            return await interaction.response.send_message(
                "Não é possível registrar o cargo padrão ou um cargo gerenciado.",
                ephemeral=True,
            )
        if bot_member is None or role >= bot_member.top_role:
            return await interaction.response.send_message(
                "Meu cargo precisa estar acima do cargo selecionado.",
                ephemeral=True,
            )

        key = boost.key(guild.id, member.id)
        previous_family = boost.families.get(key)
        previous_personal = boost.personal_roles.get(key)
        added_role = role not in member.roles
        if added_role:
            try:
                await member.add_roles(
                    role,
                    reason=f"Associação de cargo Boost pelo desenvolvedor {interaction.user}",
                )
            except discord.Forbidden:
                return await interaction.response.send_message(
                    "Não tenho permissão para atribuir esse cargo.", ephemeral=True
                )
            except discord.HTTPException as error:
                return await interaction.response.send_message(
                    f"O Discord não aceitou a atribuição do cargo: {error}",
                    ephemeral=True,
                )

        if self.mode == "family":
            voice_channel_id = (
                previous_family.get("voice_channel_id")
                if previous_family is not None
                else None
            )
            boost.families[key] = {
                "role_id": role.id,
                "voice_channel_id": voice_channel_id,
                "voice_settings": (
                    previous_family.get("voice_settings", {})
                    if previous_family is not None
                    else {}
                ),
            }
        else:
            boost.personal_roles[key] = role.id

        try:
            await boost.save()
        except Exception as error:
            if previous_family is None:
                boost.families.pop(key, None)
            else:
                boost.families[key] = previous_family
            if previous_personal is None:
                boost.personal_roles.pop(key, None)
            else:
                boost.personal_roles[key] = previous_personal
            if added_role:
                try:
                    await member.remove_roles(
                        role, reason="Falha ao registrar associação no NeonDB"
                    )
                except discord.HTTPException:
                    pass
            print(
                f"Falha ao registrar associação Boost: {type(error).__name__}: {error}",
                flush=True,
            )
            return await interaction.response.send_message(
                "Não consegui salvar a associação no NeonDB. Consulte os logs do bot.",
                ephemeral=True,
            )

        type_label = "família" if self.mode == "family" else "cargo personalizado"
        await interaction.response.edit_message(
            content=(
                f"Associação salva: {role.mention} foi registrado como {type_label} "
                f"de {member.mention}, e o cargo foi atribuído."
            ),
            view=None,
        )


class Admin(commands.Cog):
    autorole = app_commands.Group(
        name="autorole",
        description="Configure o cargo automático para novos membros",
    )

    def __init__(self, bot):
        self.bot = bot
        self.pool: Pool | None = None
        self._temporary_ban_lock = asyncio.Lock()
        self._absence_expiry_lock = asyncio.Lock()

    async def cog_load(self) -> None:
        self.pool = await create_pool()
        await self.pool.execute(
            """
            CREATE TABLE IF NOT EXISTS hakari_moderation_warnings (
                id BIGSERIAL PRIMARY KEY,
                guild_id BIGINT NOT NULL,
                member_id BIGINT NOT NULL,
                moderator_id BIGINT NOT NULL,
                reason TEXT NOT NULL,
                created_at BIGINT NOT NULL
            )
            """
        )
        await self.pool.execute(
            """
            CREATE TABLE IF NOT EXISTS hakari_ban_history (
                guild_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                ban_count INTEGER NOT NULL DEFAULT 0,
                last_banned_at BIGINT NOT NULL,
                unban_at BIGINT,
                PRIMARY KEY (guild_id, user_id)
            )
            """
        )
        await self.pool.execute(
            """
            CREATE TABLE IF NOT EXISTS hakari_staff_absences (
                guild_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                reason TEXT NOT NULL,
                expires_at BIGINT NOT NULL,
                ended_at BIGINT,
                PRIMARY KEY (guild_id, user_id)
            )
            """
        )
        await self.pool.execute(
            """
            CREATE TABLE IF NOT EXISTS hakari_autorole_config (
                guild_id BIGINT PRIMARY KEY,
                role_id BIGINT NOT NULL
            )
            """
        )
        self.bot.add_view(StaffAbsencePanelView(self))

    async def cog_unload(self) -> None:
        self.expire_temporary_bans.cancel()
        self.expire_staff_absences.cancel()

    @autorole.command(
        name="ativar",
        description="Ativa o cargo automático para novos membros",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_roles=True)
    @app_commands.checks.bot_has_permissions(manage_roles=True)
    @app_commands.describe(cargo="Cargo que será atribuído a novos membros")
    async def autorole_enable(
        self, interaction: discord.Interaction, cargo: discord.Role
    ) -> None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message(
                "Este comando só pode ser usado em um servidor.",
                ephemeral=True,
            )
        bot_member = guild.me
        if (
            cargo.is_default()
            or cargo.managed
            or bot_member is None
            or cargo >= bot_member.top_role
        ):
            return await interaction.response.send_message(
                "Não posso atribuir esse cargo. Ele precisa ser atribuível e estar "
                "abaixo do meu cargo mais alto.",
                ephemeral=True,
            )
        if (
            guild.owner_id != interaction.user.id
            and cargo >= interaction.user.top_role
        ):
            return await interaction.response.send_message(
                "Você só pode configurar um cargo abaixo do seu cargo mais alto.",
                ephemeral=True,
            )
        if self.pool is None:
            return await interaction.response.send_message(
                "O banco de dados está indisponível; não foi possível ativar o autorole.",
                ephemeral=True,
            )
        try:
            await self.pool.execute(
                """
                INSERT INTO hakari_autorole_config (guild_id, role_id)
                VALUES ($1, $2)
                ON CONFLICT (guild_id) DO UPDATE SET role_id = EXCLUDED.role_id
                """,
                guild.id,
                cargo.id,
            )
        except Exception:
            log.exception("Não foi possível salvar o autorole do servidor %s.", guild.id)
            return await interaction.response.send_message(
                "Não consegui salvar a configuração do autorole. Consulte os logs do bot.",
                ephemeral=True,
            )
        await interaction.response.send_message(
            f"Autorole ativado: novos membros receberão {cargo.mention}.",
            ephemeral=True,
        )

    @autorole.command(
        name="desativar",
        description="Desativa o cargo automático para novos membros",
    )
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_roles=True)
    async def autorole_disable(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Este comando só pode ser usado em um servidor.",
                ephemeral=True,
            )
        if self.pool is None:
            return await interaction.response.send_message(
                "O banco de dados está indisponível; não foi possível desativar o autorole.",
                ephemeral=True,
            )
        try:
            await self.pool.execute(
                "DELETE FROM hakari_autorole_config WHERE guild_id = $1",
                interaction.guild.id,
            )
        except Exception:
            log.exception(
                "Não foi possível desativar o autorole do servidor %s.",
                interaction.guild.id,
            )
            return await interaction.response.send_message(
                "Não consegui desativar o autorole. Consulte os logs do bot.",
                ephemeral=True,
            )
        await interaction.response.send_message(
            "Autorole desativado.", ephemeral=True
        )

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        if self.pool is None:
            log.error(
                "Não foi possível aplicar autorole: banco indisponível (guild=%s).",
                member.guild.id,
            )
            return
        try:
            role_id = await self.pool.fetchval(
                "SELECT role_id FROM hakari_autorole_config WHERE guild_id = $1",
                member.guild.id,
            )
        except Exception:
            log.exception(
                "Não foi possível consultar autorole (guild=%s, member=%s).",
                member.guild.id,
                member.id,
            )
            return
        if role_id is None:
            return
        role = member.guild.get_role(int(role_id))
        if role is None:
            log.error(
                "O cargo configurado para autorole não existe mais "
                "(guild=%s, role=%s).",
                member.guild.id,
                role_id,
            )
            return
        try:
            await member.add_roles(role, reason="Autorole: novo membro")
        except (discord.Forbidden, discord.HTTPException):
            log.exception(
                "Não foi possível atribuir autorole (guild=%s, member=%s, role=%s).",
                member.guild.id,
                member.id,
                role.id,
            )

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
            title="ATENÇÃO",
            description=(
                "# NÃOOOOOOOOOOOOOOOOOOOOO ENVIE MENSAGENS NESTE CANAL!\n\n"
                "- Este é um canal de armadilha. Qualquer membro que enviar uma "
                "mensagem será **punido imediatamente** conforme a configuração "
                "da moderação do servidor."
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

    @tasks.loop(seconds=30)
    async def expire_temporary_bans(self) -> None:
        if self.pool is None:
            return
        now = int(discord.utils.utcnow().timestamp())
        expired = await self.pool.fetch(
            "SELECT guild_id, user_id FROM hakari_ban_history "
            "WHERE unban_at IS NOT NULL AND unban_at <= $1",
            now,
        )
        for row in expired:
            async with self._temporary_ban_lock:
                latest_unban_at = await self.pool.fetchval(
                    "SELECT unban_at FROM hakari_ban_history "
                    "WHERE guild_id = $1 AND user_id = $2",
                    row["guild_id"],
                    row["user_id"],
                )
                if latest_unban_at is None or latest_unban_at > now:
                    continue
                guild = self.bot.get_guild(row["guild_id"])
                if guild is None:
                    continue
                try:
                    await guild.unban(
                        discord.Object(id=row["user_id"]),
                        reason="Fim do banimento temporário",
                    )
                except discord.NotFound:
                    await self.pool.execute(
                        "UPDATE hakari_ban_history SET unban_at = NULL "
                        "WHERE guild_id = $1 AND user_id = $2",
                        row["guild_id"],
                        row["user_id"],
                    )
                except discord.Forbidden as error:
                    log.error(
                        "Sem permissão para retirar ban temporário do usuário %s no servidor %s: %s",
                        row["user_id"],
                        row["guild_id"],
                        error,
                    )
                except discord.HTTPException as error:
                    log.error(
                        "Falha ao retirar ban temporário do usuário %s no servidor %s: %s",
                        row["user_id"],
                        row["guild_id"],
                        error,
                    )
                else:
                    await self.pool.execute(
                        "UPDATE hakari_ban_history SET unban_at = NULL "
                        "WHERE guild_id = $1 AND user_id = $2",
                        row["guild_id"],
                        row["user_id"],
                    )

    @expire_temporary_bans.before_loop
    async def before_expire_temporary_bans(self) -> None:
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if not self.expire_temporary_bans.is_running():
            self.expire_temporary_bans.start()
        if not self.expire_staff_absences.is_running():
            self.expire_staff_absences.start()

    @tasks.loop(seconds=30)
    async def expire_staff_absences(self) -> None:
        if self.pool is None:
            return
        async with self._absence_expiry_lock:
            now = int(discord.utils.utcnow().timestamp())
            absences = await self.pool.fetch(
                """
                SELECT guild_id, user_id, reason, expires_at
                FROM hakari_staff_absences
                WHERE ended_at IS NULL AND expires_at <= $1
                ORDER BY expires_at
                LIMIT 50
                """,
                now,
            )
            for absence in absences:
                guild = self.bot.get_guild(int(absence["guild_id"]))
                if guild is None:
                    continue
                embed = discord.Embed(
                    title="Ausência da equipe encerrada",
                    description=(
                        f"<@{absence['user_id']}> concluiu o período de ausência.\n"
                        f"**Motivo registrado:** {absence['reason']}\n"
                        f"**Retorno previsto:** <t:{absence['expires_at']}:F>"
                    ),
                    color=discord.Color.green(),
                    timestamp=discord.utils.utcnow(),
                )
                if not await self._send_absence_log(guild, embed):
                    continue
                await self.pool.execute(
                    """
                    UPDATE hakari_staff_absences SET ended_at = $1
                    WHERE guild_id = $2 AND user_id = $3
                      AND ended_at IS NULL AND expires_at <= $1
                    """,
                    now,
                    int(absence["guild_id"]),
                    int(absence["user_id"]),
                )

    @expire_staff_absences.before_loop
    async def before_expire_staff_absences(self) -> None:
        await self.bot.wait_until_ready()

    async def _send_absence_log(
        self, guild: discord.Guild, embed: discord.Embed
    ) -> bool:
        menu = self.bot.get_cog("Menu")
        channel_id = (
            menu.get_value(guild.id, "staff_absence_log_channel")
            if menu is not None
            else None
        )
        channel = (
            guild.get_channel(int(channel_id))
            if channel_id and str(channel_id).isdigit()
            else None
        )
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            log.error(
                "Canal de registros de ausência não configurado ou inválido "
                "(guild=%s).",
                guild.id,
            )
            return False
        try:
            await channel.send(
                view=components_v2(embed),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            log.error(
                "Não foi possível registrar ausência em %s: %s",
                channel.id,
                error,
            )
            return False
        return True

    @app_commands.command(
        name="ausencia_painel",
        description="Publica o painel de registro de ausência da equipe.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def publish_absence_panel(
        self, interaction: discord.Interaction
    ) -> None:
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message(
                "Use este comando dentro de um servidor.",
                ephemeral=True,
            )
        menu = self.bot.get_cog("Menu")
        panel_channel_id = (
            menu.get_value(guild.id, "staff_absence_panel_channel")
            if menu is not None
            else None
        )
        panel_channel = (
            guild.get_channel(int(panel_channel_id))
            if panel_channel_id and str(panel_channel_id).isdigit()
            else None
        )
        if not isinstance(panel_channel, discord.TextChannel):
            return await interaction.response.send_message(
                "Configure o canal do painel de ausência na seção `Moderação` "
                "do `/menu`.",
                ephemeral=True,
            )
        log_channel_id = (
            menu.get_value(guild.id, "staff_absence_log_channel")
            if menu is not None
            else None
        )
        log_channel = (
            guild.get_channel(int(log_channel_id))
            if log_channel_id and str(log_channel_id).isdigit()
            else None
        )
        if not isinstance(log_channel, (discord.TextChannel, discord.Thread)):
            return await interaction.response.send_message(
                "Configure também o canal de registros de ausência no `/menu`.",
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            message = await panel_channel.send(
                view=components_v2(
                    content=(
                        "A equipe pode registrar aqui uma ausência temporária. "
                        "Somente membros com permissão de gerenciar mensagens "
                        "podem enviar o formulário."
                    ),
                    view=StaffAbsencePanelView(self),
                )
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            log.error(
                "Não foi possível publicar painel de ausência em %s: %s",
                panel_channel.id,
                error,
            )
            return await interaction.followup.send(
                f"Não consegui publicar o painel: {error}",
                ephemeral=True,
            )
        await interaction.followup.send(
            f"Painel publicado em {message.jump_url}.",
            ephemeral=True,
        )

    def _can_act(self, actor: discord.Member, target: discord.Member, guild: discord.Guild) -> tuple[bool, str]:
        """Verifica se um membro pode agir em outro"""
        if target == actor:
            return False, "<:wrong:1554659471223947324> você não pode usar punições contra si mesmo"
        if target.top_role >= actor.top_role and guild.owner_id != actor.id:
            return False, "<:wrong:1554659471223947324> você não pode agir em alguém com cargo igual ou superior ao seu"
        bot_member = guild.me
        if bot_member is None:
            return False, "Não consegui verificar meu cargo neste servidor."
        if target.top_role >= bot_member.top_role:
            return False, "<:wrong:1554659471223947324> o bot não tem cargo suficiente para agir nesse membro"
        return True, ""

    def _parse_duration(self, duration: str) -> Optional[int]:
        """Converte durações como 30s, 10m, 2h e 7d em segundos."""
        normalized = duration.strip().lower()
        units = (
            ("sec", 1),
            ("min", 60),
            ("s", 1),
            ("m", 60),
            ("h", 3600),
            ("d", 86400),
        )
        for suffix, multiplier in units:
            if normalized.endswith(suffix):
                amount = normalized[: -len(suffix)]
                if amount.isdigit() and int(amount) > 0:
                    return int(amount) * multiplier
                return None
        return None

    def _moderation_pool(self) -> Pool:
        if self.pool is None:
            raise RuntimeError("O armazenamento de moderação ainda não está disponível.")
        return self.pool

    async def _record_warning(
        self,
        guild_id: int,
        member_id: int,
        moderator_id: int,
        reason: str,
    ) -> int:
        pool = self._moderation_pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                warning_id = await connection.fetchval(
                    "INSERT INTO hakari_moderation_warnings "
                    "(guild_id, member_id, moderator_id, reason, created_at) "
                    "VALUES ($1, $2, $3, $4, $5) RETURNING id",
                    guild_id,
                    member_id,
                    moderator_id,
                    reason,
                    int(discord.utils.utcnow().timestamp()),
                )
        if warning_id is None:
            raise RuntimeError("Não foi possível recuperar o ID da advertência criada.")
        return int(warning_id)

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        if self.pool is None:
            return
        await self.pool.execute(
            """
            INSERT INTO hakari_ban_history
                (guild_id, user_id, ban_count, last_banned_at)
            VALUES ($1, $2, 1, $3)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                ban_count = hakari_ban_history.ban_count + 1,
                last_banned_at = excluded.last_banned_at
            """,
            guild.id,
            user.id,
            int(discord.utils.utcnow().timestamp()),
        )

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User) -> None:
        if self.pool is None:
            return
        await self.pool.execute(
            "UPDATE hakari_ban_history SET unban_at = NULL "
            "WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            user.id,
        )

    async def _apply_warning_punishment(
        self,
        actor: discord.Member,
        member: discord.Member,
        guild: discord.Guild,
        reason: str,
    ) -> tuple[bool, str]:
        menu = self.bot.get_cog("Menu")
        punishment = (
            menu.get_value(guild.id, "warn_additional_punishment", "none")
            if menu
            else "none"
        )
        if punishment not in WARN_PUNISHMENT_CHOICES:
            return False, "A punição adicional configurada é inválida. Revise o /menu."
        if punishment == "none":
            return True, ""

        permission_by_punishment = {
            "timeout": ("moderate_members", "silenciar"),
            "kick": ("kick_members", "expulsar"),
            "ban": ("ban_members", "banir"),
        }
        permission, action_label = permission_by_punishment[punishment]
        if not getattr(actor.guild_permissions, permission):
            return (
                False,
                f"Você precisa da permissão para {action_label} membros para aplicar "
                "a punição adicional configurada.",
            )
        bot_member = guild.me
        if bot_member is None or not getattr(
            bot_member.guild_permissions, permission
        ):
            return (
                False,
                f"Não tenho permissão para {action_label} membros.",
            )

        if punishment == "timeout":
            try:
                duration_minutes = int(
                    menu.get_value(guild.id, "warn_timeout_minutes", 10)
                    if menu
                    else 10
                )
            except (TypeError, ValueError):
                return (
                    False,
                    "A duração do silenciamento está inválida. Configure de 1 "
                    "a 40320 minutos no /menu.",
                )
            if not 1 <= duration_minutes <= 40320:
                return (
                    False,
                    "A duração do silenciamento está inválida. Configure de 1 "
                    "a 40320 minutos no /menu.",
                )
            try:
                until = discord.utils.utcnow() + datetime.timedelta(
                    minutes=duration_minutes
                )
                await member.timeout(
                    until, reason=f"Advertência por {actor}: {reason}"
                )
                return True, f"Também foi silenciado por {duration_minutes} minutos."
            except (discord.Forbidden, discord.HTTPException) as error:
                return False, f"Não foi possível aplicar a punição adicional: {error}"

        try:
            if punishment == "kick":
                await member.kick(reason=f"Advertência por {actor}: {reason}")
                return True, "Também foi expulso."
            await member.ban(reason=f"Advertência por {actor}: {reason}")
            return True, "Também foi banido."
        except (discord.Forbidden, discord.HTTPException) as error:
            return False, f"Não foi possível aplicar a punição adicional: {error}"

    # ===== WARN COMMAND =====
    @commands.command(name="warn")
    @commands.has_permissions(manage_roles=True)
    async def warn_prefix(self, ctx: commands.Context, member: discord.Member, *, reason: str = "sem motivo informado"):
        """Avisa um membro (prefixo)"""
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)

        applied, punishment_message = await self._apply_warning_punishment(
            ctx.author, member, ctx.guild, reason
        )
        warning_id = await self._record_warning(
            ctx.guild.id, member.id, ctx.author.id, reason
        )
        embed = discord.Embed(
            title="⚠️ Aviso",
            description=f"{member.mention} recebeu uma advertência.",
            color=discord.Color.gold()
        )
        embed.add_field(name="motivo", value=reason, inline=False)
        embed.add_field(name="ID da advertência", value=str(warning_id), inline=False)
        if punishment_message:
            embed.add_field(
                name=(
                    "Punição adicional"
                    if applied
                    else "Punição adicional não aplicada"
                ),
                value=punishment_message,
                inline=False,
            )
        embed.set_footer(text=f"aviso por {ctx.author}", icon_url=ctx.author.display_avatar.url)
        await ctx.send(view=components_v2(embed))

        try:
            await member.send(
                f"Você recebeu uma advertência em {ctx.guild.name}. "
                f"Motivo: {reason} "
                + (
                    punishment_message
                    if applied
                    else f"A punição adicional não foi aplicada: {punishment_message}"
                    if punishment_message
                    else ""
                )
            )
        except discord.Forbidden:
            pass

    @app_commands.command(name="warn", description="Avisa um membro")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_roles=True)
    async def warn_slash(self, interaction: discord.Interaction, member: discord.Member, reason: str = "Sem motivo informado"):
        """Avisa um membro (slash)"""
        if interaction.guild is None or not isinstance(
            interaction.user, discord.Member
        ):
            return await interaction.response.send_message(
                "Este comando só pode ser usado em um servidor.", ephemeral=True
            )
        allowed, message = self._can_act(interaction.user, member, interaction.guild)
        if not allowed:
            return await interaction.response.send_message(message, ephemeral=True)

        applied, punishment_message = await self._apply_warning_punishment(
            interaction.user, member, interaction.guild, reason
        )
        warning_id = await self._record_warning(
            interaction.guild.id, member.id, interaction.user.id, reason
        )
        embed = discord.Embed(
            title="⚠️ Aviso",
            description=f"{member.mention} recebeu uma advertência.",
            color=discord.Color.gold()
        )
        embed.add_field(name="Motivo", value=reason, inline=False)
        embed.add_field(name="ID da advertência", value=str(warning_id), inline=False)
        if punishment_message:
            embed.add_field(
                name=(
                    "Punição adicional"
                    if applied
                    else "Punição adicional não aplicada"
                ),
                value=punishment_message,
                inline=False,
            )
        embed.set_footer(text=f"Aviso por {interaction.user}", icon_url=interaction.user.display_avatar.url)
        await interaction.response.send_message(view=components_v2(embed))

        try:
            await member.send(
                f"Você recebeu uma advertência em {interaction.guild.name}. "
                f"Motivo: {reason} "
                + (
                    punishment_message
                    if applied
                    else f"A punição adicional não foi aplicada: {punishment_message}"
                    if punishment_message
                    else ""
                )
            )
        except discord.Forbidden:
            pass

    # ===== MUTE COMMAND =====
    @commands.command(name="mute")
    @commands.has_permissions(moderate_members=True)
    async def mute_prefix(self, ctx: commands.Context, member: discord.Member, duration: str, *, reason: str = "Sem motivo informado"):
        """Muta um membro (prefixo)"""
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)

        seconds = self._parse_duration(duration)
        if seconds is None:
            return await ctx.send("use uma duração válida, por exemplo: `10min`, `1h`, `30sec`")

        until = discord.utils.utcnow() + datetime.timedelta(seconds=seconds)
        try:
            await member.timeout(until, reason=reason)
        except Exception as exc:
            return await ctx.send(f"não foi possível mutar: {exc}")

        await ctx.send(f"{member.mention} foi mutado por {duration}, motivo: {reason}")

    @app_commands.command(name="mute", description="Muta um membro")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def mute_slash(self, interaction: discord.Interaction, member: discord.Member, duration: str, reason: str = "Sem motivo informado"):
        """Muta um membro (slash)"""
        allowed, message = self._can_act(interaction.user, member, interaction.guild)
        if not allowed:
            return await interaction.response.send_message(message, ephemeral=True)

        seconds = self._parse_duration(duration)
        if seconds is None:
            return await interaction.response.send_message("use uma duração válida, por exemplo: `10min`, `1h`, `30sec`.", ephemeral=True)

        until = discord.utils.utcnow() + datetime.timedelta(seconds=seconds)
        try:
            await member.timeout(until, reason=reason)
        except Exception as exc:
            return await interaction.response.send_message(f"não foi possível mutar: {exc}", ephemeral=True)

        await interaction.response.send_message(f"{member.mention} foi mutado por {duration}, motivo: {reason}")

    # ===== KICK COMMAND =====
    @commands.command(name="kick")
    @commands.has_permissions(kick_members=True)
    async def kick_prefix(self, ctx: commands.Context, member: discord.Member, *, reason: str = "sem motivo informado"):
        """Expulsa um membro (prefixo)"""
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)

        try:
            await member.kick(reason=reason)
        except Exception as exc:
            return await ctx.send(f"não foi possível expulsar: {exc}")

        await ctx.send(f"{member.mention} foi expulso, motivo: {reason}")

    @app_commands.command(name="kick", description="Expulsa um membro")
    @app_commands.checks.has_permissions(kick_members=True)
    async def kick_slash(self, interaction: discord.Interaction, member: discord.Member, reason: str = "sem motivo informado"):
        """Expulsa um membro (slash)"""
        allowed, message = self._can_act(interaction.user, member, interaction.guild)
        if not allowed:
            return await interaction.response.send_message(message, ephemeral=True)

        try:
            await member.kick(reason=reason)
        except Exception as exc:
            return await interaction.response.send_message(f"não foi possível expulsar: {exc}", ephemeral=True)

        await interaction.response.send_message(f"{member.mention} foi expulso, motivo: {reason}")

    # ===== BAN COMMAND =====
    @commands.command(name="ban")
    @commands.has_permissions(ban_members=True)
    async def ban_prefix(self, ctx: commands.Context, member: discord.Member, *, reason: str = "sem motivo informado"):
        """Bane um membro (prefixo)"""
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)

        try:
            await member.ban(reason=reason)
        except Exception as exc:
            return await ctx.send(f"não foi possível banir: {exc}")

        await ctx.send(f"{member.mention} foi banido, motivo: {reason}")

    @app_commands.command(name="ban", description="Bane um membro")
    @app_commands.checks.has_permissions(ban_members=True)
    async def ban_slash(self, interaction: discord.Interaction, member: discord.Member, reason: str = "sem motivo informado"):
        """Bane um membro (slash)"""
        allowed, message = self._can_act(interaction.user, member, interaction.guild)
        if not allowed:
            return await interaction.response.send_message(message, ephemeral=True)

        try:
            await member.ban(reason=reason)
        except Exception as exc:
            return await interaction.response.send_message(f"mão foi possível banir: {exc}", ephemeral=True)

        await interaction.response.send_message(f"{member.mention} foi banido, motivo: {reason}")

    @commands.hybrid_command(name="addcargo", description="Adiciona um cargo a um membro")
    @commands.has_permissions(manage_roles=True)
    @app_commands.checks.has_permissions(manage_roles=True)
    @app_commands.guild_only()
    async def addcargo(
        self,
        ctx: commands.Context,
        member: discord.Member,
        role: discord.Role,
    ) -> None:
        guild = ctx.guild
        if guild is None or not isinstance(ctx.author, discord.Member):
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        if role.is_default() or role.managed:
            return await ctx.send("Não é possível atribuir esse cargo.")
        if guild.owner_id != ctx.author.id and role >= ctx.author.top_role:
            return await ctx.send("Seu cargo precisa estar acima do cargo selecionado.")
        bot_member = guild.me
        if bot_member is None or role >= bot_member.top_role:
            return await ctx.send("Meu cargo precisa estar acima do cargo selecionado.")
        if role in member.roles:
            return await ctx.send(f"{member.mention} já possui {role.mention}.")
        try:
            await member.add_roles(role, reason=f"Cargo adicionado por {ctx.author}")
        except discord.Forbidden:
            return await ctx.send("Não tenho permissão para atribuir esse cargo.")
        except discord.HTTPException as error:
            log.warning("Falha ao atribuir cargo %s a %s: %s", role.id, member.id, error)
            return await ctx.send(f"Não foi possível atribuir o cargo: {error}")
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Cargo adicionado",
                    description=f"{role.mention} foi atribuído a {member.mention}.",
                    color=discord.Color.green(),
                )
            )
        )

    @commands.hybrid_command(name="addemoji", description="Adiciona um emoji ao servidor")
    @commands.has_permissions(manage_emojis_and_stickers=True)
    @app_commands.checks.has_permissions(manage_emojis_and_stickers=True)
    @app_commands.guild_only()
    @app_commands.describe(attachment="Imagem/GIF anexado ao comando", name="Nome inicial do emoji")
    async def addemoji(
        self,
        ctx: commands.Context,
        attachment: discord.Attachment,
        name: str | None = None,
    ) -> None:
        guild = ctx.guild
        if guild is None:
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        if ctx.interaction is not None:
            return await ctx.interaction.response.send_modal(
                AssetCreationModal(
                    guild,
                    attachment,
                    sticker=False,
                    initial_name=name,
                )
            )
        emoji_name = name or attachment.filename.rsplit(".", 1)[0]
        try:
            await guild.create_custom_emoji(
                name=emoji_name,
                image=await attachment.read(),
                reason=f"Criado por {ctx.author}",
            )
        except discord.Forbidden:
            return await ctx.send("O Discord negou a criação. Verifique a permissão do bot.")
        except discord.HTTPException as error:
            log.warning("Falha ao criar emoji no servidor %s: %s", guild.id, error)
            return await ctx.send(f"Não foi possível criar o emoji: {error}")
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Emoji criado",
                    description=f"`{emoji_name}` foi adicionado ao servidor.",
                    color=discord.Color.green(),
                )
            )
        )

    @commands.hybrid_command(name="addsticker", description="Adiciona um sticker ao servidor")
    @commands.has_permissions(manage_emojis_and_stickers=True)
    @app_commands.checks.has_permissions(manage_emojis_and_stickers=True)
    @app_commands.guild_only()
    @app_commands.describe(attachment="Imagem/GIF anexado ao comando", name="Nome inicial do sticker")
    async def addsticker(
        self,
        ctx: commands.Context,
        attachment: discord.Attachment,
        name: str | None = None,
    ) -> None:
        guild = ctx.guild
        if guild is None:
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        if ctx.interaction is not None:
            return await ctx.interaction.response.send_modal(
                AssetCreationModal(
                    guild,
                    attachment,
                    sticker=True,
                    initial_name=name,
                )
            )
        sticker_name = name or attachment.filename.rsplit(".", 1)[0]
        sticker_file = discord.File(
            io.BytesIO(await attachment.read()),
            filename=attachment.filename,
        )
        try:
            try:
                await guild.create_sticker(
                    name=sticker_name,
                    description="Sticker do servidor",
                    emoji="🙂",
                    file=sticker_file,
                    reason=f"Criado por {ctx.author}",
                )
            except discord.Forbidden:
                return await ctx.send(
                    "O Discord negou a criação. Verifique a permissão do bot."
                )
            except discord.HTTPException as error:
                log.warning("Falha ao criar sticker no servidor %s: %s", guild.id, error)
                return await ctx.send(f"Não foi possível criar o sticker: {error}")
        finally:
            sticker_file.close()
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Sticker criado",
                    description=f"`{sticker_name}` foi adicionado ao servidor.",
                    color=discord.Color.green(),
                )
            )
        )

    @commands.hybrid_command(name="adv", description="Adverte um membro")
    @commands.has_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def adv(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "Sem motivo informado",
    ) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)
        warning_id = await self._record_warning(
            ctx.guild.id, member.id, ctx.author.id, reason
        )
        embed = discord.Embed(
            title="Advertência aplicada",
            description=f"{member.mention} recebeu uma advertência.",
            color=discord.Color.gold(),
        )
        embed.add_field(name="Motivo", value=reason, inline=False)
        embed.add_field(name="ID da advertência", value=str(warning_id), inline=False)
        await ctx.send(view=components_v2(embed))

    @commands.hybrid_command(name="advrm", description="Remove uma advertência de um membro")
    @commands.has_permissions(moderate_members=True)
    @app_commands.checks.has_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def advrm(
        self,
        ctx: commands.Context,
        member: discord.Member,
        warning_id: int | None = None,
    ) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)
        pool = self._moderation_pool()
        if warning_id is None:
            warning = await pool.fetchrow(
                "SELECT id FROM hakari_moderation_warnings "
                "WHERE guild_id = $1 AND member_id = $2 ORDER BY id DESC LIMIT 1",
                ctx.guild.id,
                member.id,
            )
        else:
            warning = await pool.fetchrow(
                "SELECT id FROM hakari_moderation_warnings "
                "WHERE guild_id = $1 AND member_id = $2 AND id = $3",
                ctx.guild.id,
                member.id,
                warning_id,
            )
        if warning is None:
            return await ctx.send("Não encontrei advertências para remover.")
        await pool.execute(
            "DELETE FROM hakari_moderation_warnings WHERE id = $1 AND guild_id = $2",
            warning["id"],
            ctx.guild.id,
        )
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Advertência removida",
                    description=(
                        f"A advertência `{warning['id']}` de {member.mention} foi removida."
                    ),
                    color=discord.Color.green(),
                )
            )
        )

    @commands.hybrid_command(name="bantempo", description="Bane um membro por tempo determinado")
    @commands.has_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.guild_only()
    @app_commands.describe(duration="Duração: 30s, 10m, 2h ou 7d")
    async def bantempo(
        self,
        ctx: commands.Context,
        member: discord.Member,
        duration: str,
        *,
        reason: str = "Sem motivo informado",
    ) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)
        seconds = self._parse_duration(duration)
        if seconds is None:
            return await ctx.send("Duração inválida. Use, por exemplo, `30s`, `10m`, `2h` ou `7d`.")
        now = discord.utils.utcnow()
        try:
            unban_at = now + datetime.timedelta(seconds=seconds)
        except OverflowError:
            return await ctx.send("A duração informada é longa demais.")
        async with self._temporary_ban_lock:
            await self._moderation_pool().execute(
                """
                INSERT INTO hakari_ban_history
                    (guild_id, user_id, ban_count, last_banned_at, unban_at)
                VALUES ($1, $2, 0, $3, $4)
                ON CONFLICT(guild_id, user_id) DO UPDATE SET
                    unban_at = excluded.unban_at
                """,
                ctx.guild.id,
                member.id,
                int(now.timestamp()),
                int(unban_at.timestamp()),
            )
            try:
                await ctx.guild.ban(member, reason=reason)
            except discord.Forbidden:
                await self._moderation_pool().execute(
                    "UPDATE hakari_ban_history SET unban_at = NULL "
                    "WHERE guild_id = $1 AND user_id = $2",
                    ctx.guild.id,
                    member.id,
                )
                return await ctx.send("Não tenho permissão para banir este membro.")
            except discord.HTTPException as error:
                await self._moderation_pool().execute(
                    "UPDATE hakari_ban_history SET unban_at = NULL "
                    "WHERE guild_id = $1 AND user_id = $2",
                    ctx.guild.id,
                    member.id,
                )
                log.warning("Falha ao banir temporariamente %s: %s", member.id, error)
                return await ctx.send(f"Não foi possível aplicar o banimento: {error}")
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Banimento temporário aplicado",
                    description=f"{member.mention} será desbanido <t:{int(unban_at.timestamp())}:F>.",
                    color=discord.Color.orange(),
                ).add_field(name="Motivo", value=reason, inline=False)
            )
        )

    @commands.hybrid_command(name="infoban", description="Mostra informações do banimento de um usuário")
    @commands.has_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.guild_only()
    async def infoban(self, ctx: commands.Context, user: discord.User) -> None:
        guild = ctx.guild
        if guild is None:
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        try:
            ban_entry = await guild.fetch_ban(user)
        except discord.NotFound:
            return await ctx.send(f"{user} não está banido neste servidor.")
        except discord.Forbidden:
            return await ctx.send("Não tenho permissão para consultar os banimentos.")
        except discord.HTTPException as error:
            log.warning("Falha ao consultar banimento de %s: %s", user.id, error)
            return await ctx.send(f"Não foi possível consultar o banimento: {error}")

        row = await self._moderation_pool().fetchrow(
            "SELECT ban_count, last_banned_at, unban_at FROM hakari_ban_history "
            "WHERE guild_id = $1 AND user_id = $2",
            guild.id,
            user.id,
        )
        ban_time = (
            int(row["last_banned_at"])
            if row is not None
            else int(discord.utils.utcnow().timestamp())
        )
        ban_count = int(row["ban_count"]) if row is not None else 0
        audit_available = True
        audit_count = 0
        try:
            async for entry in guild.audit_logs(
                limit=1000, action=discord.AuditLogAction.ban
            ):
                if getattr(entry.target, "id", None) == user.id:
                    if audit_count == 0:
                        ban_time = int(entry.created_at.timestamp())
                    audit_count += 1
        except discord.Forbidden:
            audit_available = False
        ban_count = max(ban_count, audit_count)

        description = (
            f"**Usuário:** {user.mention} (`{user.id}`)\n"
            f"**Banido em:** <t:{ban_time}:F>\n"
            f"**Banimentos registrados:** {ban_count or 'Sem histórico local'}"
        )
        if row is not None and row["unban_at"] is not None:
            description += f"\n**Desbanimento previsto:** <t:{row['unban_at']}:F>"
        elif row is not None and row["unban_at"] is None:
            description += "\n**Duração:** Permanente"
        if not audit_available:
            description += "\n-# Não tenho acesso ao registro de auditoria do servidor."
        embed = discord.Embed(
            title="Informações do banimento",
            description=description,
            color=discord.Color.red(),
        )
        if ban_entry.reason:
            embed.add_field(name="Motivo", value=ban_entry.reason, inline=False)
        await ctx.send(view=components_v2(embed))

    @commands.hybrid_command(name="unban", description="Remove o banimento de um usuário")
    @commands.has_permissions(ban_members=True)
    @app_commands.checks.has_permissions(ban_members=True)
    @app_commands.guild_only()
    async def unban(
        self,
        ctx: commands.Context,
        user: discord.User,
        *,
        reason: str = "Sem motivo informado",
    ) -> None:
        if ctx.guild is None:
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        try:
            await ctx.guild.unban(user, reason=reason)
        except discord.NotFound:
            return await ctx.send(f"{user} não está banido neste servidor.")
        except discord.Forbidden:
            return await ctx.send("Não tenho permissão para remover banimentos.")
        except discord.HTTPException as error:
            log.warning("Falha ao desbanir %s: %s", user.id, error)
            return await ctx.send(f"Não foi possível remover o banimento: {error}")
        await self._moderation_pool().execute(
            "UPDATE hakari_ban_history SET unban_at = NULL "
            "WHERE guild_id = $1 AND user_id = $2",
            ctx.guild.id,
            user.id,
        )
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Usuário desbanido",
                    description=f"{user.mention} foi desbanido.",
                    color=discord.Color.green(),
                )
            )
        )

    @commands.hybrid_command(name="lock", description="Bloqueia mensagens de @everyone neste canal")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True)
    @app_commands.guild_only()
    async def lock(self, ctx: commands.Context) -> None:
        guild = ctx.guild
        channel = ctx.channel
        if guild is None or not isinstance(channel, discord.TextChannel):
            return await ctx.send("Use este comando em um canal de texto do servidor.")
        overwrite = channel.overwrites_for(guild.default_role)
        overwrite.send_messages = False
        try:
            await channel.set_permissions(
                guild.default_role,
                overwrite=overwrite,
                reason=f"Canal bloqueado por {ctx.author}",
            )
        except discord.Forbidden:
            return await ctx.send("Não tenho permissão para alterar este canal.")
        except discord.HTTPException as error:
            log.warning("Falha ao bloquear canal %s: %s", channel.id, error)
            return await ctx.send(f"Não foi possível bloquear o canal: {error}")
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Canal bloqueado",
                    description=f"@everyone não pode mais enviar mensagens em {channel.mention}.",
                    color=discord.Color.orange(),
                )
            )
        )

    @commands.hybrid_command(name="unlock", description="Libera mensagens de @everyone neste canal")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True)
    @app_commands.guild_only()
    async def unlock(self, ctx: commands.Context) -> None:
        guild = ctx.guild
        channel = ctx.channel
        if guild is None or not isinstance(channel, discord.TextChannel):
            return await ctx.send("Use este comando em um canal de texto do servidor.")
        overwrite = channel.overwrites_for(guild.default_role)
        overwrite.send_messages = True
        try:
            await channel.set_permissions(
                guild.default_role,
                overwrite=overwrite,
                reason=f"Canal liberado por {ctx.author}",
            )
        except discord.Forbidden:
            return await ctx.send("Não tenho permissão para alterar este canal.")
        except discord.HTTPException as error:
            log.warning("Falha ao liberar canal %s: %s", channel.id, error)
            return await ctx.send(f"Não foi possível liberar o canal: {error}")
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Canal liberado",
                    description=f"@everyone pode enviar mensagens em {channel.mention}.",
                    color=discord.Color.green(),
                )
            )
        )

    @commands.hybrid_command(name="mutecall", description="Silencia um membro na chamada de voz")
    @commands.has_permissions(mute_members=True)
    @app_commands.checks.has_permissions(mute_members=True)
    @app_commands.guild_only()
    async def mutecall(
        self,
        ctx: commands.Context,
        member: discord.Member,
        *,
        reason: str = "Sem motivo informado",
    ) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)
        if member.voice is None or member.voice.channel is None:
            return await ctx.send("Este membro não está em uma chamada de voz.")
        try:
            await member.edit(mute=True, reason=reason)
        except discord.Forbidden:
            return await ctx.send("Não tenho permissão para silenciar este membro na chamada.")
        except discord.HTTPException as error:
            log.warning("Falha ao silenciar em chamada %s: %s", member.id, error)
            return await ctx.send(f"Não foi possível silenciar o membro: {error}")
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Membro silenciado na chamada",
                    description=f"{member.mention} foi silenciado em {member.voice.channel.mention}.",
                    color=discord.Color.orange(),
                )
            )
        )

    @commands.hybrid_command(name="unmute", description="Remove o silêncio de um membro na chamada")
    @commands.has_permissions(mute_members=True)
    @app_commands.checks.has_permissions(mute_members=True)
    @app_commands.guild_only()
    async def unmute(self, ctx: commands.Context, member: discord.Member) -> None:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        allowed, message = self._can_act(ctx.author, member, ctx.guild)
        if not allowed:
            return await ctx.send(message)
        if member.voice is None or member.voice.channel is None:
            return await ctx.send("Este membro não está em uma chamada de voz.")
        try:
            await member.edit(mute=False, reason=f"Silêncio removido por {ctx.author}")
        except discord.Forbidden:
            return await ctx.send("Não tenho permissão para remover o silêncio deste membro.")
        except discord.HTTPException as error:
            log.warning("Falha ao remover silêncio em chamada %s: %s", member.id, error)
            return await ctx.send(f"Não foi possível remover o silêncio: {error}")
        await ctx.send(
            view=components_v2(
                discord.Embed(
                    title="Silêncio removido",
                    description=f"{member.mention} pode falar novamente na chamada.",
                    color=discord.Color.green(),
                )
            )
        )

    @commands.hybrid_command(name="nukechat", description="Recria o canal após confirmação")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    @app_commands.checks.has_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True)
    @app_commands.guild_only()
    async def nukechat(self, ctx: commands.Context) -> None:
        if not isinstance(ctx.channel, discord.TextChannel):
            return await ctx.send("Use este comando em um canal de texto.")
        await ctx.send(
            "Isso clonará o canal e excluirá o atual. A ação não pode ser desfeita. Confirmar?",
            view=NukeChannelView(ctx.channel, ctx.author.id),
        )


async def setup(bot):
    await bot.add_cog(Admin(bot))
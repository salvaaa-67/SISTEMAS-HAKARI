import logging
import platform
import random
import time

import discord
from discord.ext import commands
from discord import app_commands

from .components_v2 import ComponentsV2View, components_v2

log = logging.getLogger(__name__)


class HelpPager(ComponentsV2View):
    def __init__(self, pages: list[str]) -> None:
        super().__init__(timeout=180)
        self.pages = pages
        self.page_index = 0
        self.previous_button = discord.ui.Button(
            label="Anterior",
            style=discord.ButtonStyle.secondary,
            disabled=True,
        )
        self.next_button = discord.ui.Button(
            label="Próxima",
            style=discord.ButtonStyle.primary,
            disabled=len(pages) <= 1,
        )
        self.previous_button.callback = self.previous_page
        self.next_button.callback = self.next_page
        self.add_item(self.previous_button)
        self.add_item(self.next_button)
        self.set_message(content=self.pages[0])

    async def previous_page(self, interaction: discord.Interaction) -> None:
        await self.change_page(interaction, -1)

    async def next_page(self, interaction: discord.Interaction) -> None:
        await self.change_page(interaction, 1)

    async def change_page(
        self, interaction: discord.Interaction, offset: int
    ) -> None:
        self.page_index = (self.page_index + offset) % len(self.pages)
        self.previous_button.disabled = self.page_index == 0
        self.next_button.disabled = self.page_index == len(self.pages) - 1
        self.set_message(content=self.pages[self.page_index])
        await interaction.response.edit_message(view=self)


class ServerInfo(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="serverinfo")
    async def serverinfo_prefix(self, ctx):
        """Exibe informações do servidor (prefixo)"""
        guild = ctx.guild

        embed = discord.Embed(
            title=f"🏰 {guild.name}",
            color=discord.Color.orange()
        )

        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        if guild.banner:
            embed.set_image(url=guild.banner.url)

        embed.add_field(
            name="👑 Dono com Posse",
            value=str(guild.owner),
            inline=False
        )

        embed.add_field(
            name="👥 Membros",
            value=guild.member_count or 0,
            inline=True
        )
        embed.add_field(name="🆔 ID", value=str(guild.id), inline=True)
        embed.add_field(name="📚 Canais", value=len(guild.channels), inline=True)
        embed.add_field(name="🎭 Cargos", value=len(guild.roles), inline=True)

        embed.add_field(
            name="🚀 Boosts",
            value=guild.premium_subscription_count,
            inline=True
        )

        embed.add_field(
            name="⭐ Nível Boost",
            value=guild.premium_tier,
            inline=True
        )

        embed.add_field(
            name="📆 Criado em",
            value=guild.created_at.strftime("%d/%m/%Y"),
            inline=False
        )

        await ctx.send(view=components_v2(embed))

    @app_commands.command(name="serverinfo", description="Exibe informações do servidor")
    async def serverinfo_slash(self, interaction: discord.Interaction):
        """Exibe informações do servidor (slash)"""
        guild = interaction.guild

        embed = discord.Embed(
            title=f"🏰 {guild.name}",
            color=discord.Color.orange()
        )

        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)

        if guild.banner:
            embed.set_image(url=guild.banner.url)

        embed.add_field(
            name="👑 Dono com Posse",
            value=str(guild.owner),
            inline=False
        )

        embed.add_field(
            name="👥 Membros",
            value=guild.member_count or 0,
            inline=True
        )
        embed.add_field(name="🆔 ID", value=str(guild.id), inline=True)
        embed.add_field(name="📚 Canais", value=len(guild.channels), inline=True)
        embed.add_field(name="🎭 Cargos", value=len(guild.roles), inline=True)

        embed.add_field(
            name="🚀 Boosts",
            value=guild.premium_subscription_count,
            inline=True
        )

        embed.add_field(
            name="⭐ Nível Boost",
            value=guild.premium_tier,
            inline=True
        )

        embed.add_field(
            name="📆 Criado em",
            value=guild.created_at.strftime("%d/%m/%Y"),
            inline=False
        )

        await interaction.response.send_message(view=components_v2(embed))


class UserInfo(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(name="userinfo", description="Exibe informações detalhadas de um usuário")
    @app_commands.guild_only()
    async def userinfo(
        self,
        ctx: commands.Context,
        member: discord.Member | None = None,
    ) -> None:
        member = member or ctx.author
        if not isinstance(member, discord.Member):
            return await ctx.send("Use este comando em um servidor para consultar cargos e data de entrada.")
        embed = discord.Embed(
            title=f"Informações de {member}",
            color=discord.Color.blue(),
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(
            name="Avatar",
            value=f"[Abrir imagem]({member.display_avatar.url})",
            inline=True,
        )
        embed.add_field(name="ID", value=str(member.id), inline=True)
        embed.add_field(
            name="Conta criada",
            value=f"<t:{int(member.created_at.timestamp())}:F>",
            inline=True,
        )
        if member.joined_at is not None:
            embed.add_field(
                name="Entrou no servidor",
                value=f"<t:{int(member.joined_at.timestamp())}:F>",
                inline=True,
            )
        embed.add_field(name="Bot", value="Sim" if member.bot else "Não", inline=True)
        roles = [role.mention for role in reversed(member.roles) if not role.is_default()]
        embed.add_field(
            name=f"Cargos ({len(roles)})",
            value=", ".join(roles)[:1024] or "Nenhum",
            inline=False,
        )

        try:
            profile = await self.bot.fetch_user(member.id)
        except discord.HTTPException as error:
            log.warning("Falha ao carregar o perfil de %s: %s", member.id, error)
            embed.add_field(
                name="Perfil",
                value="Não foi possível carregar o banner e as cores do perfil.",
                inline=False,
            )
        else:
            if profile.banner is not None:
                embed.set_image(url=profile.banner.url)
                embed.add_field(name="Banner", value="Exibido acima", inline=True)
            profile_colors: list[str] = []
            seen_colors: set[int] = set()
            for label, attribute in (
                ("Cor do perfil", "accent_color"),
                ("Cor principal", "primary_color"),
                ("Cor secundária", "secondary_color"),
                ("Cor terciária", "tertiary_color"),
            ):
                color = getattr(profile, attribute, None)
                if color is None or color.value in seen_colors:
                    continue
                seen_colors.add(color.value)
                profile_colors.append(f"{label}: `#{color.value:06X}`")
            if profile_colors:
                embed.add_field(
                    name="Cores do perfil",
                    value="\n".join(profile_colors),
                    inline=False,
                )

        await ctx.send(view=components_v2(embed))


class Utilities(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def uptime(self) -> str:
        seconds = max(
            0,
            int(time.monotonic() - getattr(self.bot, "started_at", time.monotonic())),
        )
        days, remainder = divmod(seconds, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{days}d {hours}h {minutes}min {seconds}s"

    def _help_pages(self) -> list[str]:
        category_names = {
            "Admin": "Moderação",
            "Relationship": "Utilidades",
            "ServerInfo": "Servidor",
            "UserInfo": "Usuários",
            "Utilities": "Utilidades",
            "AFK": "Utilidades",
        }
        groups: dict[str, list[str]] = {}
        hybrid_names: set[str] = set()
        prefix = self.bot.command_prefix
        if not isinstance(prefix, str):
            prefix = prefix[0] if prefix else ","

        for command in sorted(self.bot.commands, key=lambda item: item.name):
            if command.hidden:
                continue
            category = category_names.get(command.cog_name or "", command.cog_name or "Outros")
            description = (
                command.help
                or getattr(getattr(command, "app_command", None), "description", None)
                or "Sem descrição"
            )
            slash = getattr(command, "app_command", None)
            suffix = f" · `/{command.qualified_name}`" if slash is not None else ""
            groups.setdefault(category, []).append(
                f"`{prefix}{command.qualified_name}`{suffix} — {description}"
            )
            if slash is not None:
                hybrid_names.add(command.qualified_name)

        def add_app_commands(
            command: app_commands.Command | app_commands.Group,
            parent: str = "",
        ) -> None:
            qualified_name = f"{parent} {command.name}".strip()
            if isinstance(command, app_commands.Group):
                for child in command.commands:
                    add_app_commands(child, qualified_name)
                return
            if qualified_name in hybrid_names:
                return
            binding = getattr(command, "binding", None)
            cog_name = type(binding).__name__ if binding is not None else ""
            category = category_names.get(cog_name, cog_name or "Comandos de barra")
            description = command.description or "Sem descrição"
            groups.setdefault(category, []).append(
                f"`/{qualified_name}` — {description}"
            )

        for command in self.bot.tree.get_commands():
            if isinstance(command, (app_commands.Command, app_commands.Group)):
                add_app_commands(command)

        sections = [
            f"## {category}\n" + "\n".join(sorted(lines))
            for category, lines in sorted(groups.items())
        ]
        pages: list[str] = []
        current = "# Ajuda do bot\n"
        for section in sections:
            if len(current) + len(section) + 2 > 3500:
                if current.strip() != "# Ajuda do bot":
                    pages.append(current.rstrip())
                current = "# Ajuda do bot\n"
            if len(current) + len(section) + 2 > 3500:
                lines = section.splitlines()
                header = lines[0]
                current += header + "\n"
                for line in lines[1:]:
                    if len(current) + len(line) + 1 > 3500:
                        pages.append(current.rstrip())
                        current = "# Ajuda do bot (continuação)\n" + header + "\n"
                    current += line + "\n"
            else:
                current += section + "\n\n"
        if current.strip() != "# Ajuda do bot":
            pages.append(current.rstrip())
        return pages or ["# Ajuda do bot\nNenhum comando disponível."]

    @commands.command(name="ping")
    async def ping_prefix(self, ctx):
        """Exibe a latência da API do Discord (prefixo)"""
        latency = round(self.bot.latency * 1000)

        embed = discord.Embed(
            title="🏓 PONG PORRA!",
            description=(
                f"eu respondo seus comandos em até: **{latency} milissegundos**!\n"
                f"**Uptime:** {self.uptime()}"
            ),
            color=(
                discord.Color.green()
                if latency < 100
                else discord.Color.yellow()
                if latency < 200
                else discord.Color.red()
            )
        )

        await ctx.send(view=components_v2(embed))

    @app_commands.command(
        name="ping",
        description="Exibe a latência da API do Discord"
    )
    async def ping_slash(self, interaction: discord.Interaction):
        """Exibe a latência da API do Discord (slash)"""
        latency = round(self.bot.latency * 1000)

        embed = discord.Embed(
            title="🏓 Pong!",
            description=(
                f"Eu respondo seus comandos em até: **{latency} milissegundos**.\n"
                f"**Uptime:** {self.uptime()}"
            ),
            color=(
                discord.Color.green()
                if latency < 100
                else discord.Color.yellow()
                if latency < 200
                else discord.Color.red()
            )
        )

        await interaction.response.send_message(view=components_v2(embed))

    @app_commands.command(
        name="channelinfo",
        description="Mostra informações do canal selecionado ou atual.",
    )
    @app_commands.guild_only()
    async def channelinfo(
        self,
        interaction: discord.Interaction,
        channel: discord.abc.GuildChannel | None = None,
    ) -> None:
        channel = channel or interaction.channel
        if not isinstance(channel, discord.abc.GuildChannel):
            return await interaction.response.send_message(
                "Selecione um canal deste servidor.",
                ephemeral=True,
            )
        category = channel.category
        details = [
            f"**ID:** `{channel.id}`",
            f"**Tipo:** {channel.type.name.replace('_', ' ').title()}",
            f"**Criado:** <t:{int(channel.created_at.timestamp())}:F>",
            (
                f"**Categoria:** {category.name} (`{category.id}`)"
                if category is not None
                else "**Categoria:** Nenhuma"
            ),
        ]
        if isinstance(channel, discord.TextChannel):
            details.extend(
                (
                    f"**Tópico:** {channel.topic or 'Não definido'}",
                    f"**NSFW:** {'Sim' if channel.nsfw else 'Não'}",
                    f"**Sincronizado com categoria:** "
                    f"{'Sim' if channel.permissions_synced else 'Não'}",
                )
            )
        elif isinstance(channel, discord.VoiceChannel):
            details.extend(
                (
                    f"**Limite de participantes:** "
                    f"{channel.user_limit or 'Sem limite'}",
                    f"**Bitrate:** {channel.bitrate // 1000} kbps",
                )
            )
        await interaction.response.send_message(
            view=components_v2(
                discord.Embed(
                    title=f"Canal · {channel.name}",
                    description="\n".join(details),
                    color=discord.Color.blurple(),
                )
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="membercount",
        description="Mostra quantos membros e bots há no servidor.",
    )
    @app_commands.guild_only()
    async def membercount(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message(
                "Use este comando em um servidor.",
                ephemeral=True,
            )
        cached_members = guild.members
        humans = sum(not member.bot for member in cached_members)
        bots = len(cached_members) - humans
        await interaction.response.send_message(
            view=components_v2(
                discord.Embed(
                    title=f"Membros · {guild.name}",
                    description=(
                        f"**Total no servidor:** {guild.member_count or 0:,}\n"
                        f"**Humanos em cache:** {humans:,}\n"
                        f"**Bots em cache:** {bots:,}"
                    ),
                    color=discord.Color.blurple(),
                )
            )
        )

    @app_commands.command(
        name="stats",
        description="Mostra estatísticas do bot e do servidor.",
    )
    @app_commands.guild_only()
    async def stats(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message(
                "Use este comando em um servidor.",
                ephemeral=True,
            )
        process_memory = getattr(self.bot, "process_memory_used_mb", None)
        details = [
            f"**Latência:** {round(self.bot.latency * 1000)} ms",
            f"**Uptime:** {self.uptime()}",
            f"**Servidores conectados:** {len(self.bot.guilds):,}",
            f"**Membros neste servidor:** {guild.member_count or 0:,}",
            f"**Usuários em cache:** {len(self.bot.users):,}",
            f"**Python:** {platform.python_version()}",
        ]
        if isinstance(process_memory, (int, float)):
            details.append(f"**Memória do processo:** {process_memory:,.1f} MB")
        await interaction.response.send_message(
            view=components_v2(
                discord.Embed(
                    title="Estatísticas do bot",
                    description="\n".join(details),
                    color=discord.Color.blurple(),
                )
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="suggestion",
        description="Recebe uma sugestão para começar a participar do servidor.",
    )
    @app_commands.guild_only()
    async def suggestion(self, interaction: discord.Interaction) -> None:
        suggestions = (
            "Confira as regras e os canais importantes para conhecer a comunidade.",
            "Apresente-se em um canal apropriado e conte um pouco sobre seus interesses.",
            "Explore os canais e escolha os assuntos de que você mais gosta.",
            "Se tiver dúvidas, procure o canal de suporte ou peça ajuda à equipe.",
            "Participe de uma conversa recente para conhecer outros membros.",
        )
        await interaction.response.send_message(
            view=components_v2(
                discord.Embed(
                    title="Sugestão para participar",
                    description=random.choice(suggestions),
                    color=discord.Color.blurple(),
                )
            ),
            ephemeral=True,
        )

    @commands.hybrid_command(name="ajuda", description="Exibe todos os comandos separados por categoria")
    async def ajuda(self, ctx: commands.Context) -> None:
        await ctx.send(view=HelpPager(self._help_pages()))

    @commands.hybrid_command(name="ship", description="Calcula a compatibilidade de duas pessoas")
    async def ship(
        self,
        ctx: commands.Context,
        first: discord.Member,
        second: discord.Member,
    ) -> None:
        percentage = random.randint(1, 100)
        if percentage < 20:
            reaction = "🚫 Nem com muita sorte!"
            color = discord.Color.dark_red()
        elif percentage < 40:
            reaction = "😬 Vai ser complicado."
            color = discord.Color.red()
        elif percentage < 60:
            reaction = "🙂 Talvez role uma amizade."
            color = discord.Color.orange()
        elif percentage < 80:
            reaction = "💛 Tem potencial!"
            color = discord.Color.gold()
        else:
            reaction = "💞 Casal perfeito!"
            color = discord.Color.magenta()
        embed = discord.Embed(
            title="Ship de casal",
            description=(
                f"{first.mention} + {second.mention}\n\n"
                f"**Compatibilidade: {percentage}%**\n{reaction}"
            ),
            color=color,
        )
        await ctx.send(view=components_v2(embed))

    @commands.hybrid_command(name="roleta", description="Escolhe aleatoriamente entre 1 e 20 opções")
    @app_commands.describe(options="Separe as opções com | (exemplo: pizza | sushi | hambúrguer)")
    async def roleta(self, ctx: commands.Context, *, options: str) -> None:
        choices = [choice.strip() for choice in options.replace("\n", "|").split("|") if choice.strip()]
        if not 1 <= len(choices) <= 20:
            return await ctx.send("Informe de 1 a 20 opções, separadas por `|`.")
        selected = random.choice(choices)
        embed = discord.Embed(
            title="Roleta",
            description=f"🎯 A opção sorteada foi: **{selected}**",
            color=discord.Color.blurple(),
        )
        await ctx.send(view=components_v2(embed))

    @commands.hybrid_command(name="serverinvite", description="Mostra o convite mais usado do servidor")
    @app_commands.guild_only()
    async def serverinvite(self, ctx: commands.Context) -> None:
        guild = ctx.guild
        if guild is None:
            return await ctx.send("Este comando só pode ser usado em um servidor.")
        if guild.vanity_url is not None:
            invite_url = guild.vanity_url
            invite_details = "Convite personalizado do servidor."
        else:
            try:
                invites = await guild.invites()
            except discord.Forbidden:
                return await ctx.send(
                    "Não tenho permissão para consultar os convites deste servidor."
                )
            except discord.HTTPException as error:
                log.warning("Falha ao consultar convites do servidor %s: %s", guild.id, error)
                return await ctx.send(f"Não foi possível consultar os convites: {error}")
            if not invites:
                return await ctx.send("Este servidor não possui convites ativos.")
            most_used = max(invites, key=lambda invite: invite.uses or 0)
            invite_url = most_used.url
            invite_details = f"Convite ativo mais usado ({most_used.uses or 0} usos)."
        embed = discord.Embed(
            title="Convite do servidor",
            description=f"[Entrar no servidor]({invite_url})\n{invite_details}",
            color=discord.Color.green(),
        )
        await ctx.send(view=components_v2(embed))

async def setup(bot):
    await bot.add_cog(ServerInfo(bot))
    await bot.add_cog(UserInfo(bot))
    await bot.add_cog(Utilities(bot))

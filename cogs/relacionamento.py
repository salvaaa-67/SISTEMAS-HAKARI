import logging

import asyncpg
import discord
from discord import app_commands
from discord.ext import commands

from .components_v2 import (
    ComponentsV2View,
    hot_reload_interaction_check,
)
from .database import DatabaseUnavailable, Pool, create_pool

log = logging.getLogger(__name__)


class MarriageProposalView(ComponentsV2View):
    def __init__(
        self,
        relationship: "Relationship",
        guild_id: int,
        proposer: discord.Member,
        recipient: discord.Member,
    ) -> None:
        super().__init__(timeout=120)
        self.relationship = relationship
        self.guild_id = guild_id
        self.proposer = proposer
        self.recipient = recipient
        self.message: discord.Message | None = None
        self.accept_button = discord.ui.Button(
            label="Aceitar",
            style=discord.ButtonStyle.success,
            emoji="💍",
        )
        self.decline_button = discord.ui.Button(
            label="Recusar",
            style=discord.ButtonStyle.danger,
            emoji="💔",
        )
        self.accept_button.callback = self.accept
        self.decline_button.callback = self.decline
        self.add_item(self.accept_button)
        self.add_item(self.decline_button)
        self.set_message(
            content=(
                f"{recipient.mention}! {proposer.mention} deseja se casar com "
                "você.\n\n"
                "Você aceita construir uma vida juntos?\n"
                "Decida em até 2 minutos!"
            )
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await hot_reload_interaction_check(interaction):
            return False
        if interaction.user.id != self.recipient.id:
            await interaction.response.send_message(
                "Esse pedido só pode ser respondido pela pessoa fofinha que recebeu o convite! 💌",
                ephemeral=True,
            )
            return False
        return True

    async def on_timeout(self) -> None:
        self._disable_buttons()
        self.set_message(content="O pedido ficou esperando, esperando, esperando... e expirou.")
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException as error:
                log.warning(
                    "Não foi possível atualizar o pedido de casamento expirado: %s",
                    error,
                )

    def _disable_buttons(self) -> None:
        for item in self.children:
            if isinstance(item, discord.ui.ActionRow):
                for child in item.children:
                    if isinstance(child, discord.ui.Button):
                        child.disabled = True

    async def accept(self, interaction: discord.Interaction) -> None:
        result, married_at = await self.relationship._accept_marriage(
            self.guild_id,
            self.proposer.id,
            self.recipient.id,
            boosted=bool(
                self.proposer.premium_since or self.recipient.premium_since
            ),
        )
        self._disable_buttons()
        if result == "accepted" and married_at is not None:
            self.set_message(
                content=(
                    f"Felicidades ao novo casal!\n"
                    f"{self.proposer.mention} e {self.recipient.mention} agora estão casados!\n"
                    f"Casados desde <t:{married_at}:F> (<t:{married_at}:R>)."
                )
            )
        elif result == "already_married" and married_at is not None:
            self.set_message(
                content=(
                    f"Fofos! {self.proposer.mention} e {self.recipient.mention} "
                    f"já vivem esse amorzinho desde <t:{married_at}:F> (<t:{married_at}:R>)."
                )
            )
        else:
            self.set_message(
                content="Que isso cara, tá sendo talarico? Essa pessoa já é casada."
            )
        await interaction.response.edit_message(view=self)
        self.stop()

    async def decline(self, interaction: discord.Interaction) -> None:
        self._disable_buttons()
        self.set_message(
            content=f"Caramba, que mancada... {self.recipient.mention} recusou o pedido de casamento."
        )
        await interaction.response.edit_message(view=self)
        self.stop()


class Relationship(commands.Cog):
    DAY_SECONDS = 24 * 60 * 60
    INITIAL_POINTS = 25
    BOOSTED_INITIAL_POINTS = 30

    AFFECTION_ACTIONS = {
        "abraço": (
            "deu um abraço apertado em",
            "https://cdn.zanybot.cc/gifs_gif/hug/hug_9.gif",
            2,
            20 * 60,
            15 * 60,
        ),
        "beijo": (
            "deu um beijo carinhoso em",
            "https://cdn.zanybot.cc/gifs_gif/kiss/kiss_10.gif",
            3,
            30 * 60,
            25 * 60,
        ),
        "cafuné": (
            "fez um cafuné em",
            "https://cdn.zanybot.cc/gifs_gif/pat/pat_13.gif",
            1,
            10 * 60,
            5 * 60,
        ),
    }

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.pool: Pool | None = None

    async def cog_load(self) -> None:
        self.pool = await create_pool()
        try:
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS hakari_marriages (
                    guild_id BIGINT NOT NULL,
                    user_id BIGINT NOT NULL,
                    partner_id BIGINT NOT NULL,
                    married_at BIGINT NOT NULL,
                    points INTEGER NOT NULL DEFAULT 25,
                    last_decay_at BIGINT NOT NULL
                        DEFAULT (EXTRACT(EPOCH FROM NOW())::BIGINT),
                    recovery_until BIGINT,
                    recovery_used BOOLEAN NOT NULL DEFAULT FALSE,
                    PRIMARY KEY (guild_id, user_id),
                    UNIQUE (guild_id, partner_id)
                )
                """
            )
            await self.pool.execute(
                """
                ALTER TABLE hakari_marriages
                ADD COLUMN IF NOT EXISTS points INTEGER NOT NULL DEFAULT 25,
                ADD COLUMN IF NOT EXISTS last_decay_at BIGINT NOT NULL
                    DEFAULT (EXTRACT(EPOCH FROM NOW())::BIGINT),
                ADD COLUMN IF NOT EXISTS recovery_until BIGINT,
                ADD COLUMN IF NOT EXISTS recovery_used BOOLEAN NOT NULL DEFAULT FALSE
                """
            )
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS relationship_action_cooldowns (
                    guild_id BIGINT NOT NULL,
                    user_id BIGINT NOT NULL,
                    action TEXT NOT NULL,
                    cooldown_until BIGINT NOT NULL,
                    PRIMARY KEY (guild_id, user_id, action)
                )
                """
            )
        except DatabaseUnavailable:
            log.exception("PostgreSQL indisponível ao carregar relacionamento.")

    async def _accept_marriage(
        self,
        guild_id: int,
        proposer_id: int,
        recipient_id: int,
        *,
        boosted: bool,
    ) -> tuple[str, int | None]:
        if self.pool is None:
            raise RuntimeError("O armazenamento de casamentos não está disponível.")
        married_at = int(discord.utils.utcnow().timestamp())
        points = (
            self.BOOSTED_INITIAL_POINTS if boosted else self.INITIAL_POINTS
        )
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await self._refresh_user_marriages(
                    connection,
                    guild_id,
                    proposer_id,
                    recipient_id,
                    married_at,
                )
                existing = await connection.fetchrow(
                    "SELECT user_id, partner_id, married_at, points FROM hakari_marriages "
                    "WHERE guild_id = $1 AND "
                    "(user_id = $2 OR partner_id = $2 OR user_id = $3 OR partner_id = $3)",
                    guild_id,
                    proposer_id,
                    recipient_id,
                )
                if existing is not None:
                    if {
                        existing["user_id"],
                        existing["partner_id"],
                    } == {proposer_id, recipient_id}:
                        return "already_married", int(existing["married_at"])
                    return "unavailable", None
                await connection.execute(
                    "INSERT INTO hakari_marriages "
                    "(guild_id, user_id, partner_id, married_at, points, last_decay_at) "
                    "VALUES ($1, $2, $3, $4, $5, $4)",
                    guild_id,
                    proposer_id,
                    recipient_id,
                    married_at,
                    points,
                )
        return "accepted", married_at

    async def _refresh_user_marriages(
        self,
        connection: asyncpg.Connection,
        guild_id: int,
        first_user_id: int,
        second_user_id: int,
        now: int,
    ) -> None:
        marriages = await connection.fetch(
            "SELECT guild_id, user_id, partner_id, points, last_decay_at, "
            "recovery_until, recovery_used FROM hakari_marriages "
            "WHERE guild_id = $1 AND "
            "(user_id = $2 OR partner_id = $2 OR user_id = $3 OR partner_id = $3) "
            "FOR UPDATE",
            guild_id,
            first_user_id,
            second_user_id,
        )
        for marriage in marriages:
            await self._refresh_marriage(connection, marriage, now)

    async def _refresh_marriage(
        self,
        connection: asyncpg.Connection,
        marriage: asyncpg.Record,
        now: int,
    ) -> tuple[bool, int, int | None, bool]:
        points = int(marriage["points"])
        last_decay_at = int(marriage["last_decay_at"])
        recovery_until = (
            int(marriage["recovery_until"])
            if marriage["recovery_until"] is not None
            else None
        )
        recovery_used = bool(marriage["recovery_used"])
        elapsed_days = max(0, (now - last_decay_at) // self.DAY_SECONDS)

        if points > 0 and elapsed_days:
            decayed_days = min(points, elapsed_days)
            points -= decayed_days
            last_decay_at += decayed_days * self.DAY_SECONDS
            if points == 0:
                if recovery_used:
                    await self._end_marriage(connection, marriage)
                    return False, 0, None, recovery_used
                recovery_until = last_decay_at + self.DAY_SECONDS

        if points == 0:
            if recovery_used or (
                recovery_until is not None and now >= recovery_until
            ):
                await self._end_marriage(connection, marriage)
                return False, 0, recovery_until, recovery_used
            if recovery_until is None:
                recovery_until = last_decay_at + self.DAY_SECONDS

        await connection.execute(
            "UPDATE hakari_marriages SET points = $3, last_decay_at = $4, "
            "recovery_until = $5 WHERE guild_id = $1 AND user_id = $2",
            marriage["guild_id"],
            marriage["user_id"],
            points,
            last_decay_at,
            recovery_until,
        )
        return True, points, recovery_until, recovery_used

    async def _end_marriage(
        self,
        connection: asyncpg.Connection,
        marriage: asyncpg.Record,
    ) -> None:
        await connection.execute(
            "DELETE FROM relationship_action_cooldowns "
            "WHERE guild_id = $1 AND user_id IN ($2, $3)",
            marriage["guild_id"],
            marriage["user_id"],
            marriage["partner_id"],
        )
        await connection.execute(
            "DELETE FROM hakari_marriages WHERE guild_id = $1 AND user_id = $2",
            marriage["guild_id"],
            marriage["user_id"],
        )

    @commands.hybrid_command(name="casar", description="Casa com alguém do servidor")
    @app_commands.guild_only()
    async def casar(self, ctx: commands.Context, member: discord.Member) -> None:
        guild = ctx.guild
        if guild is None or not isinstance(ctx.author, discord.Member):
            return await ctx.send("Esse pedido só pode acontecer dentro de um servidor.")
        if member.id == ctx.author.id:
            return await ctx.send("Você já é a pessoa mais especial da sua vida, mas precisa escolher outra pessoa para casar.")
        if member.bot or ctx.author.bot:
            return await ctx.send("Contas de bot não podem entrar nesse romance.")
        if self.pool is None:
            raise RuntimeError("O armazenamento de casamentos não está disponível.")
        now = int(discord.utils.utcnow().timestamp())
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await self._refresh_user_marriages(
                    connection,
                    guild.id,
                    ctx.author.id,
                    member.id,
                    now,
                )
        existing = await self.pool.fetchrow(
            "SELECT user_id, partner_id, married_at, points FROM hakari_marriages "
            "WHERE guild_id = $1 AND "
            "(user_id = $2 OR partner_id = $2 OR user_id = $3 OR partner_id = $3)",
            guild.id,
            ctx.author.id,
            member.id,
        )
        if existing is not None and {
            existing["user_id"],
            existing["partner_id"],
        } != {ctx.author.id, member.id}:
            return await ctx.send(
                "Ô caramba, tu já tá casado idiota. Use ,divorciar para encerrar o seu casamento e começar um romance com outra pessoa."
            )
        if existing is not None:
            already_married_at = int(existing["married_at"])
            return await ctx.send(
                f"Fofura! {ctx.author.mention} e {member.mention} já estão casados "
                f"desde <t:{already_married_at}:F> (<t:{already_married_at}:R>)."
            )
        proposal = MarriageProposalView(self, guild.id, ctx.author, member)
        proposal.message = await ctx.send(view=proposal)

    @commands.hybrid_command(
        name="acao",
        description="Faz um gesto carinhoso com seu cônjuge",
    )
    @app_commands.guild_only()
    @app_commands.describe(
        action="Escolha um gesto carinhoso",
        member="A pessoa com quem você está casado",
    )
    @app_commands.choices(
        action=[
            app_commands.Choice(name="Abraço", value="abraço"),
            app_commands.Choice(name="Beijo", value="beijo"),
            app_commands.Choice(name="Cafuné", value="cafuné"),
        ]
    )
    async def acao(
        self,
        ctx: commands.Context,
        action: str,
        member: discord.Member,
    ) -> None:
        guild = ctx.guild
        if guild is None:
            return await ctx.send("Ô seu idiota, tá usando comando na minha dm porque? esse comando só pode ser usado em um servidor.")
        if member.id == ctx.author.id:
            return await ctx.send("Meh... esse não, escolhe outra pessoa para essa ação.")
        if self.pool is None:
            raise RuntimeError("O armazenamento de casamentos não está disponível.")
        if action not in self.AFFECTION_ACTIONS:
            return await ctx.send(
                "Escolha uma ação carinhosa disponível: abraço, beijo ou cafuné."
            )

        now = int(discord.utils.utcnow().timestamp())
        action_text, image_url, points_gain, cooldown, boosted_cooldown = (
            self.AFFECTION_ACTIONS[action]
        )
        is_boosting = (
            (
                isinstance(ctx.author, discord.Member)
                and ctx.author.premium_since is not None
            )
            or member.premium_since is not None
        )
        cooldown = boosted_cooldown if is_boosting else cooldown
        cooldown_until: int | None = None
        points_after: int | None = None
        recovered = False

        async with self.pool.acquire() as connection:
            async with connection.transaction():
                marriage = await connection.fetchrow(
                    "SELECT guild_id, user_id, partner_id, married_at, points, "
                    "last_decay_at, recovery_until, recovery_used "
                    "FROM hakari_marriages WHERE guild_id = $1 AND "
                    "((user_id = $2 AND partner_id = $3) OR "
                    "(user_id = $3 AND partner_id = $2)) FOR UPDATE",
                    guild.id,
                    ctx.author.id,
                    member.id,
                )
                if marriage is not None:
                    active, points, _, recovery_used = (
                        await self._refresh_marriage(connection, marriage, now)
                    )
                    if active:
                        cooldown_row = await connection.fetchrow(
                            "SELECT cooldown_until FROM relationship_action_cooldowns "
                            "WHERE guild_id = $1 AND user_id = $2 AND action = $3 "
                            "FOR UPDATE",
                            guild.id,
                            ctx.author.id,
                            action,
                        )
                        if (
                            cooldown_row is not None
                            and int(cooldown_row["cooldown_until"]) > now
                        ):
                            cooldown_until = int(cooldown_row["cooldown_until"])
                        else:
                            cooldown_until = None
                            await connection.execute(
                                "INSERT INTO relationship_action_cooldowns "
                                "(guild_id, user_id, action, cooldown_until) "
                                "VALUES ($1, $2, $3, $4) "
                                "ON CONFLICT (guild_id, user_id, action) "
                                "DO UPDATE SET cooldown_until = EXCLUDED.cooldown_until",
                                guild.id,
                                ctx.author.id,
                                action,
                                now + cooldown,
                            )
                            recovered = points == 0 and not recovery_used
                            points_after = points + points_gain
                            await connection.execute(
                                "UPDATE hakari_marriages SET points = $3, "
                                "recovery_until = NULL, recovery_used = $4 "
                                "WHERE guild_id = $1 AND user_id = $2",
                                guild.id,
                                marriage["user_id"],
                                points_after,
                                recovery_used or recovered,
                            )

        if marriage is None or points_after is None and cooldown_until is None:
            return await ctx.send(
                "Vocês precisam estar casados para usar esta ação."
            )
        if cooldown_until is not None:
            return await ctx.send(
                f"A vida não é um morango irmão. Você deu um **{action}** agora a pouco. Use isso de novo "
                f"<t:{cooldown_until}:R>."
            )
        recovery_message = (
            " Coé cara, quase que acabou o casamento de vocês KKKKKKKKK, por sorte alguém usou uma ação e ele foi recuperado."
            if recovered
            else ""
        )
        await ctx.send(
            f"{ctx.author.mention} {action_text} {member.mention} com vontade! "
            f" ganharam **+{points_gain} pontos** (agora: **{points_after}**).{recovery_message}\n"
            f"-# [GIF]({image_url})"
        )

    @commands.hybrid_command(
        name="gcasamento",
        description="Mostra os pontos e cooldowns do seu casamento",
    )
    @app_commands.guild_only()
    async def gcasamento(self, ctx: commands.Context) -> None:
        guild = ctx.guild
        if guild is None:
            return await ctx.send("PARA DE USAR COMANDO NA MINHA DM E USA COMANDO EM UM SERVIDOR DESGRAÇA")
        if self.pool is None:
            raise RuntimeError("O armazenamento de casamentos não está disponível.")

        now = int(discord.utils.utcnow().timestamp())
        marriage_info: tuple[int, int, int, int | None] | None = None
        cooldowns: dict[str, int] = {}
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                marriage = await connection.fetchrow(
                    "SELECT guild_id, user_id, partner_id, married_at, points, "
                    "last_decay_at, recovery_until, recovery_used "
                    "FROM hakari_marriages WHERE guild_id = $1 AND "
                    "(user_id = $2 OR partner_id = $2) FOR UPDATE",
                    guild.id,
                    ctx.author.id,
                )
                if marriage is not None:
                    active, points, recovery_until, _ = await self._refresh_marriage(
                        connection,
                        marriage,
                        now,
                    )
                    if active:
                        marriage_info = (
                            int(
                                marriage["partner_id"]
                                if marriage["user_id"] == ctx.author.id
                                else marriage["user_id"]
                            ),
                            points,
                            int(marriage["last_decay_at"]),
                            recovery_until,
                        )
                        rows = await connection.fetch(
                            "SELECT action, cooldown_until "
                            "FROM relationship_action_cooldowns "
                            "WHERE guild_id = $1 AND user_id = $2 AND cooldown_until > $3",
                            guild.id,
                            ctx.author.id,
                            now,
                        )
                        cooldowns = {
                            str(row["action"]): int(row["cooldown_until"])
                            for row in rows
                        }

        if marriage_info is None:
            return await ctx.send("Você não tem um casamento ativo neste servidor.")

        partner_id, points, last_decay_at, recovery_until = marriage_info
        if points == 0 and recovery_until is not None:
            point_status = (
                f"**Pontos:** 0\n"
                f"Ainda há uma chance de recuperar com uma ação de carinho até "
                f"<t:{recovery_until}:R>."
            )
        else:
            point_status = (
                f"**Pontos:** {points}\n"
                f"Próxima perda de 1 ponto: <t:{last_decay_at + self.DAY_SECONDS}:R>."
            )
        action_names = {"abraço": "Abraço", "beijo": "Beijo", "cafuné": "Cafuné"}
        cooldown_status = "\n".join(
            f"• **{name}:** disponível agora."
            if action not in cooldowns
            else f"• **{name}:** disponível <t:{cooldowns[action]}:R>"
            for action, name in action_names.items()
        )
        await ctx.send(
            f"**Casamento de {ctx.author.mention} e <@{partner_id}>**\n"
            f"{point_status}\n\n"
            f"**Cooldowns das suas ações:**\n{cooldown_status}"
        )

    @commands.hybrid_command(
        name="divorciar", description="Encerra seu casamento registrado"
    )
    @app_commands.guild_only()
    async def divorciar(self, ctx: commands.Context) -> None:
        guild = ctx.guild
        if guild is None:
            return await ctx.send("Esse registro só pode ser encerrado dentro de um servidor.")
        if self.pool is None:
            raise RuntimeError("O armazenamento de casamentos não está disponível.")
        marriage = await self.pool.fetchrow(
            "SELECT user_id, partner_id FROM hakari_marriages "
            "WHERE guild_id = $1 AND (user_id = $2 OR partner_id = $2)",
            guild.id,
            ctx.author.id,
        )
        if marriage is None:
            return await ctx.send("Você não tem um casamento registrado neste servidor.")
        partner_id = (
            marriage["partner_id"]
            if marriage["user_id"] == ctx.author.id
            else marriage["user_id"]
        )
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    "DELETE FROM relationship_action_cooldowns "
                    "WHERE guild_id = $1 AND user_id IN ($2, $3)",
                    guild.id,
                    marriage["user_id"],
                    partner_id,
                )
                await connection.execute(
                    "DELETE FROM hakari_marriages WHERE guild_id = $1 AND user_id = $2",
                    guild.id,
                    marriage["user_id"],
                )
        await ctx.send(
            f"O casamento com <@{partner_id}> foi encerrado. "
            "Que novos caminhos tragam paz e carinho para vocês!"
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Relationship(bot))

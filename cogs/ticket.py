from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
import io
import asyncio

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .components_v2 import (
    ComponentsV2View,
    HotReloadAwareModal,
    HotReloadAwareView,
    components_v2,
    hot_reload_interaction_check,
)
from .database import (
    DatabaseUnavailable,
    Pool,
    create_pool,
    is_database_unavailable,
    respond_database_unavailable,
)


DEFAULT_TICKET_CONFIG = {
    "panel": {
        "title": "Central de atendimento",
        "description": "Selecione abaixo o assunto para abrir um ticket.",
        "footer": "",
        "image_url": "",
        "buttons": [],
        "select_menus": [
            {
                "name": "Escolha o tipo de atendimento",
                "options": [
                    {"name": "Denúncia", "description": "Relate uma denúncia."},
                    {"name": "Suporte Geral", "description": "Precisa de ajuda?"},
                    {"name": "Dúvidas", "description": "Tire suas dúvidas."},
                ],
            }
        ],
    },
    "ticket": {
        "title": "Ticket de {tipo}",
        "description": "Olá {usuario}! Descreva seu caso para que a equipe possa ajudar.",
        "footer": "",
        "image_url": "",
    },
    "types": [
        {"name": "Denúncia", "description": "Relate uma denúncia.", "emoji": "🚨"},
        {"name": "Suporte Geral", "description": "Precisa de ajuda?", "emoji": "🛟"},
        {"name": "Dúvidas", "description": "Tire suas dúvidas.", "emoji": "❔"},
    ],
    "form_title": "Abrir ticket",
    "form_fields": [],
}
DEFAULT_TICKET_CHANNEL_NAME = "ticket-[numero]"


def ticket_config_defaults() -> dict:
    import copy

    return copy.deepcopy(DEFAULT_TICKET_CONFIG)


def validate_ticket_config(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("A configuração precisa ser um objeto JSON.")
    config = ticket_config_defaults()
    config.update(value)

    types = config.get("types")
    if not isinstance(types, list) or not 1 <= len(types) <= 25:
        raise ValueError("Configure entre 1 e 25 tipos de ticket.")
    normalized_types = []
    seen_types = set()
    for ticket_type in types:
        if not isinstance(ticket_type, dict):
            raise ValueError("Cada tipo precisa ser um objeto JSON.")
        name = ticket_type.get("name")
        description = ticket_type.get("description", "")
        emoji = ticket_type.get("emoji", "")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise ValueError("O nome de cada tipo deve ter entre 1 e 100 caracteres.")
        if not isinstance(description, str) or len(description) > 100:
            raise ValueError("A descrição de cada tipo pode ter até 100 caracteres.")
        if not isinstance(emoji, str) or len(emoji) > 100:
            raise ValueError("O emoji de cada tipo pode ter até 100 caracteres.")
        slug = _ticket_slug(name)
        if slug in seen_types:
            raise ValueError("Os nomes dos tipos precisam ser únicos.")
        seen_types.add(slug)
        normalized_types.append(
            {"name": name.strip(), "description": description.strip(), "emoji": emoji}
        )
    config["types"] = normalized_types

    for section in ("panel", "ticket"):
        if not isinstance(config.get(section), dict):
            raise ValueError(f"`{section}` precisa ser um objeto JSON.")
        defaults = DEFAULT_TICKET_CONFIG[section]
        config[section] = {**defaults, **config[section]}
        for key in ("title", "description", "image_url"):
            field = config[section].get(key)
            maximum = 256 if key == "title" else 4000 if key == "description" else 500
            if not isinstance(field, str) or len(field) > maximum:
                raise ValueError(
                    f"`{section}.{key}` precisa ser texto com até {maximum} caracteres."
                )
        image_url = config[section]["image_url"].strip()
        if image_url and not _is_https_url(image_url):
            raise ValueError(f"`{section}.image_url` precisa ser uma URL HTTPS.")
        config[section]["image_url"] = image_url
        footer = config[section].get("footer", "")
        if not isinstance(footer, str) or len(footer) > 2048:
            raise ValueError(f"`{section}.footer` precisa ter até 2048 caracteres.")
        config[section]["footer"] = footer.strip()

    panel = config["panel"]
    if "select_menus" not in value.get("panel", {}):
        panel["select_menus"] = [
            {
                "name": "Escolha o tipo de atendimento",
                "options": [
                    {"name": item["name"], "description": item["description"]}
                    for item in normalized_types
                ],
            }
        ]

    panel_buttons = panel.get("buttons", [])
    if not isinstance(panel_buttons, list) or len(panel_buttons) > 25:
        raise ValueError("Configure até 25 botões no painel.")
    normalized_buttons = []
    seen_buttons = set()
    for button in panel_buttons:
        if not isinstance(button, dict):
            raise ValueError("Cada botão precisa ser um objeto.")
        label = button.get("label")
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 80:
            raise ValueError("O rótulo de cada botão deve ter de 1 a 80 caracteres.")
        slug = _ticket_slug(label)
        if slug in seen_buttons:
            raise ValueError("Os nomes dos botões precisam ser únicos.")
        seen_buttons.add(slug)
        emoji = button.get("emoji", "")
        if not isinstance(emoji, str) or len(emoji) > 100:
            raise ValueError("O emoji de cada botão pode ter até 100 caracteres.")
        color = button.get("color", "cinza")
        if not isinstance(color, str) or color not in {
            "vermelho",
            "verde",
            "azul",
            "cinza",
        }:
            raise ValueError("A cor do botão deve ser vermelho, verde, azul ou cinza.")
        normalized_buttons.append(
            {"label": label.strip(), "emoji": emoji, "color": color}
        )
    panel["buttons"] = normalized_buttons

    select_menus = panel.get("select_menus", [])
    if not isinstance(select_menus, list) or len(select_menus) > 5:
        raise ValueError("Configure até 5 Select Menus no painel.")
    normalized_menus = []
    seen_menus = set()
    for select_menu in select_menus:
        if not isinstance(select_menu, dict):
            raise ValueError("Cada Select Menu precisa ser um objeto.")
        name = select_menu.get("name")
        options = select_menu.get("options")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise ValueError("O nome de cada Select Menu deve ter de 1 a 100 caracteres.")
        menu_slug = _ticket_slug(name)
        if menu_slug in seen_menus:
            raise ValueError("Os nomes dos Select Menus precisam ser únicos.")
        seen_menus.add(menu_slug)
        if not isinstance(options, list) or not 1 <= len(options) <= 5:
            raise ValueError("Cada Select Menu precisa ter de 1 a 5 opções.")
        normalized_options = []
        seen_options = set()
        for option in options:
            if not isinstance(option, dict):
                raise ValueError("Cada opção do Select Menu precisa ser um objeto.")
            option_name = option.get("name")
            description = option.get("description", "")
            if (
                not isinstance(option_name, str)
                or not 1 <= len(option_name.strip()) <= 100
            ):
                raise ValueError("O nome de cada opção deve ter de 1 a 100 caracteres.")
            if not isinstance(description, str) or len(description) > 100:
                raise ValueError("A descrição de cada opção pode ter até 100 caracteres.")
            option_slug = _ticket_slug(option_name)
            if option_slug in seen_options:
                raise ValueError("As opções de cada Select Menu precisam ser únicas.")
            seen_options.add(option_slug)
            normalized_options.append(
                {"name": option_name.strip(), "description": description.strip()}
            )
        normalized_menus.append(
            {"name": name.strip(), "options": normalized_options}
        )
    if len(normalized_menus) + (len(normalized_buttons) + 4) // 5 > 5:
        raise ValueError(
            "O painel suporta até 5 linhas de componentes. Remova botões ou Select Menus."
        )
    panel["select_menus"] = normalized_menus

    form_title = config.get("form_title")
    if not isinstance(form_title, str) or not 1 <= len(form_title.strip()) <= 45:
        raise ValueError("`form_title` precisa ter entre 1 e 45 caracteres.")
    config["form_title"] = form_title.strip()
    fields = config.get("form_fields")
    if not isinstance(fields, list) or len(fields) > 5:
        raise ValueError("Configure até 5 campos para o formulário.")
    normalized_fields = []
    for field in fields:
        if not isinstance(field, dict):
            raise ValueError("Cada campo do formulário precisa ser um objeto JSON.")
        label = field.get("label")
        placeholder = field.get("placeholder", "")
        style = field.get("style", "paragraph")
        required = field.get("required", True)
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 45:
            raise ValueError("O rótulo de cada campo deve ter de 1 a 45 caracteres.")
        if not isinstance(placeholder, str) or len(placeholder) > 100:
            raise ValueError("O placeholder de cada campo pode ter até 100 caracteres.")
        if style not in {"short", "paragraph"} or not isinstance(required, bool):
            raise ValueError("Use `short` ou `paragraph` e `required: true/false`.")
        normalized_fields.append(
            {
                "label": label.strip(),
                "placeholder": placeholder,
                "style": style,
                "required": required,
            }
        )
    config["form_fields"] = normalized_fields
    return config


def _is_https_url(value: str) -> bool:
    parsed = urlparse(value.strip())
    return parsed.scheme == "https" and bool(parsed.netloc)


def _ticket_slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-")
    return slug[:90] or "atendimento"


def _ticket_channel_name(
    template: str,
    opener: discord.User | discord.Member,
    number: int,
    attendant: discord.Member | None = None,
) -> str:
    replacements = {
        "[user]": opener.display_name,
        "[numero]": f"{number:04d}",
        "[user.atendente]": attendant.display_name if attendant else "",
    }
    for placeholder, value in replacements.items():
        template = template.replace(placeholder, value)
    return _ticket_slug(template)


class TicketOpenModal(HotReloadAwareModal):
    def __init__(
        self,
        cog: "Ticket",
        guild_id: int,
        ticket_type: dict,
        config: dict,
    ):
        super().__init__(title=config["form_title"])
        self.cog = cog
        self.guild_id = guild_id
        self.ticket_type = ticket_type
        self.inputs: list[tuple[str, discord.ui.TextInput]] = []
        for field in config["form_fields"]:
            text_input = discord.ui.TextInput(
                label=field["label"],
                placeholder=field["placeholder"] or None,
                required=field["required"],
                style=(
                    discord.TextStyle.short
                    if field["style"] == "short"
                    else discord.TextStyle.paragraph
                ),
                max_length=4000 if field["style"] == "paragraph" else 400,
            )
            self.inputs.append((field["label"], text_input))
            self.add_item(text_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or interaction.guild.id != self.guild_id:
            return await interaction.response.send_message(
                "Este formulário não pertence a este servidor.", ephemeral=True
            )
        answers = [(label, item.value) for label, item in self.inputs]
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            channel = await self.cog.create_ticket(
                interaction.guild, interaction.user, self.ticket_type, answers
            )
        except (discord.Forbidden, discord.HTTPException, RuntimeError) as error:
            print(
                f"Não foi possível abrir ticket (guild={self.guild_id}, "
                f"user={interaction.user.id}): {type(error).__name__}: {error}",
                flush=True,
            )
            if is_database_unavailable(error):
                return await respond_database_unavailable(interaction)
            return await interaction.followup.send(
                f"Não consegui abrir seu ticket: {error}", ephemeral=True
            )
        await interaction.followup.send(
            f"Seu ticket foi aberto: {channel.mention}", ephemeral=True
        )


class TicketTypeSelect(discord.ui.Select):
    def __init__(self, cog: "Ticket", select_menu: dict):
        options = [
            discord.SelectOption(
                label=item["name"],
                value=_ticket_slug(item["name"]),
                description=item["description"] or None,
            )
            for item in select_menu["options"]
        ]
        super().__init__(
            placeholder=select_menu["name"],
            min_values=1,
            max_values=1,
            options=options,
            custom_id="tickets:open",
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Abra um ticket dentro de um servidor.", ephemeral=True
            )
        config = self.cog.ticket_config(interaction.guild.id)
        if not config["panel"]["select_menus"]:
            return await interaction.response.send_message(
                "Esse Select Menu não está mais disponível.", ephemeral=True
            )
        select_menu = config["panel"]["select_menus"][0]
        ticket_type = next(
            (
                {"name": item["name"], "description": item["description"]}
                for item in select_menu["options"]
                if _ticket_slug(item["name"]) == self.values[0]
            ),
            None,
        )
        if ticket_type is None:
            return await interaction.response.send_message(
                "Essa opção de ticket não está mais disponível.", ephemeral=True
            )
        await self.cog.open_ticket_from_panel(interaction, ticket_type, config)


class TicketPanelSelect(discord.ui.Select):
    def __init__(self, cog: "Ticket", select_menu: dict, menu_index: int):
        super().__init__(
            placeholder=select_menu["name"],
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label=option["name"],
                    value=_ticket_slug(option["name"]),
                    description=option["description"] or None,
                )
                for option in select_menu["options"]
            ],
            custom_id=f"tickets:open:select:{menu_index}",
        )
        self.cog = cog
        self.menu_index = menu_index

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Abra um ticket dentro de um servidor.", ephemeral=True
            )
        config = self.cog.ticket_config(interaction.guild.id)
        if self.menu_index >= len(config["panel"]["select_menus"]):
            return await interaction.response.send_message(
                "Esse Select Menu não está mais disponível.", ephemeral=True
            )
        select_menu = config["panel"]["select_menus"][self.menu_index]
        ticket_type = next(
            (
                {"name": item["name"], "description": item["description"]}
                for item in select_menu["options"]
                if _ticket_slug(item["name"]) == self.values[0]
            ),
            None,
        )
        if ticket_type is None:
            return await interaction.response.send_message(
                "Essa opção de ticket não está mais disponível.", ephemeral=True
            )
        await self.cog.open_ticket_from_panel(interaction, ticket_type, config)


class TicketPanelButton(discord.ui.Button):
    def __init__(self, cog: "Ticket", button: dict, button_index: int):
        styles = {
            "vermelho": discord.ButtonStyle.danger,
            "verde": discord.ButtonStyle.success,
            "azul": discord.ButtonStyle.primary,
            "cinza": discord.ButtonStyle.secondary,
        }
        super().__init__(
            label=button["label"],
            emoji=button["emoji"] or None,
            style=styles[button["color"]],
            custom_id=f"tickets:open:button:{button_index}",
        )
        self.cog = cog
        self.button_index = button_index

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Abra um ticket dentro de um servidor.", ephemeral=True
            )
        config = self.cog.ticket_config(interaction.guild.id)
        buttons = config["panel"]["buttons"]
        if self.button_index >= len(buttons):
            return await interaction.response.send_message(
                "Esse botão não está mais disponível.", ephemeral=True
            )
        button = buttons[self.button_index]
        await self.cog.open_ticket_from_panel(
            interaction,
            {"name": button["label"], "description": ""},
            config,
        )


class TicketPanelSelectRouterView(HotReloadAwareView):
    def __init__(self, cog: "Ticket"):
        super().__init__(timeout=None)
        default_menu = ticket_config_defaults()["panel"]["select_menus"][0]
        for index in range(1, 5):
            self.add_item(TicketPanelSelect(cog, default_menu, index))


class TicketPanelButtonRouterView(HotReloadAwareView):
    def __init__(self, cog: "Ticket"):
        super().__init__(timeout=None)
        for index in range(25):
            self.add_item(
                TicketPanelButton(
                    cog,
                    {"label": f"Ticket {index + 1}", "emoji": "", "color": "cinza"},
                    index,
                )
            )


class TicketPanelView(ComponentsV2View):
    def __init__(self, cog: "Ticket", config: dict):
        super().__init__(timeout=None)
        for index, select_menu in enumerate(config["panel"]["select_menus"]):
            if index == 0:
                self.add_item(TicketTypeSelect(cog, select_menu))
            else:
                self.add_item(TicketPanelSelect(cog, select_menu, index))
        for index, button in enumerate(config["panel"]["buttons"]):
            self.add_item(TicketPanelButton(cog, button, index))


class TicketActionsSelect(discord.ui.Select):
    def __init__(self, cog: "Ticket"):
        super().__init__(
            placeholder="Painel do Ticket · selecione uma ação",
            min_values=1,
            max_values=1,
            custom_id="tickets:actions",
            options=[
                discord.SelectOption(label="Assumir Ticket", value="claim", emoji="🙋"),
                discord.SelectOption(label="Fechar Ticket", value="close", emoji="🔒"),
                discord.SelectOption(label="Expulsar Usuário", value="kick", emoji="👢"),
                discord.SelectOption(label="Banir Usuário", value="ban", emoji="⛔"),
                discord.SelectOption(label="Castigar Usuário", value="timeout", emoji="🔇"),
            ],
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(
            interaction.user, discord.Member
        ):
            return await interaction.response.send_message(
                "Esta ação só pode ser usada no servidor.", ephemeral=True
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        ticket = await self.cog.get_open_ticket(interaction.channel_id)
        if ticket is None:
            return await interaction.followup.send(
                "Este canal não está registrado como ticket aberto.", ephemeral=True
            )
        if not self.cog.can_manage_ticket(interaction.user, interaction.guild.id):
            return await interaction.followup.send(
                "Somente a equipe de suporte configurada ou um administrador "
                "pode usar o Painel do Ticket.",
                ephemeral=True,
            )
        action = self.values[0]
        if action == "claim":
            await self.cog.claim_ticket(interaction)
        elif action == "close":
            try:
                await self.cog.close_ticket(
                    interaction.channel, ticket, interaction.user
                )
            except (discord.Forbidden, discord.HTTPException, RuntimeError) as error:
                if is_database_unavailable(error):
                    return await respond_database_unavailable(interaction)
                return await interaction.followup.send(
                    f"Não consegui fechar o ticket: {error}", ephemeral=True
                )
            await interaction.followup.send("Ticket fechado.", ephemeral=True)
        else:
            await self.cog.moderate_opener(interaction, ticket, action)


class CallSupportButton(discord.ui.Button):
    def __init__(self, cog: "Ticket"):
        super().__init__(
            label="Chamar Atendentes",
            style=discord.ButtonStyle.primary,
            custom_id="tickets:call_support",
            row=1,
        )
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Esta ação só pode ser usada no servidor.", ephemeral=True
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        ticket = await self.cog.get_open_ticket(interaction.channel_id)
        if ticket is None:
            return await interaction.followup.send(
                "Este canal não está registrado como ticket aberto.", ephemeral=True
            )
        if interaction.user.id != int(ticket["opener_id"]):
            return await interaction.followup.send(
                "Somente quem abriu o ticket pode chamar os atendentes.",
                ephemeral=True,
            )
        mentions = self.cog.support_mentions(interaction.guild.id)
        if not mentions:
            return await interaction.followup.send(
                "Nenhum cargo de suporte está configurado.", ephemeral=True
            )
        if not isinstance(interaction.channel, discord.TextChannel):
            return await interaction.followup.send(
                "Não consegui localizar o canal do ticket.", ephemeral=True
            )
        try:
            await interaction.channel.send(
                f"{mentions} — atendimento solicitado em {interaction.channel.mention}.",
                allowed_mentions=discord.AllowedMentions(roles=True, users=False),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Não foi possível chamar a equipe de suporte "
                f"(channel={interaction.channel_id}, user={interaction.user.id}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            return await interaction.followup.send(
                f"Não consegui chamar os atendentes: {error}", ephemeral=True
            )
        await interaction.followup.send("Atendentes chamados.", ephemeral=True)


class TicketManagerView(ComponentsV2View):
    def __init__(self, cog: "Ticket"):
        super().__init__(timeout=None)
        self.add_item(TicketActionsSelect(cog))
        self.add_item(CallSupportButton(cog))


class InactivityWarningView(ComponentsV2View):
    def __init__(self, cog: "Ticket"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="Fechar",
        style=discord.ButtonStyle.danger,
        custom_id="tickets:idle_close",
    )
    async def close_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        if _button.disabled:
            return
        await interaction.response.defer()
        ticket = await self.cog.get_open_ticket(interaction.channel_id)
        if ticket is None:
            return await interaction.followup.send(
                "Este ticket já foi fechado.", ephemeral=True
            )
        try:
            await self.cog.close_ticket(
                interaction.channel, ticket, interaction.user
            )
        except (discord.Forbidden, discord.HTTPException, RuntimeError) as error:
            if is_database_unavailable(error):
                return await respond_database_unavailable(interaction)
            return await interaction.followup.send(
                f"Não consegui fechar o ticket: {error}", ephemeral=True
            )
        await interaction.followup.send("Ticket fechado.", ephemeral=True)

    @discord.ui.button(
        label="Não fechar",
        style=discord.ButtonStyle.secondary,
        custom_id="tickets:idle_keep",
    )
    async def keep_button(
        self, interaction: discord.Interaction, _button: discord.ui.Button
    ) -> None:
        if _button.disabled:
            return
        await interaction.response.defer()
        await interaction.message.delete()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await hot_reload_interaction_check(interaction):
            return False
        if interaction.guild is None:
            return False
        if not self.cog.can_manage_ticket(interaction.user, interaction.guild.id):
            await interaction.response.send_message(
                "Somente a equipe de suporte configurada ou um administrador "
                "pode responder a este aviso.",
                ephemeral=True,
            )
            return False
        return True


class Ticket(commands.Cog):
    ticket = app_commands.Group(
        name="ticket", description="Gerencie o painel de tickets do servidor"
    )

    async def _build_transcript_file(
        self,
        channel: discord.abc.GuildChannel | None,
        guild: discord.Guild,
    ) -> discord.File | None:
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            print(f"[transcript] Canal inválido ou None: {type(channel)}", flush=True)
            return None

        try:
            import chat_exporter
        except ImportError as error:
            print(f"[transcript] chat_exporter NÃO instalado no runtime: {error}", flush=True)
            return None

        try:
            transcript_html = await chat_exporter.export(
                channel,
                limit=None,
                tz_info="America/Sao_Paulo",
                guild=guild,
                bot=self.bot,
            )
        except Exception as error:
            print(
                f"[transcript] ERRO no chat_exporter.export "
                f"(guild={guild.id}, channel={channel.id}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            return None

        if not transcript_html:
            print(f"[transcript] export retornou vazio/None em #{channel.name}", flush=True)
            return None

        safe_name = _ticket_slug(channel.name) or f"ticket-{channel.id}"
        return discord.File(
            io.BytesIO(transcript_html.encode("utf-8")),
            filename=f"transcript-{safe_name}.html",
        )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.pool: Pool | None = None
        self._auto_claim_locks: dict[int, asyncio.Lock] = {}

    async def cog_load(self) -> None:
        self.pool = await create_pool()
        try:
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS hakari_tickets (
                    channel_id BIGINT PRIMARY KEY,
                    guild_id BIGINT NOT NULL,
                    opener_id BIGINT NOT NULL,
                    ticket_type TEXT NOT NULL,
                    ticket_number INTEGER,
                    status TEXT NOT NULL DEFAULT 'open',
                    claimed_by BIGINT,
                    opened_at BIGINT NOT NULL,
                    closed_at BIGINT,
                    last_activity_at BIGINT NOT NULL,
                    inactivity_warned INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            await self.pool.execute(
                "ALTER TABLE hakari_tickets ADD COLUMN IF NOT EXISTS ticket_number INTEGER"
            )
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS hakari_ticket_counters (
                    guild_id BIGINT PRIMARY KEY,
                    last_number INTEGER NOT NULL CHECK (last_number BETWEEN 1 AND 9999)
                )
                """
            )
            await self.pool.execute(
                """
                INSERT INTO hakari_ticket_counters (guild_id, last_number)
                SELECT guild_id, LEAST(COUNT(*), 9999)::INTEGER
                FROM hakari_tickets
                GROUP BY guild_id
                HAVING COUNT(*) > 0
                ON CONFLICT (guild_id) DO NOTHING
                """
            )
        except DatabaseUnavailable:
            print("[TICKETS] PostgreSQL indisponível durante a inicialização.", flush=True)
        self.bot.add_view(TicketPanelView(self, ticket_config_defaults()))
        self.bot.add_view(TicketPanelSelectRouterView(self))
        self.bot.add_view(TicketPanelButtonRouterView(self))
        self.bot.add_view(TicketManagerView(self))
        self.bot.add_view(InactivityWarningView(self))

    async def cog_unload(self) -> None:
        if self.check_inactive_tickets.is_running():
            self.check_inactive_tickets.cancel()

    def menu(self):
        return self.bot.get_cog("Menu")

    def setting(self, guild_id: int, key: str, default=None):
        menu = self.menu()
        if menu is None:
            return default
        return menu.get_value(guild_id, key, default)

    def ticket_config(self, guild_id: int) -> dict:
        configured = self.setting(guild_id, "tickets_config", None)
        try:
            return validate_ticket_config(configured or {})
        except ValueError as error:
            print(
                f"Configuração de tickets inválida (guild={guild_id}): {error}",
                flush=True,
            )
            return ticket_config_defaults()

    async def open_ticket_from_panel(
        self,
        interaction: discord.Interaction,
        ticket_type: dict,
        config: dict,
    ) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Abra um ticket dentro de um servidor.", ephemeral=True
            )
        if config["form_fields"]:
            return await interaction.response.send_modal(
                TicketOpenModal(
                    self, interaction.guild.id, ticket_type, config
                )
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            channel = await self.create_ticket(
                interaction.guild, interaction.user, ticket_type, []
            )
        except (discord.Forbidden, discord.HTTPException, RuntimeError) as error:
            print(
                f"Não foi possível abrir ticket (guild={interaction.guild.id}, "
                f"user={interaction.user.id}): {type(error).__name__}: {error}",
                flush=True,
            )
            if is_database_unavailable(error):
                return await respond_database_unavailable(interaction)
            return await interaction.followup.send(
                f"Não consegui abrir seu ticket: {error}", ephemeral=True
            )
        await interaction.followup.send(
            f"Seu ticket foi aberto: {channel.mention}", ephemeral=True
        )

    def support_role_ids(self, guild_id: int) -> set[int]:
        value = self.setting(guild_id, "tickets_support_roles", [])
        if not isinstance(value, list):
            return set()
        return {int(role_id) for role_id in value if str(role_id).isdigit()}

    def support_mentions(self, guild_id: int) -> str:
        return " ".join(
            f"<@&{role_id}>" for role_id in sorted(self.support_role_ids(guild_id))
        )

    def can_manage_ticket(self, member: discord.Member | discord.User, guild_id: int) -> bool:
        return isinstance(member, discord.Member) and (
            member.guild_permissions.administrator
            or any(role.id in self.support_role_ids(guild_id) for role in member.roles)
        )

    async def get_open_ticket(self, channel_id: int):
        if self.pool is None:
            raise RuntimeError("O banco de tickets ainda não está disponível.")
        return await self.pool.fetchrow(
            "SELECT * FROM hakari_tickets WHERE channel_id = $1 AND status = 'open'",
            channel_id,
        )

    def panel_embed(self, guild_id: int) -> discord.Embed:
        panel = self.ticket_config(guild_id)["panel"]
        embed = discord.Embed(
            title=panel["title"],
            description=panel["description"],
            color=discord.Color.blurple(),
        )
        if panel["footer"]:
            embed.set_footer(text=panel["footer"])
        if panel["image_url"]:
            embed.set_image(url=panel["image_url"])
        return embed

    async def create_ticket(
        self,
        guild: discord.Guild,
        opener: discord.User | discord.Member,
        ticket_type: dict,
        answers: list[tuple[str, str]],
    ) -> discord.TextChannel:
        if self.pool is None:
            raise RuntimeError("O banco de tickets ainda não está disponível.")
        if not self.setting(guild.id, "module_tickets", False):
            raise RuntimeError("O sistema de tickets está desativado no `/menu`.")
        role_ids = self.support_role_ids(guild.id)
        support_roles = [
            role for role_id in role_ids if (role := guild.get_role(role_id)) is not None
        ]
        if not support_roles:
            raise RuntimeError("Configure ao menos um cargo de suporte no `/menu`.")
        category_id = self.setting(guild.id, "tickets_category")
        category = guild.get_channel(int(category_id)) if category_id else None
        if category_id and not isinstance(category, discord.CategoryChannel):
            raise RuntimeError(
                "A categoria configurada para os tickets não existe mais."
            )
        bot_member = guild.me
        if bot_member is None:
            raise RuntimeError("Não consegui localizar o bot neste servidor.")
        overwrites: dict[discord.abc.Snowflake, discord.PermissionOverwrite] = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            opener: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            ),
            bot_member: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
            ),
        }
        for role in support_roles:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_messages=True,
            )
        config = self.ticket_config(guild.id)
        name_template = self.setting(
            guild.id, "tickets_channel_name", DEFAULT_TICKET_CHANNEL_NAME
        )
        if not isinstance(name_template, str) or not name_template.strip():
            name_template = DEFAULT_TICKET_CHANNEL_NAME

        async with self.pool.acquire() as connection:
            async with connection.transaction():
                ticket_number = await connection.fetchval(
                    """
                    INSERT INTO hakari_ticket_counters (guild_id, last_number)
                    VALUES ($1, 1)
                    ON CONFLICT (guild_id) DO UPDATE
                    SET last_number = LEAST(hakari_ticket_counters.last_number + 1, 9999)
                    RETURNING last_number
                    """,
                    guild.id,
                )
                channel = await guild.create_text_channel(
                    name=_ticket_channel_name(name_template, opener, ticket_number),
                    overwrites=overwrites,
                    category=category,
                    reason=f"Ticket de {opener} ({opener.id})",
                )
                now = int(datetime.now(timezone.utc).timestamp())
                try:
                    await connection.execute(
                        """
                        INSERT INTO hakari_tickets (
                            channel_id, guild_id, opener_id, ticket_type,
                            ticket_number, status, opened_at, last_activity_at
                        ) VALUES ($1, $2, $3, $4, $5, 'open', $6, $6)
                        """,
                        channel.id,
                        guild.id,
                        opener.id,
                        ticket_type["name"],
                        ticket_number,
                        now,
                    )
                    ticket_embed_config = config["ticket"]
                    roles_text = self.support_mentions(guild.id)
                    title = (
                        ticket_embed_config["title"]
                        .replace("{tipo}", ticket_type["name"])
                        .replace("{usuario}", opener.display_name)
                        .replace("{numero}", str(ticket_number))
                    )
                    description = (
                        ticket_embed_config["description"]
                        .replace("{tipo}", ticket_type["name"])
                        .replace("{usuario}", opener.mention)
                        .replace("{cargos_suporte}", roles_text)
                        .replace("{numero}", str(ticket_number))
                    )
                    footer = (
                        ticket_embed_config["footer"]
                        .replace("{tipo}", ticket_type["name"])
                        .replace("{usuario}", opener.display_name)
                        .replace("{cargos_suporte}", roles_text)
                        .replace("{numero}", str(ticket_number))
                    )
                    footer_text = footer[:2048] or (
                        f"Ticket aberto por {opener} · ID {opener.id}"
                    )
                    embed = discord.Embed(
                        title=title[:256] or "Ticket",
                        description=description[:3500] or None,
                        color=discord.Color.blurple(),
                        timestamp=datetime.fromtimestamp(now, timezone.utc),
                    )
                    if ticket_embed_config["image_url"]:
                        embed.set_image(url=ticket_embed_config["image_url"])
                    embed.add_field(name="Tipo de atendimento", value=ticket_type["name"])
                    embed.add_field(
                        name="Equipe de suporte",
                        value=roles_text or "Nenhum cargo configurado",
                        inline=False,
                    )
                    if answers:
                        for label, answer in answers:
                            embed.add_field(
                                name=label[:256],
                                value=(answer or "*(sem resposta)*")[:250],
                                inline=False,
                            )
                    fixed_embed_text = (
                        len(title[:256])
                        + len(footer_text)
                        + sum(
                            len(field.name or "") + len(field.value or "")
                            for field in embed.fields
                        )
                    )
                    description_limit = max(0, 6000 - fixed_embed_text)
                    embed.description = (
                        description[: min(3500, description_limit)] or None
                    )
                    embed.set_footer(text=footer_text)
                    content = f"{opener.mention} {roles_text}".strip()
                    await channel.send(
                        view=components_v2(
                            embed,
                            view=TicketManagerView(self),
                            content=content or None,
                        ),
                        allowed_mentions=discord.AllowedMentions(
                            users=True, roles=True, everyone=False
                        ),
                    )
                except BaseException:
                    try:
                        await channel.delete(reason="Falha ao inicializar ticket")
                    except (discord.Forbidden, discord.HTTPException) as error:
                        print(
                            f"Não foi possível remover canal de ticket incompleto "
                            f"(guild={guild.id}, channel={channel.id}): "
                            f"{type(error).__name__}: {error}",
                            flush=True,
                        )
                    raise
        return channel

    def _channel_claim_lock(self, channel_id: int) -> asyncio.Lock:
        lock = self._auto_claim_locks.get(channel_id)
        if lock is None:
            lock = asyncio.Lock()
            self._auto_claim_locks[channel_id] = lock
        return lock

    async def _apply_claim(
        self,
        guild: discord.Guild,
        channel: discord.abc.GuildChannel | None,
        ticket,
        staff_member: discord.Member,
        *,
        only_if_unclaimed: bool = False,
    ) -> bool:
        if self.pool is None:
            raise RuntimeError("O banco de tickets ainda não está disponível.")

        channel_id = int(ticket["channel_id"])
        if only_if_unclaimed:
            ticket = await self.pool.fetchrow(
                """
                UPDATE hakari_tickets
                SET claimed_by = $1
                WHERE channel_id = $2 AND status = 'open' AND claimed_by IS NULL
                RETURNING *
                """,
                staff_member.id,
                channel_id,
            )
            if ticket is None:
                return False
        else:
            await self.pool.execute(
                "UPDATE hakari_tickets SET claimed_by = $1 WHERE channel_id = $2 AND status = 'open'",
                staff_member.id,
                channel_id,
            )
            ticket = await self.get_open_ticket(channel_id)

        if ticket is None:
            return False

        if (
            ticket["ticket_number"] is not None
            and isinstance(channel, discord.TextChannel)
        ):
            opener = guild.get_member(int(ticket["opener_id"]))
            if opener is None:
                try:
                    opener = await guild.fetch_member(int(ticket["opener_id"]))
                except discord.NotFound:
                    opener = None
                except (discord.Forbidden, discord.HTTPException) as error:
                    print(
                        f"Não foi possível buscar quem abriu o ticket "
                        f"(guild={guild.id}, user={ticket['opener_id']}): "
                        f"{type(error).__name__}: {error}",
                        flush=True,
                    )
            if opener is not None:
                template = self.setting(
                    guild.id,
                    "tickets_channel_name",
                    DEFAULT_TICKET_CHANNEL_NAME,
                )
                if not isinstance(template, str) or not template.strip():
                    template = DEFAULT_TICKET_CHANNEL_NAME
                try:
                    await channel.edit(
                        name=_ticket_channel_name(
                            template,
                            opener,
                            int(ticket["ticket_number"]),
                            staff_member,
                        ),
                        reason=f"Ticket assumido por {staff_member}",
                    )
                except (discord.Forbidden, discord.HTTPException) as error:
                    print(
                        f"Não foi possível atualizar o nome do ticket "
                        f"(channel={channel_id}, staff={staff_member.id}): "
                        f"{type(error).__name__}: {error}",
                        flush=True,
                    )
        return True

    async def claim_ticket(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        ticket = await self.get_open_ticket(interaction.channel_id)
        if ticket is None:
            return await interaction.followup.send(
                "Este ticket não está aberto.", ephemeral=True
            )
        claimed = await self._apply_claim(
            interaction.guild,
            interaction.channel,
            ticket,
            interaction.user,
        )
        if claimed:
            await interaction.followup.send(
                f"{interaction.user.mention} assumiu este ticket.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions(users=True),
            )

    async def moderate_opener(
        self, interaction: discord.Interaction, ticket, action: str
    ) -> None:
        guild = interaction.guild
        if guild is None:
            return
        try:
            member = guild.get_member(int(ticket["opener_id"]))
            if member is None:
                member = await guild.fetch_member(int(ticket["opener_id"]))
            if action == "kick":
                await member.kick(reason=f"Ticket moderado por {interaction.user}")
                result = f"{member} foi expulso do servidor."
            elif action == "ban":
                await guild.ban(
                    member, reason=f"Ticket moderado por {interaction.user}"
                )
                result = f"{member} foi banido do servidor."
            else:
                await member.timeout(
                    discord.utils.utcnow() + timedelta(minutes=10),
                    reason=f"Ticket moderado por {interaction.user}",
                )
                result = f"{member} recebeu castigo de 10 minutos."
        except discord.NotFound:
            return await interaction.followup.send(
                "A pessoa que abriu o ticket não está mais no servidor.",
                ephemeral=True,
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Falha na ação {action} de ticket (guild={guild.id}, "
                f"actor={interaction.user.id}): {type(error).__name__}: {error}",
                flush=True,
            )
            return await interaction.followup.send(
                f"Não consegui executar a ação: {error}", ephemeral=True
            )
        await interaction.followup.send(result, ephemeral=True)

    async def close_ticket(
        self,
        channel: discord.abc.GuildChannel | None,
        ticket,
        closed_by: discord.User | discord.Member | None,
    ) -> None:
        if self.pool is None:
            raise RuntimeError("O banco de tickets ainda não está disponível.")
        guild = channel.guild if channel is not None else self.bot.get_guild(int(ticket["guild_id"]))
        if guild is None:
            raise RuntimeError("O servidor do ticket não está disponível.")
        log_channel_id = self.setting(guild.id, "tickets_log_channel")
        log_channel = guild.get_channel(int(log_channel_id)) if log_channel_id else None
        opened_at = datetime.fromtimestamp(int(ticket["opened_at"]), timezone.utc)
        closed_at = datetime.now(timezone.utc)
        opener = guild.get_member(int(ticket["opener_id"]))
        embed = discord.Embed(
            title="Ticket fechado",
            color=discord.Color.dark_grey(),
            timestamp=closed_at,
        )
        embed.add_field(
            name="Pessoa que assumiu",
            value=(
                f"<@{ticket['claimed_by']}>"
                if ticket["claimed_by"]
                else "Ninguém assumiu"
            ),
            inline=True,
        )
        embed.add_field(
            name="Pessoa que abriu",
            value=(
                opener.mention
                if opener is not None
                else f"<@{ticket['opener_id']}>"
            ),
            inline=True,
        )
        embed.add_field(name="Tipo de atendimento", value=ticket["ticket_type"], inline=True)
        embed.add_field(
            name="Abertura",
            value=f"<t:{int(opened_at.timestamp())}:F>",
            inline=True,
        )
        embed.add_field(name="Fechamento", value=f"<t:{int(closed_at.timestamp())}:F>", inline=True)
        embed.add_field(
            name="Fechado por",
            value=closed_by.mention if closed_by is not None else "Saída do servidor",
            inline=True,
        )
        transcript_file = await self._build_transcript_file(channel, guild)

        if isinstance(log_channel, (discord.TextChannel, discord.Thread)):
            # Mensagem 1: Log do ticket fechado
            try:
                await log_channel.send(
                    view=components_v2(embed),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except (discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"Não foi possível enviar log de fechamento "
                    f"(guild={guild.id}, ticket={ticket['channel_id']}): "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )

            # Mensagem 2: Arquivo do transcript
            if transcript_file is not None:
                try:
                    await log_channel.send(
                        content=f"Transcript de `#{channel.name}`",
                        file=transcript_file,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except (discord.Forbidden, discord.HTTPException) as error:
                    print(
                        f"Não foi possível enviar o arquivo de transcript "
                        f"(guild={guild.id}, ticket={ticket['channel_id']}): "
                        f"{type(error).__name__}: {error}",
                        flush=True,
                    )
            else:
                print(
                    f"[transcript] transcript_file veio None em "
                    f"(guild={guild.id}, ticket={ticket['channel_id']}).",
                    flush=True,
                )
        else:
            print(
                f"Canal de logs de tickets não configurado ou inválido "
                f"(guild={guild.id}, ticket={ticket['channel_id']}).",
                flush=True,
            )
        await self.pool.execute(
            "UPDATE hakari_tickets SET status = 'closing' WHERE channel_id = $1 AND status = 'open'",
            int(ticket["channel_id"]),
        )
        if channel is not None:
            try:
                await channel.delete(reason=f"Ticket fechado por {closed_by or 'sistema'}")
            except (discord.Forbidden, discord.HTTPException):
                await self.pool.execute(
                    "UPDATE hakari_tickets SET status = 'open' WHERE channel_id = $1",
                    int(ticket["channel_id"]),
                )
                raise
        await self.pool.execute(
            "UPDATE hakari_tickets SET status = 'closed', closed_at = $1 WHERE channel_id = $2",
            int(closed_at.timestamp()),
            int(ticket["channel_id"]),
        )

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        await self.reconcile_tickets()
        if not self.check_inactive_tickets.is_running():
            self.check_inactive_tickets.start()

    async def reconcile_tickets(self) -> None:
        if self.pool is None:
            return
        rows = await self.pool.fetch(
            """
            SELECT channel_id, guild_id FROM hakari_tickets
            WHERE status IN ('open', 'closing')
            """
        )
        now = int(datetime.now(timezone.utc).timestamp())
        for row in rows:
            guild = self.bot.get_guild(int(row["guild_id"]))
            channel = (
                guild.get_channel(int(row["channel_id"])) if guild is not None else None
            )
            if channel is None:
                await self.pool.execute(
                    """
                    UPDATE hakari_tickets SET status = 'closed',
                        closed_at = COALESCE(closed_at, $1)
                    WHERE channel_id = $2 AND status IN ('open', 'closing')
                    """,
                    now,
                    int(row["channel_id"]),
                )
            else:
                await self.pool.execute(
                    """
                    UPDATE hakari_tickets SET status = 'open'
                    WHERE channel_id = $1 AND status = 'closing'
                    """,
                    int(row["channel_id"]),
                )

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        if self.pool is None:
            return
        rows = await self.pool.fetch(
            """
            SELECT * FROM hakari_tickets
            WHERE guild_id = $1 AND opener_id = $2 AND status = 'open'
            """,
            member.guild.id,
            member.id,
        )
        for ticket in rows:
            channel = member.guild.get_channel(int(ticket["channel_id"]))
            try:
                await self.close_ticket(channel, ticket, None)
            except (discord.Forbidden, discord.HTTPException, RuntimeError) as error:
                print(
                    f"Não foi possível fechar ticket após saída de membro "
                    f"(guild={member.guild.id}, user={member.id}, "
                    f"channel={ticket['channel_id']}): "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if self.pool is None:
            return
        now = int(datetime.now(timezone.utc).timestamp())
        ticket = await self.pool.fetchrow(
            """
            SELECT * FROM hakari_tickets
            WHERE channel_id = $1 AND status = 'open'
            """,
            channel.id,
        )
        if ticket is not None:
            await self.pool.execute(
                """
                UPDATE hakari_tickets SET status = 'closing'
                WHERE channel_id = $1 AND status = 'open'
                """,
                channel.id,
            )
            await self.log_deleted_ticket(channel.guild, ticket, now)
        await self.pool.execute(
            """
            UPDATE hakari_tickets SET status = 'closed', closed_at = COALESCE(closed_at, $1)
            WHERE channel_id = $2 AND status IN ('open', 'closing')
            """,
            now,
            channel.id,
        )

    async def log_deleted_ticket(self, guild: discord.Guild, ticket, closed_at: int) -> None:
        log_channel_id = self.setting(guild.id, "tickets_log_channel")
        log_channel = guild.get_channel(int(log_channel_id)) if log_channel_id else None
        if not isinstance(log_channel, (discord.TextChannel, discord.Thread)):
            print(
                f"Canal de logs de tickets não configurado ou inválido "
                f"(guild={guild.id}, ticket={ticket['channel_id']}).",
                flush=True,
            )
            return
        opener = guild.get_member(int(ticket["opener_id"]))
        embed = discord.Embed(
            title="Ticket removido",
            color=discord.Color.dark_grey(),
            timestamp=datetime.fromtimestamp(closed_at, timezone.utc),
        )
        embed.add_field(
            name="Pessoa que assumiu",
            value=f"<@{ticket['claimed_by']}>" if ticket["claimed_by"] else "Ninguém assumiu",
            inline=True,
        )
        embed.add_field(
            name="Pessoa que abriu",
            value=opener.mention if opener is not None else f"<@{ticket['opener_id']}>",
            inline=True,
        )
        embed.add_field(
            name="Tipo de atendimento", value=ticket["ticket_type"], inline=True
        )
        embed.add_field(
            name="Abertura",
            value=f"<t:{int(ticket['opened_at'])}:F>",
            inline=True,
        )
        embed.add_field(name="Fechamento", value=f"<t:{closed_at}:F>", inline=True)
        embed.add_field(name="Fechado por", value="Canal removido", inline=True)
        try:
            await log_channel.send(
                view=components_v2(embed),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Não foi possível enviar log de canal de ticket removido "
                f"(guild={guild.id}, ticket={ticket['channel_id']}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot or self.pool is None:
            return
        await self.pool.execute(
            """
            UPDATE hakari_tickets SET last_activity_at = $1
            WHERE channel_id = $2 AND status = 'open'
            """,
            int(datetime.now(timezone.utc).timestamp()),
            message.channel.id,
        )

        if not isinstance(message.author, discord.Member):
            return
        support_roles = self.support_role_ids(message.guild.id)
        if not support_roles or not any(
            role.id in support_roles for role in message.author.roles
        ):
            return

        async with self._channel_claim_lock(message.channel.id):
            ticket = await self.get_open_ticket(message.channel.id)
            if ticket is None or ticket["claimed_by"] is not None:
                return
            claimed = await self._apply_claim(
                message.guild,
                message.channel,
                ticket,
                message.author,
                only_if_unclaimed=True,
            )
        if not claimed:
            return
        if isinstance(message.channel, (discord.TextChannel, discord.Thread)):
            try:
                await message.channel.send(
                    f"{message.author.mention} assumiu este ticket.",
                    allowed_mentions=discord.AllowedMentions(users=True),
                )
            except (discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"Não foi possível avisar auto-claim do ticket "
                    f"(channel={message.channel.id}, staff={message.author.id}): "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )

    @tasks.loop(minutes=1)
    async def check_inactive_tickets(self) -> None:
        if self.pool is None:
            return
        threshold = int(datetime.now(timezone.utc).timestamp()) - 3600
        rows = await self.pool.fetch(
            """
            SELECT * FROM hakari_tickets
            WHERE status = 'open' AND inactivity_warned = 0
              AND last_activity_at <= $1
            """,
            threshold,
        )
        for ticket in rows:
            guild = self.bot.get_guild(int(ticket["guild_id"]))
            channel = (
                guild.get_channel(int(ticket["channel_id"])) if guild else None
            )
            if not isinstance(channel, discord.TextChannel):
                await self.pool.execute(
                    """
                    UPDATE hakari_tickets SET status = 'closed', closed_at = $1
                    WHERE channel_id = $2 AND status = 'open'
                    """,
                    int(datetime.now(timezone.utc).timestamp()),
                    int(ticket["channel_id"]),
                )
                continue
            mentions = self.support_mentions(guild.id)
            try:
                await channel.send(
                    content=(
                        f"{mentions} este ticket está inativo há mais de uma hora. "
                        "Deseja fechá-lo?"
                    ).strip(),
                    view=InactivityWarningView(self),
                    allowed_mentions=discord.AllowedMentions(
                        roles=True, users=False
                    ),
                )
            except (discord.Forbidden, discord.HTTPException) as error:
                print(
                    f"Não foi possível enviar aviso de inatividade "
                    f"(ticket={ticket['channel_id']}): "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )
                continue
            await self.pool.execute(
                "UPDATE hakari_tickets SET inactivity_warned = 1 WHERE channel_id = $1 AND status = 'open'",
                int(ticket["channel_id"]),
            )

    @check_inactive_tickets.before_loop
    async def before_check_inactive_tickets(self) -> None:
        await self.bot.wait_until_ready()

    @ticket.command(name="painel", description="Publica o painel de abertura de tickets")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def publish_panel(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message(
                "Use este comando dentro de um servidor.", ephemeral=True
            )
        if not self.setting(guild.id, "module_tickets", False):
            return await interaction.response.send_message(
                "Ative o Sistema de tickets no `/menu` antes de publicar o painel.",
                ephemeral=True,
            )
        if not self.support_role_ids(guild.id):
            return await interaction.response.send_message(
                "Configure os cargos de suporte no `/menu` antes de publicar o painel.",
                ephemeral=True,
            )
        log_channel_id = self.setting(guild.id, "tickets_log_channel")
        log_channel = guild.get_channel(int(log_channel_id)) if log_channel_id else None
        if not isinstance(log_channel, (discord.TextChannel, discord.Thread)):
            return await interaction.response.send_message(
                "Configure um canal de logs de tickets no `/menu` antes de publicar.",
                ephemeral=True,
            )
        panel_channel_id = self.setting(guild.id, "tickets_panel_channel")
        panel_channel = (
            guild.get_channel(int(panel_channel_id))
            if panel_channel_id
            else interaction.channel
        )
        if not isinstance(panel_channel, discord.TextChannel):
            return await interaction.response.send_message(
                "Configure um canal de texto para o painel no `/menu`.",
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            message = await panel_channel.send(
                view=components_v2(
                    self.panel_embed(guild.id),
                    view=TicketPanelView(self, self.ticket_config(guild.id)),
                ),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Não foi possível publicar painel de tickets (guild={guild.id}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            return await interaction.followup.send(
                f"Não consegui publicar o painel: {error}", ephemeral=True
            )
        await interaction.followup.send(
            f"Painel publicado em {message.jump_url}", ephemeral=True
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Ticket(bot))

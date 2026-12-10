import asyncio
import html
import logging
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger(__name__)

OPENVERSE_API_URL = "https://api.openverse.org/v1/images/"
OPENVERSE_API_TIMEOUT = aiohttp.ClientTimeout(total=20, connect=8)
OPENVERSE_USER_AGENT = (
    "SISTEMAS-HAKARI/1.0 "
    "(https://github.com/tomatt4/SISTEMAS-HAKARI/issues; Discord bot)"
)
RESULTS_PER_PAGE = 20


class PhotoSearchError(Exception):
    pass


@dataclass(frozen=True)
class PhotoResult:
    title: str
    image_url: str
    source_url: str
    creator: str
    creator_url: str
    license: str
    license_url: str

    def embed(
        self, index: int, total: int, has_more: bool = False
    ) -> discord.Embed:
        creator = self.creator[:300]
        if self.creator_url.startswith("https://"):
            creator = f"[{creator}]({self.creator_url})"
        license_name = self.license[:100]
        if self.license_url.startswith("https://"):
            license_name = f"[{license_name}]({self.license_url})"
        embed = discord.Embed(
            title=self.title[:256],
            url=self.source_url,
            description=(
                f"**Fonte:** [Openverse](https://openverse.org/) · "
                f"[Imagem original]({self.source_url})\n"
                f"**Criador:** {creator}\n"
                f"**Licença:** {license_name}"
            ),
            color=discord.Color.blurple(),
        )
        embed.set_image(url=self.image_url)
        embed.set_footer(
            text=(
                f"Foto {index + 1} de {total}{'+' if has_more else ''} · "
                "Fonte: Openverse"
            )
        )
        return embed


class PhotoResultsView(discord.ui.View):
    def __init__(
        self,
        cog: "Fotos",
        owner_id: int,
        query: str,
        results: list[PhotoResult],
        continuation: int | None,
    ):
        super().__init__(timeout=300)
        self.cog = cog
        self.owner_id = owner_id
        self.query = query
        self.results = results
        self.continuation = continuation
        self.index = 0
        self.message: discord.WebhookMessage | None = None

        self.previous_button = discord.ui.Button(
            label="Foto anterior",
            style=discord.ButtonStyle.secondary,
        )
        self.previous_button.callback = self.show_previous
        self.next_button = discord.ui.Button(
            label="Próxima foto",
            style=discord.ButtonStyle.primary,
        )
        self.next_button.callback = self.show_next
        self.add_item(self.previous_button)
        self.add_item(self.next_button)
        self.refresh_buttons()

    def refresh_buttons(self) -> None:
        self.previous_button.disabled = self.index == 0
        self.next_button.disabled = (
            self.index >= len(self.results) - 1 and self.continuation is None
        )

    def current_embed(self) -> discord.Embed:
        return self.results[self.index].embed(
            self.index,
            len(self.results),
            has_more=self.continuation is not None,
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Somente quem iniciou a busca pode navegar pelos resultados.",
                ephemeral=True,
            )
            return False
        return True

    async def show_previous(self, interaction: discord.Interaction) -> None:
        self.index = max(0, self.index - 1)
        self.refresh_buttons()
        await interaction.response.edit_message(
            embed=self.current_embed(),
            view=self,
        )

    async def show_next(self, interaction: discord.Interaction) -> None:
        if (
            self.index >= len(self.results) - 1
            and self.continuation is not None
        ):
            await interaction.response.defer()
            try:
                results, continuation = await self.cog.search_photos(
                    self.query,
                    self.continuation,
                )
            except PhotoSearchError:
                log.exception(
                    "Falha ao carregar mais resultados do Openverse."
                )
                return await interaction.followup.send(
                    "Não consegui carregar mais fotos agora. Tente novamente.",
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            self.continuation = continuation
            if not results:
                self.refresh_buttons()
                await interaction.edit_original_response(
                    embed=self.current_embed(),
                    view=self,
                )
                return await interaction.followup.send(
                    "Não há mais fotos compatíveis nesta página da pesquisa.",
                    ephemeral=True,
                )
            self.results.extend(results)
            self.index += 1
            self.refresh_buttons()
            return await interaction.edit_original_response(
                embed=self.current_embed(),
                view=self,
            )

        self.index = min(len(self.results) - 1, self.index + 1)
        self.refresh_buttons()
        await interaction.response.edit_message(
            embed=self.current_embed(),
            view=self,
        )

    async def on_timeout(self) -> None:
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True
        if self.message is None:
            return
        try:
            await self.message.edit(view=self)
        except discord.NotFound:
            return
        except (discord.Forbidden, discord.HTTPException):
            log.exception("Não foi possível desativar os botões da busca de fotos.")


class Fotos(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @staticmethod
    def is_https_url(value: object) -> bool:
        if not isinstance(value, str):
            return False
        try:
            parsed_url = urlsplit(value)
        except ValueError:
            return False
        return parsed_url.scheme == "https" and bool(parsed_url.netloc)

    async def search_photos(
        self,
        query: str,
        continuation: int | None = None,
    ) -> tuple[list[PhotoResult], int | None]:
        params = {
            "q": query,
            "page_size": str(RESULTS_PER_PAGE),
            "page": str(continuation or 1),
        }
        headers = {"User-Agent": OPENVERSE_USER_AGENT}

        try:
            async with aiohttp.ClientSession(
                timeout=OPENVERSE_API_TIMEOUT,
                headers=headers,
            ) as session:
                async with session.get(OPENVERSE_API_URL, params=params) as response:
                    if response.status in {401, 403}:
                        raise PhotoSearchError(
                            "O Openverse recusou a busca. Tente novamente mais tarde."
                        )
                    if response.status == 429:
                        raise PhotoSearchError(
                            "O limite de buscas do Openverse foi atingido. Tente novamente mais tarde."
                        )
                    response.raise_for_status()
                    payload = await response.json()
        except PhotoSearchError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            raise PhotoSearchError(
                f"Falha ao consultar a API Openverse ({type(error).__name__})."
            ) from error

        if not isinstance(payload, dict) or not isinstance(
            payload.get("results"), list
        ):
            raise PhotoSearchError("O Openverse retornou uma resposta inválida.")

        current_page = payload.get("page", continuation or 1)
        if type(current_page) is not int or current_page < 1:
            raise PhotoSearchError("O Openverse retornou uma página inválida.")
        page_count = payload.get("page_count")
        if type(page_count) is not int or page_count < 0:
            raise PhotoSearchError("O Openverse retornou uma quantidade de páginas inválida.")
        next_page = current_page + 1 if current_page < page_count else None

        results = []
        for item in payload["results"]:
            if not isinstance(item, dict):
                continue
            image_url = item.get("thumbnail") or item.get("url")
            source_url = item.get("foreign_landing_url") or item.get("url")
            if (
                not self.is_https_url(image_url)
                or not self.is_https_url(source_url)
            ):
                continue

            creator_url = item.get("creator_url")
            license_url = item.get("license_url")
            creator = item.get("creator")
            license_name = item.get("license")
            title = item.get("title")
            results.append(
                PhotoResult(
                    title=self.clean_text(title, "Foto sem título"),
                    image_url=image_url,
                    source_url=source_url,
                    creator=self.clean_text(creator, "Criador não informado"),
                    creator_url=(
                        creator_url
                        if self.is_https_url(creator_url)
                        else ""
                    ),
                    license=self.clean_text(
                        " ".join(
                            str(value)
                            for value in (
                                license_name,
                                item.get("license_version"),
                            )
                            if value
                        ),
                        "Licença não informada",
                    ),
                    license_url=(
                        license_url
                        if self.is_https_url(license_url)
                        else ""
                    ),
                )
            )
        return results, next_page

    @staticmethod
    def clean_text(value: object, fallback: str) -> str:
        if not isinstance(value, str) or not value.strip():
            return fallback
        text = html.unescape(re.sub(r"<[^>]*>", " ", value))
        return " ".join(text.split()) or fallback

    @app_commands.command(
        name="buscar_foto",
        description="Busca fotos no Openverse com navegação pelos resultados",
    )
    @app_commands.describe(foto="Termo ou descrição da foto que deseja encontrar")
    async def buscar_foto(self, interaction: discord.Interaction, foto: str) -> None:
        query = foto.strip()
        if not query:
            return await interaction.response.send_message(
                "Digite o que você quer buscar.",
                ephemeral=True,
            )
        if len(query) > 100:
            return await interaction.response.send_message(
                "A pesquisa deve ter no máximo 100 caracteres.",
                ephemeral=True,
            )
        await interaction.response.defer(thinking=True)
        try:
            results, continuation = await self.search_photos(query)
        except PhotoSearchError as error:
            log.error("Busca de fotos no Openverse falhou: %s", error)
            return await interaction.followup.send(
                str(error),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )

        if not results:
            return await interaction.followup.send(
                f"Não encontrei fotos para **{query[:100]}**.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )

        view = PhotoResultsView(
            self,
            interaction.user.id,
            query,
            results,
            continuation,
        )
        message = await interaction.followup.send(
            embed=view.current_embed(),
            view=view,
            allowed_mentions=discord.AllowedMentions.none(),
            wait=True,
        )
        view.message = message


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Fotos(bot))
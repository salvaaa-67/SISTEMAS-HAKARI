import asyncio
import logging
import re
from dataclasses import dataclass
from html import unescape

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger(__name__)

COMMONS_API_URL = "https://commons.wikimedia.org/w/api.php"
COMMONS_API_TIMEOUT = aiohttp.ClientTimeout(total=20, connect=8)
COMMONS_API_USER_AGENT = (
    "SISTEMAS-HAKARI/1.0 "
    "(https://github.com/tomatt4/SISTEMAS-HAKARI/issues; Discord bot)"
)
MAX_PHOTO_RESULTS = 50


class PhotoSearchError(Exception):
    pass


@dataclass(frozen=True)
class PhotoResult:
    title: str
    image_url: str
    source_url: str
    artist: str
    license: str

    def embed(
        self, index: int, total: int, has_more: bool = False
    ) -> discord.Embed:
        embed = discord.Embed(
            title=self.title[:256],
            url=self.source_url,
            description=f"**Autor:** {self.artist[:500]}\n**Licença:** {self.license[:100]}",
            color=discord.Color.blurple(),
        )
        embed.set_image(url=self.image_url)
        embed.set_footer(
            text=(
                f"Foto {index + 1} de {total}{'+' if has_more else ''} · "
                "Fonte: Wikimedia Commons"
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
        continuation: dict[str, str] | None,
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
                    "Falha ao carregar mais resultados do Wikimedia Commons."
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
    def metadata_text(metadata: dict, key: str, fallback: str) -> str:
        item = metadata.get(key)
        value = item.get("value") if isinstance(item, dict) else None
        if not isinstance(value, str) or not value.strip():
            return fallback
        text = unescape(re.sub(r"<[^>]*>", " ", value))
        return " ".join(text.split()) or fallback

    async def search_photos(
        self,
        query: str,
        continuation: dict[str, str] | None = None,
    ) -> tuple[list[PhotoResult], dict[str, str] | None]:
        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": query,
            "gsrnamespace": "6",
            "gsrlimit": str(MAX_PHOTO_RESULTS),
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": "1200",
            "iiextmetadatafilter": "Artist|LicenseShortName",
            "format": "json",
            "formatversion": "2",
        }
        if continuation is not None:
            params.update(continuation)
        headers = {"User-Agent": COMMONS_API_USER_AGENT}

        try:
            async with aiohttp.ClientSession(
                timeout=COMMONS_API_TIMEOUT,
                headers=headers,
            ) as session:
                async with session.get(COMMONS_API_URL, params=params) as response:
                    response.raise_for_status()
                    payload = await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            raise PhotoSearchError("Falha ao consultar o Wikimedia Commons.") from error

        if not isinstance(payload, dict) or payload.get("error"):
            raise PhotoSearchError("A API do Wikimedia Commons retornou uma resposta inválida.")

        continuation_data = payload.get("continue")
        if continuation_data is not None:
            if not isinstance(continuation_data, dict) or not all(
                isinstance(key, str) and isinstance(value, (str, int))
                for key, value in continuation_data.items()
            ):
                raise PhotoSearchError(
                    "A API retornou um cursor de paginação inválido."
                )
            next_continuation = {
                key: str(value) for key, value in continuation_data.items()
            }
        else:
            next_continuation = None

        query_data = payload.get("query")
        pages = query_data.get("pages", []) if isinstance(query_data, dict) else []
        if not isinstance(pages, list):
            raise PhotoSearchError("A API retornou resultados em um formato inválido.")

        results = []
        for page in pages:
            if not isinstance(page, dict):
                continue
            image_info_list = page.get("imageinfo")
            if not isinstance(image_info_list, list) or not image_info_list:
                continue
            image_info = image_info_list[0]
            if not isinstance(image_info, dict):
                continue

            image_url = image_info.get("thumburl") or image_info.get("url")
            source_url = image_info.get("descriptionurl")
            if (
                not isinstance(image_url, str)
                or not image_url.startswith(
                    (
                        "https://upload.wikimedia.org/",
                        "https://thumb.wikimedia.org/",
                    )
                )
                or not isinstance(source_url, str)
                or not source_url.startswith("https://commons.wikimedia.org/wiki/")
            ):
                continue

            metadata = image_info.get("extmetadata")
            if not isinstance(metadata, dict):
                metadata = {}
            results.append(
                PhotoResult(
                    title=str(page.get("title") or "Foto do Wikimedia Commons")
                    .removeprefix("File:"),
                    image_url=image_url,
                    source_url=source_url,
                    artist=self.metadata_text(
                        metadata, "Artist", "Autor não informado"
                    ),
                    license=self.metadata_text(
                        metadata, "LicenseShortName", "Licença não informada"
                    ),
                )
            )
        return results, next_continuation

    @app_commands.command(
        name="buscar_foto",
        description="Busca fotos no Wikimedia Commons com navegação pelos resultados",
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
        except PhotoSearchError:
            log.exception("Busca de fotos falhou ao consultar o Wikimedia Commons.")
            return await interaction.followup.send(
                "Não consegui buscar fotos agora. Tente novamente em alguns instantes.",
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
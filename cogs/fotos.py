import asyncio
import html
import logging
import os
import re
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic
from typing import Final
from urllib.parse import quote, urlsplit

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger(__name__)

PIXABAY_API_URL: Final = "https://pixabay.com/api/"
PIXABAY_LICENSE_URL: Final = "https://pixabay.com/service/terms/"
PIXABAY_API_TIMEOUT: Final = aiohttp.ClientTimeout(total=20, connect=8)
RESULTS_PER_PAGE: Final = 200
MAX_PIXABAY_RESULTS: Final = 500
PHOTO_CACHE_TTL_SECONDS: Final = 24 * 60 * 60
MAX_CACHED_SEARCH_PAGES: Final = 512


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
                f"**Fotos fornecidas pelo [Pixabay](https://pixabay.com/)**\n"
                f"**Criador:** {creator}\n"
                f"**Imagem:** [Abrir no Pixabay]({self.source_url})\n"
                f"**Licença:** {license_name}"
            ),
            color=discord.Color.blurple(),
        )
        embed.set_image(url=self.image_url)
        embed.set_footer(
            text=(
                f"Foto {index + 1} de {total}{'+' if has_more else ''} · "
                "Fonte: Pixabay"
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
            except PhotoSearchError as error:
                log.error("Falha ao carregar mais resultados do Pixabay: %s", error)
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
        if self.message is None:
            return
        try:
            await self.message.delete()
        except discord.NotFound:
            return
        except (discord.Forbidden, discord.HTTPException):
            log.exception("Não foi possível remover os resultados temporários do Pixabay.")


class Fotos(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cache: OrderedDict[
            tuple[str, int],
            tuple[float, tuple[PhotoResult, ...], int | None],
        ] = OrderedDict()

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
        current_page = continuation or 1
        cache_key = (" ".join(query.casefold().split()), current_page)
        now = monotonic()
        expired_keys = [
            key for key, (expires_at, _, _) in self._cache.items()
            if expires_at <= now
        ]
        for key in expired_keys:
            del self._cache[key]
        cached = self._cache.get(cache_key)
        if cached is not None:
            self._cache.move_to_end(cache_key)
            return list(cached[1]), cached[2]

        api_key = os.getenv("PIXABAY_API_KEY", "").strip()
        if not api_key:
            raise PhotoSearchError(
                "Configure PIXABAY_API_KEY nas variáveis de ambiente do bot."
            )
        if len(self._cache) >= MAX_CACHED_SEARCH_PAGES:
            raise PhotoSearchError(
                "O cache de buscas está cheio no momento. Tente novamente mais tarde."
            )

        params = {
            "key": api_key,
            "q": query,
            "image_type": "photo",
            "safesearch": "true",
            "lang": "pt",
            "order": "popular",
            "per_page": str(RESULTS_PER_PAGE),
            "page": str(current_page),
        }
        headers = {"User-Agent": "SISTEMAS-HAKARI/1.0 Discord photo search"}

        try:
            async with aiohttp.ClientSession(
                timeout=PIXABAY_API_TIMEOUT,
                headers=headers,
            ) as session:
                async with session.get(PIXABAY_API_URL, params=params) as response:
                    if response.status in {400, 401, 403}:
                        raise PhotoSearchError(
                            "O Pixabay recusou a chave ou a consulta. Confira PIXABAY_API_KEY."
                        )
                    if response.status == 429:
                        raise PhotoSearchError(
                            "O limite de buscas do Pixabay foi atingido. Tente novamente mais tarde."
                        )
                    response.raise_for_status()
                    payload = await response.json()
        except PhotoSearchError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            raise PhotoSearchError(
                f"Falha ao consultar a API Pixabay ({type(error).__name__})."
            ) from error

        hits = payload.get("hits") if isinstance(payload, dict) else None
        total_hits = payload.get("totalHits") if isinstance(payload, dict) else None
        if not isinstance(hits, list) or type(total_hits) is not int or total_hits < 0:
            raise PhotoSearchError("O Pixabay retornou uma resposta inválida.")
        next_page = (
            current_page + 1
            if hits
            and current_page * RESULTS_PER_PAGE
            < min(total_hits, MAX_PIXABAY_RESULTS)
            else None
        )

        results = []
        for item in hits:
            if not isinstance(item, dict):
                continue
            image_url = item.get("largeImageURL") or item.get("webformatURL")
            source_url = item.get("pageURL")
            if (
                not self.is_https_url(image_url)
                or not self.is_https_url(source_url)
            ):
                continue
            image_host = urlsplit(image_url).hostname
            source_host = urlsplit(source_url).hostname
            if image_host not in {"pixabay.com", "cdn.pixabay.com"}:
                continue
            if source_host not in {"pixabay.com", "www.pixabay.com"}:
                continue

            creator = item.get("user")
            creator_id = item.get("user_id")
            creator_url = (
                f"https://pixabay.com/users/{quote(creator, safe='')}-{creator_id}/"
                if isinstance(creator, str)
                and creator
                and type(creator_id) is int
                else ""
            )
            results.append(
                PhotoResult(
                    title=self.clean_text(item.get("tags"), "Foto do Pixabay"),
                    image_url=image_url,
                    source_url=source_url,
                    creator=self.clean_text(creator, "Criador não informado"),
                    creator_url=creator_url,
                    license="Licença Pixabay",
                    license_url=PIXABAY_LICENSE_URL,
                )
            )
        self._cache[cache_key] = (
            monotonic() + PHOTO_CACHE_TTL_SECONDS,
            tuple(results),
            next_page,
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
        description="Busca fotos no Pixabay com navegação pelos resultados",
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
            log.error("Busca de fotos no Pixabay falhou: %s", error)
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
            ephemeral=True,
            wait=True,
        )
        view.message = message


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Fotos(bot))
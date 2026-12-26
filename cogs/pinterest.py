import os
from typing import Any
from urllib.parse import urlsplit

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from .components_v2 import HotReloadAwareView


PINTEREST_SEARCH_URL = "https://api.pinterest.com/v5/search/partner/pins"
PINTEREST_COUNTRIES = {"AU", "CA", "GB", "IE", "NZ", "US"}
PINTEREST_PAGE_SIZE = 50


def pinterest_access_token() -> str:
    token = os.getenv("PINTEREST_ACCESS_TOKEN", "").strip().strip("\"'").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


class PinterestAPIError(RuntimeError):
    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f"Pinterest API respondeu com HTTP {status}.")


def pinterest_image_url(pin: dict[str, Any]) -> str | None:
    media = pin.get("media")
    images = media.get("images") if isinstance(media, dict) else None
    if not isinstance(images, dict):
        return None

    preferred_sizes = ("1200x", "originals", "600x", "400x300", "150x150")
    for size in preferred_sizes:
        image = images.get(size)
        if isinstance(image, dict):
            url = image.get("url")
            if isinstance(url, str) and urlsplit(url).scheme == "https":
                return url

    for image in images.values():
        if isinstance(image, dict):
            url = image.get("url")
            if isinstance(url, str) and urlsplit(url).scheme == "https":
                return url
    return None


def pinterest_pin_url(pin: dict[str, Any]) -> str | None:
    pin_id = pin.get("id")
    if isinstance(pin_id, (str, int)) and str(pin_id).isdigit():
        return f"https://www.pinterest.com/pin/{pin_id}/"
    return None


def usable_pins(data: dict[str, Any]) -> list[dict[str, str]]:
    items = data.get("items")
    if not isinstance(items, list):
        return []

    results: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        image_url = pinterest_image_url(item)
        pin_url = pinterest_pin_url(item)
        if not image_url or not pin_url:
            continue

        title = item.get("title")
        description = item.get("description")
        results.append(
            {
                "image_url": image_url,
                "pin_url": pin_url,
                "title": title.strip()[:256]
                if isinstance(title, str) and title.strip()
                else "Foto do Pinterest",
                "description": description.strip()[:3000]
                if isinstance(description, str)
                else "",
            }
        )
    return results


class PinterestSearchView(HotReloadAwareView):
    def __init__(
        self,
        cog: "Pinterest",
        owner_id: int,
        query: str,
        country_code: str,
        results: list[dict[str, str]],
        bookmark: str | None,
    ) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.owner_id = owner_id
        self.query = query
        self.country_code = country_code
        self.results = results
        self.bookmark = bookmark
        self.index = 0
        self._rebuild_controls()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Esse resultado pertence a outra pessoa. Rode `/procurar_foto` "
                "para abrir a sua própria busca.",
                ephemeral=True,
            )
            return False
        return True

    def current_embed(self) -> discord.Embed:
        result = self.results[self.index]
        embed = discord.Embed(
            title=result["title"],
            description=result["description"] or None,
            url=result["pin_url"],
            color=discord.Color.blurple(),
        )
        embed.set_image(url=result["image_url"])
        more_results = " • há mais resultados" if self.bookmark else ""
        embed.set_footer(
            text=(
                f"Pinterest • {self.query[:150]} • Foto {self.index + 1}"
                f"{more_results}"
            )
        )
        return embed

    def _rebuild_controls(self) -> None:
        self.clear_items()

        previous = discord.ui.Button(
            label="Foto anterior",
            style=discord.ButtonStyle.secondary,
            disabled=self.index == 0,
        )
        previous.callback = self.show_previous
        self.add_item(previous)

        next_button = discord.ui.Button(
            label="Próxima foto",
            style=discord.ButtonStyle.primary,
            disabled=(self.index >= len(self.results) - 1 and not self.bookmark),
        )
        next_button.callback = self.show_next
        self.add_item(next_button)

        self.add_item(
            discord.ui.Button(
                label="Abrir Pin no Pinterest",
                style=discord.ButtonStyle.link,
                url=self.results[self.index]["pin_url"],
            )
        )

    async def show_previous(self, interaction: discord.Interaction) -> None:
        self.index = max(0, self.index - 1)
        self._rebuild_controls()
        await interaction.response.edit_message(
            embed=self.current_embed(),
            view=self,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def show_next(self, interaction: discord.Interaction) -> None:
        if self.index + 1 < len(self.results):
            self.index += 1
            self._rebuild_controls()
            await interaction.response.edit_message(
                embed=self.current_embed(),
                view=self,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        await interaction.response.defer()
        try:
            previous_count = len(self.results)
            await self._load_next_results()
        except PinterestAPIError as error:
            await interaction.followup.send(
                self.cog.api_error_message(error.status),
                ephemeral=True,
            )
            return
        except (aiohttp.ClientError, TimeoutError, ValueError):
            await interaction.followup.send(
                "Não consegui buscar a próxima página no Pinterest. Tente de novo em instantes.",
                ephemeral=True,
            )
            return

        if len(self.results) > previous_count:
            self.index = previous_count
        self._rebuild_controls()
        await interaction.edit_original_response(
            embed=self.current_embed(),
            view=self,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def _load_next_results(self) -> None:
        cursor = self.bookmark
        while cursor:
            data = await self.cog.search_page(
                self.query,
                self.country_code,
                bookmark=cursor,
            )
            new_cursor = data.get("bookmark")
            self.bookmark = (
                new_cursor
                if isinstance(new_cursor, str) and new_cursor and new_cursor != cursor
                else None
            )
            self.results.extend(usable_pins(data))
            if self.results and self.index < len(self.results) - 1:
                return
            cursor = self.bookmark


class Pinterest(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def search_page(
        self,
        query: str,
        country_code: str,
        *,
        bookmark: str | None = None,
    ) -> dict[str, Any]:
        access_token = pinterest_access_token()
        if not access_token:
            raise RuntimeError("PINTEREST_ACCESS_TOKEN não configurado.")

        params: dict[str, str | int] = {
            "term": query,
            "country_code": country_code,
            "limit": PINTEREST_PAGE_SIZE,
        }
        locale = os.getenv("PINTEREST_SEARCH_LOCALE", "").strip()
        if locale:
            params["locale"] = locale
        if bookmark:
            params["bookmark"] = bookmark

        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(
                PINTEREST_SEARCH_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params=params,
            ) as response:
                if response.status >= 400:
                    raise PinterestAPIError(response.status)
                data = await response.json(content_type=None)

        if not isinstance(data, dict):
            raise ValueError("Pinterest retornou uma resposta inválida.")
        return data

    async def check_token_status(self) -> int | None:
        access_token = pinterest_access_token()
        timeout = aiohttp.ClientTimeout(total=10)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(
                    "https://api.pinterest.com/v5/user_account",
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json",
                    },
                ) as response:
                    return response.status
        except (aiohttp.ClientError, TimeoutError):
            return None

    @staticmethod
    def api_error_message(
        status: int,
        token_check_status: int | None = None,
    ) -> str:
        if status == 401:
            if token_check_status == 200:
                return (
                    "O token foi aceito pelo endpoint `/v5/user_account`, mas a "
                    "busca de Pins retornou 401. Isso aponta para um problema "
                    "específico do endpoint de busca beta ou da autorização do "
                    "app. Confirme o acesso a `/search/partner/pins` no Pinterest."
                )
            if token_check_status == 401:
                return (
                    "O Pinterest também rejeitou o token em `/v5/user_account`. "
                    "O valor carregado pelo bot não é o mesmo token ativo do "
                    "debugger, ou chegou alterado à hospedagem. Copie novamente "
                    "o access token completo para `PINTEREST_ACCESS_TOKEN` e reinicie."
                )
            return (
                "O Pinterest respondeu 401 ao validar a busca. Confirme que "
                "`PINTEREST_ACCESS_TOKEN` contém o access token completo verificado "
                "no debugger. Não envie o token no chat."
            )
        if status == 403:
            return (
                "O Pinterest recusou a busca. Confirme se o app tem acesso ao "
                "endpoint beta `/search/partner/pins` e os escopos `pins:read` "
                "e `boards:read`."
            )
        if status == 429:
            return "O Pinterest limitou as buscas por enquanto. Tente novamente mais tarde."
        return f"A API do Pinterest respondeu com erro HTTP {status}. Tente novamente mais tarde."

    @app_commands.command(
        name="procurar_foto",
        description="Procura fotos no Pinterest",
    )
    @app_commands.describe(termo="O que você quer encontrar no Pinterest")
    async def procurar_foto(
        self,
        interaction: discord.Interaction,
        termo: str,
    ) -> None:
        query = " ".join(termo.split())
        if len(query) < 2 or len(query) > 100:
            await interaction.response.send_message(
                "O termo da busca precisa ter entre 2 e 100 caracteres.",
                ephemeral=True,
            )
            return

        access_token = pinterest_access_token()
        if not access_token:
            await interaction.response.send_message(
                "A busca está indisponível: configure `PINTEREST_ACCESS_TOKEN` "
                "nas variáveis de ambiente do bot.",
                ephemeral=True,
            )
            return
        if access_token.lower().startswith("pinr"):
            await interaction.response.send_message(
                "`PINTEREST_ACCESS_TOKEN` recebeu um refresh token (`pinr`). "
                "Configure o access token (`pina`) nessa variável.",
                ephemeral=True,
            )
            return

        country_code = os.getenv("PINTEREST_SEARCH_COUNTRY", "US").strip().upper()
        if country_code not in PINTEREST_COUNTRIES:
            await interaction.response.send_message(
                "`PINTEREST_SEARCH_COUNTRY` precisa ser AU, CA, GB, IE, NZ ou US.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(thinking=True)
        try:
            data = await self.search_page(query, country_code)
        except PinterestAPIError as error:
            token_check_status = (
                await self.check_token_status()
                if error.status == 401
                else None
            )
            await interaction.followup.send(
                self.api_error_message(error.status, token_check_status),
                ephemeral=True,
            )
            return
        except (aiohttp.ClientError, TimeoutError, ValueError):
            await interaction.followup.send(
                "Não consegui acessar a busca do Pinterest. Tente novamente em instantes.",
                ephemeral=True,
            )
            return

        results = usable_pins(data)
        if not results:
            await interaction.followup.send(
                "Não encontrei fotos para esse termo.",
                ephemeral=True,
            )
            return

        bookmark = data.get("bookmark")
        view = PinterestSearchView(
            self,
            interaction.user.id,
            query,
            country_code,
            results,
            bookmark if isinstance(bookmark, str) and bookmark else None,
        )
        await interaction.followup.send(
            embed=view.current_embed(),
            view=view,
            allowed_mentions=discord.AllowedMentions.none(),
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Pinterest(bot))

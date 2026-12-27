from __future__ import annotations

from collections.abc import Iterable

import discord

from .database import is_database_unavailable, respond_database_unavailable

HOT_RELOAD_MESSAGE = (
    "Estou recarregando meus cogs via Hot-Reload. "
    "Espere de 3 a 5 minutos para rodar este comando novamente."
)


async def hot_reload_interaction_check(
    interaction: discord.Interaction,
) -> bool:
    if getattr(interaction.client, "hot_reload_in_progress", False):
        await interaction.response.send_message(
            HOT_RELOAD_MESSAGE,
            ephemeral=True,
        )
        return False
    return True


class HotReloadAwareView(discord.ui.View):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await hot_reload_interaction_check(interaction)

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ) -> None:
        if is_database_unavailable(error):
            await respond_database_unavailable(interaction)
            return
        await super().on_error(interaction, error, item)


class HotReloadAwareModal(discord.ui.Modal):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await hot_reload_interaction_check(interaction)

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
    ) -> None:
        if is_database_unavailable(error):
            await respond_database_unavailable(interaction)
            return
        await super().on_error(interaction, error)


class ComponentsV2View(discord.ui.LayoutView):
    def __init__(self, *, timeout: float | None = 180):
        super().__init__(timeout=timeout)
        self._message_components: list[discord.ui.Item] = []
        self._control_rows: dict[int, discord.ui.ActionRow] = {}

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await hot_reload_interaction_check(interaction)

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ) -> None:
        if is_database_unavailable(error):
            await respond_database_unavailable(interaction)
            return
        await super().on_error(interaction, error, item)

    def add_item(self, item: discord.ui.Item) -> ComponentsV2View:
        if isinstance(
            item,
            (
                discord.ui.Button,
                discord.ui.Select,
                discord.ui.RoleSelect,
                discord.ui.UserSelect,
                discord.ui.MentionableSelect,
                discord.ui.ChannelSelect,
            ),
        ):
            row_index = item.row
            if row_index is None:
                row_index = next(
                    (
                        index
                        for index, row in self._control_rows.items()
                        if sum(child.width for child in row.children) + item.width <= 5
                    ),
                    max(self._control_rows, default=-1) + 1,
                )

            while (
                row_index in self._control_rows
                and sum(child.width for child in self._control_rows[row_index].children)
                + item.width
                > 5
            ):
                row_index += 5
            row = self._control_rows.get(row_index)
            if row is None:
                row = discord.ui.ActionRow()
                super().add_item(row)
                self._control_rows[row_index] = row
            row.add_item(item)
            return self

        super().add_item(item)
        return self

    def clear_items(self) -> ComponentsV2View:
        for item in list(self.children):
            if item not in self._message_components:
                self.remove_item(item)
        self._control_rows.clear()
        return self

    def set_message(
        self,
        embeds: discord.Embed | Iterable[discord.Embed] | None = None,
        *,
        content: str | None = None,
        hero_url: str | None = None,
    ) -> ComponentsV2View:
        for item in self._message_components:
            self.remove_item(item)
        self._message_components.clear()

        if hero_url:
            hero = discord.ui.MediaGallery()
            hero.add_item(media=hero_url)
            self._message_components.append(hero)

        if content:
            self._message_components.append(
                discord.ui.Container(discord.ui.TextDisplay(content))
            )

        if isinstance(embeds, discord.Embed):
            embeds = (embeds,)
        for embed in embeds or ():
            container = self._container_for_embed(embed)
            if container is not None:
                self._message_components.append(container)

        control_rows = list(self._control_rows.values())
        for row in control_rows:
            self.remove_item(row)
        for item in self._message_components:
            super().add_item(item)
        for row in control_rows:
            super().add_item(row)
        if self.content_length() > 4000:
            raise ValueError("Components V2 messages cannot exceed 4000 text characters.")
        return self

    @staticmethod
    def _container_for_embed(embed: discord.Embed) -> discord.ui.Container | None:
        data = embed.to_dict()
        text: list[str] = []

        author = data.get("author")
        if author and author.get("name"):
            name = author["name"]
            if author.get("url"):
                name = f"[{name}]({author['url']})"
            text.append(f"**{name}**")

        title = data.get("title")
        if title:
            if data.get("url"):
                title = f"[{title}]({data['url']})"
            text.append(f"# {title}")

        if data.get("description"):
            text.append(data["description"])

        for field in data.get("fields", ()):
            text.append(f"**{field['name']}**\n{field['value']}")

        footer = data.get("footer")
        if footer and footer.get("text"):
            text.append(f"-# {footer['text']}")
        if embed.timestamp:
            text.append(f"-# <t:{int(embed.timestamp.timestamp())}:F>")

        children: list[discord.ui.Item] = []
        author_icon_url = author.get("icon_url") if author else None
        thumbnail = data.get("thumbnail")
        thumbnail_url = thumbnail.get("url") if thumbnail else None
        accessory_url = author_icon_url or thumbnail_url
        thumbnail_used_as_accessory = bool(
            thumbnail_url and text and not author_icon_url
        )
        if accessory_url and text:
            author_display = discord.ui.Section(
                discord.ui.TextDisplay(text.pop(0)),
                accessory=discord.ui.Thumbnail(media=accessory_url),
            )
            children.append(author_display)

        combined_text = "\n\n".join(text)
        while combined_text:
            chunk = combined_text[:4000]
            split_at = chunk.rfind("\n")
            if len(combined_text) > 4000 and split_at > 0:
                chunk = combined_text[:split_at]
            children.append(discord.ui.TextDisplay(chunk))
            combined_text = combined_text[len(chunk):].lstrip()

        media_urls = []
        if thumbnail_url and not thumbnail_used_as_accessory:
            media_urls.append(thumbnail_url)
        image = data.get("image")
        if image and image.get("url"):
            media_urls.append(image["url"])
        if media_urls:
            gallery = discord.ui.MediaGallery()
            for url in media_urls[:10]:
                gallery.add_item(media=url)
            children.append(gallery)

        if not children:
            children.append(discord.ui.TextDisplay("\u200b"))

        return discord.ui.Container(*children, accent_color=embed.color.value if embed.color else None)


def components_v2(
    embeds: discord.Embed | Iterable[discord.Embed] | None = None,
    *,
    view: ComponentsV2View | None = None,
    content: str | None = None,
    hero_url: str | None = None,
) -> ComponentsV2View:
    if view is None:
        view = ComponentsV2View()
    elif not isinstance(view, ComponentsV2View):
        raise TypeError("Components V2 messages require a ComponentsV2View.")
    return view.set_message(embeds, content=content, hero_url=hero_url)

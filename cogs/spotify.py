from __future__ import annotations

import asyncio
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import discord
import spotipy
from discord import app_commands
from discord.ext import commands
from flask import Response, request
from spotipy.cache_handler import CacheHandler
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOAuth

import keep_alive


SPOTIFY_SCOPES = (
    "user-read-playback-state "
    "user-modify-playback-state "
    "user-read-currently-playing "
    "playlist-read-private "
    "playlist-read-collaborative"
)
AUTHORIZATION_TIMEOUT_SECONDS = 600
SPOTIFY_PLAYLIST_URL = re.compile(r"^[A-Za-z0-9]{22}$")


class MemoryTokenCache(CacheHandler):
    def __init__(self) -> None:
        self._token: dict[str, Any] | None = None
        self._lock = threading.RLock()

    def get_cached_token(self) -> dict[str, Any] | None:
        with self._lock:
            return self._token.copy() if self._token else None

    def save_token_to_cache(self, token_info: dict[str, Any]) -> None:
        with self._lock:
            self._token = token_info.copy()

    def delete_cached_token(self) -> None:
        with self._lock:
            self._token = None


@dataclass
class PendingAuthorization:
    user_id: int
    oauth: SpotifyOAuth
    started_at: float


_lock = threading.RLock()
_token_caches: dict[int, MemoryTokenCache] = {}
_oauth_by_user: dict[int, SpotifyOAuth] = {}
_pending_authorizations: dict[str, PendingAuthorization] = {}


def _spotify_configuration() -> tuple[str, str, str] | None:
    client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
    client_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("SPOTIFY_REDIRECT_URI", "").strip()
    if not client_id or not client_secret or not redirect_uri:
        return None
    return client_id, client_secret, redirect_uri


def _create_oauth(cache_handler: MemoryTokenCache) -> SpotifyOAuth:
    configuration = _spotify_configuration()
    if configuration is None:
        raise RuntimeError("As variáveis do Spotify não foram configuradas.")
    client_id, client_secret, redirect_uri = configuration
    return SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        scope=SPOTIFY_SCOPES,
        cache_handler=cache_handler,
        open_browser=False,
    )


def _new_authorization(user_id: int) -> str:
    cache_handler = MemoryTokenCache()
    oauth = _create_oauth(cache_handler)
    state = secrets.token_urlsafe(32)
    authorization_url = oauth.get_authorize_url(state=state)

    with _lock:
        _token_caches[user_id] = cache_handler
        _oauth_by_user.pop(user_id, None)
        for old_state, authorization in list(_pending_authorizations.items()):
            if authorization.user_id == user_id:
                _pending_authorizations.pop(old_state, None)
        _pending_authorizations[state] = PendingAuthorization(
            user_id=user_id,
            oauth=oauth,
            started_at=time.time(),
        )

    return authorization_url


def _connected_oauth(user_id: int) -> SpotifyOAuth | None:
    with _lock:
        oauth = _oauth_by_user.get(user_id)
        cache_handler = _token_caches.get(user_id)
    if oauth is None or cache_handler is None:
        return None
    if cache_handler.get_cached_token() is None:
        return None
    return oauth


def _spotify_client(user_id: int) -> spotipy.Spotify | None:
    oauth = _connected_oauth(user_id)
    if oauth is None:
        return None
    return spotipy.Spotify(auth_manager=oauth)


def _playlist_id(value: str) -> str | None:
    value = value.strip()
    if value.startswith("spotify:playlist:"):
        candidate = value.removeprefix("spotify:playlist:")
    elif "://" in value:
        parsed = urlparse(value)
        parts = parsed.path.strip("/").split("/")
        if parsed.hostname not in {"open.spotify.com", "www.open.spotify.com"}:
            return None
        if len(parts) < 2 or parts[0] != "playlist":
            return None
        candidate = parts[1]
    else:
        candidate = value
    return candidate if SPOTIFY_PLAYLIST_URL.fullmatch(candidate) else None


def _callback_response(message: str, status: int = 200) -> Response:
    return Response(message, status=status, mimetype="text/plain; charset=utf-8")


def handle_spotify_callback() -> Response:
    state = request.args.get("state", "")
    with _lock:
        authorization = _pending_authorizations.pop(state, None)

    if authorization is None:
        return _callback_response(
            "Este link de conexão é inválido ou expirou. Volte ao Discord e use /spotify novamente.",
            400,
        )
    if time.time() - authorization.started_at > AUTHORIZATION_TIMEOUT_SECONDS:
        return _callback_response(
            "O link de conexão expirou. Volte ao Discord e use /spotify novamente.",
            400,
        )

    if request.args.get("error"):
        return _callback_response(
            "A autorização foi cancelada. Volte ao Discord e tente /spotify novamente.",
            400,
        )

    code = request.args.get("code")
    if not code:
        return _callback_response(
            "O Spotify não retornou o código de autorização. Tente /spotify novamente.",
            400,
        )

    try:
        token_info = authorization.oauth.get_access_token(
            code,
            as_dict=True,
            check_cache=False,
        )
    except SpotifyException:
        return _callback_response(
            "Não foi possível concluir a conexão com o Spotify. Volte ao Discord e tente novamente.",
            502,
        )

    if not token_info:
        return _callback_response(
            "O Spotify não confirmou a conexão. Volte ao Discord e tente novamente.",
            502,
        )

    with _lock:
        _oauth_by_user[authorization.user_id] = authorization.oauth
    return _callback_response(
        "Conta Spotify conectada. Volte ao Discord e use /spotify para consultar a reprodução."
    )


class Spotify(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def require_spotify(
        self, interaction: discord.Interaction
    ) -> spotipy.Spotify | None:
        client = _spotify_client(interaction.user.id)
        if client is None:
            await interaction.response.send_message(
                "Sua conta Spotify não está conectada. Use `/spotify` para fazer login ou criar uma conta e conectá-la ao bot.",
                ephemeral=True,
            )
        return client

    async def report_spotify_error(
        self, interaction: discord.Interaction, error: SpotifyException
    ) -> None:
        if error.http_status == 401:
            user_id = interaction.user.id
            with _lock:
                cache_handler = _token_caches.get(user_id)
                _oauth_by_user.pop(user_id, None)
            if cache_handler is not None:
                cache_handler.delete_cached_token()
            message = "Sua sessão Spotify expirou. Use `/spotify` para fazer login novamente."
        elif error.http_status == 403:
            message = (
                "O Spotify recusou essa ação. A reprodução remota exige uma conta "
                "Spotify Premium e um dispositivo Spotify ativo."
            )
        elif error.http_status == 404:
            message = (
                "Não encontrei um dispositivo Spotify ativo. Abra o Spotify em um "
                "celular, computador ou outro dispositivo e tente novamente."
            )
        else:
            message = "Não foi possível concluir a ação no Spotify. Tente novamente mais tarde."

        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    @app_commands.command(
        name="spotify",
        description="Conecta sua conta Spotify ou mostra o que está tocando",
    )
    async def spotify_status(self, interaction: discord.Interaction) -> None:
        client = _spotify_client(interaction.user.id)
        if client is None:
            if _spotify_configuration() is None:
                await interaction.response.send_message(
                    "A integração Spotify ainda não foi configurada pelo administrador do bot.",
                    ephemeral=True,
                )
                return
            try:
                authorization_url = _new_authorization(interaction.user.id)
            except RuntimeError as error:
                await interaction.response.send_message(str(error), ephemeral=True)
                return
            await interaction.response.send_message(
                "Para usar os comandos Spotify, conecte sua conta neste link. "
                "Faça login ou crie uma conta Spotify e autorize o bot:\n"
                f"{authorization_url}",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        try:
            current = await asyncio.to_thread(client.current_user_playing_track)
        except SpotifyException as error:
            await self.report_spotify_error(interaction, error)
            return

        item = current.get("item") if current else None
        if not current or not current.get("is_playing") or not item:
            await interaction.followup.send(
                "Sua conta está conectada, mas não há música tocando no momento.",
                ephemeral=True,
            )
            return

        artists = ", ".join(artist["name"] for artist in item.get("artists", []))
        embed = discord.Embed(
            title=item.get("name", "Música desconhecida"),
            description=f"Artista(s): {artists or 'desconhecido'}",
            color=discord.Color.green(),
        )
        album_images = item.get("album", {}).get("images", [])
        if album_images:
            embed.set_thumbnail(url=album_images[0]["url"])
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="spotify_tocar", description="Toca uma música no Spotify")
    @app_commands.describe(busca="Nome da música, artista ou trecho da letra")
    async def spotify_play(
        self, interaction: discord.Interaction, busca: str
    ) -> None:
        client = await self.require_spotify(interaction)
        if client is None:
            return
        await interaction.response.defer(ephemeral=True)
        try:
            results = await asyncio.to_thread(
                client.search, q=busca, type="track", limit=1
            )
            tracks = results.get("tracks", {}).get("items", [])
            if not tracks:
                await interaction.followup.send(
                    "Não encontrei essa música no Spotify.", ephemeral=True
                )
                return
            track = tracks[0]
            await asyncio.to_thread(client.start_playback, uris=[track["uri"]])
        except SpotifyException as error:
            await self.report_spotify_error(interaction, error)
            return

        artist_names = ", ".join(artist["name"] for artist in track["artists"])
        await interaction.followup.send(
            f"Tocando **{track['name']}** — {artist_names}.", ephemeral=True
        )

    @app_commands.command(
        name="spotify_playlist", description="Reproduz uma playlist no Spotify"
    )
    @app_commands.describe(playlist="Link ou ID da playlist Spotify")
    async def spotify_playlist(
        self, interaction: discord.Interaction, playlist: str
    ) -> None:
        client = await self.require_spotify(interaction)
        if client is None:
            return
        playlist_id = _playlist_id(playlist)
        if playlist_id is None:
            await interaction.response.send_message(
                "Informe o link ou o ID de uma playlist Spotify válida.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        try:
            details = await asyncio.to_thread(
                client.playlist, playlist_id, fields="name"
            )
            await asyncio.to_thread(
                client.start_playback,
                context_uri=f"spotify:playlist:{playlist_id}",
            )
        except SpotifyException as error:
            await self.report_spotify_error(interaction, error)
            return
        await interaction.followup.send(
            f"Reproduzindo a playlist **{details.get('name', 'Spotify')}**.",
            ephemeral=True,
        )

    @app_commands.command(name="spotify_pause", description="Pausa a música no Spotify")
    async def spotify_pause(self, interaction: discord.Interaction) -> None:
        client = await self.require_spotify(interaction)
        if client is None:
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await asyncio.to_thread(client.pause_playback)
        except SpotifyException as error:
            await self.report_spotify_error(interaction, error)
            return
        await interaction.followup.send("Música pausada.", ephemeral=True)

    @app_commands.command(name="spotify_resume", description="Retoma a música no Spotify")
    async def spotify_resume(self, interaction: discord.Interaction) -> None:
        client = await self.require_spotify(interaction)
        if client is None:
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await asyncio.to_thread(client.start_playback)
        except SpotifyException as error:
            await self.report_spotify_error(interaction, error)
            return
        await interaction.followup.send("Reprodução retomada.", ephemeral=True)

    @app_commands.command(name="spotify_pular", description="Pula para a próxima música")
    async def spotify_skip(self, interaction: discord.Interaction) -> None:
        client = await self.require_spotify(interaction)
        if client is None:
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await asyncio.to_thread(client.next_track)
        except SpotifyException as error:
            await self.report_spotify_error(interaction, error)
            return
        await interaction.followup.send("Música pulada.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    keep_alive.spotify_callback_handler = handle_spotify_callback
    await bot.add_cog(Spotify(bot))

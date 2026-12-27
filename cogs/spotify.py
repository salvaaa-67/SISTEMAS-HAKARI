from __future__ import annotations

import asyncio
import asyncpg
import html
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
from cryptography.fernet import Fernet, InvalidToken
from discord import app_commands
from discord.ext import commands
from flask import Response, request
from spotipy.cache_handler import CacheHandler
from spotipy.exceptions import SpotifyException, SpotifyOauthError
from spotipy.oauth2 import SpotifyOAuth

import keep_alive
from .components_v2 import ComponentsV2View, components_v2
from .database import (
    DATABASE_UNAVAILABLE_MESSAGE,
    DatabaseUnavailable,
    Pool,
    create_pool,
    is_database_unavailable,
    respond_database_unavailable,
)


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
    def __init__(self, user_id: int) -> None:
        self.user_id = user_id
        self._token: dict[str, Any] | None = None
        self._lock = threading.RLock()

    def get_cached_token(self) -> dict[str, Any] | None:
        with self._lock:
            return self._token.copy() if self._token else None

    def save_token_to_cache(self, token_info: dict[str, Any]) -> None:
        token = token_info.copy()
        with self._lock:
            refresh_token = token.get("refresh_token")
            if not refresh_token and self._token is not None:
                refresh_token = self._token.get("refresh_token")
                if refresh_token:
                    token["refresh_token"] = refresh_token
        if not refresh_token:
            raise TokenPersistenceError(
                "O Spotify não forneceu um token de renovação para persistir."
            )
        _persist_refresh_token_sync(self.user_id, refresh_token)
        with self._lock:
            self._token = token

    def delete_cached_token(self) -> None:
        with self._lock:
            self._token = None


class TokenPersistenceError(RuntimeError):
    pass


@dataclass
class PendingAuthorization:
    user_id: int
    oauth: SpotifyOAuth
    started_at: float


_lock = threading.RLock()
_token_caches: dict[int, MemoryTokenCache] = {}
_oauth_by_user: dict[int, SpotifyOAuth] = {}
_pending_authorizations: dict[str, PendingAuthorization] = {}
_token_pool: Pool | None = None
_token_fernet: Fernet | None = None
_token_loop: asyncio.AbstractEventLoop | None = None
_token_loop_thread_id: int | None = None
_token_store_error: str | None = None
_token_store_database_unavailable = False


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


async def _store_refresh_token(user_id: int, refresh_token: str) -> None:
    if _token_pool is None or _token_fernet is None:
        raise TokenPersistenceError("O armazenamento seguro não foi inicializado.")
    encrypted_token = _token_fernet.encrypt(
        refresh_token.encode("utf-8")
    ).decode("ascii")
    try:
        await _token_pool.execute(
            """
            INSERT INTO spotify_refresh_tokens (
                discord_user_id, encrypted_refresh_token, updated_at
            )
            VALUES ($1, $2, NOW())
            ON CONFLICT (discord_user_id) DO UPDATE SET
                encrypted_refresh_token = EXCLUDED.encrypted_refresh_token,
                updated_at = NOW()
            """,
            user_id,
            encrypted_token,
        )
    except (
        DatabaseUnavailable,
        asyncpg.PostgresError,
        asyncpg.InterfaceError,
        OSError,
        TimeoutError,
    ) as error:
        raise TokenPersistenceError(
            "Não foi possível salvar o token Spotify criptografado."
        ) from error


def _persist_refresh_token_sync(user_id: int, refresh_token: str) -> None:
    loop = _token_loop
    if (
        loop is None
        or loop.is_closed()
        or _token_loop_thread_id == threading.get_ident()
    ):
        raise TokenPersistenceError(
            "O armazenamento seguro Spotify não está pronto para persistir tokens."
        )
    try:
        future = asyncio.run_coroutine_threadsafe(
            _store_refresh_token(user_id, refresh_token),
            loop,
        )
    except RuntimeError as error:
        raise TokenPersistenceError(
            "O armazenamento seguro Spotify não está disponível."
        ) from error
    try:
        future.result(timeout=30)
    except TimeoutError as error:
        future.cancel()
        raise TokenPersistenceError(
            "A gravação segura do token Spotify expirou."
        ) from error


async def _delete_refresh_token(user_id: int) -> None:
    if _token_pool is None:
        raise TokenPersistenceError("O armazenamento seguro não foi inicializado.")
    try:
        await _token_pool.execute(
            "DELETE FROM spotify_refresh_tokens WHERE discord_user_id = $1",
            user_id,
        )
    except (
        DatabaseUnavailable,
        asyncpg.PostgresError,
        asyncpg.InterfaceError,
        OSError,
        TimeoutError,
    ) as error:
        raise TokenPersistenceError(
            "Não foi possível remover o token Spotify inválido do banco."
        ) from error


async def _initialize_token_store() -> None:
    global _token_pool, _token_fernet, _token_loop, _token_loop_thread_id
    global _token_store_error, _token_store_database_unavailable

    encryption_key = os.getenv("SPOTIFY_TOKEN_ENCRYPTION_KEY", "").strip()
    if not encryption_key:
        raise TokenPersistenceError(
            "A variável SPOTIFY_TOKEN_ENCRYPTION_KEY não está configurada."
        )
    try:
        fernet = Fernet(encryption_key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as error:
        raise TokenPersistenceError(
            "SPOTIFY_TOKEN_ENCRYPTION_KEY não é uma chave Fernet válida."
        ) from error

    if _spotify_configuration() is None:
        raise TokenPersistenceError(
            "As variáveis SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET e "
            "SPOTIFY_REDIRECT_URI precisam estar configuradas."
        )

    pool = await create_pool()
    await pool.execute(
        """
        CREATE TABLE IF NOT EXISTS spotify_refresh_tokens (
            discord_user_id BIGINT PRIMARY KEY,
            encrypted_refresh_token TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    rows = await pool.fetch(
        "SELECT discord_user_id, encrypted_refresh_token "
        "FROM spotify_refresh_tokens"
    )

    restored: list[tuple[int, str, SpotifyOAuth, MemoryTokenCache]] = []
    for row in rows:
        user_id = int(row["discord_user_id"])
        try:
            refresh_token = fernet.decrypt(
                row["encrypted_refresh_token"].encode("ascii")
            ).decode("utf-8")
        except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError) as error:
            raise TokenPersistenceError(
                "Não foi possível descriptografar um token Spotify. "
                "Verifique se SPOTIFY_TOKEN_ENCRYPTION_KEY não foi alterada."
            ) from error

        cache_handler = MemoryTokenCache(user_id)
        cache_handler._token = {
            "access_token": "",
            "expires_at": 0,
            "refresh_token": refresh_token,
            "scope": SPOTIFY_SCOPES,
            "token_type": "Bearer",
        }
        restored.append(
            (user_id, refresh_token, _create_oauth(cache_handler), cache_handler)
        )

    _token_pool = pool
    _token_fernet = fernet
    _token_loop = asyncio.get_running_loop()
    _token_loop_thread_id = threading.get_ident()
    with _lock:
        for user_id, _, oauth, cache_handler in restored:
            _token_caches[user_id] = cache_handler
            _oauth_by_user[user_id] = oauth
    _token_store_error = None
    _token_store_database_unavailable = False


def _new_authorization(user_id: int) -> str:
    cache_handler = MemoryTokenCache(user_id)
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


def _format_duration(milliseconds: int | None) -> str:
    if not isinstance(milliseconds, int) or milliseconds < 0:
        return "Não informado"
    minutes, seconds = divmod(milliseconds // 1000, 60)
    return f"{minutes}:{seconds:02d}"


def _spotify_embed(
    title: str,
    description: str,
    *,
    color: discord.Color | None = None,
    url: str | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=description,
        color=color or discord.Color.green(),
        url=url,
    )
    embed.set_author(name="Spotify")
    embed.set_footer(text="Integração Spotify • HAKARI")
    return embed


async def _find_playlist(
    client: spotipy.Spotify, query: str
) -> tuple[str, dict[str, Any], bool] | None:
    playlist_id = _playlist_id(query)
    matched_by_name = playlist_id is None
    if matched_by_name:
        if "://" in query or query.startswith("spotify:"):
            return None
        results = await asyncio.to_thread(
            client.search, q=query, type="playlist", limit=10
        )
        items = results.get("playlists", {}).get("items", []) or []
        items = [item for item in items if item]
        if not items:
            return None

        exact_matches = [
            item
            for item in items
            if str(item.get("name") or "").casefold() == query.casefold()
        ]
        playlist_id = (exact_matches or items)[0].get("id")
        if not playlist_id:
            return None

    details = await asyncio.to_thread(
        client.playlist,
        playlist_id,
        fields=(
            "name,description,images,tracks.total,owner.display_name,"
            "public,external_urls"
        ),
    )
    return playlist_id, details, matched_by_name


def _callback_response(message: str, status: int = 200) -> Response:
    success = status < 400
    title = "Conta conectada!" if success else "Conexão não concluída"
    status_text = "AUTORIZAÇÃO CONCLUÍDA" if success else "NÃO FOI POSSÍVEL AUTORIZAR"
    accent = "#1db954" if success else "#e56b6f"
    symbol = "&#10003;" if success else "!"
    safe_message = html.escape(message)
    page = f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#101820">
  <title>{title} | HAKARI Spotify</title>
  <style>
    :root {{ color-scheme: light; font-family: Inter, "Segoe UI", Arial, sans-serif; }}
    * {{ box-sizing: border-box; }}
    body {{
      min-height: 100vh; margin: 0; padding: 24px;
      display: grid; place-items: center;
      background: radial-gradient(ellipse at 15% 10%, #243b45 0, transparent 42%),
                  linear-gradient(145deg, #101820, #17242c 62%, #101820);
      color: #17212b;
    }}
    main {{
      width: min(100%, 520px); padding: clamp(28px, 7vw, 48px);
      border: 1px solid rgba(255,255,255,.55); border-radius: 24px;
      background: #fff; box-shadow: 0 28px 80px rgba(0,0,0,.32);
    }}
    .brand {{ color: #687681; font-size: .76rem; font-weight: 800;
      letter-spacing: .16em; text-transform: uppercase; }}
    .mark {{
      width: 64px; height: 64px; margin: 30px 0 22px;
      display: grid; place-items: center; border-radius: 20px;
      background: {accent}; color: #fff; font-size: 2rem; font-weight: 700;
      box-shadow: 0 10px 24px {accent}44;
    }}
    .eyebrow {{ color: {accent}; font-size: .7rem; font-weight: 800;
      letter-spacing: .12em; }}
    h1 {{ margin: 10px 0 14px; color: #15212b;
      font-size: clamp(1.8rem, 7vw, 2.45rem); letter-spacing: -.045em; }}
    p {{ margin: 0; color: #586571; font-size: 1rem; line-height: 1.7; }}
    .next {{ margin-top: 28px; padding-top: 20px;
      border-top: 1px solid #e8edf0; color: #81909b; font-size: .82rem; }}
    a {{ display: inline-flex; align-items: center; justify-content: center;
      min-height: 46px; margin-top: 24px; padding: 0 20px;
      border-radius: 12px; background: #15212b; color: #fff;
      font-size: .92rem; font-weight: 700; text-decoration: none; }}
    a:hover {{ background: #263a46; }}
    a:focus-visible {{ outline: 3px solid {accent}; outline-offset: 3px; }}
  </style>
</head>
<body>
  <main>
    <div class="brand">HAKARI <span aria-hidden="true">×</span> Spotify</div>
    <div class="mark" aria-hidden="true">{symbol}</div>
    <div class="eyebrow">{status_text}</div>
    <h1>{title}</h1>
    <p role="status" aria-live="polite">{safe_message}</p>
    <div class="next">Você pode fechar esta página e continuar no Discord.</div>
    <a href="https://discord.com/app">Voltar ao Discord</a>
  </main>
</body>
</html>"""
    return Response(page, status=status, mimetype="text/html; charset=utf-8")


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
    except TokenPersistenceError as error:
        print(
            f"[SPOTIFY] Não foi possível persistir o token OAuth: {error}",
            flush=True,
        )
        if is_database_unavailable(error):
            return _callback_response(DATABASE_UNAVAILABLE_MESSAGE, 503)
        return _callback_response(
            "O login foi autorizado, mas não foi possível salvar a conexão com segurança. "
            "Avise o administrador do bot e tente novamente mais tarde.",
            503,
        )
    except (SpotifyException, SpotifyOauthError):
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


class SpotifyControlView(ComponentsV2View):
    def __init__(self, cog: Spotify, user_id: int) -> None:
        super().__init__(timeout=900)
        self.cog = cog
        self.user_id = user_id
        self.add_control(
            "Tocar música",
            discord.ButtonStyle.primary,
            "spotify:play_track",
            self.play_track,
            row=0,
        )
        self.add_control(
            "Playlist",
            discord.ButtonStyle.primary,
            "spotify:play_playlist",
            self.play_playlist,
            row=0,
        )
        self.add_control(
            "⏯️ Pausar / retomar",
            discord.ButtonStyle.success,
            "spotify:toggle_playback",
            self.toggle_playback,
            row=1,
        )
        self.add_control(
            "⏭️ Pular",
            discord.ButtonStyle.secondary,
            "spotify:skip",
            self.skip,
            row=1,
        )
        self.add_control(
            "🔄 Atualizar",
            discord.ButtonStyle.secondary,
            "spotify:refresh",
            self.refresh,
            row=1,
        )

    def add_control(
        self,
        label: str,
        style: discord.ButtonStyle,
        custom_id: str,
        callback: Any,
        *,
        row: int,
    ) -> None:
        button = discord.ui.Button(
            label=label,
            style=style,
            custom_id=custom_id,
            row=row,
        )
        button.callback = callback
        self.add_item(button)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "Este painel Spotify pertence a outra pessoa. Use `/spotify` para abrir o seu.",
                ephemeral=True,
            )
            return False
        return True

    async def play_track(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(
            SpotifySearchModal(
                self.cog,
                self.user_id,
                "track",
            )
        )

    async def play_playlist(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(
            SpotifySearchModal(
                self.cog,
                self.user_id,
                "playlist",
            )
        )

    async def toggle_playback(self, interaction: discord.Interaction) -> None:
        await self.cog.toggle_playback(interaction)

    async def skip(self, interaction: discord.Interaction) -> None:
        await self.cog.skip_track(interaction)

    async def refresh(self, interaction: discord.Interaction) -> None:
        await self.cog.refresh_controls(interaction)


class SpotifySearchModal(discord.ui.Modal):
    def __init__(
        self,
        cog: Spotify,
        user_id: int,
        search_type: str,
    ) -> None:
        title = (
            "Tocar música no Spotify"
            if search_type == "track"
            else "Buscar playlist no Spotify"
        )
        super().__init__(title=title, timeout=300)
        self.cog = cog
        self.user_id = user_id
        self.search_type = search_type
        self.query = discord.ui.TextInput(
            label=(
                "Nome da música ou artista"
                if search_type == "track"
                else "Nome, link ou ID da playlist"
            ),
            placeholder=(
                "Ex.: artista e nome da música"
                if search_type == "track"
                else "Ex.: minha playlist ou link do Spotify"
            ),
            max_length=100,
        )
        self.add_item(self.query)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.user_id:
            await self.cog.send_embed(
                interaction,
                _spotify_embed(
                    "Ação não autorizada",
                    "Este formulário pertence a outra pessoa.",
                    color=discord.Color.red(),
                ),
            )
            return

        await interaction.response.defer(ephemeral=True)
        client = _spotify_client(self.user_id)
        if client is None:
            await self.cog.send_embed(
                interaction,
                _spotify_embed(
                    "Conecte sua conta",
                    "Sua conta Spotify não está conectada. Use `/spotify` para entrar ou criar uma conta.",
                    color=discord.Color.orange(),
                ),
            )
            return

        query = self.query.value.strip()
        if not query:
            await self.cog.send_embed(
                interaction,
                _spotify_embed(
                    "Busca vazia",
                    "Digite o nome da música ou playlist, ou informe o link/ID.",
                    color=discord.Color.orange(),
                ),
            )
            return

        try:
            if self.search_type == "track":
                results = await asyncio.to_thread(
                    client.search, q=query, type="track", limit=1
                )
                tracks = results.get("tracks", {}).get("items", [])
                if not tracks:
                    await self.cog.send_embed(
                        interaction,
                        _spotify_embed(
                            "Música não encontrada",
                            f"Não encontrei resultados no Spotify para **{query}**.",
                            color=discord.Color.orange(),
                        ),
                    )
                    return
                track = tracks[0]
                await asyncio.to_thread(
                    client.start_playback, uris=[track["uri"]]
                )
                embed = self.cog.track_embed(
                    track,
                    "A reprodução foi iniciada no dispositivo Spotify ativo.",
                )
            else:
                found_playlist = await _find_playlist(client, query)
                if found_playlist is None:
                    await self.cog.send_embed(
                        interaction,
                        _spotify_embed(
                            "Playlist não encontrada",
                            "Não encontrei uma playlist correspondente. Informe um nome, link ou ID válido.",
                            color=discord.Color.orange(),
                        ),
                    )
                    return
                playlist_id, details, matched_by_name = found_playlist
                await asyncio.to_thread(
                    client.start_playback,
                    context_uri=f"spotify:playlist:{playlist_id}",
                )
                embed = self.cog.playlist_embed(details, matched_by_name)
        except TokenPersistenceError as error:
            await self.cog.report_persistence_error(interaction, error)
            return
        except (SpotifyException, SpotifyOauthError) as error:
            await self.cog.report_spotify_error(interaction, error)
            return

        embed.add_field(
            name="Painel",
            value="Use **Atualizar** para sincronizar os controles com a reprodução.",
            inline=False,
        )
        await self.cog.send_embed(interaction, embed)


class Spotify(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def send_embed(
        self, interaction: discord.Interaction, embed: discord.Embed
    ) -> None:
        view = components_v2(embed)
        if interaction.response.is_done():
            await interaction.followup.send(view=view, ephemeral=True)
        else:
            await interaction.response.send_message(view=view, ephemeral=True)

    async def require_spotify(
        self, interaction: discord.Interaction
    ) -> spotipy.Spotify | None:
        if _token_store_error:
            if _token_store_database_unavailable:
                await respond_database_unavailable(interaction)
                return None
            await self.send_embed(
                interaction,
                _spotify_embed(
                    "Conexão Spotify indisponível",
                    "O armazenamento seguro de conexões não está pronto. "
                    "O administrador deve conferir o banco de dados e "
                    "SPOTIFY_TOKEN_ENCRYPTION_KEY.",
                    color=discord.Color.red(),
                ),
            )
            return None

        client = _spotify_client(interaction.user.id)
        if client is None:
            await self.send_embed(
                interaction,
                _spotify_embed(
                    "Conecte sua conta",
                    "Este comando precisa de uma conta Spotify conectada. "
                    "Use `/spotify` para entrar ou criar sua conta e autorizar o bot.",
                    color=discord.Color.orange(),
                ),
            )
        return client

    async def report_persistence_error(
        self, interaction: discord.Interaction, error: TokenPersistenceError
    ) -> None:
        print(f"[SPOTIFY] Erro no armazenamento de tokens: {error}", flush=True)
        if is_database_unavailable(error):
            await respond_database_unavailable(interaction)
            return
        await self.send_embed(
            interaction,
            _spotify_embed(
                "Conexão não salva",
                "Não foi possível guardar a conexão Spotify com segurança. "
                "A ação não foi concluída; tente novamente mais tarde.",
                color=discord.Color.red(),
            ),
        )

    async def report_spotify_error(
        self,
        interaction: discord.Interaction,
        error: SpotifyException | SpotifyOauthError,
    ) -> None:
        if isinstance(error, SpotifyOauthError):
            if error.error in {"invalid_grant", "invalid_token"}:
                await self.discard_session(interaction.user.id)
                message = (
                    "A autorização Spotify expirou ou foi revogada. "
                    "Use `/spotify` para conectar sua conta novamente."
                )
            else:
                message = (
                    "O Spotify recusou a autorização. O administrador deve "
                    "verificar as credenciais e configurações do app."
                )
        elif error.http_status == 401:
            user_id = interaction.user.id
            await self.discard_session(user_id)
            message = "Sua sessão Spotify expirou. Use `/spotify` para fazer login novamente."
        elif (
            error.http_status == 403
            and "not registered for this application"
            in (error.msg or "").casefold()
        ):
            message = (
                "Você precisa de uma conta Premium para usar este recurso. O Spotify não permite reprodução remota em contas gratuítas."
            )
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

        await self.send_embed(
            interaction,
            _spotify_embed(
                "Não foi possível concluir a ação",
                message,
                color=discord.Color.red(),
            ),
        )

    async def discard_session(self, user_id: int) -> None:
        with _lock:
            cache_handler = _token_caches.get(user_id)
            _oauth_by_user.pop(user_id, None)
        if cache_handler is not None:
            cache_handler.delete_cached_token()
        try:
            await _delete_refresh_token(user_id)
        except TokenPersistenceError as error:
            print(f"[SPOTIFY] Não foi possível remover token inválido: {error}", flush=True)

    def track_embed(
        self, track: dict[str, Any], description: str
    ) -> discord.Embed:
        artists = ", ".join(
            artist["name"] for artist in track.get("artists", [])
        )
        embed = _spotify_embed(
            track.get("name", "Música desconhecida"),
            description,
            url=track.get("external_urls", {}).get("spotify"),
        )
        embed.add_field(
            name="Artista(s)", value=artists or "Não informado", inline=True
        )
        embed.add_field(
            name="Álbum",
            value=track.get("album", {}).get("name", "Não informado"),
            inline=True,
        )
        embed.add_field(
            name="Duração",
            value=_format_duration(track.get("duration_ms")),
            inline=True,
        )
        images = track.get("album", {}).get("images", [])
        if images:
            embed.set_thumbnail(url=images[0]["url"])
        return embed

    def playlist_embed(
        self, details: dict[str, Any], matched_by_name: bool
    ) -> discord.Embed:
        embed = _spotify_embed(
            details.get("name", "Playlist do Spotify"),
            (
                "Playlist encontrada pelo nome e reprodução iniciada."
                if matched_by_name
                else "Reprodução da playlist iniciada."
            ),
            url=details.get("external_urls", {}).get("spotify"),
        )
        owner = details.get("owner") or {}
        embed.add_field(
            name="Criada por",
            value=owner.get("display_name", "Não informado"),
            inline=True,
        )
        total_tracks = (details.get("tracks") or {}).get("total")
        embed.add_field(
            name="Faixas",
            value=str(total_tracks) if total_tracks is not None else "Não informado",
            inline=True,
        )
        visibility = details.get("public")
        embed.add_field(
            name="Visibilidade",
            value=(
                "Pública"
                if visibility is True
                else "Privada"
                if visibility is False
                else "Não informada"
            ),
            inline=True,
        )
        description = details.get("description")
        if description:
            embed.add_field(name="Descrição", value=description[:1024], inline=False)
        images = details.get("images") or []
        if images:
            embed.set_thumbnail(url=images[0]["url"])
        return embed

    async def control_panel(
        self, user_id: int, client: spotipy.Spotify
    ) -> ComponentsV2View:
        current = await asyncio.to_thread(client.current_user_playing_track)
        item = current.get("item") if current else None
        is_playing = bool(current and current.get("is_playing") and item)

        if item:
            artists = ", ".join(
                artist["name"] for artist in item.get("artists", [])
            )
            embed = _spotify_embed(
                item.get("name", "Música desconhecida"),
                (
                    "Tocando agora"
                    if is_playing
                    else "A reprodução está pausada no Spotify."
                ),
                color=(
                    discord.Color.green()
                    if is_playing
                    else discord.Color.orange()
                ),
                url=item.get("external_urls", {}).get("spotify"),
            )
            embed.add_field(
                name="Artista(s)",
                value=artists or "Não informado",
                inline=True,
            )
            embed.add_field(
                name="Álbum",
                value=item.get("album", {}).get("name", "Não informado"),
                inline=True,
            )
            embed.add_field(
                name="Duração",
                value=_format_duration(item.get("duration_ms")),
                inline=True,
            )
            progress = current.get("progress_ms")
            if isinstance(progress, int):
                embed.add_field(
                    name="Progresso",
                    value=(
                        f"{_format_duration(progress)} / "
                        f"{_format_duration(item.get('duration_ms'))}"
                    ),
                    inline=True,
                )
            album_images = item.get("album", {}).get("images", [])
            if album_images:
                embed.set_thumbnail(url=album_images[0]["url"])
        else:
            embed = _spotify_embed(
                "Nenhuma música ativa",
                "Use os botões abaixo para tocar uma música ou playlist. "
                "A reprodução será controlada no seu dispositivo Spotify ativo.",
                color=discord.Color.blurple(),
            )

        controls = SpotifyControlView(self, user_id)
        return components_v2(embed, view=controls)

    async def toggle_playback(
        self, interaction: discord.Interaction
    ) -> None:
        client = await self.require_spotify(interaction)
        if client is None:
            return
        await interaction.response.defer()
        try:
            current = await asyncio.to_thread(
                client.current_user_playing_track
            )
            if current and current.get("is_playing"):
                await asyncio.to_thread(client.pause_playback)
                action = "pausada"
                description = "O Spotify pausou a reprodução."
            else:
                await asyncio.to_thread(client.start_playback)
                action = "retomada"
                description = "O Spotify retomou a reprodução."
            panel = await self.control_panel(interaction.user.id, client)
        except TokenPersistenceError as error:
            await self.report_persistence_error(interaction, error)
            return
        except (SpotifyException, SpotifyOauthError) as error:
            await self.report_spotify_error(interaction, error)
            return

        await interaction.edit_original_response(view=panel)
        await self.send_embed(
            interaction,
            _spotify_embed(
                f"Reprodução {action}",
                description,
            ),
        )

    async def skip_track(self, interaction: discord.Interaction) -> None:
        client = await self.require_spotify(interaction)
        if client is None:
            return
        await interaction.response.defer()
        try:
            await asyncio.to_thread(client.next_track)
            panel = await self.control_panel(interaction.user.id, client)
        except TokenPersistenceError as error:
            await self.report_persistence_error(interaction, error)
            return
        except (SpotifyException, SpotifyOauthError) as error:
            await self.report_spotify_error(interaction, error)
            return

        await interaction.edit_original_response(view=panel)
        await self.send_embed(
            interaction,
            _spotify_embed(
                "Próxima faixa",
                "O Spotify avançou para a próxima música.",
            ),
        )

    async def refresh_controls(
        self, interaction: discord.Interaction
    ) -> None:
        client = await self.require_spotify(interaction)
        if client is None:
            return
        await interaction.response.defer()
        try:
            panel = await self.control_panel(interaction.user.id, client)
        except TokenPersistenceError as error:
            await self.report_persistence_error(interaction, error)
            return
        except (SpotifyException, SpotifyOauthError) as error:
            await self.report_spotify_error(interaction, error)
            return
        await interaction.edit_original_response(view=panel)

    @app_commands.command(
        name="spotify",
        description="Abre o painel para conectar e controlar sua conta Spotify",
    )
    async def spotify_status(self, interaction: discord.Interaction) -> None:
        if _token_store_error:
            if _token_store_database_unavailable:
                await respond_database_unavailable(interaction)
                return
            await self.send_embed(
                interaction,
                _spotify_embed(
                    "Conexão Spotify indisponível",
                    "O armazenamento seguro de conexões não está pronto. "
                    "O administrador deve conferir o banco de dados e "
                    "SPOTIFY_TOKEN_ENCRYPTION_KEY.",
                    color=discord.Color.red(),
                ),
            )
            return

        client = _spotify_client(interaction.user.id)
        if client is None:
            if _spotify_configuration() is None:
                await self.send_embed(
                    interaction,
                    _spotify_embed(
                        "Spotify indisponível",
                        "A integração ainda não foi configurada pelo administrador do bot.",
                        color=discord.Color.orange(),
                    ),
                )
                return
            try:
                authorization_url = _new_authorization(interaction.user.id)
            except RuntimeError as error:
                await self.send_embed(
                    interaction,
                    _spotify_embed(
                        "Não foi possível conectar",
                        str(error),
                        color=discord.Color.red(),
                    ),
                )
                return
            embed = _spotify_embed(
                "Conecte sua conta Spotify",
                "Para continuar, entre na sua conta Spotify ou crie uma conta e "
                "autorize o HAKARI. Depois da autorização, volte aqui e use `/spotify`.\n\n"
                f"[Entrar e autorizar o Spotify]({authorization_url})",
                color=discord.Color.green(),
            )
            embed.add_field(
                name="Sua privacidade",
                value="A autorização permite ao bot consultar e controlar sua reprodução.",
                inline=False,
            )
            await self.send_embed(interaction, embed)
            return

        await interaction.response.defer(ephemeral=True)
        try:
            panel = await self.control_panel(interaction.user.id, client)
        except TokenPersistenceError as error:
            await self.report_persistence_error(interaction, error)
            return
        except (SpotifyException, SpotifyOauthError) as error:
            await self.report_spotify_error(interaction, error)
            return
        await interaction.followup.send(view=panel, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    global _token_store_error
    global _token_store_database_unavailable
    try:
        await _initialize_token_store()
    except (
        DatabaseUnavailable,
        TokenPersistenceError,
        RuntimeError,
        ValueError,
        asyncpg.PostgresError,
        asyncpg.InterfaceError,
        OSError,
        TimeoutError,
    ) as error:
        _token_store_error = f"{type(error).__name__}: {error}"
        _token_store_database_unavailable = is_database_unavailable(error)
        print(
            "[SPOTIFY] Persistência desativada; verifique DATABASE_URL, "
            f"SPOTIFY_TOKEN_ENCRYPTION_KEY e as credenciais Spotify: {error}",
            flush=True,
        )
    keep_alive.spotify_callback_handler = handle_spotify_callback
    await bot.add_cog(Spotify(bot))

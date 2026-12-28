import asyncio
import array
import math
import shlex
import shutil
import traceback
from dataclasses import dataclass, field
from typing import Callable

import discord
import imageio_ffmpeg
import yt_dlp
from discord import app_commands
from discord.ext import commands

from .components_v2 import HotReloadAwareView, components_v2


YTDL_OPTIONS = {
    "format": "bestaudio/best",
    "format_sort": ["+abr", "+asr"],
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "default_search": "scsearch1",
    "source_address": "0.0.0.0",
    "http_headers": {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
    },
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}
FFMPEG_EXECUTABLE = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()


class AudioLevelMonitor(discord.AudioSource):
    def __init__(
        self,
        source: discord.AudioSource,
        on_levels: Callable[[int, float], None] | None = None,
    ):
        self.source = source
        self.on_levels = on_levels
        self.frames_checked = 0
        self.sample_count = 0
        self.peak = 0
        self.sum_squares = 0
        self.logged = False

    def read(self) -> bytes:
        data = self.source.read()
        if data and self.frames_checked < 100:
            samples = array.array("h")
            samples.frombytes(data)
            if samples:
                self.peak = max(self.peak, max(abs(sample) for sample in samples))
                self.sample_count += len(samples)
                self.sum_squares += sum(sample * sample for sample in samples)
            self.frames_checked += 1

        if not self.logged and (self.frames_checked >= 100 or not data):
            rms = (
                math.sqrt(self.sum_squares / self.sample_count)
                if self.sample_count
                else 0
            )
            print(
                f"Nível PCM inicial: pico={self.peak}/32768, "
                f"RMS={rms:.0f}/32768, quadros={self.frames_checked}",
                flush=True,
            )
            if self.on_levels:
                self.on_levels(self.peak, rms)
            self.logged = True

        return data

    def is_opus(self) -> bool:
        return self.source.is_opus()

    def cleanup(self) -> None:
        self.source.cleanup()


def soundcloud_dl_instance(noplaylist: bool = True) -> yt_dlp.YoutubeDL:
    options = YTDL_OPTIONS.copy()
    options["noplaylist"] = noplaylist
    return yt_dlp.YoutubeDL(options)


def describe_soundcloud_error(error: Exception) -> str:
    message = str(error)
    normalized = message.lower()

    print(f"[LOG DE ERRO DO PLAYER/SOUNDCLOUD]: {type(error).__name__}: {message}", flush=True)
    traceback.print_exc()

    if "404" in normalized or "not found" in normalized:
        return "Essa faixa ou playlist do SoundCloud não foi encontrada ou ficou privada."

    if "403" in normalized or "geo" in normalized or "region" in normalized:
        return "O SoundCloud bloqueou o acesso a essa faixa na região do servidor."

    if "unavailable" in normalized or "removed" in normalized:
        return "Essa música do SoundCloud está indisponível ou foi removida."

    return f"Erro ao processar áudio do SoundCloud: {message}"


@dataclass
class Track:
    title: str
    url: str
    requested_by: str
    text_channel_id: int
    artist: str
    duration: float | None
    thumbnail: str | None
    recovery_attempts: int = 0


@dataclass
class MusicState:
    queue: list[Track] = field(default_factory=list)
    history: list[Track] = field(default_factory=list)
    current: Track | None = None
    worker: asyncio.Task | None = None
    generation: int = 0
    volume: int = 100
    started_at: float | None = None
    elapsed: float = 0
    preparing: bool = False
    last_error: str | None = None
    last_failed_track: Track | None = None
    pcm_peak: int | None = None
    pcm_rms: float | None = None
    loop: bool = False


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "Desconhecida"
    if seconds > 10 * 60 * 60:
        return "Mais de 10 horas"

    total_seconds = int(seconds)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}min {secs}s"
    if minutes:
        return f"{minutes}min {secs}s"
    return f"{secs}s"


def format_elapsed(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    minutes, remainder = divmod(total_seconds, 60)
    hours, mins = divmod(minutes, 60)
    if hours:
        return f"{hours}h {mins}min {remainder}s"
    return f"{mins}min {remainder}s"


def format_clock(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    if seconds > 10 * 60 * 60:
        return "Mais de 10 horas"

    total_seconds = int(seconds)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02}:{secs:02}"
    return f"{minutes}:{secs:02}"


def _build_search_query(query: str) -> str:
    cleaned = query.strip()
    if cleaned.startswith(("http://", "https://", "scsearch:")):
        return cleaned
    return f"scsearch1:{cleaned}"


def extract_track(query: str) -> Track:
    search_target = _build_search_query(query)
    with soundcloud_dl_instance(noplaylist=True) as ytdl:
        result = ytdl.extract_info(search_target, download=False)

    if result is None:
        raise ValueError("Não encontrei essa música no SoundCloud.")

    if "entries" in result:
        result = next(
            (entry for entry in result["entries"] if entry is not None),
            None,
        )

    if result is None:
        raise ValueError("Não encontrei resultados no SoundCloud para essa busca.")

    webpage_url = (
        result.get("webpage_url")
        or result.get("original_url")
        or result.get("url")
    )
    if not webpage_url:
        raise ValueError("Não consegui obter o link dessa música no SoundCloud.")

    return Track(
        title=result.get("title") or "Música sem título",
        url=webpage_url,
        requested_by="",
        text_channel_id=0,
        artist=str(
            result.get("artist")
            or result.get("creator")
            or result.get("uploader")
            or result.get("channel")
            or "SoundCloud"
        ),
        duration=result.get("duration"),
        thumbnail=result.get("thumbnail"),
    )


def extract_playlist_tracks(url: str) -> list[Track]:
    with soundcloud_dl_instance(noplaylist=False) as ytdl:
        result = ytdl.extract_info(url.strip(), download=False)

    if result is None:
        raise ValueError("Não foi possível carregar os dados dessa playlist no SoundCloud.")

    entries = result.get("entries")
    if entries is None:
        webpage_url = (
            result.get("webpage_url")
            or result.get("original_url")
            or result.get("url")
        )
        if not webpage_url:
            raise ValueError("Não foi possível obter o link da faixa.")
        return [
            Track(
                title=result.get("title") or "Música sem título",
                url=webpage_url,
                requested_by="",
                text_channel_id=0,
                artist=str(
                    result.get("artist")
                    or result.get("creator")
                    or result.get("uploader")
                    or result.get("channel")
                    or "SoundCloud"
                ),
                duration=result.get("duration"),
                thumbnail=result.get("thumbnail"),
            )
        ]

    tracks: list[Track] = []
    for entry in entries:
        if entry is None:
            continue
        webpage_url = (
            entry.get("webpage_url")
            or entry.get("original_url")
            or entry.get("url")
        )
        if not webpage_url:
            continue

        tracks.append(
            Track(
                title=entry.get("title") or "Música sem título",
                url=webpage_url,
                requested_by="",
                text_channel_id=0,
                artist=str(
                    entry.get("artist")
                    or entry.get("creator")
                    or entry.get("uploader")
                    or entry.get("channel")
                    or "SoundCloud"
                ),
                duration=entry.get("duration"),
                thumbnail=entry.get("thumbnail"),
            )
        )
    return tracks


def extract_audio_url(url: str) -> tuple[str, dict[str, str]]:
    with soundcloud_dl_instance(noplaylist=True) as ytdl:
        result = ytdl.extract_info(url, download=False)

    if result is None:
        raise ValueError("Não foi possível abrir o áudio no SoundCloud.")

    if "entries" in result:
        result = next(
            (entry for entry in result["entries"] if entry is not None),
            None,
        )

    audio_url = result.get("url") if result else None
    if not audio_url:
        raise ValueError("O SoundCloud não retornou um endereço de áudio válido.")

    audio_headers = result.get("http_headers") or {}
    return audio_url, audio_headers


class MusicLoopModal(discord.ui.Modal, title="Tocar uma música em Loop"):
    query = discord.ui.TextInput(
        label="Nome ou Link do SoundCloud",
        placeholder="Digite o nome ou link da música no SoundCloud...",
        required=True,
        max_length=200,
    )

    def __init__(self, cog: "Music", guild: discord.Guild, text_channel_id: int):
        super().__init__()
        self.cog = cog
        self.guild = guild
        self.text_channel_id = text_channel_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        query_str = self.query.value

        try:
            track = await asyncio.to_thread(extract_track, query_str)
        except Exception as error:
            print(f"[ERRO AO BUSCAR MÚSICA EM LOOP] {error}", flush=True)
            traceback.print_exc()
            await interaction.followup.send(
                f"<:wrong:1554659471223947324> Não achei a música especificada: {describe_soundcloud_error(error)}",
                ephemeral=True,
            )
            return

        voice = self.guild.voice_client
        if voice is None or not voice.is_connected():
            if isinstance(interaction.user, discord.Member) and interaction.user.voice and interaction.user.voice.channel:
                try:
                    voice = await interaction.user.voice.channel.connect()
                except Exception as e:
                    print(f"[ERRO DE CONEXÃO DE VOZ] {e}", flush=True)
                    await interaction.followup.send(
                        "<:wrong:1554659471223947324> Não foi possível conectar ao canal de voz.",
                        ephemeral=True,
                    )
                    return
            else:
                await interaction.followup.send(
                    "<:wrong:1554659471223947324> Você precisa estar em um canal de voz.",
                    ephemeral=True,
                )
                return

        track.requested_by = interaction.user.mention
        track.text_channel_id = self.text_channel_id
        state = self.cog._state_for(self.guild.id)
        state.loop = True
        state.queue.append(track)

        if state.worker is None or state.worker.done():
            state.worker = asyncio.create_task(self.cog._play_queue(self.guild, state))

        await interaction.followup.send(
            "<:correct:1554659481512841267> Música encontrada e colocada em modo loop!",
            ephemeral=True,
        )


class EndOfQueueView(HotReloadAwareView):
    def __init__(self, cog: "Music", guild: discord.Guild, text_channel_id: int):
        super().__init__(timeout=None)
        self.cog = cog
        self.guild = guild
        self.text_channel_id = text_channel_id

    @discord.ui.button(label="Tocar desde o Início", style=discord.ButtonStyle.green, custom_id="play_from_start")
    async def play_from_start(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = self.cog._state_for(self.guild.id)
        if not state.history:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Não há histórico de músicas anteriores.",
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        state.queue = list(state.history)
        if state.worker is None or state.worker.done():
            state.worker = asyncio.create_task(self.cog._play_queue(self.guild, state))

        await interaction.followup.send(
            "<:correct:1554659481512841267> Reproduzindo novamente a primeira música e as seguintes do histórico!"
        )

    @discord.ui.button(label="Tocar uma música em Loop", style=discord.ButtonStyle.blurple, custom_id="play_loop_modal")
    async def play_loop_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        modal = MusicLoopModal(self.cog, self.guild, self.text_channel_id)
        await interaction.response.send_modal(modal)


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.states: dict[int, MusicState] = {}
        print(f"FFmpeg selecionado: {FFMPEG_EXECUTABLE}", flush=True)

    async def _get_requester_voice(
        self,
        interaction: discord.Interaction,
    ) -> discord.VoiceClient | None:
        if interaction.guild is None or not isinstance(
            interaction.user, discord.Member
        ):
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Esse comando só funciona dentro de um servidor.",
                ephemeral=True,
            )
            return None

        if interaction.user.voice is None or interaction.user.voice.channel is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Entre em um canal de voz primeiro.",
                ephemeral=True,
            )
            return None

        voice = interaction.guild.voice_client
        if voice is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Não estou em um canal de voz.",
                ephemeral=True,
            )
            return None
        elif voice.channel != interaction.user.voice.channel:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Você precisa estar no mesmo canal de voz que eu.",
                ephemeral=True,
            )
            return None

        return voice

    def _state_for(self, guild_id: int) -> MusicState:
        return self.states.setdefault(guild_id, MusicState())

    def _track_embed(
        self,
        track: Track,
        user: discord.abc.User,
        action: str,
        timestamp,
    ) -> discord.Embed:
        embed = discord.Embed(
            title=f"<a:MusicNotes:1554875954281717761> {track.title}",
            url=track.url,
            color=discord.Color.green(),
            timestamp=timestamp,
        )
        embed.set_author(
            name="<:correct:1554659481512841267> Música adicionada à fila"
        )
        if track.thumbnail:
            embed.set_thumbnail(url=track.thumbnail)
        embed.add_field(name="Artista", value=track.artist, inline=True)
        embed.add_field(
            name="Duração",
            value=format_duration(track.duration),
            inline=True,
        )
        embed.add_field(
            name="Solicitado por",
            value=user.mention,
            inline=True,
        )
        embed.add_field(
            name="Progresso",
            value=f"🔘──────────── [0:00 / {format_clock(track.duration)}]",
            inline=False,
        )
        embed.set_footer(text=f"Música {action} por {user.display_name}")
        return embed

    async def _restart_track(
        self,
        guild: discord.Guild,
        state: MusicState,
        voice: discord.VoiceClient,
        track: Track,
    ) -> None:
        worker = state.worker
        if worker and not worker.done():
            worker.cancel()
        if voice.is_playing() or voice.is_paused():
            voice.stop()
        if worker and not worker.done():
            await asyncio.gather(worker, return_exceptions=True)

        track.recovery_attempts += 1
        state.current = None
        state.started_at = None
        state.elapsed = 0
        state.preparing = False
        state.last_error = None
        state.last_failed_track = None
        state.queue.insert(0, track)
        state.worker = asyncio.create_task(self._play_queue(guild, state))

    async def _wait_for_dave_session(
        self, voice: discord.VoiceClient, timeout: float = 10.0
    ) -> None:
        connection = getattr(voice, "_connection", None)
        protocol_version = getattr(connection, "dave_protocol_version", 0)
        if protocol_version <= 0:
            return

        deadline = asyncio.get_running_loop().time() + timeout
        while not getattr(connection, "can_encrypt", False):
            if not voice.is_connected():
                raise RuntimeError(
                    "A conexÃ£o de voz caiu durante a negociaÃ§Ã£o DAVE."
                )
            if asyncio.get_running_loop().time() >= deadline:
                session = getattr(connection, "dave_session", None)
                session_ready = bool(getattr(session, "ready", False))
                raise RuntimeError(
                    "A sessÃ£o DAVE do Discord nÃ£o ficou pronta "
                    f"(protocolo={protocol_version}, sessÃ£o_pronta={session_ready})."
                )
            await asyncio.sleep(0.1)

    async def _play_queue(self, guild: discord.Guild, state: MusicState) -> None:
        while state.queue:
            voice = guild.voice_client
            if voice is None or not voice.is_connected():
                break

            generation = state.generation
            track = state.queue.pop(0)
            state.current = track
            state.preparing = True
            state.pcm_peak = None
            state.pcm_rms = None
            channel = self.bot.get_channel(track.text_channel_id)

            if not state.history or state.history[-1].url != track.url:
                state.history.append(track)

            playback_failed = False
            try:
                audio_url, audio_headers = await asyncio.to_thread(
                    extract_audio_url,
                    track.url,
                )
                if generation != state.generation:
                    continue

                await self._wait_for_dave_session(voice)

                ffmpeg_options = FFMPEG_OPTIONS.copy()
                header_lines = "".join(
                    f"{name}: {value}\r\n"
                    for name, value in audio_headers.items()
                    if name.lower() not in {
                        "cookie",
                        "authorization",
                        "proxy-authorization",
                    }
                )
                if header_lines:
                    ffmpeg_options["before_options"] += (
                        f" -headers {shlex.quote(header_lines)}"
                    )

                source = discord.FFmpegPCMAudio(
                    audio_url,
                    executable=FFMPEG_EXECUTABLE,
                    **ffmpeg_options,
                )
                finished = asyncio.Event()
                after_error: list[Exception | None] = [None]

                def record_audio_levels(peak: int, rms: float) -> None:
                    state.pcm_peak = peak
                    state.pcm_rms = rms

                def after(error: Exception | None) -> None:
                    if error:
                        after_error[0] = error
                        print(f"[ERRO DE ÁUDIO] Erro ao reproduzir: {error}", flush=True)
                        traceback.print_exc()
                    self.bot.loop.call_soon_threadsafe(finished.set)

                monitored_source = AudioLevelMonitor(source, record_audio_levels)
                volume_source = discord.PCMVolumeTransformer(
                    monitored_source,
                    volume=state.volume / 100,
                )
                voice.play(volume_source, after=after)

                state.preparing = False
                state.started_at = asyncio.get_running_loop().time()
                state.elapsed = 0
                state.last_error = None
                state.last_failed_track = None

                if channel:
                    await channel.send(
                        f"▶️ Tocando agora: "
                        f"<a:MusicNotes:1554875954281717761> **{track.title}**"
                    )
                await finished.wait()

                if after_error[0] is not None:
                    playback_failed = True
                    state.last_error = f"{type(after_error[0]).__name__}: {after_error[0]}"
                    state.last_failed_track = track
                elif state.loop and generation == state.generation:
                    state.queue.insert(0, track)

            except asyncio.CancelledError:
                raise
            except Exception as error:
                playback_failed = True
                state.last_error = f"{type(error).__name__}: {error}"
                state.last_failed_track = track
                print(
                    f"[ERRO] Falha ao reproduzir '{track.title}': {error}",
                    flush=True,
                )
                traceback.print_exc()
                if channel:
                    await channel.send(
                        f"<:wrong:1554659471223947324> Não consegui reproduzir "
                        f"<a:MusicNotes:1554875954281717761> **{track.title}**. "
                        f"{describe_soundcloud_error(error)}"
                    )
            finally:
                if playback_failed:
                    state.loop = False
                state.preparing = False
                state.current = None
                state.started_at = None
                state.elapsed = 0

        if not state.queue:
            state.worker = None
            if state.history:
                last_channel_id = state.history[-1].text_channel_id
                channel = self.bot.get_channel(last_channel_id)
                if channel:
                    embed = discord.Embed(
                        title="🎵 Fila Encerrada",
                        description="Todas as músicas acabaram. Escolha uma das opções abaixo:",
                        color=discord.Color.blue(),
                        timestamp=discord.utils.utcnow(),
                    )
                    view = EndOfQueueView(self, guild, last_channel_id)
                    try:
                        await channel.send(embed=embed, view=view)
                    except Exception as e:
                        print(f"[ERRO AO ENVIAR EMBED DE FIM DE FILA] {e}", flush=True)

    @app_commands.command(name="play", description="Toca uma música do SoundCloud")
    @app_commands.describe(busca="Link ou nome da música no SoundCloud")
    async def play(self, interaction: discord.Interaction, busca: str) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Esse comando só funciona dentro de um servidor.",
                ephemeral=True,
            )
            return

        if not isinstance(interaction.user, discord.Member) or interaction.user.voice is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Entre em um canal de voz primeiro.",
                ephemeral=True,
            )
            return

        await interaction.response.defer()

        try:
            track = await asyncio.to_thread(extract_track, busca)
        except Exception as error:
            print(f"[ERRO NO PLAY] {error}", flush=True)
            traceback.print_exc()
            await interaction.followup.send(
                f"<:wrong:1554659471223947324> Não encontrei essa música: "
                f"{describe_soundcloud_error(error)}"
            )
            return

        try:
            voice = interaction.guild.voice_client
            if voice is None:
                voice = await interaction.user.voice.channel.connect()
            elif voice.channel != interaction.user.voice.channel:
                await interaction.followup.send(
                    "<:wrong:1554659471223947324> Você precisa estar no mesmo canal de voz que eu."
                )
                return
        except (discord.ClientException, discord.HTTPException) as error:
            print(f"[ERRO DE VOZ NO PLAY] {error}", flush=True)
            await interaction.followup.send(
                f"<:wrong:1554659471223947324> Não consegui entrar no canal: {error}"
            )
            return

        track.requested_by = interaction.user.mention
        track.text_channel_id = interaction.channel_id
        state = self._state_for(interaction.guild.id)
        state.queue.append(track)

        if state.worker is None or state.worker.done():
            state.worker = asyncio.create_task(self._play_queue(interaction.guild, state))
        embed = self._track_embed(
            track,
            interaction.user,
            "adicionada",
            interaction.created_at,
        )
        await interaction.followup.send(view=components_v2(embed))

    @app_commands.command(name="loop", description="Deixa a música atual em loop, até rodar o comando de novo")
    async def loop(self, interaction: discord.Interaction) -> None:
        voice = await self._get_requester_voice(interaction)
        if voice is None:
            return

        state = self._state_for(interaction.guild.id)
        state.loop = not state.loop
        status = "ativado"
        emoji = "<:correct:1554659481512841267>"
        if not state.loop:
            status = "desativado"
            emoji = "<:wrong:1554659471223947324>"

        await interaction.response.send_message(
            f"{emoji} O modo **loop** foi **{status}** para a música atual."
        )

    importar_group = app_commands.Group(name="importar", description="Comandos para importar playlists")

    @importar_group.command(name="playlist", description="Importa uma playlist do SoundCloud")
    @app_commands.describe(link="Link da playlist do SoundCloud")
    async def importar_playlist(self, interaction: discord.Interaction, link: str) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Esse comando só funciona dentro de um servidor.",
                ephemeral=True,
            )
            return

        if not isinstance(interaction.user, discord.Member) or interaction.user.voice is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Entre em um canal de voz primeiro.",
                ephemeral=True,
            )
            return

        await interaction.response.defer()

        try:
            tracks = await asyncio.to_thread(extract_playlist_tracks, link)
        except Exception as error:
            print(f"[ERRO AO IMPORTAR PLAYLIST] {error}", flush=True)
            traceback.print_exc()
            await interaction.followup.send(
                f"<:wrong:1554659471223947324> Não foi possível importar a playlist: {describe_soundcloud_error(error)}"
            )
            return

        if not tracks:
            await interaction.followup.send(
                "<:wrong:1554659471223947324> Nenhuma música foi encontrada nesta playlist."
            )
            return

        try:
            voice = interaction.guild.voice_client
            if voice is None:
                voice = await interaction.user.voice.channel.connect()
            elif voice.channel != interaction.user.voice.channel:
                await interaction.followup.send(
                    "<:wrong:1554659471223947324> Você precisa estar no mesmo canal de voz que eu."
                )
                return
        except (discord.ClientException, discord.HTTPException) as error:
            print(f"[ERRO DE VOZ AO IMPORTAR] {error}", flush=True)
            await interaction.followup.send(
                f"<:wrong:1554659471223947324> Não consegui entrar no canal: {error}"
            )
            return

        state = self._state_for(interaction.guild.id)
        added_count = 0
        for track in tracks:
            track.requested_by = interaction.user.mention
            track.text_channel_id = interaction.channel_id
            state.queue.append(track)
            added_count += 1

        if state.worker is None or state.worker.done():
            state.worker = asyncio.create_task(self._play_queue(interaction.guild, state))

        embed = discord.Embed(
            title="📥 Playlist Importada",
            description=f"Foram adicionadas **{added_count}** músicas à fila.",
            color=discord.Color.green(),
            timestamp=interaction.created_at,
        )
        embed.set_footer(text=f"Importado por {interaction.user.display_name}")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="pause", description="Pausa a música atual")
    async def pause(self, interaction: discord.Interaction) -> None:
        voice = await self._get_requester_voice(interaction)
        if voice is None:
            return
        if not voice.is_playing():
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Não há música tocando.",
                ephemeral=True,
            )
            return
        state = self._state_for(interaction.guild.id)
        loop = asyncio.get_running_loop()
        if state.started_at is not None:
            state.elapsed += loop.time() - state.started_at
            state.started_at = None
        voice.pause()
        await interaction.response.send_message(
            f"<:Pause:1554875566530764842> Música pausada em "
            f"{format_elapsed(state.elapsed)}"
        )

    @app_commands.command(name="resume", description="Retoma a música pausada")
    async def resume(self, interaction: discord.Interaction) -> None:
        voice = await self._get_requester_voice(interaction)
        if voice is None:
            return
        if not voice.is_paused():
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> A música não está pausada.",
                ephemeral=True,
            )
            return
        voice.resume()
        state = self._state_for(interaction.guild.id)
        state.started_at = asyncio.get_running_loop().time()
        await interaction.response.send_message(
            "<:resume:1554875578472071188> Música retomada."
        )

    @app_commands.command(name="skip", description="Pula para a próxima música")
    async def skip(self, interaction: discord.Interaction) -> None:
        voice = await self._get_requester_voice(interaction)
        if voice is None:
            return
        state = self.states.get(interaction.guild.id)
        if (
            state is None
            or state.current is None
            or (not voice.is_playing() and not voice.is_paused())
        ):
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Não há música tocando.",
                ephemeral=True,
            )
            return
        current_track = state.current
        next_track = state.queue[0] if state.queue else None
        next_title = (
            f"<a:MusicNotes:1554875954281717761> **{next_track.title}**"
            if next_track
            else "a fila acabou"
        )
        embed = discord.Embed(
            title="⏭️ Música pulada",
            description=(
                f"<a:MusicNotes:1554875954281717761> **{current_track.title}** "
                f"foi pulada para {next_title}."
            ),
            color=discord.Color.yellow(),
            timestamp=interaction.created_at,
        )
        if current_track.thumbnail:
            embed.set_thumbnail(url=current_track.thumbnail)
        embed.add_field(name="Artista", value=current_track.artist, inline=True)
        if next_track:
            embed.add_field(
                name="Próxima música",
                value=f"<a:MusicNotes:1554875954281717761> {next_track.title}",
                inline=True,
            )
        embed.set_footer(text=f"Música pulada por {interaction.user.display_name}")
        voice.stop()
        await interaction.response.send_message(view=components_v2(embed))

    @app_commands.command(name="stop", description="Para a música e limpa a fila")
    async def stop(self, interaction: discord.Interaction) -> None:
        voice = await self._get_requester_voice(interaction)
        if voice is None:
            return
        state = self._state_for(interaction.guild.id)
        stopped_track = state.current
        cleared_count = len(state.queue)
        state.queue.clear()
        state.current = None
        state.generation += 1
        state.started_at = None
        state.elapsed = 0
        if voice.is_playing() or voice.is_paused():
            voice.stop()

        embed = discord.Embed(
            title="⏹️ Reprodução parada",
            description=(
                f"<a:MusicNotes:1554875954281717761> **{stopped_track.title}** "
                "foi interrompida."
                if stopped_track
                else "O player foi parado."
            ),
            color=discord.Color.red(),
            timestamp=interaction.created_at,
        )
        embed.add_field(
            name="Fila limpa",
            value=f"{cleared_count} música(s) removida(s)",
            inline=True,
        )
        embed.set_footer(text=f"Player parado por {interaction.user.display_name}")
        await interaction.response.send_message(view=components_v2(embed))

    @app_commands.command(name="volume", description="Altera o volume do player")
    @app_commands.describe(percentual="Volume entre 1 e 100")
    async def volume(
        self,
        interaction: discord.Interaction,
        percentual: app_commands.Range[int, 1, 100],
    ) -> None:
        voice = await self._get_requester_voice(interaction)
        if voice is None:
            return

        state = self._state_for(interaction.guild.id)
        old_volume = state.volume
        state.volume = percentual
        source = voice.source
        if isinstance(source, discord.PCMVolumeTransformer):
            source.volume = percentual / 100

        filled_blocks = round(percentual / 10)
        volume_bar = f"{'▰' * filled_blocks}{'▱' * (10 - filled_blocks)}"
        embed = discord.Embed(
            title="🔊 Volume atualizado",
            description=f"`{volume_bar}` **{percentual}%**",
            color=discord.Color.blue(),
            timestamp=interaction.created_at,
        )
        embed.add_field(name="Antes", value=f"{old_volume}%", inline=True)
        embed.add_field(name="Agora", value=f"{percentual}%", inline=True)
        embed.set_footer(text=f"Ajustado por {interaction.user.display_name}")
        await interaction.response.send_message(view=components_v2(embed))

    @app_commands.command(
        name="infoplayer",
        description="Mostra informações e comandos do player de música",
    )
    async def infoplayer(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Esse comando só funciona dentro de um servidor.",
                ephemeral=True,
            )
            return

        voice = interaction.guild.voice_client
        state = self.states.get(interaction.guild.id)
        latency_ms = self.bot.latency * 1000

        if voice is None or not voice.is_connected():
            player_status = "Desconectado da call"
        elif voice.is_playing():
            player_status = "Tocando"
        elif voice.is_paused():
            player_status = "Pausado"
        elif state and state.preparing:
            player_status = "Carregando música"
        else:
            player_status = "Conectado, sem reprodução"

        embed = discord.Embed(
            title="<:info:1554875585359118547> Informações do player",
            description="Status e comandos disponíveis para o player de música (SoundCloud).",
            color=discord.Color.green(),
            timestamp=interaction.created_at,
        )
        embed.add_field(name="Fornecedor", value="SoundCloud", inline=True)
        embed.add_field(
            name="Qualidade",
            value="Áudio via FFmpeg / Opus",
            inline=True,
        )
        embed.add_field(
            name="Latência do bot",
            value=f"{latency_ms:.0f} ms",
            inline=True,
        )
        embed.add_field(name="Estado do Player", value=player_status, inline=True)
        if state is not None and state.pcm_rms is not None:
            pcm_status = (
                f"RMS: {state.pcm_rms:.0f}/32768\n"
                f"Pico: {state.pcm_peak or 0}/32768"
            )
        else:
            pcm_status = "Aguardando amostras da faixa atual."
        embed.add_field(name="Nível de áudio PCM", value=pcm_status, inline=True)
        embed.add_field(
            name="Volume do player",
            value=f"{state.volume if state is not None else 100}%",
            inline=True,
        )
        bot_member = interaction.guild.me
        if voice is not None and voice.is_connected() and bot_member is not None:
            voice_state = bot_member.voice
            can_speak = voice.channel.permissions_for(bot_member).speak
            voice_connection = getattr(voice, "_connection", None)
            dave_ready = getattr(voice_connection, "can_encrypt", None)
            dave_protocol = getattr(voice_connection, "dave_protocol_version", 0)
            dave_max_protocol = getattr(
                voice_connection, "max_dave_protocol_version", 0
            )
            dave_session = getattr(voice_connection, "dave_session", None)
            dave_session_ready = bool(getattr(dave_session, "ready", False))
            if dave_ready is None:
                dave_status = "unavailable"
            else:
                dave_status = (
                    f"protocol={dave_protocol}/{dave_max_protocol}, "
                    f"session_ready={dave_session_ready}, can_encrypt={dave_ready}"
                )
            voice_output_status = (
                f"PermissÃ£o Falar: {'sim' if can_speak else 'nÃ£o'}\n"
                f"Mudo pelo servidor: {'sim' if voice_state and voice_state.mute else 'nÃ£o'}\n"
                f"Suprimido no palco: {'sim' if voice_state and voice_state.suppress else 'nÃ£o'}\n"
                f"DAVE: {dave_status}"
            )
        else:
            voice_output_status = "Sem conexÃ£o de voz ativa."
        embed.add_field(
            name="PermissÃ£o e estado de voz",
            value=voice_output_status,
            inline=False,
        )
        embed.add_field(
            name="Canal de voz",
            value=voice.channel.mention if voice and voice.is_connected() else "Nenhum",
            inline=True,
        )
        embed.add_field(
            name="Comandos de música",
            value=(
                "`/play` · `/loop` · `/importar playlist` · `/pause` · `/resume`\n"
                "`/skip` · `/stop` · `/volume` · `/queue` · `/leave` · `/autofix`"
            ),
            inline=False,
        )
        embed.set_footer(text=f"Solicitado por {interaction.user.display_name}")
        await interaction.response.send_message(
            view=components_v2(embed), ephemeral=True
        )

    @app_commands.command(
        name="autofix",
        description="Verifica e tenta recuperar o player de música",
    )
    async def autofix(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(
            interaction.user, discord.Member
        ):
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Esse comando só funciona dentro de um servidor.",
                ephemeral=True,
            )
            return

        member_voice = interaction.user.voice
        if member_voice is None or member_voice.channel is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Entre em um canal de voz para verificar o player.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        state = self._state_for(guild.id)
        voice = guild.voice_client
        connection_repaired = False

        try:
            if voice is None or not voice.is_connected():
                voice = await member_voice.channel.connect()
                connection_repaired = True
            elif voice.channel != member_voice.channel:
                await voice.move_to(member_voice.channel)
                connection_repaired = True
        except (discord.ClientException, discord.HTTPException) as error:
            await interaction.followup.send(
                "<:wrong:1554659471223947324> Não consegui recuperar a conexão de voz. "
                f"({error})",
                ephemeral=True,
            )
            return

        track_to_retry = state.last_failed_track
        if track_to_retry is None and state.current is not None:
            playback_stopped = (
                not voice.is_playing()
                and not voice.is_paused()
                and not state.preparing
            )
            stream_is_silent = (
                voice.is_playing()
                and state.pcm_rms is not None
                and state.pcm_rms < 50
            )
            if connection_repaired or playback_stopped or stream_is_silent:
                track_to_retry = state.current

        if track_to_retry is not None:
            if track_to_retry.recovery_attempts >= 1:
                detail = state.last_error or "a faixa continuou sem áudio"
                await interaction.followup.send(
                    "<:wrong:1554659471223947324> O player já tentou recuperar "
                    f"essa faixa anteriormente. ({detail})",
                    ephemeral=True,
                )
                return

            await self._restart_track(guild, state, voice, track_to_retry)
            await interaction.followup.send(
                f"Player recuperado; reiniciei "
                f"<a:MusicNotes:1554875954281717761> **{track_to_retry.title}**.",
                ephemeral=True,
            )
            return

        if state.queue and (state.worker is None or state.worker.done()):
            state.worker = asyncio.create_task(self._play_queue(guild, state))
            await interaction.followup.send(
                "Encontrei músicas na fila sem processo ativo e reiniciei o player.",
                ephemeral=True,
            )
            return

        if state.preparing:
            await interaction.followup.send(
                "O player está carregando a faixa. Aguarde alguns segundos.",
                ephemeral=True,
            )
            return

        result = (
            "Conexão de voz restaurada. Não há música tocando agora."
            if connection_repaired
            else "Não encontrei erro ativo no player."
        )
        await interaction.followup.send(result, ephemeral=True)

    @app_commands.command(name="queue", description="Mostra a fila de músicas")
    async def queue(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "<:wrong:1554659471223947324> Esse comando só funciona dentro de um servidor.",
                ephemeral=True,
            )
            return

        state = self.states.get(interaction.guild.id)
        if state is None or (state.current is None and not state.queue):
            await interaction.response.send_message("A fila está vazia.")
            return

        lines = []
        if state.current:
            loop_status = " 🔂 (Loop Ativado)" if state.loop else ""
            lines.append(
                f"▶️ Tocando: <a:MusicNotes:1554875954281717761> "
                f"**{state.current.title}**{loop_status}"
            )
        lines.extend(
            f"{index}. <a:MusicNotes:1554875954281717761> {track.title} "
            f"(pedido por {track.requested_by})"
            for index, track in enumerate(state.queue, start=1)
        )
        await interaction.response.send_message("\n".join(lines)[:1900])

    @app_commands.command(name="leave", description="Desconecta do canal de voz")
    async def leave(self, interaction: discord.Interaction) -> None:
        voice = await self._get_requester_voice(interaction)
        if voice is None:
            return

        await interaction.response.defer(ephemeral=True)
        state = self.states.pop(interaction.guild.id, None)
        if state:
            state.queue.clear()
            if state.worker and not state.worker.done():
                state.worker.cancel()
        voice.stop()
        await voice.disconnect()
        await interaction.delete_original_response()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Music(bot))

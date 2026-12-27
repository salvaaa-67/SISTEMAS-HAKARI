import asyncio
import os
import random
import sys
import time
import traceback
from pathlib import Path

import discord
import psutil
from discord import app_commands
from discord.ext import commands, tasks

from keep_alive import keep_alive
from cogs.components_v2 import HOT_RELOAD_MESSAGE
from cogs.database import (
    close_pool,
    is_database_unavailable,
    respond_database_unavailable,
)


# ============================================================
# CONFIGURAÇÕES
# ============================================================

TOKEN = os.getenv("TOKEN", "").strip()
APPLICATION_ID_TEXT = os.getenv("APPLICATION_ID", "").strip()

COMMAND_PREFIX = ","

BASE_DIR = Path(__file__).resolve().parent
COGS_DIR = BASE_DIR / "cogs"

OWNER_HAKARI = "Asta" 


# ============================================================
# VALIDAÇÃO DAS VARIÁVEIS
# ============================================================

def get_application_id() -> int:
    if not APPLICATION_ID_TEXT:
        raise RuntimeError(
            "A variável APPLICATION_ID não foi configurada no Render."
        )

    try:
        return int(APPLICATION_ID_TEXT)
    except ValueError as error:
        raise RuntimeError(
            "A variável APPLICATION_ID precisa conter somente números."
        ) from error


APPLICATION_ID = get_application_id()


# ============================================================
# INTENTS
# ============================================================

intents = discord.Intents.all()


# ============================================================
# CLASSE PRINCIPAL DO BOT
# ============================================================

class HotReloadCommandTree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if getattr(self.client, "hot_reload_in_progress", False):
            await interaction.response.send_message(
                HOT_RELOAD_MESSAGE,
                ephemeral=True,
            )
            return False
        return True

    async def on_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if is_database_unavailable(error):
            await respond_database_unavailable(interaction)
            return
        await super().on_error(interaction, error)


class HakariBot(commands.Bot):
    def __init__(self) -> None:
        super().__init__(
            command_prefix=COMMAND_PREFIX,
            intents=intents,
            application_id=APPLICATION_ID,
            help_command=None,
            case_insensitive=True,
            tree_cls=HotReloadCommandTree,
        )
        self.guild_command_sync_attempted = False
        self.guild_command_sync_semaphore = asyncio.Semaphore(5)
        self.hot_reload_lock = asyncio.Lock()
        self.hot_reload_in_progress = False
        self.started_at = time.monotonic()
        self.presence_status = discord.Status.idle
        self.restart_requested = False
        self.process = psutil.Process(os.getpid())
        self.process.cpu_percent(interval=None)
        self.process_cpu_percent = 0.0
        self.process_memory_used_mb = (
            self.process.memory_info().rss / (1024 ** 2)
        )
        self.process_memory_percent = self.process.memory_percent()
        self.host_cpu_percent = 0.0
        host_memory = psutil.virtual_memory()
        self.host_memory_percent = host_memory.percent
        self.host_memory_used_gb = host_memory.used / (1024 ** 3)
        self.host_memory_total_gb = host_memory.total / (1024 ** 3)

    async def process_commands(self, message: discord.Message) -> None:
        if self.hot_reload_in_progress:
            context = await self.get_context(message)
            if context.valid:
                await context.send(HOT_RELOAD_MESSAGE)
            return
        await super().process_commands(message)

    async def on_command_error(
        self, ctx: commands.Context, error: commands.CommandError
    ) -> None:
        if is_database_unavailable(error):
            await respond_database_unavailable(ctx)
            return
        await super().on_command_error(ctx, error)

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            await close_pool()

    async def setup_hook(self) -> None:
        """
        Executado automaticamente antes do bot ficar pronto.

        Aqui são carregadas as Cogs, registradas as Views persistentes
        e sincronizados os slash commands.
        """

        print("=" * 60, flush=True)
        print("🔧 setup_hook iniciado:", flush=True)
        print("=" * 60, flush=True)

        await self.load_all_cogs()
        await self.sync_slash_commands()

    async def load_all_cogs(self) -> None:
        print(f"📁 Procurando Cogs em: {COGS_DIR}...", flush=True)
        print(f"📁 Pasta existe! Pasta: {COGS_DIR.is_dir()}", flush=True)

        root_menu_file = BASE_DIR / "menu.py"
        if root_menu_file.is_file():
            print(
                f"📄 menu.py encontrado: {root_menu_file}",
                flush=True,
            )
        else:
            print(
                f"❌ menu.py não encontrado na raiz do projeto: {root_menu_file}",
                flush=True,
            )

        if not COGS_DIR.is_dir():
            print(
                "❌ A pasta 'cogs' não foi encontrada!",
                flush=True,
            )
            return

        cog_files = sorted(
            (
                file
                for file in COGS_DIR.iterdir()
                if file.is_file()
                and file.suffix == ".py"
                and not file.name.startswith("__")
                and file.stem != "components_v2"
            ),
            key=lambda file: (file.stem != "menu", file.name),
        )

        if not cog_files:
            print(
                "⚠️ Nenhum arquivo Python foi encontrado na pasta cogs!",
                flush=True,
            )
            return

        print(
            "📄 Arquivos encontrados: "
            + ", ".join(file.name for file in cog_files),
            flush=True,
        )

        loaded_count = 0
        failed_count = 0

        for file in cog_files:
            extension_name = f"cogs.{file.stem}"

            try:
                await self.load_extension(extension_name)

                loaded_count += 1

                print(
                    f"✅ Arquivo carregado: {extension_name}!",
                    flush=True,
                )

            except commands.ExtensionAlreadyLoaded:
                print(
                    f"⚠️ Arquivo já estava carregado: {extension_name}!",
                    flush=True,
                )

            except commands.NoEntryPointError:
                failed_count += 1

                print(
                    f"❌ {extension_name} não possui a função "
                    "`async def setup(bot)`.",
                    flush=True,
                )

            except commands.ExtensionFailed as error:
                failed_count += 1

                original_error = error.original

                print(
                    f"❌ Erro dentro do arquivo {extension_name}: "
                    f"{type(original_error).__name__}: {original_error}",
                    flush=True,
                )

                traceback.print_exception(
                    type(original_error),
                    original_error,
                    original_error.__traceback__,
                )

            except Exception as error:
                failed_count += 1

                print(
                    f"❌ Erro ao carregar {extension_name}: "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )

                traceback.print_exc()

        print("-" * 60, flush=True)
        print(
            f"📦 Resultado: {loaded_count} carregadas e "
            f"{failed_count} com erro.",
            flush=True,
        )
        print(
            f"📦 Arquivos ativos: {list(self.cogs.keys())}",
            flush=True,
        )
        print("-" * 60, flush=True)

    async def hot_reload_cogs(self) -> str:
        async with self.hot_reload_lock:
            if self.hot_reload_in_progress:
                raise RuntimeError("Já existe um Hot-Reload em andamento.")

            self.hot_reload_in_progress = True
            reloaded: list[str] = []
            loaded: list[str] = []
            unloaded: list[str] = []
            errors: list[str] = []

            try:
                current_extensions = {
                    name for name in self.extensions if name.startswith("cogs.")
                }
                cog_files = {
                    f"cogs.{file.stem}"
                    for file in COGS_DIR.iterdir()
                    if file.is_file()
                    and file.suffix == ".py"
                    and not file.name.startswith("__")
                    and file.stem != "components_v2"
                }

                for extension_name in sorted(current_extensions - cog_files):
                    try:
                        await self.unload_extension(extension_name)
                        unloaded.append(extension_name)
                    except Exception as error:
                        errors.append(
                            f"descarregar {extension_name}: "
                            f"{type(error).__name__}: {error}"
                        )

                menu_dependents = {
                    "cogs.admin",
                    "cogs.tellonym",
                    "cogs.utilidades",
                }
                extensions_to_reload = current_extensions & cog_files
                reload_order = sorted(
                    extensions_to_reload - menu_dependents - {"cogs.menu"}
                )
                if "cogs.menu" in extensions_to_reload:
                    reload_order.append("cogs.menu")
                reload_order.extend(sorted(extensions_to_reload & menu_dependents))

                for extension_name in reload_order:
                    try:
                        await self.reload_extension(extension_name)
                        reloaded.append(extension_name)
                    except Exception as error:
                        errors.append(
                            f"recarregar {extension_name}: "
                            f"{type(error).__name__}: {error}"
                        )

                for extension_name in sorted(
                    cog_files - current_extensions,
                    key=lambda name: (name != "cogs.menu", name),
                ):
                    try:
                        await self.load_extension(extension_name)
                        loaded.append(extension_name)
                    except Exception as error:
                        errors.append(
                            f"carregar {extension_name}: "
                            f"{type(error).__name__}: {error}"
                        )

                try:
                    global_count, synced_guilds, total_guilds = (
                        await self.sync_all_slash_commands()
                    )
                except Exception as error:
                    errors.append(
                        f"sincronizar comandos: {type(error).__name__}: {error}"
                    )
                else:
                    sync_summary = (
                        f"{global_count} comandos globais e "
                        f"{synced_guilds}/{total_guilds} servidores sincronizados"
                    )

                if errors:
                    raise RuntimeError(
                        "Hot-Reload parcialmente concluído. "
                        + "; ".join(errors)
                    )

                return (
                    "Hot-Reload concluído: "
                    f"{len(reloaded)} arquivos atualizados, "
                    f"{len(loaded)} carregados e {len(unloaded)} descarregados. "
                    f"{sync_summary}."
                )
            finally:
                self.hot_reload_in_progress = False

    async def set_presence_status(self, status: discord.Status) -> None:
        self.presence_status = status
        await self.change_presence(
            status=status,
            activity=self.status_activity(),
        )

    def status_activity(self) -> discord.CustomActivity:
        if self.restart_requested:
            return discord.CustomActivity(name="Reiniciando...")

        cog_files = (
            file
            for file in COGS_DIR.iterdir()
            if file.is_file()
            and file.suffix == ".py"
            and not file.name.startswith("__")
            and file.stem != "components_v2"
            and not file.name.startswith("database")
        )
        status_messages = [
            f"Ping: {round(self.latency * 1000)}ms",
            f"{sum(1 for _ in cog_files)} sistemas ativos agora",
            f"Feito em Python por {OWNER_HAKARI}",
            "Mais de 60 comandos sincronizados agora",
            "Hakari | Versão 2.10.24"

        ]
        return discord.CustomActivity(name=random.choice(status_messages))

    async def set_restarting_presence(self) -> None:
        self.restart_requested = True
        self.presence_status = discord.Status.dnd
        await self.change_presence(
            status=self.presence_status,
            activity=self.status_activity(),
        )

    async def sync_slash_commands(self) -> None:
        try:
            synced_commands = await self.tree.sync()

            print(
                f"✅ {len(synced_commands)} slash commands "
                "sincronizados globalmente.",
                flush=True,
            )

            if synced_commands:
                command_names = ", ".join(
                    f"/{command.name}"
                    for command in synced_commands
                )

                print(
                    f"📋 Comandos sincronizados: {command_names}",
                    flush=True,
                )

        except discord.Forbidden as error:
            print(
                "❌ O Discord negou a sincronização dos comandos. "
                "Confira se o bot foi convidado com os escopos "
                "`bot` e `applications.commands`.",
                flush=True,
            )
            print(f"Detalhes: {error}", flush=True)

        except discord.HTTPException as error:
            print(
                f"❌ Erro HTTP ao sincronizar comandos: {error}",
                flush=True,
            )

        except Exception as error:
            print(
                f"❌ Erro inesperado ao sincronizar comandos: "
                f"{type(error).__name__}: {error}",
                flush=True,
            )

            traceback.print_exc()

    async def sync_guild_commands(self, guild: discord.Guild) -> list[app_commands.AppCommand]:
        guild_object = discord.Object(id=guild.id)
        self.tree.clear_commands(guild=guild_object)
        self.tree.copy_global_to(guild=guild_object)
        async with self.guild_command_sync_semaphore:
            return await self.tree.sync(guild=guild_object)

    async def sync_commands_to_all_guilds(self) -> tuple[int, int]:
        guilds = list(self.guilds)
        results = await asyncio.gather(
            *(self.sync_guild_commands(guild) for guild in guilds),
            return_exceptions=True,
        )
        synced_guilds = 0
        for guild, result in zip(guilds, results):
            if isinstance(result, BaseException):
                print(
                    f"⚠️ Não foi possível sincronizar comandos em {guild.id}: {result}",
                    flush=True,
                )
            else:
                synced_guilds += 1
        return synced_guilds, len(guilds)

    async def sync_all_slash_commands(self) -> tuple[int, int, int]:
        global_commands = await self.tree.sync()
        synced_guilds, total_guilds = await self.sync_commands_to_all_guilds()
        return len(global_commands), synced_guilds, total_guilds


# ============================================================
# INSTÂNCIA DO BOT
# ============================================================

bot = HakariBot()


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
) -> None:
    original_error = getattr(error, "original", error)
    command_name = (
        interaction.command.qualified_name
        if interaction.command is not None
        else "desconhecido"
    )
    print(
        f"Erro em comando slash /{command_name} "
        f"(guild={interaction.guild_id}, user={interaction.user.id}): "
        f"{type(original_error).__name__}: {original_error}",
        flush=True,
    )
    if isinstance(original_error, discord.HTTPException):
        response = getattr(original_error, "response", None)
        headers = getattr(response, "headers", {})
        request_info = getattr(response, "request_info", None)
        method = getattr(request_info, "method", None)
        url = getattr(request_info, "url", None)
        route = getattr(url, "path", None)
        retry_after = headers.get("Retry-After")
        bucket = headers.get("X-RateLimit-Bucket")
        if method or route or retry_after or bucket:
            print(
                f"Detalhes HTTP do comando /{command_name}: "
                f"method={method or 'indisponível'}, "
                f"route={route or 'indisponível'}, "
                f"retry_after={retry_after or 'indisponível'}, "
                f"bucket={bucket or 'indisponível'}",
                flush=True,
            )
    traceback.print_exception(
        type(original_error),
        original_error,
        original_error.__traceback__,
    )


# ============================================================
# STATUS ROTATIVO

@tasks.loop(seconds=10)
async def trocar_status() -> None:
    try:
        bot.process_cpu_percent = bot.process.cpu_percent(interval=None)
        process_memory = bot.process.memory_info()
        bot.process_memory_used_mb = process_memory.rss / (1024 ** 2)
        bot.process_memory_percent = bot.process.memory_percent()

        bot.host_cpu_percent = psutil.cpu_percent(interval=None)
        host_memory = psutil.virtual_memory()
        bot.host_memory_percent = host_memory.percent
        bot.host_memory_used_gb = host_memory.used / (1024 ** 3)
        bot.host_memory_total_gb = host_memory.total / (1024 ** 3)

        await bot.change_presence(
            status=bot.presence_status,
            activity=bot.status_activity(),
        )

    except discord.HTTPException as error:
        print(
            f"⚠️ Não foi possível trocar o status: {error}",
            flush=True,
        )

    except Exception as error:
        print(
            f"⚠️ Erro inesperado ao trocar status: "
            f"{type(error).__name__}: {error}",
            flush=True,
        )



@trocar_status.before_loop
async def antes_de_trocar_status() -> None:
    await bot.wait_until_ready()


@trocar_status.error
async def erro_no_status(error: BaseException) -> None:
    print(
        f"❌ Erro no loop de status: "
        f"{type(error).__name__}: {error}",
        flush=True,
    )


# ============================================================
# EVENTOS
# ============================================================

@bot.event
async def on_ready() -> None:
    if bot.user is None:
        return

    if not bot.guild_command_sync_attempted:
        bot.guild_command_sync_attempted = True
        synced_guilds, total_guilds = await bot.sync_commands_to_all_guilds()
        print(
            f"🔁 Comandos sincronizados em {synced_guilds}/{total_guilds} servidores.",
            flush=True,
        )

    print("=" * 60, flush=True)
    print(
        f"✅ Conectado como {bot.user} | ID: {bot.user.id}",
        flush=True,
    )
    print(
        f"🌐 Conectado em {len(bot.guilds)} servidor(es).",
        flush=True,
    )
    print(
        f"📦 Arquivos carregados: {len(bot.cogs)}",
        flush=True,
    )
    print(
        f"⚡ Ping: {round(bot.latency * 1000)} ms",
        flush=True,
    )
    print("=" * 60, flush=True)

    if not trocar_status.is_running():
        await bot.change_presence(
            status=bot.presence_status,
            activity=bot.status_activity(),
        )
        trocar_status.start()
        print("🔄 Sistema de status iniciado.", flush=True)


@bot.event
async def on_guild_join(guild: discord.Guild) -> None:
    try:
        synced_commands = await bot.sync_guild_commands(guild)
    except discord.HTTPException as error:
        print(
            f"⚠️ Não foi possível sincronizar comandos em {guild.id}: {error}",
            flush=True,
        )
        return
    print(
        f"✅ {len(synced_commands)} comandos sincronizados em {guild.id}.",
        flush=True,
    )


@bot.event
async def on_connect() -> None:
    print(
        "🔌 Conexão com o Gateway do Discord estabelecida.",
        flush=True,
    )


@bot.event
async def on_disconnect() -> None:
    print(
        "⚠️ O bot foi desconectado do Gateway. "
        "O discord.py tentará reconectar automaticamente.",
        flush=True,
    )


@bot.event
async def on_resumed() -> None:
    print(
        "♻️ Sessão com o Discord retomada.",
        flush=True,
    )


@bot.event
async def on_command_error(
    ctx: commands.Context,
    error: commands.CommandError,
) -> None:
    if isinstance(error, commands.CommandNotFound):
        return

    if isinstance(error, commands.MissingPermissions):
        await ctx.send(
            "❌ Você não possui permissão para usar esse comando."
        )
        return

    if isinstance(error, commands.BotMissingPermissions):
        await ctx.send(
            "❌ Eu não possuo as permissões necessárias para isso."
        )
        return

    if isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(
            f"❌ Está faltando o argumento `{error.param.name}`."
        )
        return

    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(
            f"⏳ Aguarde {error.retry_after:.1f} segundos "
            "para usar esse comando novamente."
        )
        return

    original_error = getattr(error, "original", error)

    print(
        f"❌ Erro no comando de prefixo "
        f"{getattr(ctx.command, 'qualified_name', 'desconhecido')}: "
        f"{type(original_error).__name__}: {original_error}",
        flush=True,
    )

    traceback.print_exception(
        type(original_error),
        original_error,
        original_error.__traceback__,
    )


@bot.event
async def on_error(
    event: str,
    *args,
    **kwargs,
) -> None:
    print(
        f"❌ Erro não tratado no evento: {event}",
        flush=True,
    )

    exc_type, exc_value, exc_traceback = sys.exc_info()

    traceback.print_exception(
        exc_type,
        exc_value,
        exc_traceback,
    )


# ============================================================
# INICIALIZAÇÃO
# ============================================================

async def main() -> None:
    if not TOKEN:
        raise RuntimeError(
            "A variável TOKEN não foi configurada no Render."
        )

    print("🚀 Inicializando", flush=True)
    print(f"📁 Diretório principal: {BASE_DIR}", flush=True)
    print(f"📁 Diretório dos Arquivos: {COGS_DIR}", flush=True)
    print(f"🆔 Application ID: {APPLICATION_ID}", flush=True)

    print("🌐 Iniciando servidor Flask...", flush=True)
    keep_alive(bot)

    print("🤖 Iniciando conexão com o Discord...", flush=True)

    try:
        async with bot:
            await bot.start(TOKEN)

    except discord.LoginFailure as error:
        print(
            f"❌ O Discord recusou o token do bot: {error}",
            flush=True,
        )
        raise error

    except discord.PrivilegedIntentsRequired as error:
        print(
            "❌ Os Intents privilegiados não estão habilitados no "
            "Discord Developer Portal.",
            flush=True,
        )
        raise error

    except Exception as error:
        print(
            f"❌ Erro fatal ao iniciar o bot: "
            f"{type(error).__name__}: {error}",
            flush=True,
        )

        traceback.print_exc()
        raise


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print(
            "⚠️ Hakari encerrado manualmente.",
            flush=True,
        )

    except Exception as error:
        print(
            f"💥 O processo foi encerrado: "
            f"{type(error).__name__}: {error}",
            flush=True,
        )

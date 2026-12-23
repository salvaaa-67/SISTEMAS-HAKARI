import asyncio
import json
import math
import os
import re
import shutil
import subprocess
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import aiohttp
import asyncpg
import discord
from discord import app_commands
from discord.ext import commands

from .components_v2 import (
    ComponentsV2View,
    HotReloadAwareModal,
    HotReloadAwareView,
    components_v2,
)
from .database import create_pool
from .quotes import (
    DEFAULT_QUOTE_STYLE,
    FONT_URLS,
    build_quote_image,
    fetch_quote_font,
    quote_style_with_defaults,
)
from .ticket import (
    DEFAULT_TICKET_CHANNEL_NAME,
    ticket_config_defaults,
    validate_ticket_config,
)


DEVELOPER_ID = 1527458278106202245
MENU_ACCESS_DENIED = (
    "**ACESSO NEGADO**: Você não tem acesso ao painel de configurações do Hakari. Obtenha a permissão pedindo para que alguém que possa acessar ele te dar permissão."
)
MENU_ADMIN_ACCESS_DENIED = (
    "**ACESSO NEGADO**: Você deve ter a permissão `Administrador` em um dos seus "
    "cargos para acessar este menu. Suba de cargo na Hierarquia até atingir um que tenha."
)
MENU_DEVELOPER_ACCESS_DENIED = (
    "**ACESSO NEGADO**: Você não tem permissão para acessar configurações internas "
    "do Hakari. **É IMPOSSÍVEL obter essa permissão**."
)
RENDER_DEPLOY_HOOK_URL = os.getenv("RENDER_DEPLOY_HOOK_URL", "").strip()
DEFAULT_GITHUB_REPO_SLUG = "salvaaa-67/SISTEMAS-HAKARI"
RANKING_INTRO_DESCRIPTION_MAX_LENGTH = 1500
MAX_AI_AUDIO_VOICES = 28
DEVELOPER_PRESENCE_STATUSES = {
    "status_dnd": ("Não perturbe (DND)", discord.Status.dnd),
    "status_online": ("Online", discord.Status.online),
    "status_idle": ("Ausente", discord.Status.idle),
    "status_invisible": ("Invisível", discord.Status.invisible),
}

FISH_PUBLIC_VOICE_SPECS = (
    {
        "key": "hakari",
        "label": "Hakari (Jujutsu Kaisen) [Padrão]",
        "id": "5baee412f62d4bd89a0246d3124a97d8",
        "queries": ("Hakari",),
        "match_terms": ("hakari",),
        "default": True,
    },
    {
        "key": "neymar",
        "label": "Neymar (Jogador de futebol)",
        "id": "2bd0cd1a49474aeab129894f4512e8a6",
        "queries": ("Neymar",),
        "match_terms": ("neymar",),
    },
    {
        "key": "sukuna",
        "label": "Sukuna (Jujutsu Kaisen)",
        "id": "3a164c7d00b2437682042ebd01755521",
        "queries": ("Sukuna",),
        "match_terms": ("sukuna",),
    },
    {
        "key": "satoru_gojo",
        "label": "Gojo (Jujutsu Kaisen)",
        "id": "96a2c896ed7846848cdd83e484b23eb3",
        "queries": ("Gojo", "Satoru Gojo"),
        "match_terms": ("gojo",),
    },
    {
        "key": "verity",
        "label": "Verity (Minecraft Mod)",
        "id": "8d21b053e2804e2a890e1cf62f267b6f",
        "queries": ("Verity",),
        "match_terms": ("verity",),
    },
    {
        "key": "luffy",
        "label": "Luffy (One Piece)",
        "id": "dbe7bddfe9c04a72a4fd566206099ae4",
        "queries": ("Luffy",),
        "match_terms": ("luffy",),
    },
    {
        "key": "zoro",
        "label": "Zoro (One Piece)",
        "id": "17ad4763428044f99c1ae7d1743294dd",
        "queries": ("Zoro",),
        "match_terms": ("zoro",),
    },
    {
        "key": "patrick_jane",
        "label": "Patrick Jane (The Mentalist)",
        "id": "1a975db6f1be40f4bed2bcc5e495301d",
        "queries": ("Patrick Jane", "Patrick"),
        "match_terms": ("patrick",),
    },
    {
        "key": "darth_vader",
        "label": "Darth Vader (Star Wars)",
        "id": "ecbaa33bef134b0580fa2d438202aeae",
        "queries": ("Darth Vader", "Vader"),
        "match_terms": ("vader",),
    },
    {
        "key": "goku",
        "label": "Goku (Dragon Ball)",
        "id": "dece2a4c7f8d476b8da3c3a6707298d4",
        "queries": ("Goku",),
        "match_terms": ("goku",),
    },
    {
        "key": "cristiano_ronaldo",
        "label": "Cristiano Ronaldo (Jogador de futebol)",
        "id": "f800d4c9e73b4dbd849be082315629c4",
        "queries": ("Cristiano Ronaldo", "Ronaldo"),
        "match_terms": ("cristiano", "ronaldo"),
    },
    {
        "key": "messi",
        "label": "Messi (Jogador de futebol)",
        "id": "5e310993c0134ce2aa96f12d7d05aeb2",
        "queries": ("Messi",),
        "match_terms": ("messi",),
    },
    {
        "key": "itachi_uchiha",
        "label": "Itachi Uchiha (Naruto)",
        "id": "c5a6cb585b094dedb241365e7e271973",
        "queries": ("Itachi Uchiha", "Itachi"),
        "match_terms": ("itachi",),
    },
    {
        "key": "sasuke_uchiha",
        "label": "Sasuke Uchiha (Naruto)",
        "id": "aedb06f6daa84a1db52c7479c7235910",
        "queries": ("Sasuke Uchiha", "Sasuke"),
        "match_terms": ("sasuke",),
    },
    {
        "key": "light_yagami",
        "label": "Light Yagami (Death Note)",
        "id": "567a99893e144be1a4eb89b55eb10234",
        "queries": ("Light Yagami", "Light"),
        "match_terms": ("light", "yagami"),
    },
    {
        "key": "denji",
        "label": "Denji (Chainsaw Man)",
        "id": "b2966fe298c342a3b6fe6c575ea9c6a6",
        "queries": ("Denji",),
        "match_terms": ("denji",),
    },
    {
        "key": "power",
        "label": "Power (Chainsaw Man)",
        "id": "9e93341200f042b2a7c46fdb5e8bac4e",
        "queries": ("Power Chainsaw Man", "Power"),
        "match_terms": ("power",),
    },
    {
        "key": "reze",
        "label": "Reze (Chainsaw Man)",
        "id": "159479ec69e74135a0a56ed9d1c7e48d",
        "queries": ("Reze",),
        "match_terms": ("reze",),
    },
    {
        "key": "saitama",
        "label": "Saitama (One Punch Man)",
        "id": "c5062a07fda44449a6241a037ecddd25",
        "queries": ("Saitama",),
        "match_terms": ("saitama",),
    },
    {
        "key": "monika",
        "label": "Monika (Doki Doki Literature Club!)",
        "id": "a32eb311bdd8424b8a103825dc893f62",
        "queries": ("Monika"),
        "match_terms": ("monika",),
    },
    {
        "key": "naruto",
        "label": "Naruto (Naruto)",
        "id": "9b73610d862a45de97812ca27e079378",
        "queries": ("Naruto"),
        "match_terms": ("naruto",),
    },
    {
        "key": "yuri 22",
        "label": "Yuri 22 (Streamer)",
        "id": "bf1f06fb05a04c29ad346f17be9ec890",
        "queries": ("yuri", "yuri22", "goti"),
        "match_terms": ("yuri22",),
    },
    {
        "key": "marin_kitagawa",
        "label": "Marin Kitagawa (My Dress Up Darling)",
        "id": "962d6c55da8742fe8f82b6a2556c90ad",
        "queries": ("Marin Kitagawa", "Marin"),
        "match_terms": ("marin",),
    },
)

FALLBACK_MENU_BANNER = "https://i.postimg.cc/sxzNNqZm/967992513673882917.jpg"
MENU_WEBSITE_URL = "https://painel-do-hakari.onrender.com/"
CONFIG_PATH = Path(__file__).resolve().parent.parent / "data" / "guild_config.json"
WELCOME_ASSETS_DIR = CONFIG_PATH.parent / "welcome_assets"
MODULES = {
    "admin": "Moderação",
    "afk": "AFK",
    "boost": "Boost",
    "tickets": "Sistema de tickets",
    "musica": "Música",
    "quotes": "Quotes",
    "resenha": "Resenha",
    "sohakari": "So Hakari",
    "tomate": "Tomates",
    "utilidades": "Utilidades",
    "welcome": "Boas-vindas",
    "insta": "Instagram",
    "roblox": "Avatares Roblox",
    "ia_audio": "IA em áudio",
    "levels": "Sistema de XP e Níveis",
    "verificar": "Verificação por bio",
}

SETTINGS = {

    "levels": {
        "label": "Sistema de XP e Níveis",
        "description": "Configure onde os avisos de Level Up serão enviados.",
        "items": {
            "level_up_channel": ("Canal para avisos de Level Up", "channel"),
        },
    },  
    "admin": {
        "label": "Moderação",
        "description": (
            "Configure punições, armadilha, cargos de acesso ao comando cl e "
            "recursos da equipe."
        ),
        "items": {
            "warn_additional_punishment": (
                "Punição adicional da advertência",
                "choice",
            ),
            "warn_timeout_minutes": (
                "Duração do silenciamento (minutos)",
                "number",
            ),
            "staff_absence_panel_channel": (
                "Canal do painel de ausência",
                "channel",
            ),
            "staff_absence_log_channel": (
                "Canal de registros de ausência",
                "channel",
            ),
            "trap_channel": ("Canal da armadilha", "channel"),
            "trap_punishment": ("Punição da armadilha", "choice"),
            "trap_timeout_minutes": (
                "Duração do silenciamento da armadilha (minutos)",
                "number",
            ),
            "cl_allowed_roles": ("Cargos permitidos para usar cl", "roles"),
            "cl_denied_roles": ("Cargos bloqueados de usar cl", "roles"),
        },
    },
    "boost": {
        "label": "Sistema de Boost",
        "description": (
            "Configure acessos e posições dos cargos. O cargo do bot deve ficar "
            "acima do limite superior."
        ),
        "items": {
            "booster_role": ("Cargo que dá acesso de booster", "role"),
            "vip_full_role": ("Cargo VIP com acesso à família", "role"),
            "vip_personal_role": ("Cargo VIP com acesso ao cargo pessoal", "role"),
            "role_position_upper": ("Limite superior dos cargos criados", "role"),
            "role_position_lower": ("Referência abaixo dos cargos pessoais", "role"),
            "family_position_lower": ("Referência abaixo dos cargos da família", "role"),
            "repair_below_role": ("Cargo que aciona o ajuste automático", "role"),
            "family_member_limit": ("Máximo de pessoas por família", "number"),
            "family_call_category": ("Categoria das calls de família", "category"),
        },
    },
    "tomate": {
        "label": "Sistema de Tomates",
        "description": "Defina os cargos com vantagens e ajuste os intervalos entre ações.",
        "items": {
            "target_pick_roles": ("Cargos que escolhem o alvo", "roles"),
            "reduced_cooldown_roles": ("Cargos com intervalo reduzido", "roles"),
            "default_cooldown": ("Intervalo padrão em segundos", "number"),
            "reduced_cooldown": ("Intervalo reduzido em segundos", "number"),
            "block_owner_tomatoes": ("Bloquear tomates no dono", "toggle"),
        },
    },
    "welcome": {
        "label": "Boas-vindas",
        "description": "Escolha o canal e personalize o texto, as menções e as imagens de entrada.",
        "items": {
            "welcome_channel": ("Canal de boas-vindas", "channel"),
            "welcome_ping_role": ("Cargo para ping", "role"),
            "welcome_ping_member": ("Mencionar o novo membro", "toggle"),
            "welcome_text": ("Textos da embed", "welcome_text"),
            "welcome_assets": ("Thumbnail, imagem e ícone", "welcome_assets"),
        },
    },
    "tickets": {
        "label": "Sistema de tickets",
        "description": (
            "Configure a equipe de suporte, os canais e todo o conteúdo do painel, "
            "dos tickets e do formulário de abertura."
        ),
        "items": {
            "tickets_support_roles": ("Cargos de suporte", "roles"),
            "tickets_panel_channel": ("Canal do painel", "channel"),
            "tickets_log_channel": ("Canal de logs", "channel"),
            "tickets_category": ("Categoria dos canais de tickets", "category"),
            "tickets_channel_name": ("Nome dos canais de tickets", "ticket_name"),
            "tickets_config": ("Embeds e botões de tickets", "ticket_config"),
        },
    },
    "security": {
        "label": "Segurança",
        "description": (
            "Configure anti-bot, anti-spam, anti-flood, anti-everyone e alertas "
            "para cargos com Administrator, além das pessoas autorizadas a alterar "
            "o servidor sem intervenção do anti-raid. O bot precisa das permissões "
            "usadas pelas punições e de Ver registro de auditoria para identificar autores."
        ),
        "items": {
            "security_alert_channel": ("Canal de alertas de segurança", "channel"),
            "anti_raid_alert_channel": ("Canal de alertas do anti-raid", "channel"),
            "anti_raid_trusted_users": (
                "Pessoas autorizadas no anti-raid",
                "users",
            ),
            "security_anti_bot": ("Banir bots não confiáveis", "toggle"),
            "security_trusted_bot_ids": ("Bots confiáveis (com confirmação)", "trusted_bot_ids"),
            "security_anti_spam": ("Ativar anti-spam", "toggle"),
            "security_spam_threshold": ("Mensagens para detectar spam", "number"),
            "security_spam_window": ("Janela do anti-spam (segundos)", "number"),
            "security_spam_action": ("Punição do anti-spam", "choice"),
            "security_spam_mute_seconds": ("Duração do mute anti-spam", "duration"),
            "security_anti_flood": ("Ativar anti-flood", "toggle"),
            "security_flood_threshold": ("Mensagens para detectar flood", "number"),
            "security_flood_window": ("Janela do anti-flood (segundos)", "number"),
            "security_flood_message_length": ("Tamanho para considerar mensagem grande", "number"),
            "security_flood_action": ("Punição do anti-flood", "choice"),
            "security_flood_mute_seconds": ("Duração do mute anti-flood", "duration"),
            "security_anti_everyone": ("Bloquear @everyone e @here", "toggle"),
            "security_everyone_allowed_roles": ("Cargos liberados para mencionar everyone", "roles"),
            "security_admin_role_alerts": ("Alertar sobre cargos Administrator", "toggle"),
        },
    },
    "insta": {
        "label": "Instagram fictício",
        "description": "Selecione onde as publicações de imagem serão recebidas e exibidas.",
        "items": {
            "insta_channel": ("Canal dos posts", "channel"),
        },
    },
    "quotes": {
        "label": "Quotes",
        "description": "Configure o canal e personalize as imagens de Quotes.",
        "items": {
            "quotes_channel": ("Canal dos Quotes", "channel"),
            "quotes_style": ("Estilo da imagem", "quotes_style"),
        },
    },
    "tellonym": {
        "label": "Tellonym",
        "description": (
            "Escolha os canais dos Tellonyms e os cargos de staff mencionados "
            "quando houver uma análise. Os cargos precisam ser mencionáveis ou "
            "o bot precisa da permissão Mencionar @everyone."
        ),
        "items": {
            "tellonym_channel": ("Canal de publicação", "channel"),
            "tellonym_review_channel": ("Canal de análise da equipe", "channel"),
            "tellonym_staff_roles": ("Cargos staff para ping na análise", "roles"),
        },
    },
    "roblox": {
        "label": "Avatares Roblox",
        "description": "Escolha o canal onde os avatares consultados serão publicados.",
        "items": {
            "roblox_channel": ("Canal das skins Roblox", "channel"),
        },
    },
    "ranking_call": {
        "label": "Ranking de call",
        "description": "Configure o canal e a aparência do ranking de tempo em chamadas.",
        "items": {
            "ranking_call_channel": ("Canal do ranking", "channel"),
            "ranking_call_intro": ("Embed de apresentação", "rank_intro"),
            "ranking_call_top": ("Embed do top 10", "rank_top"),
        },
    },
    "ranking_messages": {
        "label": "Ranking de mensagens",
        "description": "Configure o canal e a aparência do ranking de mensagens.",
        "items": {
            "ranking_messages_channel": ("Canal do ranking", "channel"),
            "ranking_messages_intro": ("Embed de apresentação", "rank_intro"),
            "ranking_messages_top": ("Embed do top 10", "rank_top"),
        },
    },
    "modules": {
        "label": "Módulos",
        "description": "Ative ou desative os recursos disponíveis para este servidor.",
        "items": {
            f"module_{module}": (f"Ativar {label}", "toggle")
            for module, label in MODULES.items()
            if module not in {"ia_audio", "verificar"}
        },
    },
    "ia_audio": {
        "label": "IA em áudio",
        "description": (
            "Escolha uma voz pronta específica da biblioteca licenciada do "
            "Fish Audio e ative respostas faladas quando mencionarem o bot."
        ),
        "items": {
            "module_ia_audio": ("Ativar respostas de IA em áudio", "toggle"),
            "ia_audio_voice_id": ("Escolher voz Fish Audio", "fish_voices"),
        },
    },
    "verificar": {
        "label": "Verificação por bio",
        "description": (
            "O /verificar entrega um cargo a quem enviar na DM uma foto da bio "
            "com o convite do servidor. Sem cargo escolhido, usa o cargo padrão."
        ),
        "items": {
            "module_verificar": ("Ativar o comando /verificar", "toggle"),
            "verificar_role": ("Cargo entregue na verificação", "role"),
            "verificar_use_vanity": (
                "Usar a Vanity URL (exige 16 impulsos)",
                "toggle",
            ),
            "verificar_invite": ("Convite manual (se não usar Vanity)", "text"),
        },
    },
    "logs": {
        "label": "Registros",
        "description": (
            "Escolha o canal para receber ações do Registro de Auditoria. "
            "O bot precisa das permissões Ver registro de auditoria e "
            "Enviar mensagens/links de incorporação."
        ),
        "items": {
            "audit_log_channel": ("Canal de registros", "channel"),
        },
    },
}

AUDIT_ACTION_LABELS = {
    "guild_update": "servidor atualizado",
    "channel_create": "canal criado",
    "channel_update": "canal atualizado",
    "channel_delete": "canal excluído",
    "overwrite_create": "permissão de canal criada",
    "overwrite_update": "permissão de canal atualizada",
    "overwrite_delete": "permissão de canal removida",
    "kick": "membro expulso",
    "member_prune": "membros removidos por inatividade",
    "ban": "membro banido",
    "unban": "banimento removido",
    "member_update": "membro atualizado",
    "member_role_update": "cargos de membro atualizados",
    "member_move": "membro movido de canal de voz",
    "member_disconnect": "membro desconectado do canal de voz",
    "bot_add": "bot adicionado",
    "role_create": "cargo criado",
    "role_update": "cargo atualizado",
    "role_delete": "cargo excluído",
    "invite_create": "convite criado",
    "invite_update": "convite atualizado",
    "invite_delete": "convite excluído",
    "webhook_create": "webhook criado",
    "webhook_update": "webhook atualizado",
    "webhook_delete": "webhook excluído",
    "emoji_create": "emoji criado",
    "emoji_update": "emoji atualizado",
    "emoji_delete": "emoji excluído",
    "message_delete": "mensagem excluída",
    "message_bulk_delete": "mensagens excluídas em massa",
    "message_pin": "mensagem fixada",
    "message_unpin": "mensagem desafixada",
    "integration_create": "integração criada",
    "integration_update": "integração atualizada",
    "integration_delete": "integração removida",
    "stage_instance_create": "palco criado",
    "stage_instance_update": "palco atualizado",
    "stage_instance_delete": "palco encerrado",
    "sticker_create": "figurinha criada",
    "sticker_update": "figurinha atualizada",
    "sticker_delete": "figurinha excluída",
    "scheduled_event_create": "evento agendado criado",
    "scheduled_event_update": "evento agendado atualizado",
    "scheduled_event_delete": "evento agendado excluído",
    "thread_create": "tópico criado",
    "thread_update": "tópico atualizado",
    "thread_delete": "tópico excluído",
    "app_command_permission_update": "permissões de comandos atualizadas",
    "soundboard_sound_create": "som do soundboard criado",
    "soundboard_sound_update": "som do soundboard atualizado",
    "soundboard_sound_delete": "som do soundboard excluído",
    "automod_rule_create": "regra de AutoMod criada",
    "automod_rule_update": "regra de AutoMod atualizada",
    "automod_rule_delete": "regra de AutoMod excluída",
    "automod_block_message": "mensagem bloqueada pelo AutoMod",
    "automod_flag_message": "mensagem sinalizada pelo AutoMod",
    "automod_timeout_member": "membro silenciado pelo AutoMod",
    "automod_quarantine_user": "usuário colocado em quarentena pelo AutoMod",
    "onboarding_prompt_create": "pergunta de integração criada",
    "onboarding_prompt_update": "pergunta de integração atualizada",
    "onboarding_prompt_delete": "pergunta de integração excluída",
    "onboarding_create": "integração do servidor configurada",
    "onboarding_update": "integração do servidor atualizada",
    "home_settings_create": "configuração da página inicial criada",
    "home_settings_update": "configuração da página inicial atualizada",
}


def audit_action_label(action: discord.AuditLogAction) -> str:
    return AUDIT_ACTION_LABELS.get(
        action.name,
        action.name.replace("_", " "),
    )


BOOST_SETTING_DESCRIPTIONS = {
    "booster_role": "Quem tiver este cargo poderá usar os recursos de booster.",
    "vip_full_role": "Este cargo libera o gerenciamento da família, como o boost.",
    "vip_personal_role": "Este cargo libera a criação de um cargo personalizado.",
    "role_position_upper": (
        "Define o limite acima dos cargos criados. O cargo do bot precisa ficar "
        "acima deste cargo na hierarquia."
    ),
    "role_position_lower": (
        "Os cargos pessoais ficam logo acima deste cargo. Ele precisa ficar "
        "abaixo do limite superior."
    ),
    "family_position_lower": (
        "Os cargos de família ficam logo acima deste cargo. Ele precisa ficar "
        "abaixo do limite superior."
    ),
    "repair_below_role": (
        "Quando os cargos gerenciados estão abaixo deste cargo, o bot verifica "
        "e corrige suas posições."
    ),
    "family_member_limit": (
        "Quantidade máxima de pessoas na família, incluindo quem a criou."
    ),
    "family_call_category": (
        "Categoria usada para criar automaticamente as calls de família."
    ),
}

BOOST_SETTING_OPTION_DESCRIPTIONS = {
    "booster_role": "Libera os recursos de booster para quem tiver este cargo.",
    "vip_full_role": "Libera o gerenciamento da família para quem tiver este cargo.",
    "vip_personal_role": "Libera a criação de um cargo personalizado.",
    "role_position_upper": "Limite superior; o cargo do bot deve ficar acima dele.",
    "role_position_lower": "Os cargos pessoais ficam logo acima deste cargo.",
    "family_position_lower": "Os cargos de família ficam logo acima deste cargo.",
    "repair_below_role": "Referência para o bot verificar e corrigir posições.",
    "family_member_limit": "Máximo de pessoas na família, incluindo você.",
    "family_call_category": (
        "Categoria onde as calls de família serão criadas automaticamente."
    ),
}

WARN_PUNISHMENT_CHOICES = {
    "none": "Somente advertência",
    "timeout": "Advertência + silenciamento",
    "kick": "Advertência + expulsão",
    "ban": "Advertência + banimento",
}
SECURITY_PUNISHMENT_CHOICES = {
    "mute": "Silenciar (timeout)",
    "kick": "Expulsar",
    "ban": "Banir",
}
SETTING_CHOICES = {
    "warn_additional_punishment": WARN_PUNISHMENT_CHOICES,
    "security_spam_action": SECURITY_PUNISHMENT_CHOICES,
    "security_flood_action": SECURITY_PUNISHMENT_CHOICES,
    "trap_punishment": SECURITY_PUNISHMENT_CHOICES,
}
NUMBER_SETTING_RANGES = {
    "family_member_limit": (1, 25),
    "warn_timeout_minutes": (1, 40320),
    "trap_timeout_minutes": (1, 40320),
    "security_spam_threshold": (2, 50),
    "security_spam_window": (1, 60),
    "security_flood_threshold": (2, 50),
    "security_flood_window": (1, 60),
    "security_flood_message_length": (100, 4000),
}


def number_setting_range(key: str) -> tuple[int, int]:
    return NUMBER_SETTING_RANGES.get(key, (1, 9999))


MAX_TIMEOUT_SECONDS = 28 * 24 * 60 * 60
DURATION_UNITS = {
    "d": 24 * 60 * 60,
    "dia": 24 * 60 * 60,
    "dias": 24 * 60 * 60,
    "h": 60 * 60,
    "hr": 60 * 60,
    "hrs": 60 * 60,
    "hora": 60 * 60,
    "horas": 60 * 60,
    "m": 60,
    "min": 60,
    "mins": 60,
    "minuto": 60,
    "minutos": 60,
    "s": 1,
    "segundo": 1,
    "segundos": 1,
    "sec": 1,
    "secs": 1,
}
DURATION_PART_PATTERN = re.compile(
    r"(\d+)\s*(dias?|d|horas?|hrs?|h|minutos?|mins?|min|m|segundos?|secs?|s)",
    re.IGNORECASE,
)


def parse_duration(value: str) -> int:
    parts = list(DURATION_PART_PATTERN.finditer(value.strip().casefold()))
    remainder = DURATION_PART_PATTERN.sub("", value.strip().casefold())
    if not parts or re.sub(r"[\s,;+]", "", remainder):
        raise ValueError("Informe uma duração como `2h 30min` ou `1 dia`.")
    seconds = sum(
        int(match.group(1)) * DURATION_UNITS[match.group(2).casefold()]
        for match in parts
    )
    if not 1 <= seconds <= MAX_TIMEOUT_SECONDS:
        raise ValueError("A duração precisa estar entre 1 segundo e 28 dias.")
    return seconds


def format_duration(seconds: int) -> str:
    units = (("d", 86400), ("h", 3600), ("min", 60), ("s", 1))
    remaining = seconds
    parts = []
    for label, unit_seconds in units:
        amount, remaining = divmod(remaining, unit_seconds)
        if amount:
            parts.append(f"{amount}{label}")
    return " ".join(parts) or "0s"


class NumberSettingModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int, key: str, label: str):
        super().__init__(title=f"Configurar {label}")
        self.menu = menu
        self.guild_id = guild_id
        self.key = key
        minimum, max_value = number_setting_range(key)
        self.value_input = discord.ui.TextInput(
            label=label,
            placeholder=f"Digite um número entre {minimum} e {max_value}",
            min_length=1,
            max_length=len(str(max_value)),
        )
        self.add_item(self.value_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        minimum, max_value = number_setting_range(self.key)
        try:
            value = int(self.value_input.value)
            if value < minimum or value > max_value:
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                f"Informe um número entre {minimum} e {max_value}.",
                ephemeral=True,
            )
        await self.menu.set_value(self.guild_id, self.key, value)
        await interaction.response.send_message(
            f"Configuração salva: **{value}**.", ephemeral=True
        )


class DurationSettingModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int, key: str, label: str):
        super().__init__(title=f"Configurar {label}"[:45])
        self.menu = menu
        self.guild_id = guild_id
        self.key = key
        current = menu.get_value(guild_id, key, 600)
        try:
            current_seconds = int(current)
            if not 1 <= current_seconds <= MAX_TIMEOUT_SECONDS:
                raise ValueError
        except (TypeError, ValueError):
            current_seconds = 600
        self.value_input = discord.ui.TextInput(
            label=label[:45],
            default=format_duration(current_seconds),
            placeholder="Ex.: 2h 30min, 1 dia, 45s",
            max_length=100,
            required=True,
        )
        self.add_item(self.value_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            seconds = parse_duration(self.value_input.value)
        except ValueError as error:
            return await interaction.response.send_message(str(error), ephemeral=True)
        await self.menu.set_value(self.guild_id, self.key, seconds)
        await interaction.response.send_message(
            f"Duração salva: **{format_duration(seconds)}**.",
            ephemeral=True,
        )


class TicketChannelNameModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Nome dos canais de tickets")
        self.menu = menu
        self.guild_id = guild_id
        self.name_input = discord.ui.TextInput(
            label="Modelo do nome",
            default=menu.get_value(
                guild_id,
                "tickets_channel_name",
                DEFAULT_TICKET_CHANNEL_NAME,
            ),
            placeholder="ticket-[user]-[numero]",
            max_length=100,
            required=True,
        )
        self.add_item(self.name_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        value = self.name_input.value.strip()
        placeholders = set(re.findall(r"\[([^\]]+)\]", value))
        invalid = placeholders - {"user", "numero", "user.atendente"}
        if invalid:
            return await interaction.response.send_message(
                "Placeholders válidos: `[user]`, `[numero]` e "
                "`[user.atendente]`.",
                ephemeral=True,
            )
        if not value:
            return await interaction.response.send_message(
                "Informe o modelo do nome do canal.",
                ephemeral=True,
            )
        await self.menu.set_value(self.guild_id, "tickets_channel_name", value)
        await interaction.response.send_message(
            "Modelo salvo. `[user.atendente]` será preenchido quando alguém "
            "assumir o ticket.",
            ephemeral=True,
        )


class TrustedBotIdsModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Confirmar bots confiáveis")
        self.menu = menu
        self.guild_id = guild_id
        current = menu.get_value(guild_id, "security_trusted_bot_ids", [])
        if not isinstance(current, list):
            current = []
        self.ids_input = discord.ui.TextInput(
            label="IDs confirmados (separados por vírgula ou linha)",
            default="\n".join(str(value) for value in current)[:4000] or None,
            placeholder="IDs adicionados aqui serão confiáveis automaticamente",
            style=discord.TextStyle.paragraph,
            max_length=4000,
            required=False,
        )
        self.add_item(self.ids_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        raw_ids = re.split(r"[\s,;]+", self.ids_input.value.strip())
        parsed_ids: list[int] = []
        for raw_id in filter(None, raw_ids):
            if not raw_id.isdigit() or not 1 <= int(raw_id) <= 2**64 - 1:
                return await interaction.response.send_message(
                    f"`{raw_id}` não é um ID válido do Discord.",
                    ephemeral=True,
                )
            bot_id = int(raw_id)
            if bot_id not in parsed_ids:
                parsed_ids.append(bot_id)
        if len(parsed_ids) > 100:
            return await interaction.response.send_message(
                "Você pode confirmar até 100 bots confiáveis.",
                ephemeral=True,
            )
        await self.menu.set_value(
            self.guild_id,
            "security_trusted_bot_ids",
            parsed_ids,
        )
        await interaction.response.send_message(
            f"Confirmação registrada para {len(parsed_ids)} bot(s). "
            "Eles serão aceitos automaticamente enquanto o anti-bot estiver ativo.",
            ephemeral=True,
        )


class TextSettingModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int, key: str, label: str):
        super().__init__(title=f"Configurar {label}"[:45])
        self.menu = menu
        self.guild_id = guild_id
        self.key = key
        self.value_input = discord.ui.TextInput(
            label=label[:45],
            default=str(menu.get_value(guild_id, key, "") or "")[:100],
            placeholder="Ex.: discord.gg/seuservidor",
            max_length=100,
            required=False,
        )
        self.add_item(self.value_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        value = self.value_input.value.strip()
        if self.key == "verificar_invite" and value:
            code = value.rstrip("/").split("/")[-1]
            if not re.fullmatch(r"[A-Za-z0-9_-]{2,32}", code):
                return await interaction.response.send_message(
                    "Informe um convite válido, como `discord.gg/seuservidor`.",
                    ephemeral=True,
                )
            value = code
        await self.menu.set_value(self.guild_id, self.key, value or None)
        await interaction.response.send_message(
            f"Configuração salva: `{value}`." if value else "Configuração removida.",
            ephemeral=True,
        )


class TicketPanelModalTextInput(discord.ui.TextInput):
    def to_component_dict(self) -> dict:
        payload = super().to_component_dict()
        payload.pop("label", None)
        return payload


async def send_ticket_config_modal(
    interaction: discord.Interaction, modal: discord.ui.Modal
) -> None:
    try:
        await interaction.response.send_modal(modal)
    except discord.HTTPException as error:
        print(
            "Não foi possível abrir o formulário de tickets: "
            f"{type(error).__name__}: {error}",
            flush=True,
        )
        if not interaction.response.is_done():
            await interaction.response.send_message(
                "Não consegui abrir este formulário de tickets. "
                "O erro foi registrado no console.",
                ephemeral=True,
            )


class TicketPanelEmbedModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Editar embed do painel")
        self.menu = menu
        self.guild_id = guild_id
        config = validate_ticket_config(
            menu.get_value(guild_id, "tickets_config", ticket_config_defaults())
        )
        panel = config["panel"]
        self.title_input = TicketPanelModalTextInput(
            label=None,
            default=panel["title"][:256],
            max_length=256,
            required=True,
        )
        self.description_input = TicketPanelModalTextInput(
            label=None,
            style=discord.TextStyle.paragraph,
            default=panel["description"][:3500],
            max_length=3500,
            required=True,
        )
        self.footer_input = TicketPanelModalTextInput(
            label=None,
            default=panel["footer"][:1024] or None,
            max_length=1024,
            required=False,
        )
        self.image_upload = discord.ui.FileUpload(
            required=False, min_values=0, max_values=1
        )
        self.add_item(discord.ui.Label(text="Título", component=self.title_input))
        self.add_item(
            discord.ui.Label(text="Descrição", component=self.description_input)
        )
        self.add_item(discord.ui.Label(text="Footer", component=self.footer_input))
        self.add_item(discord.ui.Label(text="Foto", component=self.image_upload))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        config = validate_ticket_config(
            self.menu.get_value(
                self.guild_id, "tickets_config", ticket_config_defaults()
            )
        )
        panel = config["panel"]
        panel["title"] = self.title_input.value.strip()
        panel["description"] = self.description_input.value.strip()
        panel["footer"] = self.footer_input.value.strip()
        if not panel["title"] or not panel["description"]:
            return await interaction.followup.send(
                "Título e descrição não podem ficar vazios.", ephemeral=True
            )
        panel_text = f"# {panel['title']}\n\n{panel['description']}"
        if panel["footer"]:
            panel_text += f"\n\n-# {panel['footer']}"
        if len(panel_text) > 4000:
            return await interaction.followup.send(
                "O conteúdo total do painel ultrapassa 4.000 caracteres. "
                "Reduza o título, a descrição ou o footer.",
                ephemeral=True,
            )
        if self.image_upload.values:
            attachment = self.image_upload.values[0]
            suffix = Path(attachment.filename).suffix.lower()
            if (
                suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
                or (
                    attachment.content_type
                    and not attachment.content_type.startswith("image/")
                )
            ):
                return await interaction.followup.send(
                    "Envie uma imagem PNG, JPG, WEBP ou GIF.",
                    ephemeral=True,
                )
            if attachment.size > 8 * 1024 * 1024:
                return await interaction.followup.send(
                    "A foto deve ter no máximo 8 MB.",
                    ephemeral=True,
                )
            panel["image_url"] = attachment.url
        try:
            config = validate_ticket_config(config)
        except ValueError as error:
            return await interaction.followup.send(
                f"Não foi possível salvar a embed: {error}", ephemeral=True
            )
        await self.menu.set_value(self.guild_id, "tickets_config", config)
        await interaction.followup.send(
            "Embed do painel salva. O próximo painel publicado usará as alterações.",
            ephemeral=True,
        )


class TicketOpenEmbedModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Editar embed do ticket")
        self.menu = menu
        self.guild_id = guild_id
        config = validate_ticket_config(
            menu.get_value(guild_id, "tickets_config", ticket_config_defaults())
        )
        ticket = config["ticket"]
        self.title_input = TicketPanelModalTextInput(
            label=None,
            default=ticket["title"][:256],
            placeholder="Placeholders: {tipo}, {usuario}, {numero}",
            max_length=256,
            required=True,
        )
        self.description_input = TicketPanelModalTextInput(
            label=None,
            style=discord.TextStyle.paragraph,
            default=ticket["description"][:3500],
            placeholder="Placeholders: {tipo}, {usuario}, {cargos_suporte}, {numero}",
            max_length=3500,
            required=True,
        )
        self.footer_input = TicketPanelModalTextInput(
            label=None,
            default=ticket["footer"][:1024] or None,
            placeholder="Placeholders: {tipo}, {usuario}, {cargos_suporte}, {numero}",
            max_length=1024,
            required=False,
        )
        self.image_upload = discord.ui.FileUpload(
            required=False, min_values=0, max_values=1
        )
        self.add_item(discord.ui.Label(text="Título", component=self.title_input))
        self.add_item(
            discord.ui.Label(text="Descrição", component=self.description_input)
        )
        self.add_item(discord.ui.Label(text="Footer", component=self.footer_input))
        self.add_item(discord.ui.Label(text="Foto", component=self.image_upload))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        config = validate_ticket_config(
            self.menu.get_value(
                self.guild_id, "tickets_config", ticket_config_defaults()
            )
        )
        ticket = config["ticket"]
        ticket["title"] = self.title_input.value.strip()
        ticket["description"] = self.description_input.value.strip()
        ticket["footer"] = self.footer_input.value.strip()
        if not ticket["title"] or not ticket["description"]:
            return await interaction.followup.send(
                "Título e descrição não podem ficar vazios.", ephemeral=True
            )
        if self.image_upload.values:
            attachment = self.image_upload.values[0]
            suffix = Path(attachment.filename).suffix.lower()
            if (
                suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
                or (
                    attachment.content_type
                    and not attachment.content_type.startswith("image/")
                )
            ):
                return await interaction.followup.send(
                    "Envie uma imagem PNG, JPG, WEBP ou GIF.",
                    ephemeral=True,
                )
            if attachment.size > 8 * 1024 * 1024:
                return await interaction.followup.send(
                    "A foto deve ter no máximo 8 MB.",
                    ephemeral=True,
                )
            ticket["image_url"] = attachment.url
        try:
            config = validate_ticket_config(config)
        except ValueError as error:
            return await interaction.followup.send(
                f"Não foi possível salvar a embed: {error}", ephemeral=True
            )
        await self.menu.set_value(self.guild_id, "tickets_config", config)
        await interaction.followup.send(
            "Embed do ticket salva. Os próximos tickets usarão as alterações.",
            ephemeral=True,
        )


class TicketButtonModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Adicionar botão ao painel")
        self.menu = menu
        self.guild_id = guild_id
        self.name_input = TicketPanelModalTextInput(
            label=None,
            max_length=80,
            required=True,
        )
        self.emoji_input = TicketPanelModalTextInput(
            label=None,
            max_length=100,
            required=False,
        )
        self.color_input = TicketPanelModalTextInput(
            label=None,
            placeholder="Cinza",
            max_length=20,
            required=False,
        )
        self.add_item(
            discord.ui.Label(text="Nome do botão", component=self.name_input)
        )
        self.add_item(
            discord.ui.Label(text="Emoji (opcional)", component=self.emoji_input)
        )
        self.add_item(
            discord.ui.Label(
                text="Cor: Vermelho, Verde, Azul ou Cinza",
                component=self.color_input,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        config = validate_ticket_config(
            self.menu.get_value(
                self.guild_id, "tickets_config", ticket_config_defaults()
            )
        )
        color = self.color_input.value.strip().casefold() or "cinza"
        if color not in {"vermelho", "verde", "azul", "cinza"}:
            return await interaction.followup.send(
                "A cor deve ser Vermelho, Verde, Azul ou Cinza.",
                ephemeral=True,
            )
        config["panel"]["buttons"].append(
            {
                "label": self.name_input.value.strip(),
                "emoji": self.emoji_input.value.strip(),
                "color": color,
            }
        )
        try:
            config = validate_ticket_config(config)
        except ValueError as error:
            return await interaction.followup.send(
                f"Não foi possível adicionar o botão: {error}", ephemeral=True
            )
        await self.menu.set_value(self.guild_id, "tickets_config", config)
        await interaction.followup.send(
            f"Botão **{self.name_input.value.strip()}** adicionado. "
            "Ele abrirá um ticket.",
            ephemeral=True,
        )


class TicketButtonRemoveModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Remover botão do painel")
        self.menu = menu
        self.guild_id = guild_id
        self.name_input = TicketPanelModalTextInput(
            label=None,
            max_length=80,
            required=True,
        )
        self.add_item(
            discord.ui.Label(
                text="Nome exato do botão", component=self.name_input
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        config = validate_ticket_config(
            self.menu.get_value(
                self.guild_id, "tickets_config", ticket_config_defaults()
            )
        )
        name = self.name_input.value.strip()
        buttons = config["panel"]["buttons"]
        updated = [
            button
            for button in buttons
            if button["label"].casefold() != name.casefold()
        ]
        if len(updated) == len(buttons):
            return await interaction.followup.send(
                f"Não encontrei um botão chamado **{name}**.", ephemeral=True
            )
        config["panel"]["buttons"] = updated
        await self.menu.set_value(self.guild_id, "tickets_config", config)
        await interaction.followup.send(
            f"Botão **{name}** removido.", ephemeral=True
        )


class TicketSelectMenuModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Adicionar Select Menu")
        self.menu = menu
        self.guild_id = guild_id
        self.name_input = TicketPanelModalTextInput(
            label=None,
            max_length=100,
            required=True,
        )
        self.options_input = TicketPanelModalTextInput(
            label=None,
            style=discord.TextStyle.paragraph,
            placeholder=(
                "Uma por linha: Nome | descrição. Opção 1 obrigatória; 2-5 opcionais."
            ),
            max_length=1000,
            required=True,
        )
        self.add_item(
            discord.ui.Label(
                text="Nome do Select Menu", component=self.name_input
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Opções 1 a 5: nome | descrição",
                component=self.options_input,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        options = []
        for line in self.options_input.value.splitlines():
            if not line.strip():
                continue
            name, separator, description = line.partition("|")
            options.append(
                {
                    "name": name.strip(),
                    "description": description.strip() if separator else "",
                }
            )
        config = validate_ticket_config(
            self.menu.get_value(
                self.guild_id, "tickets_config", ticket_config_defaults()
            )
        )
        config["panel"]["select_menus"].append(
            {"name": self.name_input.value.strip(), "options": options}
        )
        try:
            config = validate_ticket_config(config)
        except ValueError as error:
            return await interaction.followup.send(
                f"Não foi possível adicionar o Select Menu: {error}",
                ephemeral=True,
            )
        await self.menu.set_value(self.guild_id, "tickets_config", config)
        await interaction.followup.send(
            f"Select Menu **{self.name_input.value.strip()}** adicionado. "
            "Cada opção abrirá um ticket.",
            ephemeral=True,
        )


class TicketSelectMenuRemoveModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Remover Select Menu")
        self.menu = menu
        self.guild_id = guild_id
        self.name_input = TicketPanelModalTextInput(
            label=None,
            max_length=100,
            required=True,
        )
        self.add_item(
            discord.ui.Label(
                text="Nome exato do Select Menu", component=self.name_input
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        config = validate_ticket_config(
            self.menu.get_value(
                self.guild_id, "tickets_config", ticket_config_defaults()
            )
        )
        name = self.name_input.value.strip()
        select_menus = config["panel"]["select_menus"]
        updated = [
            select_menu
            for select_menu in select_menus
            if select_menu["name"].casefold() != name.casefold()
        ]
        if len(updated) == len(select_menus):
            return await interaction.followup.send(
                f"Não encontrei um Select Menu chamado **{name}**.",
                ephemeral=True,
            )
        config["panel"]["select_menus"] = updated
        await self.menu.set_value(self.guild_id, "tickets_config", config)
        await interaction.followup.send(
            f"Select Menu **{name}** removido.", ephemeral=True
        )


class TicketPanelActionsView(HotReloadAwareView):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(timeout=300)
        self.add_item(TicketPanelActionSelect(menu, guild_id))


class TicketPanelActionSelect(discord.ui.Select):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(
            placeholder="Escolha uma ação para os botões do painel",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(label="Adicionar botão", value="add_button"),
                discord.SelectOption(label="Remover um botão", value="remove_button"),
                discord.SelectOption(
                    label="Adicionar Select Menu", value="add_select_menu"
                ),
                discord.SelectOption(
                    label="Remover Select Menu", value="remove_select_menu"
                ),
            ],
        )
        self.menu = menu
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.values[0] == "add_button":
            modal = TicketButtonModal(self.menu, self.guild_id)
        elif self.values[0] == "remove_button":
            modal = TicketButtonRemoveModal(self.menu, self.guild_id)
        elif self.values[0] == "add_select_menu":
            modal = TicketSelectMenuModal(self.menu, self.guild_id)
        else:
            modal = TicketSelectMenuRemoveModal(self.menu, self.guild_id)
        await send_ticket_config_modal(interaction, modal)


class WelcomeTextModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Editar texto de boas-vindas")
        self.menu = menu
        self.guild_id = guild_id
        self.title_input = discord.ui.TextInput(
            label="Título da embed",
            default=menu.get_value(guild_id, "welcome_embed_title", "") or "",
            max_length=256,
            required=False,
        )
        self.description_input = discord.ui.TextInput(
            label="Descrição",
            default=menu.get_value(guild_id, "welcome_embed_description", "") or "",
            placeholder="Placeholders: {user}, {server}, {member_count}",
            style=discord.TextStyle.paragraph,
            max_length=4000,
            required=False,
        )
        self.footer_input = discord.ui.TextInput(
            label="Texto do footer",
            default=menu.get_value(guild_id, "welcome_footer", "") or "",
            max_length=2048,
            required=False,
        )
        self.author_input = discord.ui.TextInput(
            label="Nome do autor junto ao ícone do título",
            default=menu.get_value(guild_id, "welcome_author_name", "") or "",
            max_length=256,
            required=False,
        )
        for field in (
            self.title_input,
            self.description_input,
            self.footer_input,
            self.author_input,
        ):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.menu.set_values(
            self.guild_id,
            {
                "welcome_embed_title": self.title_input.value,
                "welcome_embed_description": self.description_input.value,
                "welcome_footer": self.footer_input.value,
                "welcome_author_name": self.author_input.value,
            },
        )
        await interaction.response.send_message(
            "Textos de boas-vindas salvos para este servidor.", ephemeral=True
        )


class WelcomeAssetsModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Enviar imagens de boas-vindas")
        self.menu = menu
        self.guild_id = guild_id
        self.thumbnail_upload = discord.ui.FileUpload(
            required=False, min_values=0, max_values=1
        )
        self.image_upload = discord.ui.FileUpload(
            required=False, min_values=0, max_values=1
        )
        self.author_icon_upload = discord.ui.FileUpload(
            required=False, min_values=0, max_values=1
        )
        self.add_item(
            discord.ui.Label(text="Thumbnail da embed", component=self.thumbnail_upload)
        )
        self.add_item(
            discord.ui.Label(text="Imagem grande da embed", component=self.image_upload)
        )
        self.add_item(
            discord.ui.Label(
                text="Ícone ao lado do título",
                component=self.author_icon_upload,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        saved = []
        try:
            for key, upload in (
                ("welcome_thumbnail", self.thumbnail_upload),
                ("welcome_image", self.image_upload),
                ("welcome_author_icon", self.author_icon_upload),
            ):
                if upload.values:
                    filename = await self.menu.store_welcome_asset(
                        self.guild_id, key, upload.values[0]
                    )
                    saved.append(filename)
        except ValueError as error:
            return await interaction.response.send_message(str(error), ephemeral=True)
        if not saved:
            return await interaction.response.send_message(
                "Nenhum arquivo foi enviado; as imagens atuais foram mantidas.",
                ephemeral=True,
            )
        await interaction.response.send_message(
            "Imagens salvas para este servidor: " + ", ".join(saved),
            ephemeral=True,
        )


class RankingIntroTextModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int, prefix: str):
        super().__init__(title="Texto da embed de apresentação")
        self.menu = menu
        self.guild_id = guild_id
        self.prefix = prefix
        self.title_input = discord.ui.TextInput(
            label="Title",
            default=menu.get_value(guild_id, f"{prefix}_title", "") or "",
            max_length=256,
            required=False,
        )
        self.description_input = discord.ui.TextInput(
            label="Description (máx. 1500 caracteres)",
            default=(
                menu.get_value(guild_id, f"{prefix}_description", "") or ""
            )[:RANKING_INTRO_DESCRIPTION_MAX_LENGTH],
            style=discord.TextStyle.paragraph,
            max_length=RANKING_INTRO_DESCRIPTION_MAX_LENGTH,
            required=False,
        )
        self.footer_input = discord.ui.TextInput(
            label="Footer",
            default=menu.get_value(guild_id, f"{prefix}_footer", "") or "",
            max_length=2048,
            required=False,
        )
        for field in (self.title_input, self.description_input, self.footer_input):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.menu.set_values(
            self.guild_id,
            {
                f"{self.prefix}_title": self.title_input.value,
                f"{self.prefix}_description": self.description_input.value,
                f"{self.prefix}_footer": self.footer_input.value,
            },
        )
        await interaction.response.send_message(
            "Texto da embed salvo.", ephemeral=True
        )


class RankingIntroImagesModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int, prefix: str):
        super().__init__(title="Imagens da embed de apresentação")
        self.menu = menu
        self.guild_id = guild_id
        self.prefix = prefix
        self.thumbnail_input = discord.ui.TextInput(
            label="Thumbnail (URL)",
            default=menu.get_value(guild_id, f"{prefix}_thumbnail", "") or "",
            max_length=400,
            required=False,
        )
        self.image_input = discord.ui.TextInput(
            label="Image (URL)",
            default=menu.get_value(guild_id, f"{prefix}_image", "") or "",
            max_length=400,
            required=False,
        )
        self.title_image_input = discord.ui.TextInput(
            label="Title Image (URL)",
            default=menu.get_value(guild_id, f"{prefix}_title_image", "") or "",
            max_length=400,
            required=False,
        )
        for field in (
            self.thumbnail_input,
            self.image_input,
            self.title_image_input,
        ):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.menu.set_values(
            self.guild_id,
            {
                f"{self.prefix}_thumbnail": self.thumbnail_input.value.strip(),
                f"{self.prefix}_image": self.image_input.value.strip(),
                f"{self.prefix}_title_image": self.title_image_input.value.strip(),
            },
        )
        await interaction.response.send_message(
            "Imagens da embed salvas.", ephemeral=True
        )


class RankingTopModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int, prefix: str):
        super().__init__(title="Configurar embed do top 10")
        self.menu = menu
        self.guild_id = guild_id
        self.prefix = prefix
        self.title_input = discord.ui.TextInput(
            label="Title",
            default=menu.get_value(guild_id, f"{prefix}_title", "") or "",
            max_length=256,
            required=False,
        )
        self.thumbnail_input = discord.ui.TextInput(
            label="Thumbnail (URL)",
            default=menu.get_value(guild_id, f"{prefix}_thumbnail", "") or "",
            max_length=400,
            required=False,
        )
        self.add_item(self.title_input)
        self.add_item(self.thumbnail_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.menu.set_values(
            self.guild_id,
            {
                f"{self.prefix}_title": self.title_input.value,
                f"{self.prefix}_thumbnail": self.thumbnail_input.value.strip(),
            },
        )
        await interaction.response.send_message(
            "Embed do ranking salva.", ephemeral=True
        )


class RankingIntroConfigView(HotReloadAwareView):
    def __init__(self, menu: "Menu", guild_id: int, prefix: str):
        super().__init__(timeout=300)
        self.menu = menu
        self.guild_id = guild_id
        self.prefix = prefix
        self.add_item(RankingIntroTextButton())
        self.add_item(RankingIntroImagesButton())


class RankingIntroTextButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Editar texto", style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RankingIntroConfigView = self.view
        await interaction.response.send_modal(
            RankingIntroTextModal(view.menu, view.guild_id, view.prefix)
        )


class RankingIntroImagesButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Editar imagens", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RankingIntroConfigView = self.view
        await interaction.response.send_modal(
            RankingIntroImagesModal(view.menu, view.guild_id, view.prefix)
        )


class RankingIntroButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Editar embed", style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        prefix = view.setting
        await interaction.response.send_message(
            "Escolha quais campos da embed deseja editar.",
            view=RankingIntroConfigView(view.menu, interaction.guild_id, prefix),
            ephemeral=True,
        )


class RankingTopButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Editar embed", style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        prefix = view.setting
        await interaction.response.send_modal(
            RankingTopModal(view.menu, interaction.guild_id, prefix)
        )


class CategorySelect(discord.ui.Select):
    def __init__(self, view: "MenuView"):
        options = [
            discord.SelectOption(
                label=details["label"],
                value=key,
                description=(
                    details.get("description")
                    or f"{len(details['items'])} opções · selecione para configurar"
                )[:100],
                default=key == view.category,
            )
            for key, details in SETTINGS.items()
        ]
        super().__init__(
            placeholder="Selecione uma área para configurar",
            min_values=1,
            max_values=1,
            options=options,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        view.category = self.values[0]
        view.setting = None
        view.rebuild()
        await interaction.response.edit_message(
            embeds=[], view=view.message_view(interaction.guild)
        )


class SettingSelect(discord.ui.Select):
    def __init__(self, view: "MenuView"):
        category = SETTINGS[view.category]
        options = [
            discord.SelectOption(
                label=label,
                value=key,
                description=(
                    BOOST_SETTING_OPTION_DESCRIPTIONS[key]
                    if view.category == "boost"
                    else "Escolha a punição aplicada a quem enviar mensagem no canal-armadilha."
                    if key == "trap_punishment"
                    else "Escolha a ação aplicada junto com a advertência."
                    if kind == "choice"
                    else "Ative ou desative este recurso."
                    if kind == "toggle"
                    else "Selecione uma ou mais opções para aplicar."
                    if kind == "roles"
                    else "Adicione pessoas que podem alterar o servidor sem intervenção do anti-raid."
                    if kind == "users"
                    else "Selecione o item que será usado por este módulo."
                    if kind in {"role", "channel", "category"}
                    else "Revise o status atual e abra o editor."
                    if kind in {
                        "rank_intro",
                        "rank_top",
                        "welcome_text",
                        "welcome_assets",
                        "quotes_style",
                        "fish_voices",
                        "ticket_config",
                        "ticket_name",
                        "trusted_bot_ids",
                        "users",
                    }
                    else "Informe o texto usado por este módulo."
                    if kind == "text"
                    else "Use h, d, min e s, por exemplo `2h 30min`."
                    if kind == "duration"
                    else "Defina o valor numérico desta configuração."
                    if kind == "number"
                    else f"Tipo: {kind}"
                ),
                default=key == view.setting,
            )
            for key, (label, kind) in category.get("items", {}).items()
        ]
        super().__init__(
            placeholder="Escolha uma configuração",
            min_values=1,
            max_values=1,
            options=options,
            row=2,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        view.setting = self.values[0]
        view.rebuild()
        await interaction.response.edit_message(
            embeds=[], view=view.message_view(interaction.guild)
        )


class RoleSettingSelect(discord.ui.RoleSelect):
    def __init__(self, view: "MenuView", multiple: bool):
        placeholder = (
            f"Escolha: {SETTINGS[view.category]['items'][view.setting][0]}"
            if view.category == "boost"
            else "Selecione cargo(s) deste servidor"
        )
        super().__init__(
            placeholder=placeholder,
            min_values=0,
            max_values=10 if multiple else 1,
        )
        self.multiple = multiple

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        if self.multiple:
            value = [role.id for role in self.values]
        else:
            value = self.values[0].id if self.values else None
        await view.menu.set_value(interaction.guild_id, view.setting, value)
        view.rebuild()
        await interaction.response.edit_message(
            embeds=[], view=view.message_view(interaction.guild)
        )


class AntiRaidTrustedUserSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="Adicionar pessoas autorizadas (máx. 25)",
            min_values=1,
            max_values=25,
            row=4,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        current = view.menu.get_value(
            interaction.guild_id, "anti_raid_trusted_users", []
        )
        current = current if isinstance(current, list) else []
        current_ids = list(dict.fromkeys(int(user_id) for user_id in current))
        new_ids = [user.id for user in self.values]
        trusted_ids = list(dict.fromkeys([*current_ids, *new_ids]))
        if len(trusted_ids) > 25:
            return await interaction.response.send_message(
                "A lista aceita até 25 pessoas. Remova alguém antes de adicionar outra.",
                ephemeral=True,
            )
        await interaction.response.defer()
        try:
            await view.menu.set_value(
                interaction.guild_id, "anti_raid_trusted_users", trusted_ids
            )
        except OSError as error:
            print(
                f"Não foi possível salvar a lista de pessoas autorizadas "
                f"do anti-raid: {error}",
                flush=True,
            )
            return await interaction.followup.send(
                "Não foi possível salvar a lista. Tente novamente.",
                ephemeral=True,
            )
        view.rebuild()
        await interaction.edit_original_response(
            embeds=[], view=view.message_view(interaction.guild)
        )


class AntiRaidTrustedUserRemoveSelect(discord.ui.Select):
    def __init__(self, view: "MenuView", trusted_ids: list[int]):
        guild = view.menu.bot.get_guild(view.guild_id)
        options = [
            discord.SelectOption(
                label=(
                    guild.get_member(user_id).display_name
                    if guild and guild.get_member(user_id)
                    else f"Usuário {user_id}"
                )[:100],
                value=str(user_id),
            )
            for user_id in trusted_ids[:25]
        ]
        super().__init__(
            placeholder="Remover pessoa(s) autorizada(s)",
            min_values=1,
            max_values=min(25, len(options)),
            options=options,
            row=3,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        removed_ids = {int(user_id) for user_id in self.values}
        trusted_ids = view.menu.get_value(
            interaction.guild_id, "anti_raid_trusted_users", []
        )
        trusted_ids = trusted_ids if isinstance(trusted_ids, list) else []
        await interaction.response.defer()
        try:
            await view.menu.set_value(
                interaction.guild_id,
                "anti_raid_trusted_users",
                [
                    int(user_id)
                    for user_id in trusted_ids
                    if int(user_id) not in removed_ids
                ],
            )
        except OSError as error:
            print(
                f"Não foi possível salvar a lista de pessoas autorizadas "
                f"do anti-raid: {error}",
                flush=True,
            )
            return await interaction.followup.send(
                "Não foi possível salvar a lista. Tente novamente.",
                ephemeral=True,
            )
        view.rebuild()
        await interaction.edit_original_response(
            embeds=[], view=view.message_view(interaction.guild)
        )


class ChoiceSettingSelect(discord.ui.Select):
    def __init__(self, view: "MenuView"):
        choices = SETTING_CHOICES.get(view.setting, WARN_PUNISHMENT_CHOICES)
        current_value = view.menu.get_value(
            view.guild_id,
            view.setting,
            (
                "mute"
                if view.setting.startswith("security_")
                or view.setting == "trap_punishment"
                else "none"
            ),
        )
        options = [
            discord.SelectOption(
                label=label,
                value=value,
                default=value == current_value,
            )
            for value, label in choices.items()
        ]
        super().__init__(
            placeholder="Escolha a punição",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        if (
            self.values[0] == "mute"
            and view.setting
            in {"security_spam_action", "security_flood_action"}
        ):
            duration_key = (
                "security_spam_mute_seconds"
                if view.setting == "security_spam_action"
                else "security_flood_mute_seconds"
            )
            if view.menu.get_value(interaction.guild_id, duration_key) is None:
                return await interaction.response.send_message(
                    "Configure a duração do mute antes de selecionar essa punição.",
                    ephemeral=True,
                )
        await view.menu.set_value(
            interaction.guild_id, view.setting, self.values[0]
        )
        view.rebuild()
        await interaction.response.edit_message(
            embeds=[], view=view.message_view(interaction.guild)
        )


class ChannelSettingSelect(discord.ui.ChannelSelect):
    def __init__(self, view: "MenuView"):
        placeholder = {
            "welcome": "Selecione o canal de boas-vindas",
            "insta": "Selecione o canal do Instagram fictício",
            "quotes": "Selecione o canal dos Quotes",
            "roblox": "Selecione o canal das skins Roblox",
            "ranking_call": "Selecione o canal do ranking de call",
            "ranking_messages": "Selecione o canal do ranking de mensagens",
            "logs": "Selecione o canal que receberá os registros",
            "levels": "Selecione o canal para enviar os níveis",
            "tickets": "Selecione um canal de texto",
            "security": "Selecione o canal de alertas de segurança",
            "tellonym": "Selecione um canal de publicação ou análise",
            "admin": "Selecione o canal da armadilha ou da equipe",
        }.get(view.category, "Selecione o canal deste módulo")
        super().__init__(
            placeholder=placeholder,
            min_values=0,
            max_values=1,
            channel_types=[discord.ChannelType.text],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        channel_id = self.values[0].id if self.values else None
        previous_channel_id = (
            view.menu.get_value(interaction.guild_id, "trap_channel")
            if view.setting == "trap_channel"
            else None
        )
        await view.menu.set_value(interaction.guild_id, view.setting, channel_id)
        notice_published = True
        if view.setting == "trap_channel":
            trap = interaction.client.get_cog("Armadilha")
            if trap is not None:
                notice_published = await trap.update_trap_notice(
                    interaction.guild,
                    channel_id,
                    previous_channel_id,
                )
            else:
                notice_published = False
        view.rebuild()
        await interaction.response.edit_message(
            embeds=[], view=view.message_view(interaction.guild)
        )
        if not notice_published:
            await interaction.followup.send(
                "A configuração foi salva, mas não consegui publicar o aviso "
                "da armadilha. Verifique as permissões do bot e os logs.",
                ephemeral=True,
            )


class ChannelCategorySettingSelect(discord.ui.ChannelSelect):
    def __init__(self, view: "MenuView"):
        placeholder = (
            "Selecione a categoria dos tickets"
            if view.setting == "tickets_category"
            else "Selecione a categoria das calls de família"
        )
        super().__init__(
            placeholder=placeholder,
            min_values=0,
            max_values=1,
            channel_types=[discord.ChannelType.category],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        category_id = self.values[0].id if self.values else None
        await view.menu.set_value(interaction.guild_id, view.setting, category_id)
        view.rebuild()
        await interaction.response.edit_message(
            embeds=[], view=view.message_view(interaction.guild)
        )


QUOTE_AVATAR_POSITIONS = {
    "left": "Esquerda",
    "right": "Direita",
    "top": "Em cima",
    "bottom": "Em baixo",
    "hidden": "Removido",
}
QUOTE_STYLE_SELECTS = {
    "font": {
        "default": "Padrão do bot",
        **{key: name for key, (name, _) in FONT_URLS.items()},
    },
    "avatar_position": QUOTE_AVATAR_POSITIONS,
    "background_mode": {"solid": "Cor sólida", "gradient": "Gradiente"},
    "avatar_grayscale": {"true": "Preto e branco", "false": "Colorido"},
}


class QuoteStyleSelect(discord.ui.Select):
    def __init__(self, setting: str, placeholder: str, options: dict[str, str], current: str):
        super().__init__(
            placeholder=placeholder,
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label=label,
                    value=value,
                    default=value == current,
                )
                for value, label in options.items()
            ],
        )
        self.setting = setting

    async def callback(self, interaction: discord.Interaction) -> None:
        view: QuoteStyleView = self.view
        value = self.values[0]
        if self.setting == "avatar_grayscale":
            value = value == "true"
        style = view.style()
        style[self.setting] = value
        await view.menu.set_value(interaction.guild_id, "quotes_style", style)
        refreshed_view = QuoteStyleView(view.menu, interaction.guild_id)
        await interaction.response.edit_message(
            embed=refreshed_view.embed(), view=refreshed_view
        )


class QuoteColorsModal(HotReloadAwareModal):
    def __init__(self, view: "QuoteStyleView"):
        super().__init__(title="Cores da imagem de Quotes")
        self.style_view = view
        self.menu = view.menu
        self.guild_id = view.guild_id
        self.background_input = discord.ui.TextInput(
            label="Cor de fundo (HEX)",
            placeholder="#000000",
            default=view.style()["background_color"],
            min_length=7,
            max_length=7,
        )
        self.gradient_input = discord.ui.TextInput(
            label="Segunda cor do gradiente (HEX)",
            placeholder="#252542",
            default=view.style()["gradient_color"],
            min_length=7,
            max_length=7,
        )
        self.text_input = discord.ui.TextInput(
            label="Cor do texto (HEX)",
            placeholder="#EEEEF1",
            default=view.style()["text_color"],
            min_length=7,
            max_length=7,
        )
        self.signature_input = discord.ui.TextInput(
            label="Cor da assinatura (HEX)",
            placeholder="#CDCDD3",
            default=view.style()["signature_color"],
            min_length=7,
            max_length=7,
        )
        for field in (
            self.background_input,
            self.gradient_input,
            self.text_input,
            self.signature_input,
        ):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        values = {
            "background_color": self.background_input.value.strip().upper(),
            "gradient_color": self.gradient_input.value.strip().upper(),
            "text_color": self.text_input.value.strip().upper(),
            "signature_color": self.signature_input.value.strip().upper(),
        }
        if any(
            re.fullmatch(r"#[0-9A-F]{6}", value) is None
            for value in values.values()
        ):
            return await interaction.response.send_message(
                "Use cores no formato hexadecimal #RRGGBB, por exemplo #12ABEF.",
                ephemeral=True,
            )
        style = self.style_view.style()
        style.update(values)
        await self.menu.set_value(self.guild_id, "quotes_style", style)
        await interaction.response.send_message(
            "Cores dos Quotes salvas.", ephemeral=True
        )


class QuoteColorsButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Editar cores",
            style=discord.ButtonStyle.primary,
            row=4,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(QuoteColorsModal(self.view))


class QuotePreviewButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Prévia efêmera",
            style=discord.ButtonStyle.success,
            row=4,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: QuoteStyleView = self.view
        user = view.menu.bot.user
        if user is None:
            return await interaction.response.send_message(
                "Não foi possível carregar o avatar do bot para a prévia.",
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            style = view.style()
            font_data = await fetch_quote_font(style["font"])
            avatar_data = await user.display_avatar.read()
            image_data = await asyncio.to_thread(
                build_quote_image,
                avatar_data,
                "Este texto é onde a sua fonte customizada aparece.",
                user.display_name,
                style,
                font_data,
            )
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            discord.HTTPException,
            OSError,
            ValueError,
        ) as error:
            print(
                f"Quotes: falha ao gerar prévia em {view.guild_id}: "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            return await interaction.followup.send(
                "Não foi possível gerar a prévia. Confira a fonte selecionada e tente novamente.",
                ephemeral=True,
            )
        await interaction.followup.send(
            file=discord.File(BytesIO(image_data), filename="hakari_quote_preview.png"),
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class QuoteStyleResetButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Restaurar padrão",
            style=discord.ButtonStyle.secondary,
            row=4,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: QuoteStyleView = self.view
        await view.menu.set_value(
            interaction.guild_id, "quotes_style", DEFAULT_QUOTE_STYLE.copy()
        )
        refreshed_view = QuoteStyleView(view.menu, interaction.guild_id)
        await interaction.response.edit_message(
            embed=refreshed_view.embed(), view=refreshed_view
        )


class QuoteStyleView(HotReloadAwareView):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(timeout=300)
        self.menu = menu
        self.guild_id = guild_id
        style = self.style()
        self.add_item(
            QuoteStyleSelect(
                "font",
                "Fonte (20 fontes online)",
                QUOTE_STYLE_SELECTS["font"],
                style["font"],
            )
        )
        self.add_item(
            QuoteStyleSelect(
                "avatar_position",
                "Posição da foto de perfil",
                QUOTE_STYLE_SELECTS["avatar_position"],
                style["avatar_position"],
            )
        )
        self.add_item(
            QuoteStyleSelect(
                "background_mode",
                "Fundo",
                QUOTE_STYLE_SELECTS["background_mode"],
                style["background_mode"],
            )
        )
        self.add_item(
            QuoteStyleSelect(
                "avatar_grayscale",
                "Aparência da foto de perfil",
                QUOTE_STYLE_SELECTS["avatar_grayscale"],
                str(style["avatar_grayscale"]).lower(),
            )
        )
        self.add_item(QuoteColorsButton())
        self.add_item(QuotePreviewButton())
        self.add_item(QuoteStyleResetButton())

    def style(self) -> dict:
        return quote_style_with_defaults(
            self.menu.get_value(
                self.guild_id, "quotes_style", DEFAULT_QUOTE_STYLE
            )
        )

    def embed(self) -> discord.Embed:
        style = self.style()
        font_label = QUOTE_STYLE_SELECTS["font"][style["font"]]
        avatar_label = QUOTE_AVATAR_POSITIONS[style["avatar_position"]]
        background = (
            f"Gradiente: {style['background_color']} → {style['gradient_color']}"
            if style["background_mode"] == "gradient"
            else style["background_color"]
        )
        embed = discord.Embed(
            title="Estilo das imagens de Quotes",
            description=(
                "As alterações são aplicadas automaticamente aos próximos Quotes. "
                "As 20 fontes customizadas são carregadas do Google Fonts quando usadas."
            ),
            color=discord.Color.blurple(),
        )
        embed.add_field(
            name="Fonte",
            value=font_label,
            inline=True,
        )
        embed.add_field(
            name="Foto de perfil",
            value=(
                f"{avatar_label} · "
                f"{'preto e branco' if style['avatar_grayscale'] else 'colorida'}"
            ),
            inline=True,
        )
        embed.add_field(name="Fundo", value=background, inline=True)
        embed.add_field(
            name="Texto / assinatura",
            value=f"{style['text_color']} / {style['signature_color']}",
            inline=True,
        )
        return embed


class QuoteStyleButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Estilizar imagem",
            style=discord.ButtonStyle.primary,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        style_view = QuoteStyleView(view.menu, interaction.guild_id)
        await interaction.response.send_message(
            embed=style_view.embed(),
            view=style_view,
            ephemeral=True,
        )


class FishVoiceSelect(discord.ui.Select):
    def __init__(self, view: "FishVoiceConfigView"):
        options = [
            discord.SelectOption(
                label=voice["label"][:100],
                value=voice["id"],
                default=voice["id"] == view.selected_voice_id,
            )
            for voice in view.voices[:25]
        ]
        super().__init__(
            placeholder="Selecione um personagem para a voz do bot",
            min_values=1,
            max_values=1,
            options=options,
        )
        self.config_view = view

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.config_view
        selected_voice_id = self.values[0]
        selected_voice = next(
            voice for voice in view.voices
            if voice["id"] == selected_voice_id
        )
        await view.menu.set_values(
            view.guild_id,
            {
                "ia_audio_voice_id": selected_voice_id,
                "ia_audio_voice_name": selected_voice["label"],
            },
        )
        was_enabled = bool(
            view.menu.get_value(view.guild_id, "module_ia_audio", False)
        )
        await interaction.response.edit_message(
            content=(
                f"Personagem selecionado: **{selected_voice.get('label') or 'Voz Fish Audio'}**."
                if not was_enabled
                else f"Personagem selecionado: **{selected_voice.get('label') or 'Voz Fish Audio'}**. "
                "Ela será usada nas próximas respostas."
            ),
            view=FishVoiceConfigView(
                view.menu,
                view.guild_id,
                view.voices,
                selected_voice_id,
            ),
        )


class ClearFishVoicesButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Limpar seleção",
            style=discord.ButtonStyle.secondary,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: FishVoiceConfigView = self.view
        await view.menu.set_values(
            view.guild_id,
            {
                "ia_audio_voice_id": None,
                "ia_audio_voice_name": None,
            },
        )
        was_enabled = bool(
            view.menu.get_value(view.guild_id, "module_ia_audio", False)
        )
        if was_enabled:
            await view.menu.set_value(view.guild_id, "module_ia_audio", False)
        status = "Seleção de personagens limpa."
        if was_enabled:
            status += " O sistema foi desativado."
        await interaction.response.edit_message(
            content=status,
            view=FishVoiceConfigView(
                view.menu,
                view.guild_id,
                view.voices,
                None,
            ),
        )


class FishVoiceConfigView(HotReloadAwareView):
    def __init__(
        self,
        menu: "Menu",
        guild_id: int,
        voices: list[dict],
        selected_voice_id: str | None,
    ):
        super().__init__(timeout=300)
        self.menu = menu
        self.guild_id = guild_id
        self.voices = voices
        self.selected_voice_id = selected_voice_id
        if self.voices:
            self.add_item(FishVoiceSelect(self))
        self.add_item(ClearFishVoicesButton())


class FishVoiceConfigButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Carregar personagens (Vozes)",
            style=discord.ButtonStyle.primary,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            voices = await view.menu.fetch_fish_audio_voices()
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            RuntimeError,
            ValueError,
        ) as error:
            print(
                f"Não foi possível carregar as vozes Fish Audio "
                f"(guild={interaction.guild_id}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            return await interaction.followup.send(
                "Não consegui carregar as vozes Fish Audio. Verifique se "
                "`FISH_API_KEY` está configurada no Render e tente novamente.",
                ephemeral=True,
            )

        if not voices:
            return await interaction.followup.send(
                "Nenhum dos personagens solicitados está disponível na biblioteca "
                "licenciada do Fish Audio. Verifique os logs do bot.",
                ephemeral=True,
            )

        selected_voice_id = view.menu.ai_audio_voice_id(interaction.guild_id)
        selected_voice = next(
            (
                voice
                for voice in voices
                if voice["id"] == selected_voice_id
            ),
            None,
        )
        if selected_voice is None:
            selected_voice = next(
                (voice for voice in voices if voice.get("default")),
                None,
            )
            if selected_voice is not None:
                selected_voice_id = selected_voice["id"]
                await view.menu.set_values(
                    interaction.guild_id,
                    {
                        "ia_audio_voice_id": selected_voice_id,
                        "ia_audio_voice_name": selected_voice["label"],
                    },
                )
            else:
                await view.menu.set_values(
                    interaction.guild_id,
                    {
                        "ia_audio_voice_id": None,
                        "ia_audio_voice_name": None,
                    },
                )
                if view.menu.get_value(
                    interaction.guild_id,
                    "module_ia_audio",
                    False,
                ):
                    await view.menu.set_value(
                        interaction.guild_id,
                        "module_ia_audio",
                        False,
                    )

        await interaction.followup.send(
            content=(
                (
                    "Use o menu abaixo para escolher o personagem. Hakari é selecionado por padrão "
                    "quando está disponível; todas as opções são vozes licenciadas."
                    if selected_voice is not None
                    else "A voz padrão Hakari não está disponível; escolha um "
                    "dos outros personagens listados através do menu abaixo. O sistema precisa de uma voz "
                    "selecionada para ser ativado."
                )
            ),
            view=FishVoiceConfigView(
                view.menu,
                interaction.guild_id,
                voices[:MAX_AI_AUDIO_VOICES],
                selected_voice_id,
            ),
            ephemeral=True,
        )


class NumberSettingButton(discord.ui.Button):
    def __init__(self, view: "MenuView", label: str):
        super().__init__(label=f"Definir: {label}", style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        label = SETTINGS[view.category]["items"][view.setting][0]
        await interaction.response.send_modal(
            NumberSettingModal(view.menu, interaction.guild_id, view.setting, label)
        )


class DurationSettingButton(discord.ui.Button):
    def __init__(self, label: str):
        super().__init__(
            label=f"Definir: {label}"[:80],
            style=discord.ButtonStyle.primary,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        label = SETTINGS[view.category]["items"][view.setting][0]
        await interaction.response.send_modal(
            DurationSettingModal(
                view.menu,
                interaction.guild_id,
                view.setting,
                label,
            )
        )


class TextSettingButton(discord.ui.Button):
    def __init__(self, view: "MenuView", label: str):
        super().__init__(label=f"Definir: {label}"[:80], style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        label = SETTINGS[view.category]["items"][view.setting][0]
        await interaction.response.send_modal(
            TextSettingModal(view.menu, interaction.guild_id, view.setting, label)
        )


class TicketPanelEmbedButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Editar embed atual",
            style=discord.ButtonStyle.primary,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        try:
            modal = TicketPanelEmbedModal(view.menu, interaction.guild_id)
        except ValueError as error:
            return await interaction.response.send_message(
                f"A configuração atual do painel é inválida: {error}",
                ephemeral=True,
            )
        await send_ticket_config_modal(interaction, modal)


class TicketOpenEmbedButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Editar embed do ticket",
            style=discord.ButtonStyle.primary,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        try:
            modal = TicketOpenEmbedModal(view.menu, interaction.guild_id)
        except ValueError as error:
            return await interaction.response.send_message(
                f"A configuração atual do ticket é inválida: {error}",
                ephemeral=True,
            )
        await send_ticket_config_modal(interaction, modal)


class TicketPanelButtonsButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Editar botões",
            style=discord.ButtonStyle.secondary,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        await interaction.response.send_message(
            "Escolha o que deseja alterar no painel. Ao adicionar um Select Menu, "
            "informe uma opção por linha no formato `Nome | descrição`; a primeira "
            "opção é obrigatória e as demais são opcionais.",
            view=TicketPanelActionsView(view.menu, interaction.guild_id),
            ephemeral=True,
        )


class TicketChannelNameButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Editar modelo do nome",
            style=discord.ButtonStyle.primary,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        await interaction.response.send_modal(
            TicketChannelNameModal(view.menu, interaction.guild_id)
        )


class TrustedBotIdsButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Confirmar IDs confiáveis",
            style=discord.ButtonStyle.primary,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        await interaction.response.send_modal(
            TrustedBotIdsModal(view.menu, interaction.guild_id)
        )


class WelcomeTextButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Editar textos", style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        await interaction.response.send_modal(
            WelcomeTextModal(view.menu, interaction.guild_id)
        )


class WelcomeAssetsButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Enviar imagens", style=discord.ButtonStyle.primary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        await interaction.response.send_modal(
            WelcomeAssetsModal(view.menu, interaction.guild_id)
        )


class ToggleSettingButton(discord.ui.Button):
    def __init__(self, view: "MenuView", enabled: bool):
        label = "Desativar" if enabled else "Ativar"
        super().__init__(label=label, style=discord.ButtonStyle.success if not enabled else discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        current = bool(view.menu.get_value(interaction.guild_id, view.setting, False))
        if (
            view.setting == "module_ia_audio"
            and not current
            and not view.menu.ai_audio_voice_id(interaction.guild_id)
        ):
            return await interaction.response.send_message(
                "Escolha um personagem em `IA em áudio` antes de ativar "
                "o sistema.",
                ephemeral=True,
            )
        if not current and view.setting in {
            "security_anti_spam",
            "security_anti_flood",
        }:
            action_key = (
                "security_spam_action"
                if view.setting == "security_anti_spam"
                else "security_flood_action"
            )
            duration_key = (
                "security_spam_mute_seconds"
                if view.setting == "security_anti_spam"
                else "security_flood_mute_seconds"
            )
            if (
                view.menu.get_value(interaction.guild_id, action_key, "mute")
                == "mute"
                and view.menu.get_value(interaction.guild_id, duration_key) is None
            ):
                return await interaction.response.send_message(
                    "Configure a duração do mute antes de ativar esse filtro.",
                    ephemeral=True,
                )
        await view.menu.set_value(interaction.guild_id, view.setting, not current)
        view.rebuild()
        await interaction.response.edit_message(
            embeds=[], view=view.message_view(interaction.guild)
        )


class AccessButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Gerenciar acessos", style=discord.ButtonStyle.secondary, row=4)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: MenuView = self.view
        if not view.menu.can_manage_access(interaction.user.id, interaction.guild):
            return await interaction.response.send_message(
                "Somente o dono do servidor ou o desenvolvedor pode gerenciar acessos.",
                ephemeral=True,
            )
        await interaction.response.edit_message(
            embeds=[],
            view=components_v2(
                view.menu.access_embed(interaction.guild),
                view=AccessView(view.menu, interaction.guild_id),
                hero_url=view.menu.banner_url(),
            ),
        )


class BackButton(discord.ui.Button):
    def __init__(self, menu: "Menu"):
        super().__init__(label="Voltar ao painel", style=discord.ButtonStyle.secondary, row=4)
        self.menu = menu

    async def callback(self, interaction: discord.Interaction) -> None:
        if isinstance(self.view, DeveloperToolsView):
            self.view.stop_monitoring()
        view = MenuView(self.menu, interaction.guild_id, interaction.user.id)
        await interaction.response.edit_message(
            embeds=[], view=view.message_view(interaction.guild)
        )


class RestrictedAreaButton(discord.ui.Button):
    def __init__(self, menu: "Menu"):
        super().__init__(label="Área Restrita", style=discord.ButtonStyle.danger, row=4)
        self.menu = menu

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                "A Área Restrita é exclusiva do desenvolvedor.", ephemeral=True
            )
        view = DeveloperToolsView(self.menu, interaction.guild_id)
        await interaction.response.edit_message(
            embeds=[],
            view=components_v2(
                view.embed(),
                view=view,
                hero_url=self.menu.banner_url(),
            ),
        )
        view.start_monitoring(interaction.message)


class AdministratorMenuButton(discord.ui.Button):
    def __init__(self, menu: "Menu"):
        super().__init__(label="Menu administrador", style=discord.ButtonStyle.primary, row=4)
        self.menu = menu

    async def callback(self, interaction: discord.Interaction) -> None:
        if not has_native_administrator(interaction):
            return await interaction.response.send_message(
                MENU_ADMIN_ACCESS_DENIED,
                ephemeral=True,
            )
        view = AdministratorToolsView(self.menu, interaction.guild_id)
        await interaction.response.edit_message(
            embeds=[],
            view=components_v2(view.embed(), view=view),
        )


class DeveloperPersonalRoleButton(discord.ui.Button):
    def __init__(self, menu: "Menu"):
        super().__init__(
            label="Associar cargo pessoal",
            style=discord.ButtonStyle.success,
            row=4,
        )
        self.menu = menu

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                "A Área Restrita é exclusiva do desenvolvedor.", ephemeral=True
            )

        from .admin import Admin, BoostAssignmentDetailsView

        admin = self.menu.bot.get_cog("Admin")
        if not isinstance(admin, Admin):
            return await interaction.response.send_message(
                "O painel de administração não está disponível.", ephemeral=True
            )
        await interaction.response.send_message(
            "Selecione o cargo pessoal e a pessoa que será sua dona.",
            view=BoostAssignmentDetailsView(admin, "personal"),
            ephemeral=True,
        )


DEVELOPER_ACTION_BUTTONS = (
    ("deploy_latest", "Atualizar código e reiniciar", 1, discord.ButtonStyle.primary),
    ("hot_reload", "Recarregar cogs", 1, discord.ButtonStyle.secondary),
    ("sync", "Sincronizar comandos", 1, discord.ButtonStyle.secondary),
    ("unsync", "Remover comando global", 1, discord.ButtonStyle.secondary),
    ("shutdown", "Desligar bot", 1, discord.ButtonStyle.danger),
    ("reset", "Resetar configurações", 2, discord.ButtonStyle.danger),
    ("leave_server", "Sair de um servidor", 2, discord.ButtonStyle.danger),
    ("status_online", "Status: online", 2, discord.ButtonStyle.secondary),
    ("status_idle", "Status: ausente", 2, discord.ButtonStyle.secondary),
    ("status_dnd", "Status: não perturbe", 2, discord.ButtonStyle.secondary),
    ("status_invisible", "Status: invisível", 3, discord.ButtonStyle.secondary),
)


class DeveloperSectionSelect(discord.ui.Select):
    def __init__(self, selected: str):
        super().__init__(
            placeholder="Escolha uma seção do menu de desenvolvedor",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label="Monitoramento do bot",
                    value="monitoring",
                    default=selected == "monitoring",
                ),
                discord.SelectOption(
                    label="Cogs e comandos",
                    value="cogs",
                    default=selected == "cogs",
                ),
                discord.SelectOption(
                    label="Ações",
                    value="actions",
                    default=selected == "actions",
                ),
            ],
            row=0,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                MENU_DEVELOPER_ACCESS_DENIED, ephemeral=True
            )
        view: DeveloperToolsView = self.view
        async with view.update_lock:
            view.section = self.values[0]
            view.rebuild()
            await interaction.response.edit_message(
                embeds=[],
                view=components_v2(
                    view.embed(),
                    view=view,
                    hero_url=view.menu.banner_url(),
                ),
            )


class DeveloperActionButton(discord.ui.Button):
    def __init__(
        self,
        action: str,
        label: str,
        row: int,
        style: discord.ButtonStyle,
    ):
        super().__init__(label=label, style=style, row=row)
        self.action = action

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                MENU_DEVELOPER_ACCESS_DENIED, ephemeral=True
            )
        view: DeveloperToolsView = self.view
        if self.action == "leave_server":
            return await interaction.response.send_modal(
                DeveloperLeaveServerModal(view.menu, view.guild_id)
            )
        if self.action == "unsync":
            return await interaction.response.send_modal(
                DeveloperUnsyncModal(view.menu, view.guild_id)
            )

        await interaction.response.edit_message(
            embeds=[],
            view=components_v2(
                developer_action_confirmation_embed(
                    self.action,
                ),
                view=ConfirmDeveloperActionView(
                    view.menu,
                    view.guild_id,
                    self.action,
                    "",
                ),
                hero_url=view.menu.banner_url(),
            ),
        )


class DeveloperLeaveServerModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Sair de um servidor")
        self.menu = menu
        self.guild_id = guild_id
        self.server_input = discord.ui.TextInput(
            label="Nome exato ou ID do servidor",
            placeholder="Servidor da comunidade ou 123456789012345678",
            max_length=100,
            required=True,
        )
        self.add_item(self.server_input)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != DEVELOPER_ID:
            await interaction.response.send_message(
                MENU_DEVELOPER_ACCESS_DENIED, ephemeral=True
            )
            return False
        return True

    async def on_submit(self, interaction: discord.Interaction) -> None:
        value = self.server_input.value.strip()
        if value.isdecimal():
            guild = self.menu.bot.get_guild(int(value))
            matches = [guild] if guild is not None else []
        else:
            matches = [
                guild
                for guild in self.menu.bot.guilds
                if guild.name.casefold() == value.casefold()
            ]
        if not matches:
            return await interaction.response.send_message(
                "Não encontrei um servidor conectado com esse nome ou ID.",
                ephemeral=True,
            )
        if len(matches) > 1:
            return await interaction.response.send_message(
                "Há mais de um servidor com esse nome. Envie o ID para identificar "
                "o servidor correto.",
                ephemeral=True,
            )
        guild = matches[0]
        await interaction.response.send_message(
            view=components_v2(
                developer_leave_confirmation_embed(guild),
                view=ConfirmDeveloperActionView(
                    self.menu,
                    self.guild_id,
                    "leave_server",
                    "",
                    guild.id,
                ),
                hero_url=self.menu.banner_url(),
            ),
            ephemeral=True,
        )


class DeveloperUnsyncModal(HotReloadAwareModal):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(title="Remover comando global")
        self.menu = menu
        self.guild_id = guild_id
        self.command_input = discord.ui.TextInput(
            label="Nome do comando (sem /)",
            placeholder="menu_sync",
            max_length=100,
            required=True,
        )
        self.add_item(self.command_input)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != DEVELOPER_ID:
            await interaction.response.send_message(
                MENU_DEVELOPER_ACCESS_DENIED, ephemeral=True
            )
            return False
        return True

    async def on_submit(self, interaction: discord.Interaction) -> None:
        command_name = self.command_input.value.strip().removeprefix("/")
        if not command_name or self.menu.bot.tree.get_command(command_name) is None:
            return await interaction.response.send_message(
                "Esse comando não está registrado. Informe o nome de um comando "
                "global carregado, sem a barra inicial.",
                ephemeral=True,
            )
        await interaction.response.send_message(
            view=components_v2(
                developer_action_confirmation_embed(
                    "unsync",
                    command_name=command_name,
                ),
                view=ConfirmDeveloperActionView(
                    self.menu,
                    self.guild_id,
                    "unsync",
                    command_name,
                ),
                hero_url=self.menu.banner_url(),
            ),
            ephemeral=True,
        )


def developer_action_confirmation_embed(
    action: str,
    *,
    command_name: str = "",
) -> discord.Embed:
    labels = {
        "hot_reload": "recarregar as cogs carregadas sem buscar commits",
        "deploy_latest": "atualizar pelo commit mais recente e reiniciar no Render",
        "shutdown": "desligar o bot",
        "unsync": f"remover globalmente o comando `/{command_name}`",
        "reset": "apagar as configurações de todos os servidores",
        "sync": "sincronizar novamente todos os comandos globais",
        **{
            action: f"alterar o status do bot para {label}"
            for action, (label, _) in DEVELOPER_PRESENCE_STATUSES.items()
        },
    }
    return discord.Embed(
        title="Confirmar ação do desenvolvedor",
        description=(
            f"Você está prestes a **{labels[action]}**.\n\n"
            "Confirme somente se tiver certeza."
        ),
        color=discord.Color.red(),
    )


def developer_leave_confirmation_embed(guild: discord.Guild) -> discord.Embed:
    return discord.Embed(
        title="Confirmar saída do servidor",
        description=(
            f"O bot sairá de **{guild.name}** (`{guild.id}`) e as configurações "
            "do `/menu`, permissões de acesso e imagens de boas-vindas desse "
            "servidor serão apagadas.\n\nEsta ação não pode ser desfeita."
        ),
        color=discord.Color.red(),
    )


class DeveloperRefreshButton(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Atualizar agora",
            style=discord.ButtonStyle.secondary,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                MENU_DEVELOPER_ACCESS_DENIED, ephemeral=True
            )
        view: DeveloperToolsView = self.view
        await interaction.response.defer()
        if view.section == "monitoring":
            await view.menu.load_runtime_commit_title(retry=True)
        async with view.update_lock:
            await interaction.edit_original_response(
                view=components_v2(
                    view.embed(),
                    view=view,
                    hero_url=view.menu.banner_url(),
                )
            )


class DeveloperToolsView(ComponentsV2View):
    def __init__(
        self,
        menu: "Menu",
        guild_id: int,
        section: str = "monitoring",
    ):
        super().__init__(timeout=300)
        self.menu = menu
        self.guild_id = guild_id
        self.section = section
        self.message: discord.Message | None = None
        self.monitor_task: asyncio.Task | None = None
        self.update_lock = asyncio.Lock()
        self.rebuild()

    def rebuild(self) -> None:
        self.clear_items()
        self.add_item(DeveloperSectionSelect(self.section))
        if self.section == "actions":
            for action, label, row, style in DEVELOPER_ACTION_BUTTONS:
                self.add_item(DeveloperActionButton(action, label, row, style))
            self.add_item(DeveloperPersonalRoleButton(self.menu))
        else:
            self.add_item(DeveloperRefreshButton())
        self.add_item(BackButton(self.menu))

    def embed(self) -> discord.Embed:
        if self.section == "cogs":
            return self.menu.developer_components_embed()
        if self.section == "actions":
            return self.menu.developer_actions_embed()
        return self.menu.developer_monitoring_embed()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != DEVELOPER_ID:
            await interaction.response.send_message(
                MENU_DEVELOPER_ACCESS_DENIED, ephemeral=True
            )
            return False
        return True

    def start_monitoring(self, message: discord.Message | None) -> None:
        self.message = message
        if message is None or message.flags.ephemeral:
            return
        if self.monitor_task is None or self.monitor_task.done():
            self.monitor_task = asyncio.create_task(self.monitor_updates())

    async def monitor_updates(self) -> None:
        await self.menu.load_runtime_commit_title()
        while not self.is_finished():
            await asyncio.sleep(10)
            if self.section != "monitoring" or self.message is None:
                continue
            async with self.update_lock:
                if self.section != "monitoring" or self.message is None:
                    continue
                try:
                    await self.message.edit(
                        view=components_v2(
                            self.embed(),
                            view=self,
                            hero_url=self.menu.banner_url(),
                        )
                    )
                except discord.NotFound:
                    return
                except discord.HTTPException as error:
                    print(
                        f"Não foi possível atualizar o monitor do desenvolvedor: {error}",
                        flush=True,
                    )
                    return

    def stop_monitoring(self) -> None:
        if self.monitor_task is not None and not self.monitor_task.done():
            self.monitor_task.cancel()
        self.monitor_task = None

    async def on_timeout(self) -> None:
        self.stop_monitoring()


class ConfirmDeveloperActionButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Confirmar", style=discord.ButtonStyle.danger, row=0)

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                "A Área Restrita é exclusiva do desenvolvedor.", ephemeral=True
            )
        view: ConfirmDeveloperActionView = self.view
        if view.completed or view.executing:
            return await interaction.response.send_message(
                "Esta ação já foi confirmada ou está em andamento.",
                ephemeral=True,
            )
        view.executing = True
        await interaction.response.defer()
        try:
            result = await view.menu.execute_restricted_action(
                interaction.user.id,
                view.action,
                view.command_name,
                view.target_guild_id,
            )
        except Exception as error:
            view.executing = False
            return await interaction.followup.send(
                f"A ação falhou: {type(error).__name__}: {error}", ephemeral=True
            )
        view.executing = False
        view.completed = True
        for item in view.children:
            item.disabled = True
        try:
            await interaction.edit_original_response(view=view)
        except discord.NotFound:
            pass
        except discord.HTTPException as error:
            result += f"\nA ação foi executada, mas não consegui desativar os botões: {error}"
        await interaction.followup.send(result, ephemeral=True)
        if view.action == "shutdown":
            await view.menu.bot.close()


class CancelDeveloperActionButton(discord.ui.Button):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(label="Cancelar", style=discord.ButtonStyle.secondary, row=0)
        self.menu = menu
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                "A Área Restrita é exclusiva do desenvolvedor.", ephemeral=True
            )
        view = DeveloperToolsView(
            self.menu,
            self.guild_id,
            section="actions",
        )
        await interaction.response.edit_message(
            embeds=[],
            view=components_v2(
                view.embed(),
                view=view,
                hero_url=self.menu.banner_url(),
            ),
        )
        view.start_monitoring(interaction.message)


class ConfirmDeveloperActionView(ComponentsV2View):
    def __init__(
        self,
        menu: "Menu",
        guild_id: int,
        action: str,
        command_name: str,
        target_guild_id: int | None = None,
    ):
        super().__init__(timeout=60)
        self.menu = menu
        self.action = action
        self.command_name = command_name
        self.target_guild_id = target_guild_id
        self.completed = False
        self.executing = False
        self.add_item(ConfirmDeveloperActionButton())
        self.add_item(CancelDeveloperActionButton(menu, guild_id))


class AccessModeSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(
            placeholder="Escolha a ação para os usuários selecionados",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(label="Conceder acesso", value="grant"),
                discord.SelectOption(label="Remover acesso", value="revoke"),
            ],
            row=0,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()


class AccessUserSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="Selecione usuários deste servidor",
            min_values=1,
            max_values=10,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: AccessView = self.view
        if not view.menu.can_manage_access(interaction.user.id, interaction.guild):
            return await interaction.response.send_message(
                "Somente o dono do servidor ou o desenvolvedor pode gerenciar acessos.",
                ephemeral=True,
            )
        mode = view.mode_select.values[0] if view.mode_select.values else None
        if mode is None:
            return await interaction.response.send_message(
                "Escolha primeiro conceder ou remover acesso.", ephemeral=True
            )
        current = set(view.menu.access_for(interaction.guild_id))
        for user in self.values:
            if mode == "grant":
                current.add(user.id)
            else:
                current.discard(user.id)
                
        await view.menu.set_access(interaction.guild_id, current)
        await interaction.response.edit_message(
            embeds=[],
            view=components_v2(
                view.menu.access_embed(interaction.guild),
                view=view,
                hero_url=view.menu.banner_url(),
            )
        )


class AccessView(ComponentsV2View):
    def __init__(self, menu: "Menu", guild_id: int):
        super().__init__(timeout=300)
        self.menu = menu
        self.mode_select = AccessModeSelect()
        self.add_item(self.mode_select)
        self.add_item(AccessUserSelect())
        self.add_item(BackButton(menu))


class MenuView(ComponentsV2View):
    def __init__(self, menu: "Menu", guild_id: int, user_id: int | None = None):
        super().__init__(timeout=300)
        self.menu = menu
        self.guild_id = guild_id
        self.user_id = user_id
        self.category = None
        self.setting = None
        self.rebuild()

    def embed(self, guild: discord.Guild) -> discord.Embed:
        embed = self.menu.overview_embed(guild)
        if not self.category:
            return embed
        category = SETTINGS[self.category]
        embed.add_field(
            name=f"🧭 Área selecionada · {category['label']}",
            value=category.get(
                "description",
                "Escolha uma configuração abaixo para consultar ou editar.",
            ),
            inline=False,
        )
        if not self.setting:
            return embed
        label, kind = SETTINGS[self.category]["items"][self.setting]
        description = (
            BOOST_SETTING_DESCRIPTIONS.get(self.setting)
            if self.category == "boost"
            else None
        )
        setting_defaults = {
            "warn_additional_punishment": "none",
            "warn_timeout_minutes": 10,
            "trap_punishment": "mute",
            "trap_timeout_minutes": 60,
            "tickets_channel_name": DEFAULT_TICKET_CHANNEL_NAME,
            "security_spam_threshold": 5,
            "security_spam_window": 5,
            "security_spam_action": "mute",
            "security_flood_threshold": 3,
            "security_flood_window": 5,
            "security_flood_message_length": 1000,
            "security_flood_action": "mute",
            "cl_allowed_roles": [],
            "cl_denied_roles": [],
        }
        value = self.menu.get_value(
            guild.id,
            self.setting,
            setting_defaults.get(self.setting),
        )
        if kind == "rank_intro":
            prefix = self.setting
            configured = any(
                self.menu.get_value(guild.id, f"{prefix}_{suffix}")
                for suffix in (
                    "title",
                    "description",
                    "footer",
                    "thumbnail",
                    "image",
                    "title_image",
                )
            )
            display = "Embed configurada" if configured else "Embed não configurada"
        elif kind == "rank_top":
            prefix = self.setting
            configured = any(
                self.menu.get_value(guild.id, f"{prefix}_{suffix}")
                for suffix in ("title", "thumbnail")
            )
            display = "Embed configurada" if configured else "Embed não configurada"
        elif kind == "welcome_text":
            configured = bool(
                self.menu.get_value(guild.id, "welcome_embed_title")
                or self.menu.get_value(guild.id, "welcome_embed_description")
            )
            display = "Textos configurados" if configured else "Textos não configurados"
        elif kind == "welcome_assets":
            thumbnail = self.menu.get_value(guild.id, "welcome_thumbnail_filename")
            image = self.menu.get_value(guild.id, "welcome_image_filename")
            author_icon = self.menu.get_value(guild.id, "welcome_author_icon_filename")
            display = (
                f"Thumbnail: {thumbnail or 'não enviada'}\n"
                f"Imagem: {image or 'não enviada'}\n"
                f"Ícone do título: {author_icon or 'não enviado'}"
            )
        elif kind == "fish_voices":
            display = (
                self.menu.get_value(guild.id, "ia_audio_voice_name")
                or "Nenhum personagem selecionado"
            )
        elif kind == "quotes_style":
            style = quote_style_with_defaults(
                self.menu.get_value(
                    guild.id, "quotes_style", DEFAULT_QUOTE_STYLE
                )
            )
            display = (
                f"Fonte: {QUOTE_STYLE_SELECTS['font'][style['font']]}\n"
                f"Foto de perfil: "
                f"{QUOTE_AVATAR_POSITIONS[style['avatar_position']]}\n"
                f"Fundo: {style['background_mode']}"
            )
        elif kind == "ticket_config":
            try:
                ticket_config = validate_ticket_config(
                    value or ticket_config_defaults()
                )
                display = (
                    f"Botões no painel: {len(ticket_config['panel']['buttons'])}\n"
                    f"Select Menus: {len(ticket_config['panel']['select_menus'])}\n"
                    f"Título do painel: {ticket_config['panel']['title']}\n"
                    f"Título da embed do ticket: {ticket_config['ticket']['title']}\n"
                    f"Campos do formulário de abertura: "
                    f"{len(ticket_config['form_fields'])}"
                )
            except ValueError:
                display = "Configuração inválida; abra o editor para corrigir."
        elif kind == "trusted_bot_ids":
            trusted_ids = value if isinstance(value, list) else []
            listed_ids = ", ".join(str(bot_id) for bot_id in trusted_ids)
            display = (
                f"{len(trusted_ids)} ID(s) confirmado(s): "
                + (listed_ids[:700] or "nenhum")
            )
        elif kind == "users":
            trusted_ids = value if isinstance(value, list) else []
            display = (
                ", ".join(f"<@{int(user_id)}>" for user_id in trusted_ids)
                or "Nenhuma pessoa autorizada"
            )
        elif kind == "ticket_name":
            display = str(value or DEFAULT_TICKET_CHANNEL_NAME)
        elif kind == "duration":
            if value is None:
                display = "Duração não configurada"
            else:
                try:
                    display = format_duration(int(value))
                except (TypeError, ValueError):
                    display = "Duração inválida; abra o editor para corrigir."
        elif value is None:
            display = "Desconfigurado"
        elif kind == "role":
            role = guild.get_role(int(value))
            display = role.mention if role else "Cargo removido do servidor"
        elif kind == "roles":
            mentions = [
                role.mention
                for role_id in value
                if (role := guild.get_role(int(role_id))) is not None
            ]
            display = ", ".join(mentions) if mentions else "Nenhum cargo configurado"
        elif kind == "channel":
            channel = guild.get_channel(int(value)) if value else None
            display = channel.mention if channel else "Canal não configurado"
        elif kind == "category":
            category = guild.get_channel(int(value)) if value else None
            display = category.name if category else "Categoria não configurada"
        elif kind == "toggle":
            display = "Ativado" if value else "Desativado"
        elif kind == "choice":
            choices = SETTING_CHOICES.get(
                self.setting,
                WARN_PUNISHMENT_CHOICES,
            )
            display = choices.get(str(value), "Não configurada")
        else:
            display = str(value)
        setting_text = f"**Valor atual:** {display}"
        if description:
            setting_text += f"\n\n{description}"
        embed.add_field(
            name=f"🛠️ Configuração · {label}",
            value=setting_text,
            inline=False,
        )
        embed.set_footer(text="Use o seletor para trocar a opção; as alterações são salvas automaticamente.")
        return embed

    def message_view(self, guild: discord.Guild) -> ComponentsV2View:
        return components_v2(
            self.embed(guild),
            view=self,
        )

    def rebuild(self) -> None:
        self.clear_items()
        self.add_item(
            discord.ui.Button(
                label="Abrir site",
                url=MENU_WEBSITE_URL,
                row=0,
            )
        )
        self.add_item(CategorySelect(self))
        if self.category and SETTINGS[self.category].get("items"):
            self.add_item(SettingSelect(self))
        if self.setting:
            kind = SETTINGS[self.category]["items"][self.setting][1]
            if kind == "role":
                self.add_item(RoleSettingSelect(self, multiple=False))
            elif kind == "roles":
                self.add_item(RoleSettingSelect(self, multiple=True))
            elif kind == "choice":
                self.add_item(ChoiceSettingSelect(self))
            elif kind == "channel":
                self.add_item(ChannelSettingSelect(self))
            elif kind == "category":
                self.add_item(ChannelCategorySettingSelect(self))
            elif kind == "quotes_style":
                self.add_item(QuoteStyleButton())
            elif kind == "number":
                label = SETTINGS[self.category]["items"][self.setting][0]
                self.add_item(NumberSettingButton(self, label))
            elif kind == "text":
                label = SETTINGS[self.category]["items"][self.setting][0]
                self.add_item(TextSettingButton(self, label))
            elif kind == "ticket_config":
                self.add_item(TicketPanelEmbedButton())
                self.add_item(TicketOpenEmbedButton())
                self.add_item(TicketPanelButtonsButton())
            elif kind == "ticket_name":
                self.add_item(TicketChannelNameButton())
            elif kind == "trusted_bot_ids":
                self.add_item(TrustedBotIdsButton())
            elif kind == "users":
                trusted_ids = self.menu.get_value(
                    self.guild_id, "anti_raid_trusted_users", []
                )
                trusted_ids = (
                    list(dict.fromkeys(int(user_id) for user_id in trusted_ids))
                    if isinstance(trusted_ids, list)
                    else []
                )
                if trusted_ids:
                    self.add_item(
                        AntiRaidTrustedUserRemoveSelect(self, trusted_ids)
                    )
                self.add_item(AntiRaidTrustedUserSelect())
            elif kind == "duration":
                label = SETTINGS[self.category]["items"][self.setting][0]
                self.add_item(DurationSettingButton(label))
            elif kind == "welcome_text":
                self.add_item(WelcomeTextButton())
            elif kind == "welcome_assets":
                self.add_item(WelcomeAssetsButton())
            elif kind == "rank_intro":
                self.add_item(RankingIntroButton())
            elif kind == "rank_top":
                self.add_item(RankingTopButton())
            elif kind == "toggle":
                enabled = self.menu.get_value(self.guild_id, self.setting, False)
                self.add_item(ToggleSettingButton(self, bool(enabled)))
            elif kind == "fish_voices":
                self.add_item(FishVoiceConfigButton())
        self.add_item(AccessButton())
        if self.user_id == DEVELOPER_ID:
            self.add_item(RestrictedAreaButton(self.menu))
        guild = self.menu.bot.get_guild(self.guild_id)
        member = guild.get_member(self.user_id) if guild and self.user_id else None
        if member is not None and member.guild_permissions.administrator:
            self.add_item(AdministratorMenuButton(self.menu))


def has_native_administrator(interaction: discord.Interaction) -> bool:
    return (
        isinstance(interaction.user, discord.Member)
        and interaction.user.guild_permissions.administrator
    )


ADMINISTRATOR_ACTIONS = {
    "ban": "Banir uma pessoa",
    "ban_mass": "Banir várias pessoas (máx. 25)",
    "mute": "Silenciar uma pessoa",
    "mute_mass": "Silenciar várias pessoas (máx. 25)",
    "role_create": "Criar um cargo",
    "role_edit": "Editar um cargo",
    "role_delete": "Excluir um cargo",
    "automod_create": "Criar regra AutoMod (palavras-chave)",
    "automod_edit": "Editar regra AutoMod (palavras-chave)",
    "automod_delete": "Excluir regra AutoMod",
}


class AdministratorActionSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(
            placeholder="Escolha uma ação administrativa",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(label=label, value=action)
                for action, label in ADMINISTRATOR_ACTIONS.items()
            ],
            row=0,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: AdministratorToolsView = self.view
        view.action = self.values[0]
        view.selected_member_ids = []
        view.selected_role_id = None
        view.selected_automod_rule_id = None
        if view.action in {"automod_edit", "automod_delete"}:
            guild = interaction.guild
            if guild is None:
                return await interaction.response.send_message(
                    "Este painel só funciona dentro de um servidor.",
                    ephemeral=True,
                )
            try:
                view.set_automod_rules(await guild.fetch_automod_rules())
            except discord.Forbidden:
                return await interaction.response.send_message(
                    "O bot não tem permissão para consultar as regras do AutoMod.",
                    ephemeral=True,
                )
            except discord.HTTPException as error:
                return await interaction.response.send_message(
                    f"Não foi possível consultar o AutoMod: {error}",
                    ephemeral=True,
                )
        await interaction.response.edit_message(
            embeds=[],
            view=components_v2(view.embed(), view=view),
        )


class AdministratorMemberSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(
            placeholder="Selecione até 25 membros para banir/silenciar",
            min_values=1,
            max_values=25,
            row=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: AdministratorToolsView = self.view
        view.selected_member_ids = [member.id for member in self.values]
        await interaction.response.defer()


class AdministratorRoleSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(
            placeholder="Selecione um cargo para editar ou excluir",
            min_values=1,
            max_values=1,
            row=2,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: AdministratorToolsView = self.view
        view.selected_role_id = self.values[0].id
        await interaction.response.defer()


class AdministratorAutoModSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(
            placeholder="Atualize a lista escolhendo uma ação AutoMod",
            min_values=1,
            max_values=1,
            options=[discord.SelectOption(label="Nenhuma regra carregada", value="_none")],
            disabled=True,
            row=3,
        )

    def set_rules(self, rules: list[discord.AutoModRule]) -> None:
        self.options = [
            discord.SelectOption(
                label=rule.name[:100] or "Regra sem nome",
                value=str(rule.id),
                description=f"Tipo: {rule.trigger.type}"[:100],
            )
            for rule in rules[:25]
        ] or [discord.SelectOption(label="Nenhuma regra AutoMod", value="_none")]
        self.disabled = not rules
        self.placeholder = (
            "Selecione uma regra AutoMod"
            if rules
            else "Nenhuma regra AutoMod encontrada"
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: AdministratorToolsView = self.view
        if self.values and self.values[0] != "_none":
            view.selected_automod_rule_id = int(self.values[0])
        await interaction.response.defer()


class AdministratorRunButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Continuar", style=discord.ButtonStyle.primary, row=4)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: AdministratorToolsView = self.view
        if view.action is None:
            return await interaction.response.send_message(
                "Escolha uma ação administrativa primeiro.",
                ephemeral=True,
            )

        if view.action in {"ban", "ban_mass", "mute", "mute_mass"}:
            if not view.selected_member_ids:
                return await interaction.response.send_message(
                    "Selecione pelo menos um membro.",
                    ephemeral=True,
                )
            if view.action in {"ban", "mute"} and len(view.selected_member_ids) != 1:
                return await interaction.response.send_message(
                    "Essa ação aceita somente um membro. Escolha a opção em massa "
                    "para selecionar vários.",
                    ephemeral=True,
                )
            return await interaction.response.send_modal(
                AdministratorModerationModal(
                    view.menu,
                    view.action,
                    view.guild_id,
                    view.selected_member_ids,
                )
            )

        if view.action == "role_create":
            return await interaction.response.send_modal(
                AdministratorCreateRoleModal(view.guild_id)
            )
        if view.action == "role_edit":
            if view.selected_role_id is None:
                return await interaction.response.send_message(
                    "Selecione o cargo que deseja editar.",
                    ephemeral=True,
                )
            guild = interaction.guild
            role = guild.get_role(view.selected_role_id) if guild else None
            if role is None:
                return await interaction.response.send_message(
                    "Esse cargo não existe mais neste servidor.",
                    ephemeral=True,
                )
            return await interaction.response.send_modal(
                AdministratorEditRoleModal(
                    view.guild_id,
                    view.selected_role_id,
                    role.name,
                )
            )
        if view.action == "role_delete":
            if view.selected_role_id is None:
                return await interaction.response.send_message(
                    "Selecione o cargo que deseja excluir.",
                    ephemeral=True,
                )
            guild = interaction.guild
            role = guild.get_role(view.selected_role_id) if guild else None
            if role is None:
                return await interaction.response.send_message(
                    "Esse cargo não existe mais neste servidor.",
                    ephemeral=True,
                )
            return await interaction.response.edit_message(
                embeds=[],
                view=components_v2(
                    discord.Embed(
                        title="Confirmar exclusão do cargo",
                        description=(
                            f"Excluir {role.mention} (**{role.name}**) é uma ação "
                            "permanente. Deseja continuar?"
                        ),
                        color=discord.Color.red(),
                    ),
                    view=AdministratorConfirmationView(
                        view.menu,
                        view.guild_id,
                        "role_delete",
                        role_id=role.id,
                    ),
                ),
            )
        if view.action == "automod_create":
            return await interaction.response.send_modal(
                AdministratorAutoModModal(view.guild_id)
            )
        if view.action in {"automod_edit", "automod_delete"}:
            rule = view.automod_rules.get(view.selected_automod_rule_id or 0)
            if rule is None:
                return await interaction.response.send_message(
                    "Selecione uma regra AutoMod carregada no menu.",
                    ephemeral=True,
                )
            if view.action == "automod_edit":
                return await interaction.response.send_modal(
                    AdministratorAutoModModal(view.guild_id, rule)
                )
            return await interaction.response.edit_message(
                embeds=[],
                view=components_v2(
                    discord.Embed(
                        title="Confirmar exclusão da regra AutoMod",
                        description=(
                            f"A regra **{rule.name}** será removida permanentemente. "
                            "Deseja continuar?"
                        ),
                        color=discord.Color.red(),
                    ),
                    view=AdministratorConfirmationView(
                        view.menu,
                        view.guild_id,
                        "automod_delete",
                        automod_rule_id=rule.id,
                    ),
                ),
            )


class AdministratorBackButton(discord.ui.Button):
    def __init__(self, menu: "Menu"):
        super().__init__(
            label="Voltar ao menu geral",
            style=discord.ButtonStyle.secondary,
            row=4,
        )
        self.menu = menu

    async def callback(self, interaction: discord.Interaction) -> None:
        if not self.menu.can_access(interaction.user.id, interaction.guild_id):
            return await interaction.response.send_message(
                "Para abrir o menu geral, use `/menu` e confirme seu acesso.",
                ephemeral=True,
            )
        view = MenuView(self.menu, interaction.guild_id, interaction.user.id)
        await interaction.response.edit_message(
            embeds=[],
            view=view.message_view(interaction.guild),
        )


class AdministratorToolsView(ComponentsV2View):
    def __init__(self, menu: "Menu", guild_id: int | None):
        super().__init__(timeout=300)
        self.menu = menu
        self.guild_id = guild_id
        self.action: str | None = None
        self.selected_member_ids: list[int] = []
        self.selected_role_id: int | None = None
        self.selected_automod_rule_id: int | None = None
        self.automod_rules: dict[int, discord.AutoModRule] = {}
        self.automod_select = AdministratorAutoModSelect()
        self.add_item(AdministratorActionSelect())
        self.add_item(AdministratorMemberSelect())
        self.add_item(AdministratorRoleSelect())
        self.add_item(self.automod_select)
        self.add_item(AdministratorRunButton())
        self.add_item(AdministratorBackButton(menu))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not has_native_administrator(interaction):
            await interaction.response.send_message(
                MENU_ADMIN_ACCESS_DENIED,
                ephemeral=True,
            )
            return False
        return True

    def set_automod_rules(self, rules: list[discord.AutoModRule]) -> None:
        self.automod_rules = {rule.id: rule for rule in rules}
        self.selected_automod_rule_id = None
        self.automod_select.set_rules(rules)

    def embed(self) -> discord.Embed:
        guild = self.menu.bot.get_guild(self.guild_id) if self.guild_id else None
        embed = discord.Embed(
            title=f"Menu administrador · {guild.name if guild else 'Servidor'}",
            description=(
                "Acesso restrito à permissão **Administrator** nativa do Discord. "
                "Selecione uma ação e seus alvos; ações de moderação em massa "
                "aceitam até 25 membros e exigem confirmação.\n\n"
                "O painel gerencia regras AutoMod de palavras-chave. O bot precisa "
                "das permissões de cargos e de gerenciamento do servidor para as "
                "ações correspondentes."
            ),
            color=discord.Color.blurple(),
        )
        if self.action:
            embed.add_field(
                name="Ação selecionada",
                value=ADMINISTRATOR_ACTIONS[self.action],
                inline=False,
            )
        return embed


class AdministratorModerationModal(HotReloadAwareModal):
    def __init__(
        self,
        menu: "Menu",
        action: str,
        guild_id: int | None,
        member_ids: list[int],
    ):
        super().__init__(title="Detalhes da ação de moderação")
        self.menu = menu
        self.action = action
        self.guild_id = guild_id
        self.member_ids = member_ids
        self.reason = discord.ui.TextInput(
            label="Motivo",
            placeholder="Motivo da ação",
            max_length=400,
            required=True,
        )
        self.add_item(self.reason)
        self.duration: discord.ui.TextInput | None = None
        if action in {"mute", "mute_mass"}:
            self.duration = discord.ui.TextInput(
                label="Duração (ex.: 30min, 2h, 7d)",
                placeholder="30min",
                max_length=20,
                required=True,
            )
            self.add_item(self.duration)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not has_native_administrator(interaction):
            await interaction.response.send_message(
                MENU_ADMIN_ACCESS_DENIED,
                ephemeral=True,
            )
            return False
        return True

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or guild.id != self.guild_id:
            return await interaction.response.send_message(
                "Este painel só funciona dentro do servidor em que foi aberto.",
                ephemeral=True,
            )
        seconds = None
        if self.duration is not None:
            admin = self.menu.bot.get_cog("Admin")
            if admin is None or not hasattr(admin, "_parse_duration"):
                return await interaction.response.send_message(
                    "O serviço de moderação não está disponível.",
                    ephemeral=True,
                )
            seconds = admin._parse_duration(self.duration.value)
            if seconds is None or seconds > 28 * 24 * 60 * 60:
                return await interaction.response.send_message(
                    "Informe uma duração válida entre 1 segundo e 28 dias "
                    "(ex.: `30min`, `2h`, `7d`).",
                    ephemeral=True,
                )
        action_label = ADMINISTRATOR_ACTIONS[self.action]
        targets = ", ".join(f"<@{member_id}>" for member_id in self.member_ids)
        description = (
            f"**Ação:** {action_label}\n"
            f"**Alvos:** {targets}\n"
            f"**Motivo:** {self.reason.value}"
        )
        if seconds is not None:
            description += f"\n**Duração:** {self.duration.value}"
        await interaction.response.send_message(
            view=components_v2(
                discord.Embed(
                    title="Confirme a ação de moderação",
                    description=description,
                    color=discord.Color.orange(),
                ),
                view=AdministratorConfirmationView(
                    self.menu,
                    self.guild_id,
                    self.action,
                    member_ids=self.member_ids,
                    reason=self.reason.value,
                    duration_seconds=seconds,
                ),
            ),
            ephemeral=True,
        )


class AdministratorCreateRoleModal(HotReloadAwareModal):
    def __init__(self, guild_id: int | None):
        super().__init__(title="Criar cargo")
        self.guild_id = guild_id
        self.name_input = discord.ui.TextInput(
            label="Nome do cargo",
            max_length=100,
            required=True,
        )
        self.color_input = discord.ui.TextInput(
            label="Cor hexadecimal (opcional)",
            placeholder="#5865F2",
            max_length=7,
            required=False,
        )
        self.add_item(self.name_input)
        self.add_item(self.color_input)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not has_native_administrator(interaction):
            await interaction.response.send_message(
                MENU_ADMIN_ACCESS_DENIED,
                ephemeral=True,
            )
            return False
        return True

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or guild.id != self.guild_id:
            return await interaction.response.send_message(
                "Este painel só funciona dentro de um servidor.",
                ephemeral=True,
            )
        bot_member = guild.me
        if bot_member is None or not bot_member.guild_permissions.manage_roles:
            return await interaction.response.send_message(
                "O bot precisa da permissão Gerenciar cargos.",
                ephemeral=True,
            )
        try:
            color = parse_role_color(self.color_input.value)
            role = await guild.create_role(
                name=self.name_input.value,
                color=color or discord.Color.default(),
                reason=f"Criado pelo administrador {interaction.user}",
            )
        except ValueError as error:
            return await interaction.response.send_message(str(error), ephemeral=True)
        except discord.Forbidden:
            return await interaction.response.send_message(
                "O Discord não permitiu criar o cargo. Verifique a hierarquia do bot.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            return await interaction.response.send_message(
                f"Não foi possível criar o cargo: {error}",
                ephemeral=True,
            )
        await interaction.response.send_message(
            f"Cargo {role.mention} criado com sucesso.",
            ephemeral=True,
        )


class AdministratorEditRoleModal(HotReloadAwareModal):
    def __init__(self, guild_id: int | None, role_id: int, role_name: str):
        super().__init__(title="Editar cargo")
        self.guild_id = guild_id
        self.role_id = role_id
        self.name_input = discord.ui.TextInput(
            label="Novo nome",
            default=role_name,
            max_length=100,
            required=True,
        )
        self.color_input = discord.ui.TextInput(
            label="Nova cor hexadecimal (opcional)",
            placeholder="#5865F2",
            max_length=7,
            required=False,
        )
        self.add_item(self.name_input)
        self.add_item(self.color_input)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not has_native_administrator(interaction):
            await interaction.response.send_message(
                MENU_ADMIN_ACCESS_DENIED,
                ephemeral=True,
            )
            return False
        return True

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        role = guild.get_role(self.role_id) if guild else None
        if guild is None or guild.id != self.guild_id or role is None:
            return await interaction.response.send_message(
                "O cargo selecionado não existe mais neste servidor.",
                ephemeral=True,
            )
        bot_member = guild.me
        if (
            role.is_default()
            or role.managed
            or bot_member is None
            or not bot_member.guild_permissions.manage_roles
            or role >= bot_member.top_role
        ):
            return await interaction.response.send_message(
                "O cargo não pode ser editado: confira se não é gerenciado e se "
                "está abaixo do cargo mais alto do bot.",
                ephemeral=True,
            )
        try:
            color_text = self.color_input.value.strip()
            kwargs: dict[str, object] = {"name": self.name_input.value}
            if color_text:
                kwargs["color"] = parse_role_color(color_text)
            await role.edit(
                **kwargs,
                reason=f"Editado pelo administrador {interaction.user}",
            )
        except ValueError as error:
            return await interaction.response.send_message(str(error), ephemeral=True)
        except discord.Forbidden:
            return await interaction.response.send_message(
                "O Discord não permitiu editar o cargo. Verifique a hierarquia do bot.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            return await interaction.response.send_message(
                f"Não foi possível editar o cargo: {error}",
                ephemeral=True,
            )
        await interaction.response.send_message(
            "Cargo atualizado com sucesso.",
            ephemeral=True,
        )


def parse_role_color(value: str) -> discord.Color | None:
    if not value.strip():
        return None
    normalized = value.strip().removeprefix("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", normalized):
        raise ValueError("A cor deve estar no formato hexadecimal `#RRGGBB`.")
    return discord.Color(int(normalized, 16))


class AdministratorAutoModModal(HotReloadAwareModal):
    def __init__(
        self,
        guild_id: int | None,
        rule: discord.AutoModRule | None = None,
    ):
        super().__init__(
            title="Editar regra AutoMod" if rule else "Criar regra AutoMod"
        )
        self.guild_id = guild_id
        self.rule_id = rule.id if rule else None
        self.name_input = discord.ui.TextInput(
            label="Nome da regra",
            default=rule.name if rule else "",
            max_length=100,
            required=True,
        )
        self.enabled_input = discord.ui.TextInput(
            label="Ativa? (sim/não)",
            default="sim" if rule is None or rule.enabled else "não",
            max_length=3,
            required=True,
        )
        self.add_item(self.name_input)
        self.add_item(self.enabled_input)
        self.keywords_input: discord.ui.TextInput | None = None
        if rule is None or rule.trigger.type == discord.AutoModRuleTriggerType.keyword:
            existing_keywords = (
                "\n".join(rule.trigger.keyword_filter or [])[:1000]
                if rule is not None
                else ""
            )
            self.keywords_input = discord.ui.TextInput(
                label="Palavras ou frases (uma por linha)",
                default=existing_keywords,
                placeholder="palavra1\nfrase proibida",
                max_length=1000,
                required=True,
                style=discord.TextStyle.paragraph,
            )
            self.add_item(self.keywords_input)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not has_native_administrator(interaction):
            await interaction.response.send_message(
                MENU_ADMIN_ACCESS_DENIED,
                ephemeral=True,
            )
            return False
        return True

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or guild.id != self.guild_id:
            return await interaction.response.send_message(
                "Este painel só funciona dentro de um servidor.",
                ephemeral=True,
            )
        bot_member = guild.me
        if bot_member is None or not bot_member.guild_permissions.manage_guild:
            return await interaction.response.send_message(
                "O bot precisa da permissão Gerenciar servidor para configurar o AutoMod.",
                ephemeral=True,
            )
        enabled_text = self.enabled_input.value.strip().casefold()
        if enabled_text not in {"sim", "não", "nao"}:
            return await interaction.response.send_message(
                "Informe `sim` ou `não` no campo de ativação.",
                ephemeral=True,
            )
        enabled = enabled_text == "sim"
        keywords: list[str] = []
        if self.keywords_input is not None:
            keywords = [
                keyword.strip()
                for keyword in self.keywords_input.value.replace(",", "\n").splitlines()
                if keyword.strip()
            ]
            if not keywords or len(keywords) > 100:
                return await interaction.response.send_message(
                    "Informe de 1 a 100 palavras ou frases.",
                    ephemeral=True,
                )
        trigger = (
            discord.AutoModTrigger(
                type=discord.AutoModRuleTriggerType.keyword,
                keyword_filter=keywords,
            )
            if self.keywords_input is not None
            else None
        )
        try:
            if self.rule_id is None:
                if trigger is None:
                    raise ValueError("A regra precisa ter ao menos uma palavra-chave.")
                await guild.create_automod_rule(
                    name=self.name_input.value,
                    event_type=discord.AutoModRuleEventType.message_send,
                    trigger=trigger,
                    actions=[
                        discord.AutoModRuleAction(
                            type=discord.AutoModRuleActionType.block_message
                        )
                    ],
                    enabled=enabled,
                    reason=f"Criada pelo administrador {interaction.user}",
                )
                result = (
                    f"Regra AutoMod criada e "
                    f"{'ativada.' if enabled else 'desativada.'}"
                )
            else:
                rules = await guild.fetch_automod_rules()
                rule = next(
                    (item for item in rules if item.id == self.rule_id),
                    None,
                )
                if rule is None:
                    return await interaction.response.send_message(
                        "A regra selecionada não existe mais.",
                        ephemeral=True,
                    )
                edit_kwargs: dict[str, object] = {
                    "name": self.name_input.value,
                    "enabled": enabled,
                    "reason": f"Editada pelo administrador {interaction.user}",
                }
                if trigger is not None:
                    trigger = discord.AutoModTrigger(
                        type=discord.AutoModRuleTriggerType.keyword,
                        keyword_filter=keywords,
                        allow_list=rule.trigger.allow_list,
                    )
                    edit_kwargs["trigger"] = trigger
                await rule.edit(
                    **edit_kwargs,
                )
                result = (
                    f"Regra AutoMod atualizada e "
                    f"{'ativada.' if enabled else 'desativada.'}"
                )
        except discord.Forbidden:
            return await interaction.response.send_message(
                "O Discord não permitiu alterar o AutoMod. Verifique as permissões do bot.",
                ephemeral=True,
            )
        except discord.HTTPException as error:
            return await interaction.response.send_message(
                f"Não foi possível salvar a regra AutoMod: {error}",
                ephemeral=True,
            )
        await interaction.response.send_message(result, ephemeral=True)


class AdministratorConfirmationButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Confirmar", style=discord.ButtonStyle.danger, row=0)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: AdministratorConfirmationView = self.view
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            result = await view.execute(interaction)
        except (
            ValueError,
            RuntimeError,
            PermissionError,
            discord.Forbidden,
            discord.HTTPException,
        ) as error:
            return await interaction.followup.send(
                f"A ação não foi concluída: {error}",
                ephemeral=True,
            )
        await interaction.followup.send(result, ephemeral=True)


class AdministratorCancelButton(discord.ui.Button):
    def __init__(self, menu: "Menu", guild_id: int | None):
        super().__init__(label="Cancelar", style=discord.ButtonStyle.secondary, row=0)
        self.menu = menu
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        view = AdministratorToolsView(self.menu, self.guild_id)
        await interaction.response.edit_message(
            embeds=[],
            view=components_v2(view.embed(), view=view),
        )


class AdministratorConfirmationView(ComponentsV2View):
    def __init__(
        self,
        menu: "Menu",
        guild_id: int | None,
        action: str,
        *,
        member_ids: list[int] | None = None,
        reason: str = "",
        duration_seconds: int | None = None,
        role_id: int | None = None,
        automod_rule_id: int | None = None,
    ):
        super().__init__(timeout=180)
        self.menu = menu
        self.guild_id = guild_id
        self.action = action
        self.member_ids = member_ids or []
        self.reason = reason
        self.duration_seconds = duration_seconds
        self.role_id = role_id
        self.automod_rule_id = automod_rule_id
        self.add_item(AdministratorConfirmationButton())
        self.add_item(AdministratorCancelButton(menu, guild_id))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not has_native_administrator(interaction):
            await interaction.response.send_message(
                MENU_ADMIN_ACCESS_DENIED,
                ephemeral=True,
            )
            return False
        return True

    async def execute(self, interaction: discord.Interaction) -> str:
        guild = interaction.guild
        if guild is None or guild.id != self.guild_id:
            raise ValueError("O servidor desta ação não está mais disponível.")
        if self.action in {"ban", "ban_mass", "mute", "mute_mass"}:
            admin = self.menu.bot.get_cog("Admin")
            if admin is None:
                raise RuntimeError("O serviço de administração não está disponível.")
            if not isinstance(interaction.user, discord.Member):
                raise ValueError("Não foi possível verificar o administrador.")
            members: list[discord.Member] = []
            for member_id in self.member_ids:
                member = guild.get_member(member_id)
                if member is None:
                    member = await guild.fetch_member(member_id)
                allowed, message = admin._can_act(interaction.user, member, guild)
                if not allowed:
                    raise ValueError(f"{member.mention}: {message}")
                members.append(member)

            successes: list[str] = []
            failures: list[str] = []
            for member in members:
                try:
                    if self.action in {"ban", "ban_mass"}:
                        await member.ban(reason=self.reason)
                        successes.append(member.mention)
                    else:
                        if self.duration_seconds is None:
                            raise ValueError("A duração do silêncio não foi informada.")
                        until = discord.utils.utcnow() + timedelta(
                            seconds=self.duration_seconds
                        )
                        await member.timeout(until, reason=self.reason)
                        successes.append(member.mention)
                except (discord.Forbidden, discord.HTTPException) as error:
                    failures.append(f"{member.mention}: {error}")
            summary = f"Ação concluída para {len(successes)} de {len(members)} membro(s)."
            if successes:
                summary += "\nConcluída: " + ", ".join(successes)
            if failures:
                summary += "\nFalhas: " + "; ".join(failures)
            return summary

        bot_member = guild.me
        if bot_member is None or not bot_member.guild_permissions.manage_roles:
            if self.action == "role_delete":
                raise PermissionError("O bot precisa da permissão Gerenciar cargos.")
        if self.action == "role_delete":
            role = guild.get_role(self.role_id or 0)
            if role is None:
                raise ValueError("O cargo selecionado não existe mais.")
            if (
                role.is_default()
                or role.managed
                or bot_member is None
                or role >= bot_member.top_role
            ):
                raise ValueError(
                    "O cargo não pode ser excluído: ele é gerenciado ou está acima "
                    "do cargo mais alto do bot."
                )
            await role.delete(reason=f"Excluído pelo administrador {interaction.user}")
            return "Cargo excluído."

        if self.action == "automod_delete":
            if bot_member is None or not bot_member.guild_permissions.manage_guild:
                raise PermissionError(
                    "O bot precisa da permissão Gerenciar servidor para alterar o AutoMod."
                )
            rules = await guild.fetch_automod_rules()
            rule = next(
                (item for item in rules if item.id == self.automod_rule_id),
                None,
            )
            if rule is None:
                raise ValueError("A regra AutoMod selecionada não existe mais.")
            await rule.delete(
                reason=f"Excluída pelo administrador {interaction.user}"
            )
            return "Regra AutoMod excluída."
        raise ValueError("Ação administrativa desconhecida.")


class Menu(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.github_repo_slug = os.getenv(
            "RENDER_GIT_REPO_SLUG", DEFAULT_GITHUB_REPO_SLUG
        ).strip()
        if not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
            self.github_repo_slug,
        ):
            self.github_repo_slug = DEFAULT_GITHUB_REPO_SLUG
        self.github_repository_url = (
            f"https://github.com/{self.github_repo_slug}"
        )
        self.runtime_commit_sha = os.getenv("RENDER_GIT_COMMIT", "").strip()
        if not self.runtime_commit_sha:
            self.runtime_commit_sha = self.read_local_commit_sha()
        self.runtime_commit_title: str | None = None
        self.commit_title_lookup_done = False
        self.commit_title_lock = asyncio.Lock()
        self.config: dict[str, dict] = {}
        self.invites: dict[int, str] = {}
        self.pool: asyncpg.Pool | None = None
        self.message_cache: OrderedDict[
            tuple[int, int, int], discord.Message
        ] = OrderedDict()
        self.recent_delete_audit_entries: dict[
            tuple[int, int], list[tuple[discord.AuditLogEntry, bool]]
        ] = {}

    @staticmethod
    def read_local_commit_sha() -> str:
        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=Path(__file__).resolve().parent.parent,
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        return result.stdout.strip()

    async def load_runtime_commit_title(self, *, retry: bool = False) -> None:
        async with self.commit_title_lock:
            if self.commit_title_lookup_done and not (
                retry
                and self.runtime_commit_title is not None
                and self.runtime_commit_title.startswith("Indisponível")
            ):
                return
            self.commit_title_lookup_done = True
            if not self.runtime_commit_sha:
                self.runtime_commit_title = "SHA do commit não fornecido"
                return
            if not re.fullmatch(r"[0-9a-fA-F]{7,40}", self.runtime_commit_sha):
                self.runtime_commit_title = "Indisponível (SHA de commit inválido)"
                return

            git_error: Exception | None = None
            try:
                result = await asyncio.to_thread(
                    subprocess.run,
                    [
                        "git",
                        "show",
                        "-s",
                        "--format=%s",
                        self.runtime_commit_sha,
                    ],
                    cwd=Path(__file__).resolve().parent.parent,
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            except (OSError, subprocess.SubprocessError) as error:
                git_error = error
            else:
                title = result.stdout.strip()
                if title:
                    self.runtime_commit_title = title[:900]
                    return

            api_url = (
                f"https://api.github.com/repos/{self.github_repo_slug}"
                f"/commits/{self.runtime_commit_sha}"
            )
            timeout = aiohttp.ClientTimeout(total=10)
            try:
                async with aiohttp.ClientSession(
                    timeout=timeout,
                    headers={
                        "Accept": "application/vnd.github+json",
                        "User-Agent": "HakariDiscordBot",
                    },
                ) as session:
                    async with session.get(api_url) as response:
                        if response.status != 200:
                            self.runtime_commit_title = (
                                f"Indisponível (GitHub HTTP {response.status})"
                            )
                            return
                        payload = await response.json()
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
                details = type(error).__name__
                if git_error is not None:
                    details += f"; git: {type(git_error).__name__}"
                self.runtime_commit_title = f"Indisponível ({details})"
                return

            commit = payload.get("commit") if isinstance(payload, dict) else None
            metadata = commit.get("message") if isinstance(commit, dict) else None
            if isinstance(metadata, str) and metadata.strip():
                self.runtime_commit_title = metadata.splitlines()[0].strip()[:900]
            else:
                self.runtime_commit_title = "Indisponível (resposta GitHub inválida)"

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if (
            message.guild is None
            or self.get_value(message.guild.id, "audit_log_channel") is None
        ):
            return

        key = (message.guild.id, message.channel.id, message.id)
        self.message_cache[key] = message
        self.message_cache.move_to_end(key)
        while len(self.message_cache) > 2000:
            self.message_cache.popitem(last=False)

    @commands.Cog.listener()
    async def on_raw_message_delete(
        self, payload: discord.RawMessageDeleteEvent
    ) -> None:
        if payload.guild_id is None:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return

        key = (payload.guild_id, payload.channel_id, payload.message_id)
        cached_message = self.message_cache.pop(key, None)
        message = payload.cached_message or cached_message
        await self.send_deleted_messages_log(
            guild,
            payload.channel_id,
            [message] if message is not None else [],
            [payload.message_id],
            bulk=False,
        )

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(
        self, payload: discord.RawBulkMessageDeleteEvent
    ) -> None:
        if payload.guild_id is None:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return

        messages_by_id = {
            message.id: message for message in payload.cached_messages
        }
        for message_id in payload.message_ids:
            key = (payload.guild_id, payload.channel_id, message_id)
            cached_message = self.message_cache.pop(key, None)
            if cached_message is not None:
                messages_by_id.setdefault(message_id, cached_message)

        await self.send_deleted_messages_log(
            guild,
            payload.channel_id,
            list(messages_by_id.values()),
            sorted(payload.message_ids),
            bulk=True,
        )

    async def find_message_delete_actor(
        self,
        guild: discord.Guild,
        channel_id: int,
        deleted_at: datetime,
        *,
        bulk: bool,
    ) -> discord.User | discord.Member | None:
        entries = self.recent_delete_audit_entries.get(
            (guild.id, channel_id), []
        )
        for index, (entry, used) in enumerate(entries):
            if used or abs((entry.created_at - deleted_at).total_seconds()) > 15:
                continue
            if bulk != (
                entry.action is discord.AuditLogAction.message_bulk_delete
            ):
                continue
            entries[index] = (entry, True)
            return entry.user
        return None

    async def send_deleted_messages_log(
        self,
        guild: discord.Guild,
        channel_id: int,
        messages: list[discord.Message],
        message_ids: list[int],
        *,
        bulk: bool,
    ) -> None:
        log_channel_id = self.get_value(guild.id, "audit_log_channel")
        log_channel = (
            guild.get_channel(int(log_channel_id))
            if log_channel_id is not None
            else None
        )
        if log_channel is None or not hasattr(log_channel, "send"):
            if log_channel_id is not None:
                print(
                    f"Canal de registros {log_channel_id} não encontrado "
                    f"no servidor {guild.id}.",
                    flush=True,
                )
            return

        deleted_at = datetime.now(timezone.utc)
        await asyncio.sleep(1)
        actor = await self.find_message_delete_actor(
            guild, channel_id, deleted_at, bulk=bulk
        )
        channel = guild.get_channel_or_thread(channel_id)
        channel_text = (
            f"{channel.mention} (`{channel.name}` · `{channel_id}`)"
            if channel is not None
            else f"<#{channel_id}> (`{channel_id}`)"
        )
        title = (
            f"🗑️ {len(message_ids)} mensagens deletadas"
            if bulk
            else "🗑️ Mensagem deletada"
        )
        embed = discord.Embed(
            title=title,
            color=discord.Color.from_rgb(220, 54, 77),
            timestamp=deleted_at,
        )
        embed.add_field(
            name="Ação realizada por",
            value=(
                f"{actor.mention} (`{actor}` · `{actor.id}`)"
                if actor is not None
                else "Não identificado pelo Registro de Auditoria"
            ),
            inline=False,
        )
        embed.add_field(name="Canal", value=channel_text, inline=False)

        display_messages = messages[:4]
        author_ids = []
        if display_messages:
            for index, message in enumerate(display_messages, start=1):
                author = message.author
                author_mention = getattr(author, "mention", None)
                author_text = (
                    f"{author_mention} (`{author}` · `{author.id}`)"
                    if author_mention
                    else f"`{author}`"
                )
                author_ids.append(str(author.id))
                source_parts = [message.content.strip()] if message.content.strip() else []
                for original_embed in message.embeds[:2]:
                    embed_parts = [
                        part
                        for part in (
                            original_embed.title,
                            original_embed.description,
                        )
                        if part
                    ]
                    if embed_parts:
                        source_parts.append(" · ".join(embed_parts))
                content = "\n".join(source_parts) or "*(sem texto)*"
                if len(content) > 650:
                    content = content[:647] + "..."
                attachments = [
                    f"[{attachment.filename}]({attachment.url[:160]})"
                    for attachment in message.attachments[:3]
                ]
                if attachments:
                    content += "\n" + " · ".join(attachments)
                origin = f"**Autor:** {author_text}\n> {content}"
                if len(origin) > 1024:
                    origin = origin[:1021] + "..."
                embed.add_field(
                    name=f"Origem · mensagem {index}",
                    value=origin,
                    inline=False,
                )
                embed.set_thumbnail(url=author.display_avatar.url)
        else:
            embed.add_field(
                name="Origem",
                value="A mensagem não estava no cache; o conteúdo e o autor não estão disponíveis.",
                inline=False,
            )

        links = [
            f"[{message_id}](https://discord.com/channels/"
            f"{guild.id}/{channel_id}/{message_id})"
            for message_id in message_ids[:10]
        ]
        embed.add_field(
            name="Links das mensagens",
            value=" · ".join(links) if links else "Indisponíveis",
            inline=False,
        )
        embed.set_footer(
            text=(
                f"IDs dos usuários: {', '.join(dict.fromkeys(author_ids)) or 'indisponíveis'} · "
                f"ID do servidor: {guild.id} · ID do canal: {channel_id} · "
                f"IDs das mensagens: {', '.join(map(str, message_ids[:10]))}"
            )[:2048]
        )

        try:
            await log_channel.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Não foi possível enviar o registro de mensagem apagada "
                f"no servidor {guild.id}: {type(error).__name__}: {error}",
                flush=True,
            )

    @commands.Cog.listener()
    async def on_audit_log_entry_create(
        self, entry: discord.AuditLogEntry
    ) -> None:
        if entry.action in {
            discord.AuditLogAction.message_delete,
            discord.AuditLogAction.message_bulk_delete,
        }:
            channel_id = (
                getattr(getattr(entry.extra, "channel", None), "id", None)
                if entry.action is discord.AuditLogAction.message_delete
                else getattr(self._get_audit_entry_target(entry), "id", None)
            )
            if channel_id is not None:
                key = (entry.guild.id, channel_id)
                recent_entries = self.recent_delete_audit_entries.setdefault(
                    key, []
                )
                recent_entries.append((entry, False))
                expiry = datetime.now(timezone.utc) - timedelta(minutes=1)
                self.recent_delete_audit_entries[key] = [
                    (cached_entry, used)
                    for cached_entry, used in recent_entries
                    if cached_entry.created_at >= expiry
                ][-50:]
            return

        guild = entry.guild
        channel_id = self.get_value(guild.id, "audit_log_channel")
        if channel_id is None:
            return

        channel = guild.get_channel(int(channel_id))
        if channel is None or not hasattr(channel, "send"):
            print(
                f"Canal de registros {channel_id} não encontrado "
                f"no servidor {guild.id}.",
                flush=True,
            )
            return

        action_label = audit_action_label(entry.action)
        actor = entry.user
        target = self._get_audit_entry_target(entry)
        actor_text = (
            f"{actor.mention} (`{actor}` · `{actor.id}`)"
            if actor is not None
            else "Discord ou integração (responsável indisponível)"
        )
        target_text = (
            f"{target.mention} (`{target}` · `{target.id}`)"
            if isinstance(target, (discord.Member, discord.User, discord.Role))
            else (
                f"`{target}` (ID `{target.id}`)"
                if target is not None and hasattr(target, "id")
                else "Não informado pelo Discord"
            )
        )

        embed = discord.Embed(
            title=f"Registro de auditoria · {action_label}",
            color=discord.Color.blurple(),
            timestamp=entry.created_at,
        )
        embed.add_field(name="Responsável", value=actor_text, inline=False)
        embed.add_field(name="Alvo", value=target_text, inline=False)
        
        def format_value(val) -> str:
            if val is None or val == "":
                return "*(nenhum)*"
            if isinstance(val, list):
                if not val:
                    return "*(vazio)*"
                return ", ".join(getattr(item, "name", str(item)) for item in val)
            if isinstance(val, datetime):
                return f"<t:{int(val.timestamp())}:f>"
            if hasattr(val, "name"):
                return val.name
            if isinstance(val, bool):
                return "Sim" if val else "Não"
            return str(val)

        before = vars(entry.changes.before)
        after = vars(entry.changes.after)
        changed_values = []
        for key in dict.fromkeys((*before, *after)):
            old_value = before.get(key)
            new_value = after.get(key)
            if old_value == new_value:
                continue
                
            key_name = {
                "roles": "Cargos",
                "timed_out_until": "Silenciado até",
                "nick": "Apelido",
                "name": "Nome",
                "type": "Tipo",
                "color": "Cor",
            }.get(key, key.replace("_", " ").capitalize())

            old_clean = format_value(old_value)
            new_clean = format_value(new_value)

            changed_values.append(
                f"**{key_name}:** `{old_clean[:180]}` ➔ `{new_clean[:180]}`"
            )
            
        if changed_values:
            embed.add_field(
                name="Alterações",
                value="\n".join(changed_values)[:1024],
                inline=False,
            )
            
        if entry.reason:
            embed.add_field(name="Motivo", value=entry.reason[:1024], inline=False)
            
        embed.set_footer(
            text=f"Servidor: {guild.id} · Registro: {entry.id}"
        )

        try:
            await channel.send(
                embeds=[],
                view=components_v2(embed),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.Forbidden, discord.HTTPException) as error:
            print(
                f"Não foi possível enviar o registro de auditoria "
                f"{entry.id} no servidor {guild.id}: "
                f"{type(error).__name__}: {error}",
                flush=True,
            )

    def _get_audit_entry_target(
        self, entry: discord.AuditLogEntry
    ) -> object | None:
        try:
            return entry.target
        except TypeError as error:
            print(
                f"Registro de auditoria {entry.id} no servidor {entry.guild.id} "
                f"com alvo inválido ({entry.action}): {type(error).__name__}: {error}",
                flush=True,
            )
            return None

    async def cog_load(self) -> None:
        if CONFIG_PATH.exists():
            try:
                self.config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                print(f"Não foi possível carregar as configurações locais: {error}")

        try:
            self.pool = await create_pool()
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS hakari_guild_config (
                    guild_id BIGINT PRIMARY KEY,
                    config JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            await self.pool.execute(
                """
                CREATE TABLE IF NOT EXISTS hakari_welcome_assets (
                    guild_id BIGINT NOT NULL,
                    asset_key TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    data BYTEA NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (guild_id, asset_key)
                )
                """
            )
            if self.config:
                await self.pool.executemany(
                    """
                    INSERT INTO hakari_guild_config (guild_id, config)
                    VALUES ($1, $2::jsonb)
                    ON CONFLICT (guild_id) DO NOTHING
                    """,
                    [
                        (int(guild_id), json.dumps(value))
                        for guild_id, value in self.config.items()
                    ],
                )
            rows = await self.pool.fetch(
                "SELECT guild_id, config FROM hakari_guild_config"
            )
            for row in rows:
                stored_config = row["config"]
                self.config[str(row["guild_id"])] = (
                    json.loads(stored_config)
                    if isinstance(stored_config, str)
                    else stored_config
                )
        except Exception as error:
            self.pool = None
            print(
                "Não foi possível iniciar a persistência SQL do menu; "
                f"usando arquivo local ({type(error).__name__}: {error})."
            )

    async def save(self) -> None:
        def _write_file():
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = CONFIG_PATH.with_suffix(".tmp")
            temporary_path.write_text(
                json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            temporary_path.replace(CONFIG_PATH)

        await asyncio.to_thread(_write_file)

        if self.pool is not None:
            try:
                await self.pool.executemany(
                    """
                    INSERT INTO hakari_guild_config (guild_id, config)
                    VALUES ($1, $2::jsonb)
                    ON CONFLICT (guild_id) DO UPDATE SET
                        config = EXCLUDED.config,
                        updated_at = NOW()
                    """,
                    [
                        (int(guild_id), json.dumps(value))
                        for guild_id, value in self.config.items()
                    ],
                )
            except Exception as error:
                print(
                    "Não foi possível salvar as configurações no SQL: "
                    f"{type(error).__name__}: {error}"
                )

    async def cog_unload(self) -> None:
        self.pool = None

    def get_value(self, guild_id: int, key: str, default=None):
        return self.config.get(str(guild_id), {}).get("settings", {}).get(key, default)

    def ai_audio_voice_id(self, guild_id: int) -> str | None:
        value = self.get_value(guild_id, "ia_audio_voice_id")
        return value if isinstance(value, str) and value else None

    async def fetch_fish_audio_voices(self) -> list[dict[str, str | bool]]:
        api_key = os.getenv("FISH_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("A variável FISH_API_KEY não está configurada.")

        timeout = aiohttp.ClientTimeout(total=60, connect=10)
        available_voices = []
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for voice_spec in FISH_PUBLIC_VOICE_SPECS:
                matching_model = None
                if voice_spec.get("id"):
                    async with session.get(
                        f"https://api.fish.audio/model/{voice_spec['id']}",
                        headers={"Authorization": f"Bearer {api_key}"},
                    ) as response:
                        if response.status == 200:
                            model = await response.json()
                            if (
                                isinstance(model, dict)
                                and model.get("state") == "trained"
                                and model.get("type") == "tts"
                                and model.get("visibility") == "public"
                                and isinstance(model.get("_id"), str)
                            ):
                                matching_model = model
                        elif response.status != 404:
                            details = (await response.text())[:300]
                            raise RuntimeError(
                                "Fish Audio retornou HTTP "
                                f"{response.status} ao validar "
                                f"{voice_spec['label']}: {details}"
                            )
                        else:
                            print(
                                "Fish Audio não encontrou o ID fixado para "
                                f"{voice_spec['label']}; buscando pelo nome.",
                                flush=True,
                            )

                if matching_model is None:
                    for query in voice_spec.get("queries", ()):
                        async with session.get(
                            "https://api.fish.audio/model",
                            headers={"Authorization": f"Bearer {api_key}"},
                            params={
                                "self": "false",
                                "title": query,
                                "page_size": "50",
                                "sort_by": "score",
                            },
                        ) as response:
                            if response.status == 404:
                                continue
                            if response.status >= 400:
                                details = (await response.text())[:300]
                                raise RuntimeError(
                                    "Fish Audio retornou HTTP "
                                    f"{response.status} ao buscar "
                                    f"{voice_spec['label']}: {details}"
                                )
                            data = await response.json()

                        if not isinstance(data, dict) or not isinstance(
                            data.get("items"), list
                        ):
                            raise ValueError(
                                "A busca Fish Audio retornou um formato "
                                f"inválido para {voice_spec['label']}."
                            )

                        matching_model = next(
                            (
                                model
                                for model in data["items"]
                                if isinstance(model, dict)
                                and model.get("state") == "trained"
                                and model.get("type") == "tts"
                                and model.get("visibility") == "public"
                                and isinstance(model.get("_id"), str)
                                and any(
                                    term.casefold()
                                    in (model.get("title") or "").casefold()
                                    for term in voice_spec["match_terms"]
                                )
                            ),
                            None,
                        )
                        if matching_model is not None:
                            break

                if matching_model is None:
                    print(
                        f"Personagem indisponível na Fish Audio, não será exibido: {voice_spec['label']}",
                        flush=True,
                    )
                    continue

                available_voices.append(
                    {
                        "id": matching_model["_id"],
                        "label": voice_spec["label"],
                        "default": voice_spec.get("default", False),
                    }
                )

        return available_voices

    async def set_values(self, guild_id: int, values: dict) -> None:
        guild_config = self.config.setdefault(str(guild_id), {})
        guild_config.setdefault("settings", {}).update(values)
        await self.save()

    async def set_value(self, guild_id: int, key: str, value) -> None:
        guild_config = self.config.setdefault(str(guild_id), {})
        guild_config.setdefault("settings", {})[key] = value
        await self.save()

    def welcome_asset_path(self, guild_id: int, asset_key: str, filename: str) -> Path:
        suffix = Path(filename).suffix.lower()
        return WELCOME_ASSETS_DIR / f"{guild_id}_{asset_key}{suffix}"

    async def store_welcome_asset(
        self, guild_id: int, asset_key: str, attachment: discord.Attachment
    ) -> str:
        if asset_key not in {
            "welcome_thumbnail",
            "welcome_image",
            "welcome_author_icon",
        }:
            raise ValueError("Tipo de imagem inválido.")
        suffix = Path(attachment.filename).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            raise ValueError("Envie uma imagem PNG, JPG, WEBP ou GIF.")
        if attachment.size > 8 * 1024 * 1024:
            raise ValueError("Cada imagem deve ter no máximo 8 MB.")
        data = await attachment.read()
        if not data or len(data) > 8 * 1024 * 1024:
            raise ValueError("Não consegui ler a imagem ou ela excede 8 MB.")
        valid_image = (
            suffix == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n")
        ) or (
            suffix in {".jpg", ".jpeg"} and data.startswith(b"\xff\xd8\xff")
        ) or (
            suffix == ".webp"
            and data.startswith(b"RIFF")
            and data[8:12] == b"WEBP"
        ) or (suffix == ".gif" and data.startswith((b"GIF87a", b"GIF89a")))
        if not valid_image:
            raise ValueError("O conteúdo do arquivo não corresponde a uma imagem suportada.")

        if self.pool is not None:
            await self.pool.execute(
                """
                INSERT INTO hakari_welcome_assets (guild_id, asset_key, filename, data)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (guild_id, asset_key) DO UPDATE SET
                    filename = EXCLUDED.filename,
                    data = EXCLUDED.data,
                    updated_at = NOW()
                """,
                guild_id,
                asset_key,
                Path(attachment.filename).name,
                data,
            )
        else:
            asset_path = self.welcome_asset_path(
                guild_id, asset_key, attachment.filename
            )
            asset_path.parent.mkdir(parents=True, exist_ok=True)
            asset_path.write_bytes(data)

        await self.set_value(
            guild_id, f"{asset_key}_filename", Path(attachment.filename).name
        )
        return Path(attachment.filename).name

    async def get_welcome_asset(
        self, guild_id: int, asset_key: str
    ) -> tuple[str, bytes] | None:
        if asset_key not in {
            "welcome_thumbnail",
            "welcome_image",
            "welcome_author_icon",
        }:
            return None
        filename = self.get_value(guild_id, f"{asset_key}_filename")
        if not filename:
            return None
        if self.pool is not None:
            row = await self.pool.fetchrow(
                """
                SELECT filename, data FROM hakari_welcome_assets
                WHERE guild_id = $1 AND asset_key = $2
                """,
                guild_id,
                asset_key,
            )
            if row:
                return row["filename"], bytes(row["data"])
        asset_path = self.welcome_asset_path(guild_id, asset_key, filename)
        if not asset_path.exists():
            return None
        return filename, asset_path.read_bytes()

    def access_for(self, guild_id: int) -> list[int]:
        return self.config.get(str(guild_id), {}).get("menu_users", [])

    async def set_access(self, guild_id: int, users: set[int]) -> None:
        guild_config = self.config.setdefault(str(guild_id), {})
        guild_config["menu_users"] = sorted(users - {DEVELOPER_ID})
        await self.save()

    def can_access(self, user_id: int, guild_id: int) -> bool:
        guild = self.bot.get_guild(guild_id)
        return (
            user_id == DEVELOPER_ID
            or (guild is not None and guild.owner_id == user_id)
            or user_id in self.access_for(guild_id)
        )

    def can_manage_access(
        self, user_id: int, guild: discord.Guild | None
    ) -> bool:
        return user_id == DEVELOPER_ID or (
            guild is not None and guild.owner_id == user_id
        )

    def module_configured(self, guild_id: int, module: str) -> bool:
        if module not in MODULES or not self.get_value(
            guild_id, f"module_{module}", False
        ):
            return False
        if module == "ia_audio":
            return self.ai_audio_voice_id(guild_id) is not None
        if module == "boost":
            required_settings = (
                "booster_role",
                "vip_full_role",
                "vip_personal_role",
                "role_position_upper",
                "role_position_lower",
                "family_position_lower",
                "repair_below_role",
            )
            return all(
                self.get_value(guild_id, key) is not None
                for key in required_settings
            )
        if module == "welcome":
            return bool(
                self.get_value(guild_id, "welcome_channel")
                and self.get_value(guild_id, "welcome_embed_description")
            )
        if module == "verificar":
            return bool(
                self.get_value(guild_id, "verificar_use_vanity", False)
                or self.get_value(guild_id, "verificar_invite")
            )
        if module == "insta":
            return bool(self.get_value(guild_id, "insta_channel"))
        if module == "roblox":
            return bool(self.get_value(guild_id, "roblox_channel"))
        return True

    def overview_embed(self, guild: discord.Guild) -> discord.Embed:
        embed = discord.Embed(
            title="menu configurativo do hakari.",
            description=(
                "encontrou um b.o no bot? chame o [asta](https://discord.com/users/1477463822607323197)"
            ),
            color=0x010101,
        )
        embed.add_field(
            name="Hakari e suas funcionalidades:",
            value=(
                "Hakari é um bot do Discord feito em Python por Asta, onde seu propósito foca em ser um bot all-in-one(tudo em um). Ele tem vários sistemas, seja de moderação, diversão, IA e etc!"
            ),
            inline=False,
        )
        embed.add_field(
            name="Asta",
            value=(
                "Asta é o Desenvolvedor do bot. Atualmente tendo 16 anos, ele possui conhecimento grande na área de desenvolvimento de bots no Discord, e o Hakari é o MAIOR projeto de programação dele."
            ),
            inline=False,
        )
        embed.add_field(
            name="Escolha por onde começar",
            value=(
                "Só você pode usar os elementos neste painel — "
                "apenas o desenvolvedor ou você que tem acesso ao painel pode conceder acesso clicando em `Gerenciar acessos`."
            ),
            inline=False,
        )
        if self.bot.user:
            embed.set_thumbnail(url=self.bot.user.display_avatar.url)
        embed.set_image(url=self.banner_url())
        embed.set_footer(
            text="six seven"
        )
        return embed

    @staticmethod
    def banner_url() -> str:
        return FALLBACK_MENU_BANNER

    def invite_link(self, guild: discord.Guild) -> str:
        if guild.vanity_url:
            return guild.vanity_url
        return self.invites.get(guild.id, "Gerando convite...")

    async def ensure_invite(self, guild: discord.Guild) -> None:
        if guild.vanity_url or guild.id in self.invites:
            return
        for channel in guild.text_channels:
            permissions = channel.permissions_for(guild.me) if guild.me else None
            if permissions and permissions.create_instant_invite:
                try:
                    invite = await channel.create_invite(
                        max_age=0,
                        max_uses=0,
                        unique=False,
                        reason="Link exibido no painel de configuração do bot",
                    )
                    self.invites[guild.id] = invite.url
                    return
                except discord.HTTPException:
                    continue
        self.invites[guild.id] = "Sem permissão para gerar convite"

    def access_embed(self, guild: discord.Guild) -> discord.Embed:
        users = self.access_for(guild.id)
        mentions = "\n".join(f"<@{user_id}>" for user_id in users) or "Nenhum usuário adicional"
        embed = discord.Embed(
            title=f"Acessos do menu | {guild.name}",
            description=(
                f"**Desenvolvedor:** <@{DEVELOPER_ID}>\n"
                f"**Acesso neste servidor:**\n{mentions}"
            ),
            color=discord.Color.blurple(),
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        return embed

    def developer_monitoring_embed(self) -> discord.Embed:
        latency_ms = self.bot.latency * 1000
        latency = (
            f"{round(latency_ms)} ms"
            if math.isfinite(latency_ms)
            else "Indisponível"
        )
        status_name = next(
            (
                label
                for label, status in DEVELOPER_PRESENCE_STATUSES.values()
                if status == getattr(self.bot, "presence_status", discord.Status.idle)
            ),
            "Desconhecido",
        )
        embed = discord.Embed(
            title="Monitoramento do bot",
            description=(
                f"**Estado:** {'Conectado' if self.bot.is_ready() else 'Inicializando'} · "
                f"**Latência:** {latency} · "
                f"**Servidores:** {len(self.bot.guilds)} · **Status:** {status_name}"
            ),
            color=discord.Color.green()
            if self.bot.is_ready()
            else discord.Color.orange(),
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(
            name="Consumo do processo do bot",
            value=(
                f"**CPU:** {getattr(self.bot, 'process_cpu_percent', 0.0):.1f}%\n"
                f"**RAM:** {getattr(self.bot, 'process_memory_used_mb', 0.0):.1f} MB "
                f"({getattr(self.bot, 'process_memory_percent', 0.0):.2f}% da memória do host)"
            ),
            inline=False,
        )
        embed.add_field(
            name="Código em execução",
            value=(
                f"**Commit:** `{self.runtime_commit_sha or 'indisponível'}`\n"
                f"**Título:** {self.runtime_commit_title or 'Consultando metadados do commit…'}"
            ),
            inline=False,
        )
        embed.add_field(
            name="Repositório GitHub",
            value=f"{self.github_repository_url}",
            inline=False,
        )
        embed.set_footer(text="Atualização automática a cada 10 segundos")
        return embed

    def developer_components_embed(self) -> discord.Embed:
        def flatten_app_commands(
            commands_list: list[app_commands.Command | app_commands.Group],
            parents: str = "",
        ) -> list[str]:
            names: list[str] = []
            for command in commands_list:
                command_path = f"{parents}{command.name}"
                if isinstance(command, app_commands.Group):
                    names.extend(
                        flatten_app_commands(
                            command.commands,
                            f"{command_path} ",
                        )
                    )
                else:
                    names.append(f"/{command_path}")
            return names

        def fit_lines(lines: list[str], limit: int) -> str:
            included: list[str] = []
            length = 0
            for line in lines:
                addition = len(line) + (1 if included else 0)
                if length + addition > limit:
                    break
                included.append(line)
                length += addition
            omitted = len(lines) - len(included)
            if omitted:
                included.append(f"… e mais {omitted}")
            return "\n".join(included) or "Nenhum item carregado"

        cog_names = sorted(self.bot.cogs)
        prefix = (
            self.bot.command_prefix
            if isinstance(self.bot.command_prefix, str)
            else ","
        )
        command_names = flatten_app_commands(self.bot.tree.get_commands())
        command_names.extend(
            f"{prefix}{command.qualified_name}"
            for command in self.bot.walk_commands()
        )
        command_names = sorted(set(command_names), key=str.casefold)

        embed = discord.Embed(
            title="Cogs e comandos",
            description=(
                "TODOS os comandos e cogs carregados agora mesmo. Essa lista deve estar um pouco grande... né? ☠️"
            ),
            color=discord.Color.blurple(),
        )
        embed.add_field(
            name=f"Cogs carregadas ({len(cog_names)})",
            value=fit_lines([f"✅ `{name}`" for name in cog_names], 950),
            inline=False,
        )
        embed.add_field(
            name=f"Comandos registrados ({len(command_names)})",
            value=fit_lines(
                [f"✅ `{name}`" for name in command_names],
                2200,
            ),
            inline=False,
        )
        return embed

    @staticmethod
    def developer_actions_embed() -> discord.Embed:
        return discord.Embed(
            title="Ações do desenvolvedor",
            description=(
                "Escolha um botão para continuar. Ações destrutivas pedem confirmação. "
            ),
            color=discord.Color.red(),
        )

    async def execute_restricted_action(
        self,
        actor_id: int,
        action: str,
        command_name: str,
        target_guild_id: int | None = None,
    ) -> str:
        if actor_id != DEVELOPER_ID:
            raise PermissionError(f"**ACESSO NEGADO**: APENAS o {DEVELOPER_ID} pode acessar este comando.")
        if action == "shutdown":
            return "Encerrando o bot."
        if action == "hot_reload":
            return await self.bot.hot_reload_cogs()
        if action == "deploy_latest":
            if not RENDER_DEPLOY_HOOK_URL:
                raise RuntimeError(
                    "Configure a variável RENDER_DEPLOY_HOOK_URL no serviço do Render."
                )
            timeout = aiohttp.ClientTimeout(total=20)
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(RENDER_DEPLOY_HOOK_URL) as response:
                        if response.status < 200 or response.status >= 300:
                            raise RuntimeError(
                                f"O Render recusou o deploy (HTTP {response.status})."
                            )
                await self.bot.set_restarting_presence()
            except aiohttp.ClientError as error:
                raise RuntimeError(
                    "Não foi possível solicitar o deploy ao Render."
                ) from error
            return (
                "Deploy solicitado ao Render. O serviço buscará o commit mais "
                "recente da branch configurada e reiniciará o bot ao concluir."
            )
        if action in DEVELOPER_PRESENCE_STATUSES:
            label, status = DEVELOPER_PRESENCE_STATUSES[action]
            await self.bot.set_presence_status(status)
            return f"Status do bot alterado para **{label}**."
        if action == "leave_server":
            if target_guild_id is None:
                raise ValueError("Informe o servidor do qual o bot deve sair.")
            guild = self.bot.get_guild(target_guild_id)
            if guild is None:
                raise ValueError(
                    f"O bot não está conectado ao servidor `{target_guild_id}`."
                )
            await self.reset_guild_config(target_guild_id)
            self.invites.pop(target_guild_id, None)
            await guild.leave()
            return (
                f"O bot saiu de **{guild.name}** (`{target_guild_id}`); "
                "as configurações do `/menu`, permissões de acesso e imagens "
                "de boas-vindas desse servidor foram apagadas."
            )
        if action == "reset":
            if self.pool is not None:
                await self.pool.execute("DELETE FROM hakari_guild_config")
                await self.pool.execute("DELETE FROM hakari_welcome_assets")
            self.config.clear()
            shutil.rmtree(WELCOME_ASSETS_DIR, ignore_errors=True)
            await self.save()
            return "Configurações do painel e permissões de acesso resetadas em todos os servidores."
        if action == "sync":
            global_count, synced_guilds, total_guilds = (
                await self.bot.sync_all_slash_commands()
            )
            return (
                f"{global_count} comandos globais sincronizados e copiados para "
                f"{synced_guilds}/{total_guilds} servidores."
            )
        if action == "unsync":
            command = self.bot.tree.get_command(command_name)
            if command is None:
                raise ValueError(f"O comando `/{command_name}` não está registrado localmente.")
            self.bot.tree.remove_command(command_name)
            try:
                synced_commands = await self.bot.tree.sync()
                synced_guilds, total_guilds = (
                    await self.bot.sync_commands_to_all_guilds()
                )
            except Exception:
                self.bot.tree.add_command(command)
                await self.bot.tree.sync()
                await self.bot.sync_commands_to_all_guilds()
                raise
            return (
                f"`/{command_name}` removido globalmente e das guilds; "
                f"restam {len(synced_commands)} comandos globais. "
                f"Sincronização de guilds: {synced_guilds}/{total_guilds}."
            )
        raise ValueError("Ação restrita desconhecida.")

    async def reset_guild_config(self, guild_id: int) -> None:
        if self.pool is not None:
            async with self.pool.acquire() as connection:
                async with connection.transaction():
                    await connection.execute(
                        "DELETE FROM hakari_guild_config WHERE guild_id = $1",
                        guild_id,
                    )
                    await connection.execute(
                        "DELETE FROM hakari_welcome_assets WHERE guild_id = $1",
                        guild_id,
                    )

        self.config.pop(str(guild_id), None)
        for asset_key in (
            "welcome_thumbnail",
            "welcome_image",
            "welcome_author_icon",
        ):
            for suffix in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                asset_path = WELCOME_ASSETS_DIR / (
                    f"{guild_id}_{asset_key}{suffix}"
                )
                try:
                    asset_path.unlink()
                except FileNotFoundError:
                    pass
        await self.save()

    @app_commands.command(name="menu", description="Abre o painel avançado de configuração do servidor")
    @app_commands.guild_only()
    async def menu_command(self, interaction: discord.Interaction) -> None:
        if not self.can_access(interaction.user.id, interaction.guild_id):
            return await interaction.response.send_message(
                MENU_ACCESS_DENIED,
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.ensure_invite(interaction.guild)
        view = MenuView(self, interaction.guild_id, interaction.user.id)
        await interaction.followup.send(
            view=components_v2(
                view.embed(interaction.guild),
                view=view,
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="menu_admin",
        description="Abre o menu administrativo do servidor",
    )
    @app_commands.guild_only()
    async def administrator_menu_command(
        self, interaction: discord.Interaction
    ) -> None:
        if not has_native_administrator(interaction):
            return await interaction.response.send_message(
                MENU_ADMIN_ACCESS_DENIED,
                ephemeral=True,
            )
        view = AdministratorToolsView(self, interaction.guild_id)
        await interaction.response.send_message(
            view=components_v2(view.embed(), view=view),
            ephemeral=True,
        )

    @app_commands.command(
        name="menu_dev",
        description="Abre o menu exclusivo do desenvolvedor",
    )
    @app_commands.guild_only()
    async def developer_menu_command(
        self, interaction: discord.Interaction
    ) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                MENU_DEVELOPER_ACCESS_DENIED,
                ephemeral=True,
            )
        if interaction.guild is None:
            return await interaction.response.send_message(
                "Este menu só pode ser aberto dentro de um servidor.",
                ephemeral=True,
            )
        view = DeveloperToolsView(self, interaction.guild.id)
        await interaction.response.send_message(
            view=components_v2(
                view.embed(),
                view=view,
                hero_url=self.banner_url(),
            ),
            ephemeral=True,
        )
        view.start_monitoring(await interaction.original_response())

    @app_commands.command(name="menu_sync", description="Atualiza os comandos globais do bot")
    @app_commands.guild_only()
    async def sync_command(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != DEVELOPER_ID:
            return await interaction.response.send_message(
                "Achou mesmo que poderia usar essa interação só porque conseguiu acessar o menu de Desenvolvedor?", ephemeral=True
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            global_count, synced_guilds, total_guilds = (
                await self.bot.sync_all_slash_commands()
            )
        except discord.HTTPException as error:
            return await interaction.followup.send(
                f"Falha ao sincronizar comandos: {error}", ephemeral=True
            )
        await interaction.followup.send(
            f"{global_count} comandos globais sincronizados e copiados para "
            f"{synced_guilds}/{total_guilds} servidores.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Menu(bot))

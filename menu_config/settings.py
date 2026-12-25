from .modules import MODULES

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

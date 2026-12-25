import discord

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

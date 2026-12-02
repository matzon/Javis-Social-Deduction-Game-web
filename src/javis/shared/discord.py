"""Discord helpers shared by the game integrations."""

import discord


async def get_user(client: discord.Client, uid: int) -> discord.User:
    # get_user reads the bot's cache; fetch_user asks Discord if it isn't there.
    return client.get_user(uid) or await client.fetch_user(uid)

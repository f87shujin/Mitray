import discord
from discord.ext import commands
import httpx
import json
import asyncio
import logging
from pathlib import Path
from collections import defaultdict, deque
from typing import Dict, Deque, List, Tuple
from dotenv import load_dotenv
import os

class AI(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        load_dotenv()
        # NOTE: the key used to be hardcoded here and got committed to a public
        # repo. It has been removed — set DEEPSEEK_API_KEY in .env instead and
        # rotate the old key, since it should be considered leaked.
        self.api_key = os.getenv("DEEPSEEK_API_KEY")
        self.api_base = "https://api.deepseek.com/v1/chat/completions"
        self.model_name = "deepseek-chat"
        self.target_channel_id = None
        self.logger = logging.getLogger("mitray.ai")
        self._configured = False
        if not self.api_key:
            self.logger.warning("DEEPSEEK_API_KEY not set — AI chat disabled.")
        self.conversation_history: Dict[int, Deque[Tuple[str, str]]] = defaultdict(lambda: deque(maxlen=10))
        self.long_term_summary = None  # Optional summary of long-term memory

    def format_conversation_history(self, history: List[Tuple[str, str]]) -> str:
        """Format conversation history into a string"""
        formatted = ""
        for author, msg in history:
            formatted += f"{author}: {msg}\n"
        return formatted.strip()

    async def generate_response(self, prompt: str, channel_id: int, username: str) -> str:
        """Generate a response using DeepSeek API, with summary and last 10 turns as context."""
        try:
            # Add the new message to history before generating response
            self.conversation_history[channel_id].append((username, prompt))

            # Build context from last 35 messages (short-term memory)
            history = list(self.conversation_history[channel_id])[-35:]
            messages = [{"role": "system", "content": "You are Mitray, a helpful Discord AI assistant. You are friendly, helpful, and concise in your responses."}]

            for author, msg in history:
                role = "assistant" if author == "Mitray" else "user"
                messages.append({"role": role, "content": msg})

            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.api_base,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json"
                    },
                    json={
                        "model": self.model_name,
                        "messages": messages,
                        "max_tokens": 1024
                    },
                    timeout=30.0
                )
                response.raise_for_status()
                result = response.json()
                bot_response = result["choices"][0]["message"]["content"].strip()

                # Add bot's response to history
                self.conversation_history[channel_id].append(("Mitray", bot_response))

                return bot_response
        except Exception as e:
            self.logger.error(f"Error generating response: {e}")
            return "Sorry, I encountered an error while processing your request."

    async def load_channel_history(self, channel: discord.TextChannel, limit: int = 10) -> None:
        """Load recent message history from the channel including usernames, print for debug."""
        messages = []
        async for msg in channel.history(limit=limit):
            if msg.content:
                author = f"{msg.author.name}"
                messages.append((author, msg.content))
        messages.reverse()
        self.conversation_history[channel.id] = deque(messages, maxlen=10)

        self.logger.debug("Loaded %s history messages for channel %s",
                          len(self.conversation_history[channel.id]), channel.id)

    @commands.command(name="aistatus")
    async def ai_status(self, ctx: commands.Context):
        """Show whether the AI chat feature is configured and active."""
        configured_channel = self.bot.get_channel(self.target_channel_id) if self.target_channel_id else None
        embed = discord.Embed(title="🤖 AI status", color=0x5865F2)
        embed.add_field(name="API key", value="✅ set" if self.api_key else "❌ missing (DEEPSEEK_API_KEY)", inline=False)
        embed.add_field(name="Chat channel",
                        value=configured_channel.mention if configured_channel
                        else (f"❌ channel {self.target_channel_id} not found" if self.target_channel_id else "not configured"),
                        inline=False)
        embed.add_field(name="Model", value=self.model_name, inline=True)
        await ctx.send(embed=embed)

    @commands.Cog.listener()
    async def on_ready(self):
        """Configure once the bot is ready.

        NOTE: this is a *cog* listener on purpose. A @bot.event on_ready in
        setup() would overwrite the one registered in main.py, because
        discord.py stores events as plain attributes (one per name).
        """
        if self._configured:
            return
        self._configured = True
        channel_id = int(os.getenv("AI_CHANNEL_ID") or 1407544434408558774)
        try:
            await self.configure(channel_id=channel_id)
            self.logger.info("AI cog configured successfully")
        except Exception as e:
            self.logger.error("Failed to configure AI cog: %s", e)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # Ignore bot messages, messages from other channels, and command invocations
        if not self.api_key or self.target_channel_id is None:
            return
        if message.author.bot or message.channel.id != self.target_channel_id:
            return
        # Skip messages that look like bot commands (prefix in any casing)
        if message.content.lower().startswith("mit "):
            return

        try:
            async with message.channel.typing():
                response = await self.generate_response(
                    message.content, 
                    message.channel.id,
                    message.author.name
                )
                await message.reply(response)
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")

    async def configure(self, channel_id: int):
        """Configure the AI cog with necessary parameters"""
        self.target_channel_id = channel_id
        self.logger.info(f"AI configured for channel {channel_id} using DeepSeek")
        
        # Check if channel exists before loading history
        channel = self.bot.get_channel(channel_id)
        if channel is None:
            self.logger.error(f"Could not find channel with ID {channel_id}")
            return
            
        # Load channel history
        await self.load_channel_history(channel)

async def setup(bot: commands.Bot):
    await bot.add_cog(AI(bot))

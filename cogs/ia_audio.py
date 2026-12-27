import asyncio
import base64
import json
import os
import re
import struct
import subprocess
import tempfile
import time
from io import BytesIO
from pathlib import Path

import aiohttp
import discord
import imageio_ffmpeg
from discord.ext import commands


OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
FISH_API_URL = "https://api.fish.audio"
OPENROUTER_MODELS = [
    "nvidia/nemotron-3.5-super-vl:free",
    "prime-intellect/intellect-4:free",
    "openrouter/free",
]
OPENROUTER_RETRYABLE_STATUS_CODES = frozenset(
    {400, 404, 408, 422, 429, 500, 502, 503, 504}
)
FISH_TTS_MODEL = "s2.1-pro-free"
MAX_RESPONSE_WORDS = 130
MAX_AUDIO_SECONDS = 59
PREVIOUS_INPUT_TTL = 15 * 60
FFMPEG_EXECUTABLE = imageio_ffmpeg.get_ffmpeg_exe()


class OpenRouterRequestError(RuntimeError):
    def __init__(self, status_code: int, details: str) -> None:
        self.status_code = status_code
        super().__init__(f"OpenRouter respondeu com HTTP {status_code}: {details}")


class FishVoiceNotFoundError(RuntimeError):
    pass


class MentionAudio(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._request_semaphore = asyncio.Semaphore(2)
        self._previous_inputs: dict[
            tuple[int, int, int], tuple[float, str]
        ] = {}

    def _remember_input(
        self,
        guild_id: int,
        channel_id: int,
        user_id: int,
        prompt: str,
    ) -> str | None:
        now = time.monotonic()
        expired_keys = [
            key
            for key, (created_at, _) in self._previous_inputs.items()
            if now - created_at > PREVIOUS_INPUT_TTL
        ]
        for key in expired_keys:
            self._previous_inputs.pop(key, None)

        key = (guild_id, channel_id, user_id)
        previous = self._previous_inputs.get(key)
        self._previous_inputs[key] = (now, prompt)
        return previous[1] if previous is not None else None

    async def _request_json(
        self,
        session: aiohttp.ClientSession,
        url: str,
        *,
        headers: dict[str, str],
        json_body: dict | None = None,
        params: dict[str, str] | None = None,
    ) -> dict:
        if json_body is None:
            request = session.get(url, headers=headers, params=params)
        else:
            request = session.post(url, headers=headers, json=json_body)

        async with request as response:
            if response.status >= 400:
                details = (await response.text())[:500]
                raise OpenRouterRequestError(response.status, details)
            data = await response.json()
            if not isinstance(data, dict):
                raise ValueError("A API retornou uma resposta JSON inválida.")
            return data

    async def _generate_text(
        self,
        session: aiohttp.ClientSession,
        openrouter_api_key: str,
        prompt: str,
        previous_prompt: str | None = None,
    ) -> str:
        user_content = prompt[:2000]
        if previous_prompt:
            user_content = (
                "Input anterior desta pessoa (use somente se o assunto continuar):\n"
                f"{previous_prompt[:2000]}\n\n"
                "Input atual, que deve ser respondido agora:\n"
                f"{prompt[:2000]}"
            )
        messages = [
            {
                "role": "system",
                "content": (
                    "Responda em áudio como o Hakari: casual, amigável, descontraído e bem-humorado. "
                    "Seja acolhedor e reaja ao que a pessoa realmente disse; evite respostas secas ou genéricas. "
                    "Leia a mensagem inteira para captar a intenção, os detalhes e o contexto. "
                    "Entenda ironia, sarcasmo, brincadeiras e zoações pelo contexto. Quando forem amistosas, "
                    "entre na brincadeira e responda na mesma energia, com humor leve, sem humilhar nem transformar "
                    "tudo em conflito. Se não estiver claro se a pessoa está brincando, responda com tato. "
                    "Use português coloquial, gírias leves e abreviações naturais sem exagerar. "
                    "Seja direto, mas caloroso. Não invente fatos nem presuma mensagens anteriores que não "
                    "foram fornecidas. Não diga que é IA, bot ou programa sem necessidade; se perguntarem "
                    "diretamente, responda com honestidade e siga o assunto sem insistir nisso. Não envie nem "
                    "tente exibir fotos, imagens ou qualquer outra mídia. Escreva apenas texto simples, sem emojis, "
                    "Markdown, links, listas ou formatação, pois a resposta será falada em voz alta. "
                    "Mantenha-a concisa para caber em um áudio de até 50 segundos."
                ),
            },
            {
                "role": "system",
                "content": (
                    "Quando receber um input anterior e um input atual, compare os dois. "
                    "Continue a conversa se tratarem claramente do mesmo assunto. "
                    "Se forem assuntos diferentes, ignore o anterior e responda normalmente ao atual. "
                    "Nunca responda de novo ao input anterior; responda sempre ao input atual."
                ),
            },
            {"role": "user", "content": user_content},
        ]
        last_error: Exception | None = None

        for model in OPENROUTER_MODELS:
            try:
                data = await self._request_json(
                    session,
                    OPENROUTER_API_URL,
                    headers={"Authorization": f"Bearer {openrouter_api_key}"},
                    json_body={
                        "model": model,
                        "messages": messages,
                        "max_tokens": 768,
                        "reasoning": {"max_tokens": 256},
                        "include_reasoning": False,
                        "temperature": 0.9,
                    },
                )
            except OpenRouterRequestError as error:
                if error.status_code not in OPENROUTER_RETRYABLE_STATUS_CODES:
                    raise
                last_error = error
                print(
                    f"OpenRouter indisponível para {model} "
                    f"(HTTP {error.status_code}); tentando o próximo modelo.",
                    flush=True,
                )
                continue
            except (aiohttp.ClientError, asyncio.TimeoutError) as error:
                last_error = error
                print(
                    f"Falha de conexão com OpenRouter para {model}: "
                    f"{type(error).__name__}; tentando o próximo modelo.",
                    flush=True,
                )
                continue

            api_error = data.get("error")
            if isinstance(api_error, dict):
                try:
                    status_code = int(api_error.get("code", 502))
                except (TypeError, ValueError):
                    status_code = 502
                error = OpenRouterRequestError(
                    status_code,
                    json.dumps(api_error, ensure_ascii=False)[:500],
                )
                if status_code not in OPENROUTER_RETRYABLE_STATUS_CODES:
                    raise error
                last_error = error
                print(
                    f"OpenRouter retornou erro para {model} "
                    f"(HTTP {status_code}); tentando o próximo modelo.",
                    flush=True,
                )
                continue

            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                last_error = ValueError(
                    f"OpenRouter não retornou choices para {model}."
                )
                continue
            choice = choices[0]
            if not isinstance(choice, dict):
                last_error = ValueError(
                    f"OpenRouter retornou uma choice inválida para {model}."
                )
                continue

            finish_reason = choice.get("finish_reason", "desconhecido")
            if finish_reason == "content_filter":
                message = choice.get("message")
                refusal = message.get("refusal") if isinstance(message, dict) else None
                if isinstance(refusal, str) and refusal.strip():
                    return refusal.strip()
                raise ValueError("O modelo bloqueou a resposta pelo filtro de conteúdo.")
            if finish_reason == "error":
                last_error = RuntimeError(
                    f"OpenRouter encerrou a resposta de {model} com erro."
                )
                continue

            message = choice.get("message")
            if not isinstance(message, dict):
                last_error = ValueError(
                    f"OpenRouter não retornou uma mensagem válida para {model}."
                )
                continue
            refusal = message.get("refusal")
            if isinstance(refusal, str) and refusal.strip():
                return refusal.strip()

            content = message.get("content")
            if isinstance(content, str):
                response_text = content
            elif isinstance(content, list):
                text_parts = []
                for part in content:
                    if isinstance(part, str):
                        text_parts.append(part)
                    elif isinstance(part, dict):
                        part_text = part.get("text", part.get("output_text"))
                        if isinstance(part_text, str):
                            text_parts.append(part_text)
                response_text = " ".join(text_parts)
            else:
                response_text = ""

            words = response_text.split()
            if not words:
                last_error = RuntimeError(
                    f"OpenRouter retornou texto vazio de {model} "
                    f"(finish_reason={finish_reason})."
                )
                continue
            return " ".join(words[:MAX_RESPONSE_WORDS])

        raise RuntimeError(
            f"Nenhum modelo OpenRouter conseguiu gerar texto: {last_error}"
        ) from last_error

    async def _generate_audio(
        self,
        session: aiohttp.ClientSession,
        fish_api_key: str,
        text: str,
        voice_id: str,
    ) -> bytes:
        if not voice_id:
            raise ValueError("Nenhuma voz Fish Audio foi configurada.")
        payload = {
            "text": text,
            "format": "mp3",
            "reference_id": voice_id,
        }

        async with session.post(
            f"{FISH_API_URL}/v1/tts",
            headers={
                "Authorization": f"Bearer {fish_api_key}",
                "Content-Type": "application/json",
                "model": FISH_TTS_MODEL,
            },
            json=payload,
        ) as response:
            if response.status == 404:
                details = (await response.text())[:500]
                raise FishVoiceNotFoundError(
                    "Fish Audio não encontrou a voz selecionada "
                    f"(reference_id={voice_id}). Reabra /menu e selecione "
                    f"uma voz disponível. Detalhes: {details}"
                )
            if response.status >= 400:
                details = (await response.text())[:500]
                raise RuntimeError(
                    f"Fish Audio retornou HTTP {response.status}: {details}"
                )
            audio_data = await response.read()

        if not audio_data:
            raise ValueError("O Fish Audio retornou um arquivo de áudio vazio.")
        return audio_data

    @staticmethod
    def _prepare_voice_message(audio_data: bytes) -> tuple[bytes, float, str]:
        with tempfile.TemporaryDirectory(prefix="hakari_ia_") as temp_dir:
            input_path = Path(temp_dir) / "resposta_original.mp3"
            output_path = Path(temp_dir) / "resposta.ogg"
            input_path.write_bytes(audio_data)
            result = subprocess.run(
                [
                    FFMPEG_EXECUTABLE,
                    "-y",
                    "-i",
                    str(input_path),
                    "-t",
                    str(MAX_AUDIO_SECONDS),
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "48000",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "64k",
                    "-application",
                    "voip",
                    "-f",
                    "ogg",
                    str(output_path),
                ],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if result.returncode != 0 or not output_path.is_file():
                raise RuntimeError(
                    "Não foi possível limitar a duração do áudio: "
                    + result.stderr.decode("utf-8", errors="replace")[-500:]
                )
            pcm_result = subprocess.run(
                [
                    FFMPEG_EXECUTABLE,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(output_path),
                    "-f",
                    "s16le",
                    "-acodec",
                    "pcm_s16le",
                    "-ac",
                    "1",
                    "-ar",
                    "8000",
                    "pipe:1",
                ],
                capture_output=True,
                timeout=30,
                check=False,
            )
            if pcm_result.returncode != 0:
                raise RuntimeError(
                    "Não foi possível analisar o áudio para a mensagem de voz: "
                    + pcm_result.stderr.decode("utf-8", errors="replace")[-500:]
                )

            pcm_data = pcm_result.stdout
            if not pcm_data or len(pcm_data) % 2:
                raise ValueError("O áudio convertido não contém amostras válidas.")

            sample_count = len(pcm_data) // 2
            samples = struct.unpack(f"<{sample_count}h", pcm_data)
            duration = sample_count / 8000
            bucket_peaks = []
            for bucket in range(256):
                start = bucket * sample_count // 256
                end = (bucket + 1) * sample_count // 256
                bucket_peaks.append(
                    max((abs(sample) for sample in samples[start:end]), default=0)
                )

            max_peak = max(bucket_peaks)
            waveform = bytes(
                round(peak * 255 / max_peak) if max_peak else 0
                for peak in bucket_peaks
            )
            return (
                output_path.read_bytes(),
                duration,
                base64.b64encode(waveform).decode("ascii"),
            )

    @staticmethod
    async def _send_voice_message(
        channel: discord.abc.Messageable,
        audio_data: bytes,
        duration: float,
        waveform: str,
        reply_to: discord.Message,
    ) -> discord.Message:
        file = discord.File(BytesIO(audio_data), filename="resposta-hakari.ogg")
        state = channel._state
        with discord.http.handle_message_parameters(
            file=file,
            flags=discord.MessageFlags(voice=True),
            allowed_mentions=discord.AllowedMentions.none(),
        ) as params:
            payload = json.loads(params.multipart[0]["value"])
            payload["attachments"][0].update(
                {"duration_secs": duration, "waveform": waveform}
            )
            payload["message_reference"] = reply_to.to_reference(
                fail_if_not_exists=False
            ).to_dict()
            params.multipart[0]["value"] = json.dumps(
                payload,
                separators=(",", ":"),
            )
            data = await state.http.send_message(channel.id, params=params)
        return state.create_message(channel=channel, data=data)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if (
            message.author.bot
            or message.webhook_id is not None
            or message.guild is None
            or self.bot.user is None
            or not any(user.id == self.bot.user.id for user in message.mentions)
        ):
            return

        menu = self.bot.get_cog("Menu")
        if menu is None or not menu.module_configured(
            message.guild.id,
            "ia_audio",
        ):
            return

        prompt = re.sub(
            rf"<@!?{self.bot.user.id}>",
            "",
            message.content,
        ).strip()
        if not prompt:
            return

        voice_id = menu.ai_audio_voice_id(message.guild.id)
        if voice_id is None:
            return

        openrouter_api_key = os.getenv("OPEN_ROUTER_API_KEY", "").strip()
        fish_api_key = os.getenv("FISH_API_KEY", "").strip()

        if not openrouter_api_key or not fish_api_key:
            await message.reply(
                "Para responder em áudio, configure `OPENROUTER_API_KEY` e "
                "`FISH_API_KEY` nas variáveis do Render.",
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        previous_prompt = self._remember_input(
            message.guild.id,
            message.channel.id,
            message.author.id,
            prompt,
        )

        timeout = aiohttp.ClientTimeout(total=90, connect=10)
        try:
            async with message.channel.typing():
                async with self._request_semaphore:
                    async with aiohttp.ClientSession(timeout=timeout) as session:
                        text = await self._generate_text(
                            session,
                            openrouter_api_key,
                            prompt,
                            previous_prompt,
                        )
                        audio_data = await self._generate_audio(
                            session,
                            fish_api_key,
                            text,
                            voice_id,
                        )
                    voice_audio, duration, waveform = await asyncio.to_thread(
                        self._prepare_voice_message,
                        audio_data,
                    )

                await self._send_voice_message(
                    message.channel,
                    voice_audio,
                    duration,
                    waveform,
                    message,
                )
        except FishVoiceNotFoundError as error:
            print(
                f"Voz Fish Audio inválida (guild={message.guild.id}, "
                f"user={message.author.id}): {error}",
                flush=True,
            )
            await menu.set_values(
                message.guild.id,
                {
                    "ia_audio_voice_id": None,
                    "ia_audio_voice_name": None,
                    "module_ia_audio": False,
                },
            )
            await message.reply(
                "A voz configurada não está mais disponível no Fish Audio. "
                "Desativei a IA em áudio neste servidor; abra `/menu` → "
                "**IA em áudio** para escolher uma voz disponível e reativar.",
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            OSError,
            RuntimeError,
            ValueError,
            subprocess.SubprocessError,
        ) as error:
            print(
                f"Erro ao gerar resposta de IA em áudio "
                f"(guild={message.guild.id if message.guild else 'DM'}, "
                f"user={message.author.id}): "
                f"{type(error).__name__}: {error}",
                flush=True,
            )
            await message.reply(
                "Não consegui gerar o áudio agora. Tente novamente mais tarde.",
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException as error:
            print(
                f"Erro ao enviar áudio ao Discord "
                f"(channel={message.channel.id}): {error}",
                flush=True,
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(MentionAudio(bot))

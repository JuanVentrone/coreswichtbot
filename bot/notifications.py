from __future__ import annotations

import asyncio
import logging
from html import escape
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError

from bot.api import CoreSwitchClient
from bot.formatters import _normalize_contactor_state

logger = logging.getLogger(__name__)


class FarmStateNotifier:
    def __init__(
        self,
        bot: Bot,
        api: CoreSwitchClient,
        allowed_user_ids: frozenset[int],
        poll_seconds: float,
    ) -> None:
        self.bot = bot
        self.api = api
        self.allowed_user_ids = allowed_user_ids
        self.poll_seconds = poll_seconds
        self._known_state: str | None = None

    async def notify_users(self, text: str) -> None:
        for user_id in sorted(self.allowed_user_ids):
            try:
                await self.bot.send_message(user_id, text, parse_mode="HTML")
            except TelegramForbiddenError:
                logger.warning(
                    "No se pudo notificar al usuario %s: inicio el chat bloqueado",
                    user_id,
                )
            except Exception:
                logger.exception("No se pudo notificar al usuario %s", user_id)

    async def notify_action(self, on: bool, actor_name: str) -> None:
        state = "ENCENDIDA" if on else "APAGADA"
        icon = "🟢" if on else "🔴"
        await self.notify_users(
            f"{icon} <b>La granja fue {state}</b>\n"
            f"Acción ejecutada por: {escape(actor_name)}"
        )
        self._known_state = "ON" if on else "OFF"

    @staticmethod
    def state_from_status(status: dict[str, Any]) -> str | None:
        payload = status.get("contactors")
        contactors = payload if isinstance(payload, dict) else status
        states: list[str] = []

        for key in ("C1", "C2", "C3"):
            entry = contactors.get(key)
            if isinstance(entry, dict):
                states.append(_normalize_contactor_state(entry.get("state")))

        if not states:
            return None
        if all(state == "ON" for state in states):
            return "ON"
        if all(state == "OFF" for state in states):
            return "OFF"
        return None

    async def monitor(self) -> None:
        try:
            status = await self.api.general_status()
            self._known_state = self.state_from_status(status)
        except Exception:
            logger.exception("No se pudo establecer el estado inicial de la granja")

        while True:
            await asyncio.sleep(self.poll_seconds)
            try:
                status = await self.api.general_status()
                current_state = self.state_from_status(status)
                if (
                    current_state is not None
                    and self._known_state is not None
                    and current_state != self._known_state
                ):
                    on = current_state == "ON"
                    state = "ENCENDIDA" if on else "APAGADA"
                    icon = "🟢" if on else "🔴"
                    await self.notify_users(
                        f"{icon} <b>La granja fue {state}</b>\n"
                        "Cambio detectado automáticamente."
                    )
                if current_state is not None:
                    self._known_state = current_state
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("No se pudo comprobar el estado de la granja")

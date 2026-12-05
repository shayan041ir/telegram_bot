"""Keep unfinished Telegram forms across restarts of the single polling worker."""

import hashlib
import json
from dataclasses import astuple

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage

from database import SessionLocal, transaction
from models import Draft


class SQLStorage(BaseStorage):
    @staticmethod
    def key_id(key):
        return hashlib.sha256(json.dumps(astuple(key)).encode()).hexdigest()

    async def write(self, key, field, value):
        async with transaction() as s:
            rid = self.key_id(key)
            row = await s.get(Draft, rid, with_for_update=True)
            if row is None:
                if value in (None, "{}"):
                    return
                row = Draft(key=rid, state=None, data="{}")
                s.add(row)
            setattr(row, field, value)
            if row.state is None and row.data == "{}":
                await s.delete(row)

    async def set_state(self, key, state=None):
        await self.write(
            key, "state", state.state if isinstance(state, State) else state
        )

    async def get_state(self, key):
        async with SessionLocal() as s:
            row = await s.get(Draft, self.key_id(key))
            return row.state if row else None

    async def set_data(self, key, data):
        await self.write(key, "data", json.dumps(data, ensure_ascii=False))

    async def get_data(self, key):
        async with SessionLocal() as s:
            row = await s.get(Draft, self.key_id(key))
            return json.loads(row.data) if row else {}

    async def close(self):
        pass

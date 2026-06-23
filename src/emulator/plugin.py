from __future__ import annotations

import uuid
from typing import Any, Literal, TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.emulator import DeviceBase
    from auto_mas_core import PluginContext, PluginHttpRequest


DEFAULT_INSTANCE = {
    "name": "模拟器管理",
    "enabled": True,
    "config": {},
}


DEFAULT_OPTION = {"label": "未选择", "value": "-"}


class EmulatorService:
    def __init__(self, ctx: "PluginContext") -> None:
        self.ctx = ctx

    async def list_options(self) -> list[dict[str, Any]]:
        from app.core.config import Config

        data = [dict(DEFAULT_OPTION)]
        for uid, emulator in Config.EmulatorConfig.items():
            data.append({"label": emulator.get("Info", "Name"), "value": str(uid)})
        return data

    async def list_device_options(self, emulator_id: str | None) -> list[dict[str, Any]]:
        from app.core.config import Config

        normalized = str(emulator_id or "").strip()
        if not normalized or normalized == "-":
            return [dict(DEFAULT_OPTION)]

        emulator_uid = uuid.UUID(normalized)
        if Config.EmulatorConfig[emulator_uid].get("Info", "Type") == "general":
            return [dict(DEFAULT_OPTION)]

        data = [dict(DEFAULT_OPTION)]
        emulator = await self.get_instance(normalized)
        for index, device in (await emulator.getInfo(None)).items():
            data.append({"label": device.title, "value": index})
        return data

    async def get_instance(self, emulator_id: str) -> DeviceBase:
        from app.core.emulator_manager import EmulatorManager

        return await EmulatorManager.get_emulator_instance(emulator_id)

    async def get_config(self, emulator_id: str | None = None) -> tuple[list, dict]:
        from app.core.config import Config

        return await Config.get_emulator(emulator_id)

    async def add(self):
        from app.core.config import Config

        return await Config.add_emulator()

    async def update(self, emulator_id: str, data: dict[str, dict[str, Any]]) -> None:
        from app.core.config import Config

        await Config.update_emulator(emulator_id, data)

    async def delete(self, emulator_id: str) -> None:
        from app.core.config import Config

        await Config.del_emulator(emulator_id)

    async def reorder(self, index_list: list[str]) -> None:
        from app.core.config import Config

        await Config.reorder_emulator(index_list)

    async def operate(
        self,
        operate: Literal["open", "close", "show"],
        emulator_id: str,
        index: str,
    ) -> None:
        from app.core.emulator_manager import EmulatorManager

        await EmulatorManager.operate_emulator(operate, emulator_id, index)

    async def status(self, emulator_id: str | None = None) -> dict[str, Any]:
        from app.core.emulator_manager import EmulatorManager

        return await EmulatorManager.get_status(emulator_id)

    async def search_installed(self) -> list[dict[str, Any]]:
        from app.utils import search_all_emulators

        return await search_all_emulators()

    async def resolve_options_provider(
        self,
        *,
        options_provider: dict[str, Any],
        config_data: dict[str, Any],
    ) -> list[dict[str, Any]] | None:
        source = str(options_provider.get("source") or "").strip()
        if source == "emulator_options":
            return await self.list_options()
        if source != "emulator_device_options":
            return None

        selected_field = str(options_provider.get("selected_field") or "Emulator.Id")
        emulator_id = _get_nested(config_data, selected_field)
        return await self.list_device_options(str(emulator_id or ""))


def _get_nested(data: dict[str, Any], dotted_path: str) -> Any:
    current: Any = data
    for part in dotted_path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


class Plugin:
    provides = "emulator"

    def __init__(self, ctx: "PluginContext") -> None:
        self.ctx = ctx
        self.service: EmulatorService | None = None

    async def on_start(self) -> None:
        self.service = EmulatorService(self.ctx)
        self.ctx.set("emulator", self.service)
        self.ctx.page.register(
            id="emulators",
            path="/emulators",
            title="模拟器管理",
            menu_label="模拟器管理",
            icon="emulator",
            renderer="custom-element",
            frontend_plugin="emulator",
            element_tag="emulator-manager-page",
            section="main",
            order=40,
        )
        self.ctx.server.http("/emulator/get", self.handle_get, methods=["POST"])
        self.ctx.server.http("/emulator/add", self.handle_add, methods=["POST"])
        self.ctx.server.http("/emulator/update", self.handle_update, methods=["POST"])
        self.ctx.server.http("/emulator/delete", self.handle_delete, methods=["POST"])
        self.ctx.server.http("/emulator/order", self.handle_order, methods=["POST"])
        self.ctx.server.http("/emulator/operate", self.handle_operate, methods=["POST"])
        self.ctx.server.http("/emulator/status", self.handle_status, methods=["POST"])
        self.ctx.server.http("/emulator/search", self.handle_search, methods=["POST"])
        self.ctx.server.http("/emulator/options", self.handle_options, methods=["GET", "POST"])
        self.ctx.server.http("/emulator/device-options", self.handle_device_options, methods=["POST"])
        self.ctx.logger.info("emulator service started")

    async def on_stop(self, reason: str) -> None:
        self.ctx.logger.info(f"emulator plugin stopped, reason={reason}")

    def _require_service(self) -> EmulatorService:
        if self.service is None:
            raise RuntimeError("emulator service is unavailable")
        return self.service

    async def handle_get(self, request: "PluginHttpRequest") -> dict[str, Any]:
        body = request.json if isinstance(request.json, dict) else {}
        index, data = await self._require_service().get_config(body.get("emulatorId"))
        return {"code": 200, "status": "success", "message": "success", "index": index, "data": data}

    async def handle_add(self, request: "PluginHttpRequest") -> dict[str, Any]:
        _ = request
        uid, config = await self._require_service().add()
        return {
            "code": 200,
            "status": "success",
            "message": "success",
            "emulatorId": str(uid),
            "data": await config.toDict(),
        }

    async def handle_update(self, request: "PluginHttpRequest") -> dict[str, Any]:
        body = request.json if isinstance(request.json, dict) else {}
        await self._require_service().update(str(body.get("emulatorId") or ""), body.get("data") or {})
        return _ok()

    async def handle_delete(self, request: "PluginHttpRequest") -> dict[str, Any]:
        body = request.json if isinstance(request.json, dict) else {}
        await self._require_service().delete(str(body.get("emulatorId") or ""))
        return _ok()

    async def handle_order(self, request: "PluginHttpRequest") -> dict[str, Any]:
        body = request.json if isinstance(request.json, dict) else {}
        raw_index = body.get("indexList")
        await self._require_service().reorder(raw_index if isinstance(raw_index, list) else [])
        return _ok()

    async def handle_operate(self, request: "PluginHttpRequest") -> dict[str, Any]:
        body = request.json if isinstance(request.json, dict) else {}
        await self._require_service().operate(
            str(body.get("operate") or "open"),  # type: ignore[arg-type]
            str(body.get("emulatorId") or ""),
            str(body.get("index") or ""),
        )
        return _ok()

    async def handle_status(self, request: "PluginHttpRequest") -> dict[str, Any]:
        body = request.json if isinstance(request.json, dict) else {}
        data = await self._require_service().status(body.get("emulatorId"))
        return {"code": 200, "status": "success", "message": "success", "data": data}

    async def handle_search(self, request: "PluginHttpRequest") -> dict[str, Any]:
        _ = request
        emulators = await self._require_service().search_installed()
        return {"code": 200, "status": "success", "message": "success", "emulators": emulators}

    async def handle_options(self, request: "PluginHttpRequest") -> dict[str, Any]:
        _ = request
        return {"code": 200, "status": "success", "message": "success", "data": await self._require_service().list_options()}

    async def handle_device_options(self, request: "PluginHttpRequest") -> dict[str, Any]:
        body = request.json if isinstance(request.json, dict) else {}
        data = await self._require_service().list_device_options(body.get("emulatorId"))
        return {"code": 200, "status": "success", "message": "success", "data": data}


def _ok() -> dict[str, Any]:
    return {"code": 200, "status": "success", "message": "success"}

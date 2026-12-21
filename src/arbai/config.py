"""Persistent JSON configuration store for ArbAI."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterable, Literal

from arbai.models import AccountStrategyConfig, AppConfig


class ConfigStore:
    """Loads, updates, and atomically persists AppConfig in data/config.json."""

    def __init__(self, path: Path | str = Path("data/config.json")) -> None:
        self.path = Path(path)
        self._config: AppConfig = self._load_or_create()

    def _load_or_create(self) -> AppConfig:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            cfg = AppConfig()
            self._atomic_write(cfg)
            return cfg
        raw = self.path.read_text(encoding="utf-8")
        if not raw.strip():
            cfg = AppConfig()
            self._atomic_write(cfg)
            return cfg
        data = json.loads(raw)
        return AppConfig.model_validate(data)

    def _atomic_write(self, cfg: AppConfig) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        payload = cfg.model_dump_json(indent=2)
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self.path)

    @property
    def config(self) -> AppConfig:
        """Returns the current in-memory configuration."""
        return self._config

    def save(self) -> None:
        """Atomically writes the current configuration to disk."""
        self._atomic_write(self._config)

    def ensure_accounts(self, account_ids: Iterable[str]) -> bool:
        """Ensures default AccountStrategyConfig exists for each discovered account."""
        changed = False
        for account_id in account_ids:
            if account_id not in self._config.accounts:
                self._config.accounts[account_id] = AccountStrategyConfig(
                    account_id=account_id
                )
                changed = True
        if changed:
            self.save()
        return changed

    def get_account_config(self, account_id: str) -> AccountStrategyConfig:
        """Gets or initializes strategy config for a given account_id."""
        if account_id not in self._config.accounts:
            self._config.accounts[account_id] = AccountStrategyConfig(
                account_id=account_id
            )
            self.save()
        return self._config.accounts[account_id]

    def update_account_config(
        self, account_id: str, new_cfg: AccountStrategyConfig
    ) -> AccountStrategyConfig:
        """Updates and persists strategy config for a given account."""
        normalized = new_cfg.model_copy(update={"account_id": account_id})
        self._config.accounts[account_id] = normalized
        self.save()
        return normalized

    def update_global(
        self,
        *,
        data_source: Literal["playwright", "mcp"] | None = None,
        refresh_interval_sec: int | None = None,
        audio_alerts_enabled: bool | None = None,
    ) -> AppConfig:
        """Updates and persists global settings."""
        updates: dict[str, object] = {}
        if data_source is not None:
            if data_source not in ("playwright", "mcp"):
                raise ValueError(f"Unsupported data_source: {data_source}")
            updates["data_source"] = data_source
        if refresh_interval_sec is not None:
            updates["refresh_interval_sec"] = max(10, int(refresh_interval_sec))
        if audio_alerts_enabled is not None:
            updates["audio_alerts_enabled"] = bool(audio_alerts_enabled)
        if updates:
            self._config = self._config.model_copy(update=updates)
            self.save()
        return self._config

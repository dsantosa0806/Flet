from __future__ import annotations

import json
import os
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable


class AtomicJsonStore:
    def __init__(self, path: Path, default_factory: Callable[[], dict[str, Any]]):
        self.path = Path(path)
        self.default_factory = default_factory
        self._lock = threading.RLock()

    def read(self) -> dict[str, Any]:
        with self._lock:
            if not self.path.exists():
                data = self.default_factory()
                self.write(data)
                return deepcopy(data)

            try:
                with self.path.open("r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if not isinstance(data, dict):
                    raise ValueError("O JSON raiz deve ser um objeto.")
                return data
            except Exception:
                # Preserva o arquivo inválido para diagnóstico e recria o padrão.
                try:
                    backup = self.path.with_suffix(self.path.suffix + ".corrompido")
                    os.replace(self.path, backup)
                except Exception:
                    pass

                data = self.default_factory()
                self.write(data)
                return deepcopy(data)

    def write(self, data: dict[str, Any]) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")

            with temporary.open("w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except Exception:
                    pass

            os.replace(temporary, self.path)

    def delete(self) -> None:
        with self._lock:
            self.path.unlink(missing_ok=True)

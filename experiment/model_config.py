"""Read only the project-local model settings, without making a network request."""
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values

ENV_PATH = Path(__file__).resolve().with_name(".env")


@dataclass(frozen=True)
class ModelConfig:
    model_name: str
    base_url: str = field(repr=False)
    api_key: str = field(repr=False)


def load_config(path=ENV_PATH):
    if not path.is_file():
        raise ValueError("找不到实验目录的 .env 文件")
    settings = dotenv_values(path, interpolate=False, encoding="utf-8")
    keys = ("MODEL_NAME", "BASE_URL", "API_KEY")
    values = [(settings.get(key) or "").strip() for key in keys]
    missing = [k for k, v in zip(keys, values) if not v]
    if missing:
        raise ValueError("尚未填写 " + "、".join(missing))
    try:
        endpoint = urlsplit(values[1])
        ok = (endpoint.scheme in ("http", "https") and endpoint.hostname
              and endpoint.username is None and endpoint.password is None)
    except ValueError:
        ok = False
    if not ok:
        raise ValueError("请检查 BASE_URL 的格式")
    return ModelConfig(*values)


if __name__ == "__main__":
    try:
        load_config()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print("配置已填写。仅检查本地格式，未发送请求。")

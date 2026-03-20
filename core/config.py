import yaml
import os
from pathlib import Path

_config = None
_config_path = "config.yaml"
_last_mtime = 0

def load_config(path="config.yaml"):
    global _config, _config_path, _last_mtime
    _config_path = path
    with open(path) as f:
        _config = yaml.safe_load(f)
    _last_mtime = os.path.getmtime(path)
    return _config

def get_config():
    global _config, _last_mtime
    if _config is None:
        return load_config()
    try:
        current_mtime = os.path.getmtime(_config_path)
        if current_mtime > _last_mtime:
            _last_mtime = current_mtime
            with open(_config_path) as f:
                _config = yaml.safe_load(f)
    except OSError:
        pass
    return _config

def save_config(data: dict = None):
    global _config
    if data:
        _config = data
    with open(_config_path, "w") as f:
        yaml.dump(_config, f, default_flow_style=False, sort_keys=False, allow_unicode=True)

def update_user_fields(fields: dict):
    cfg = get_config()
    for key, value in fields.items():
        if "." in key:
            parts = key.split(".")
            target = cfg
            for p in parts[:-1]:
                target = target.setdefault(p, {})
            target[parts[-1]] = value
        else:
            cfg["user"][key] = value
    save_config(cfg)

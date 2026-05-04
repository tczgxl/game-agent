from importlib import import_module as _import_module

_module = _import_module("browser.webpage_reader")
globals().update({name: value for name, value in _module.__dict__.items() if name != "__builtins__"})

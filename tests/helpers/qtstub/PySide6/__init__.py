import sys, types
from unittest.mock import MagicMock

class _Sig:
    def __init__(self, *a): self.handlers=[]; 
    def __set_name__(self, owner, name): self.name=name
    def __get__(self, obj, owner=None):
        if obj is None: return self
        d = obj.__dict__.setdefault('_sigs', {})
        if self.name not in d:
            b = types.SimpleNamespace(handlers=[])
            b.connect = lambda fn, *a, b=b: b.handlers.append(fn)
            b.emit = lambda *a, b=b: [h(*a) for h in list(b.handlers)]
            d[self.name] = b
        return d[self.name]

def _slot(*a, **k):
    return (lambda f: f)

class _Meta(type):
    def __getattr__(cls, name):
        if name.startswith('__'): raise AttributeError(name)
        return MagicMock()
class _Base(metaclass=_Meta):
    def __init__(self, *a, **k): pass
    # أحداث QWidget التي يستدعيها الكود عبر super(): في Qt الحقيقي موجودة دائمًا
    def hideEvent(self, event): pass
    def showEvent(self, event): pass
    def __getattr__(self, name):
        if name.startswith('__'): raise AttributeError(name)
        m = MagicMock(); object.__setattr__(self, name, m); return m

_enums = MagicMock()
def _make_mod(name):
    mod = types.ModuleType(name)
    def __getattr__(attr):
        if attr == 'Signal': return _Sig
        if attr == 'Slot': return _slot
        if attr == 'Qt': return MagicMock()
        if attr[0].isupper():
            cls = type(attr, (_Base,), {})
            setattr(mod, attr, cls); return cls
        raise AttributeError(attr)
    mod.__getattr__ = __getattr__
    return mod
for n in ('QtCore','QtGui','QtWidgets'):
    sys.modules['PySide6.'+n] = _make_mod('PySide6.'+n)
    setattr(sys.modules[__name__], n, sys.modules['PySide6.'+n])

#!/usr/bin/env python3
"""Gerenciador de Tarefas no estilo Windows 11 para Linux Mint 22 XFCE (GTK 3)."""

from collections import deque
import ctypes
import glob
import math
import os
import pwd
import re
import shlex
import shutil
import signal
import subprocess
import sys

_i18n_dirs = (
    os.environ.get("WIN11_LIB"),
    os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "settings-lib")),
    os.path.expanduser("~/.local/share/win11-settings"),
)
for _d in _i18n_dirs:
    if _d and os.path.isfile(os.path.join(_d, "i18n.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
        break
try:
    from i18n import t as _t
except ImportError:
    def _t(texto):
        return texto
import tempfile
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

try:
    gi.require_version("GdkX11", "3.0")
    from gi.repository import GdkX11
except (ValueError, ImportError):
    GdkX11 = None

try:
    _libc = ctypes.CDLL("libc.so.6")
    _libc.mallopt(-3, 1 << 20)
except (OSError, AttributeError):
    _libc = None

_START_MONO = time.monotonic()
_MY_UID = os.getuid()
_MY_PID = os.getpid()
_CLK_TCK = os.sysconf("SC_CLK_TCK")
_PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")
_NCPU = max(1, os.cpu_count() or 1)

UPDATE_INTERVAL_MS = 2000
HISTORY_LEN = 60
CLOSE_WAIT_MS = 5000
ICON_SIZE = 16
ICON_CACHE_MAX = 256

# Ancestrais nos quais o agrupamento de processos nunca deve subir
_PASTAS_COMUNS = frozenset({
    "/", "/usr", "/bin", "/sbin", "/usr/bin", "/usr/sbin", "/usr/local/bin", "/usr/games",
    "/usr/lib", "/usr/libexec", "/usr/lib/x86_64-linux-gnu", "/opt", "/snap/bin",
    os.path.expanduser("~"), os.path.expanduser("~/.local/bin"),
})
_NEVER_CLIMB = frozenset({
    "init", "systemd", "lightdm", "xfce4-session", "xfwm4", "xfce4-panel",
    "xfsettingsd", "xfdesktop", "xfconfd", "dbus", "dbus-daemon", "dbus-broker",
    "dbus-launch", "sh", "bash", "dash", "zsh", "fish", "ash", "ksh", "csh",
    "win11_start", "win11-start", "xfce4-appfinder", "gvfsd", "at-spi-bus-launcher",
    "xdg-desktop-portal", "python3", "python", "env", "sudo", "su",
})

# Processos essenciais da sessao que nao podem ser finalizados
# Inclui nomes cortados em 15 letras (limite de /proc/<pid>/comm)
_ESSENTIAL_PROCS = frozenset({
    "xfce4-session", "xfwm4", "xfsettingsd", "xfdesktop", "xfce4-panel",
    "xfconfd", "xorg", "lightdm", "systemd", "dbus-daemon", "dbus-broker",
    "pipewire", "wireplumber", "gnome-keyring-daemon", "gnome-keyring-d",
})

# Nomes amigaveis de exibicao para processos conhecidos do sistema (por comm/exe)
_SYSTEM_FRIENDLY_NAMES = {
    "xfwm4": "Gerenciador de Janelas",
    "xfce4-panel": "Barra de Tarefas",
    "xfdesktop": "Área de Trabalho",
    "xfsettingsd": "Serviço de Configurações",
    "xfconfd": "Serviço de Preferências",
    "dbus-daemon": "Barramento do Sistema (D-Bus)",
    "pipewire": "Serviço de Áudio",
    "wireplumber": "Serviço de Áudio",
    "xorg": "Servidor Gráfico",
    "networkmanager": "Rede",
    "nm-applet": "Ícone de Rede",
    "gnome-keyring-daemon": "Chaveiro de Senhas",
    "gnome-keyring-d": "Chaveiro de Senhas",
    "xfce4-clipman": "Histórico da Área de Transferência",
    "xfce4-power-manager": "Gerenciador de Energia",
    "xfce4-power-man": "Gerenciador de Energia",
    "light-locker": "Bloqueio de Tela",
    "wrapper-2.0": "Item da Barra de Tarefas",
    "xfce4-notifyd": "Notificações",
}

# Itens de inicializacao que pedem confirmacao extra ao desabilitar
_ESSENTIAL_AUTOSTART = (
    "xfsettingsd", "polkit", "keyring", "light-locker",
    "xfce4-power-manager", "nm-applet", "win11-start",
)

# Nomes amigaveis para scripts proprios do ambiente
_SCRIPT_FRIENDLY_NAMES = {
    "win11_start": ("Menu Iniciar", "view-app-grid"),
    "win11-start": ("Menu Iniciar", "view-app-grid"),
    "win11-settings": ("Configurações", "preferences-system"),
    "app_settings": ("Configurações", "preferences-system"),
    "win11-explorer": ("Explorador de Arquivos", "system-file-manager"),
    "win11_explorer": ("Explorador de Arquivos", "system-file-manager"),
    "win11-tarefas": ("Gerenciador de Tarefas", "org.xfce.taskmanager"),
    "win11_tarefas": ("Gerenciador de Tarefas", "org.xfce.taskmanager"),
    "win11-painel-de-controle": ("Painel de Controle", "preferences-system"),
    "win11-este-computador": ("Este Computador", "computer"),
    "win11-programas-e-recursos": ("Programas e Recursos", "system-software-install"),
}

_INTERPRETERS = frozenset({
    "python", "python3", "python3.12", "python3.11", "bash", "sh", "dash",
    "zsh", "perl", "ruby", "node", "nodejs", "env",
})

_SECRET_NAME_PAT = r"(?:password|passwd|token|api[-_]?key|key|secret)"
_SECRET_OPT_RE = re.compile(rf"(?i)^--?(?:.*[-_])?{_SECRET_NAME_PAT}$")
_SECRET_EQ_RE = re.compile(
    rf"(?i)^(--?(?:.*[-_])?{_SECRET_NAME_PAT}|[a-z0-9_.-]*{_SECRET_NAME_PAT})=(.*)$",
    re.DOTALL,
)
_SECRET_URL_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:@/\s]+:)([^@]+)(@)")

_TINT_LEVELS = (
    None,       # 0: sem fundo
    "#eef6fc",  # 1: baixo
    "#d6eaf9",  # 2: medio
    "#b8dbf5",  # 3: alto
    "#93c6ee",  # 4: muito alto
)

_STATE_LABELS = {
    "R": "Em execução",
    "S": "Em execução",
    "D": "Aguardando disco",
    "I": "Ocioso",
    "T": "Suspenso",
    "t": "Suspenso",
    "Z": "Zumbi",
    "X": "Encerrado",
}

CSS = b"""
window.win11-tm {
    background-color: #f3f3f3;
    color: #1f1f1f;
}
.tm-sidebar {
    background-color: #f3f3f3;
}
.tm-sidebar list,
.tm-sidebar list row {
    background-color: transparent;
    border: none;
    border-radius: 5px;
    padding: 2px 2px;
    margin: 1px 0;
    color: #1f1f1f;
}
.tm-sidebar list row:hover {
    background-color: #eaeaea;
}
.tm-sidebar list row:selected,
.tm-sidebar list row:selected:hover {
    background-color: #e6e6e6;
}
.tm-nav-indicator {
    background-color: transparent;
    border-radius: 2px;
}
.tm-sidebar list row:selected .tm-nav-indicator {
    background-color: #0067c0;
}
.tm-card-panel {
    background-color: #ffffff;
    border: 1px solid #e2e2e2;
    border-radius: 8px;
}
.tm-page-title {
    font-size: 20px;
    font-weight: 600;
    color: #1f1f1f;
}
.tm-search {
    background-color: #ffffff;
    border: 1px solid #d6d6d6;
    border-bottom: 1px solid #8a8a8a;
    border-radius: 4px;
    padding: 4px 8px;
    box-shadow: none;
}
.tm-search:focus {
    border-bottom: 2px solid #0067c0;
}
button.tm-btn {
    background-color: #ffffff;
    background-image: none;
    border: 1px solid #d4d4d4;
    border-radius: 4px;
    padding: 5px 12px;
    color: #1f1f1f;
    box-shadow: none;
}
button.tm-btn:hover {
    background-color: #f0f0f0;
    border-color: #c2c2c2;
}
button.tm-btn:disabled {
    color: #8a8a8a;
    background-color: #f5f5f5;
}
button.tm-btn-primary {
    background-color: #0067c0;
    background-image: none;
    border: 1px solid #005a9e;
    color: #ffffff;
}
button.tm-btn-primary:hover {
    background-color: #005a9e;
}
.tm-footer-bar {
    background-color: #f7f7f7;
    border-top: 1px solid #e5e5e5;
    border-bottom-left-radius: 8px;
    border-bottom-right-radius: 8px;
}
treeview.tm-tree {
    background-color: #ffffff;
    color: #1f1f1f;
}
treeview.tm-tree:selected {
    background-color: #cce4f7;
    color: #1f1f1f;
}
treeview.tm-tree header button {
    background-color: #fbfbfb;
    background-image: none;
    border: none;
    border-bottom: 1px solid #e5e5e5;
    border-right: 1px solid #efefef;
    padding: 4px 6px;
    color: #333333;
}
treeview.tm-tree header button:hover {
    background-color: #f0f0f0;
}
.tm-col-hdr-val {
    font-size: 13px;
    font-weight: 600;
    color: #1f1f1f;
}
.tm-col-hdr-lbl {
    font-size: 11px;
    color: #5f5f5f;
}
.tm-perf-list,
.tm-perf-list row {
    background-color: transparent;
    border: none;
    border-radius: 6px;
    padding: 4px 6px;
    margin: 2px 0;
}
.tm-perf-list row:hover {
    background-color: #f2f2f2;
}
.tm-perf-list row:selected {
    background-color: #e6f0fa;
}
.tm-perf-title {
    font-size: 20px;
    font-weight: 600;
    color: #1f1f1f;
}
.tm-perf-model {
    font-size: 13px;
    color: #5f5f5f;
}
.tm-metric-lbl {
    font-size: 11px;
    color: #606060;
}
.tm-metric-val {
    font-size: 17px;
    font-weight: 600;
    color: #1f1f1f;
}
.tm-card-name {
    font-size: 12.5px;
    font-weight: 600;
    color: #1f1f1f;
}
.tm-card-sub {
    font-size: 11px;
    color: #5f5f5f;
}
.tm-divider {
    background-color: #e5e5e5;
}
.tm-status-msg {
    font-size: 11.5px;
    color: #5f5f5f;
}
"""


# ---------------------------------------------------------------------------
# Utilitarios de formatacao e seguranca
# ---------------------------------------------------------------------------

def _fmt_pt(val: float, decimals: int = 1) -> str:
    return f"{val:.{decimals}f}".replace(".", ",")


def _fmt_mb(mb: float) -> str:
    return f"{_fmt_pt(max(0.0, mb), 1)} MB"


def _fmt_mbs(mbs: float) -> str:
    return f"{_fmt_pt(max(0.0, mbs), 1)} MB/s"


def _fmt_pct(pct: float, decimals: int = 0) -> str:
    pct = max(0.0, min(100.0, pct))
    return f"{_fmt_pt(pct, decimals)}%"


def _fmt_gb(gib: float) -> str:
    return f"{_fmt_pt(max(0.0, gib), 1)} GB"


def _fmt_rate_bits(bps: float) -> str:
    """Formata bytes/s como Kbps ou Mbps."""
    bits = max(0.0, bps) * 8.0
    if bits >= 1_000_000.0:
        return f"{_fmt_pt(bits / 1_000_000.0, 1)} Mbps"
    return f"{_fmt_pt(bits / 1_000.0, 0)} Kbps"


def _fmt_uptime(seconds: float) -> str:
    s = max(0, int(seconds))
    days, s = divmod(s, 86400)
    hours, s = divmod(s, 3600)
    mins, secs = divmod(s, 60)
    return f"{days}:{hours:02d}:{mins:02d}:{secs:02d}"


def _tint_cpu(pct: float) -> str | None:
    if pct >= 40.0:
        return _TINT_LEVELS[4]
    if pct >= 15.0:
        return _TINT_LEVELS[3]
    if pct >= 5.0:
        return _TINT_LEVELS[2]
    if pct >= 0.5:
        return _TINT_LEVELS[1]
    return None


def _tint_mem(mb: float) -> str | None:
    if mb >= 600.0:
        return _TINT_LEVELS[4]
    if mb >= 300.0:
        return _TINT_LEVELS[3]
    if mb >= 100.0:
        return _TINT_LEVELS[2]
    if mb >= 15.0:
        return _TINT_LEVELS[1]
    return None


def _tint_disk(mbs: float) -> str | None:
    if mbs >= 50.0:
        return _TINT_LEVELS[4]
    if mbs >= 10.0:
        return _TINT_LEVELS[3]
    if mbs >= 1.0:
        return _TINT_LEVELS[2]
    if mbs >= 0.05:
        return _TINT_LEVELS[1]
    return None


def _mask_argv(argv: list[str]) -> str:
    if not argv:
        return ""
    masked: list[str] = []
    mask_next = False
    for arg in argv:
        if mask_next:
            masked.append("***")
            mask_next = False
            continue
        m_eq = _SECRET_EQ_RE.match(arg)
        if m_eq:
            masked.append(f"{m_eq.group(1)}=***")
            continue
        arg_clean = _SECRET_URL_RE.sub(r"\1***\3", arg)
        masked.append(arg_clean)
        if _SECRET_OPT_RE.match(arg):
            mask_next = True
    return " ".join(masked).strip()


def _lookup_system_friendly_name(comm: str, exe_name: str) -> str | None:
    for cand in (exe_name, comm):
        low = (cand or "").lower()
        if not low:
            continue
        if low in _SYSTEM_FRIENDLY_NAMES:
            return _SYSTEM_FRIENDLY_NAMES[low]
        if low.startswith("gvfsd"):
            return "Serviço de Arquivos"
    return None


def _read_text(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read().strip()
    except OSError:
        return default


def _ler_proc(path: str) -> str:
    """Leitura curta e barata de /proc (sem as camadas de texto do open)."""
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    try:
        return os.read(fd, 4096).decode("utf-8", "ignore")
    finally:
        os.close(fd)


def _is_essential_proc(pid: int, comm: str, exe_name: str = "") -> bool:
    if pid == _MY_PID or pid <= 1:
        return True
    for candidate in (comm, exe_name):
        low = (candidate or "").lower()
        if low in _ESSENTIAL_PROCS or low.startswith("polkit"):
            return True
    return False


def _read_proc_stat_basic(pid: int) -> tuple[int, int, str, int, int, int, int, int] | None:
    """Retorna (ppid, starttime, state, utime, stime, num_threads, starttime_dup, uid) ou None."""
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="ascii", errors="ignore") as fh:
            data = fh.read()
        lp = data.find("(")
        rp = data.rfind(")")
        if lp == -1 or rp == -1 or rp <= lp:
            return None
        rest = data[rp + 2:].split()
        if len(rest) < 20:
            return None
        state = rest[0]
        ppid = int(rest[1])
        utime = int(rest[11])
        stime = int(rest[12])
        num_threads = int(rest[17])
        starttime = int(rest[19])
        uid = os.stat(f"/proc/{pid}").st_uid
        return ppid, starttime, state, utime, stime, num_threads, starttime, uid
    except (OSError, ValueError, IndexError):
        return None


def _verify_pid_identity(pid: int, expected_starttime: int) -> tuple[bool, str]:
    """Confere antes de cada sinal: pid > 1, mesmo starttime e usuario atual."""
    if pid <= 1 or pid == _MY_PID:
        return False, "Este processo é essencial e não pode ser finalizado."
    st = _read_proc_stat_basic(pid)
    if st is None:
        return False, "O processo já foi encerrado."
    _ppid, starttime, _state, _ut, _st, _thr, _st2, uid = st
    if starttime != expected_starttime:
        return False, "O PID foi reutilizado por outro processo."
    if uid != _MY_UID:
        return False, "Este processo é do sistema."
    return True, ""


# ---------------------------------------------------------------------------
# Indice de aplicativos (.desktop) e cache de icones
# ---------------------------------------------------------------------------

class AppIndex:
    """Mapeia executaveis/WM_CLASS/ids para nome amigavel e icone (montado uma vez)."""

    def __init__(self) -> None:
        self.by_wmclass: dict[str, tuple[str, object]] = {}
        self.by_exec: dict[str, tuple[str, object]] = {}
        self.by_id: dict[str, tuple[str, object]] = {}
        self._icon_cache: dict[str, object] = {}
        self._theme = Gtk.IconTheme.get_default()
        self._build()

    def _build(self) -> None:
        try:
            apps = Gio.AppInfo.get_all()
        except Exception:
            apps = []
        for app in apps:
            try:
                name = app.get_display_name() or app.get_name() or ""
                if not name:
                    continue
                gicon = app.get_icon()
                aid = (app.get_id() or "").lower()
                if aid.endswith(".desktop"):
                    aid_base = aid[:-8]
                else:
                    aid_base = aid
                if aid_base and aid_base not in self.by_id:
                    self.by_id[aid_base] = (name, gicon)

                exe = app.get_executable() or ""
                exe_base = os.path.basename(exe).lower()
                if exe_base and exe_base not in _INTERPRETERS:
                    if exe_base not in self.by_exec:
                        self.by_exec[exe_base] = (name, gicon)

                if hasattr(app, "get_startup_wm_class"):
                    wmc = (app.get_startup_wm_class() or "").strip().lower()
                    if wmc and wmc not in self.by_wmclass:
                        self.by_wmclass[wmc] = (name, gicon)
            except Exception:
                continue

    def match(self, key: str, wm_classes: tuple[str, ...] = ()) -> tuple[str | None, object]:
        for wmc in wm_classes:
            low = wmc.lower()
            if low in self.by_wmclass:
                return self.by_wmclass[low]
            if low in self.by_id:
                return self.by_id[low]
            if low in self.by_exec:
                return self.by_exec[low]

        klow = (key or "").lower()
        if klow in _SCRIPT_FRIENDLY_NAMES:
            friendly, icon_name = _SCRIPT_FRIENDLY_NAMES[klow]
            return friendly, icon_name
        if klow in self.by_exec:
            return self.by_exec[klow]
        if klow in self.by_id:
            return self.by_id[klow]
        if klow in self.by_wmclass:
            return self.by_wmclass[klow]
        return None, None

    def get_pixbuf(self, icon_obj, size: int = ICON_SIZE):
        if icon_obj is None:
            cache_key = f"__default__:{size}"
        elif isinstance(icon_obj, str):
            cache_key = f"s:{icon_obj}:{size}"
        else:
            try:
                cache_key = f"g:{icon_obj.to_string()}:{size}"
            except Exception:
                cache_key = f"__default__:{size}"

        if cache_key in self._icon_cache:
            return self._icon_cache[cache_key]

        pb = None
        if self._theme is not None:
            try:
                if isinstance(icon_obj, str):
                    if os.path.isabs(icon_obj) and os.path.isfile(icon_obj):
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                            icon_obj, size, size, True
                        )
                    else:
                        pb = self._theme.load_icon(
                            icon_obj, size, Gtk.IconLookupFlags.FORCE_SIZE
                        )
                elif icon_obj is not None:
                    info = self._theme.lookup_by_gicon(
                        icon_obj, size, Gtk.IconLookupFlags.FORCE_SIZE
                    )
                    if info is not None:
                        pb = info.load_icon()
            except Exception:
                pb = None

            if pb is None:
                try:
                    pb = self._theme.load_icon(
                        "application-x-executable", size, Gtk.IconLookupFlags.FORCE_SIZE
                    )
                except Exception:
                    pb = None

        if len(self._icon_cache) >= ICON_CACHE_MAX:
            self._icon_cache.clear()
        self._icon_cache[cache_key] = pb
        return pb


# ---------------------------------------------------------------------------
# Rastreamento de janelas X11 (ctypes + libX11, sem subprocess)
# ---------------------------------------------------------------------------

class _XClientMessageData(ctypes.Union):
    _fields_ = [
        ("b", ctypes.c_char * 20),
        ("s", ctypes.c_short * 10),
        ("l", ctypes.c_long * 5),
    ]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("message_type", ctypes.c_ulong),
        ("format", ctypes.c_int),
        ("data", _XClientMessageData),
    ]


_XErrorHandlerFunc = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


class X11WindowTracker:
    """Le janelas via _NET_CLIENT_LIST sem derrubar o app em BadWindow."""

    def __init__(self) -> None:
        self._x11 = None
        self._dpy = None
        self._root = 0
        self._err_cb = _XErrorHandlerFunc(lambda _dpy, _ev: 0)
        self._atoms: dict[str, int] = {}
        try:
            x11 = ctypes.CDLL("libX11.so.6")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            x11.XInternAtom.restype = ctypes.c_ulong
            x11.XGetWindowProperty.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_void_p),
            ]
            x11.XGetWindowProperty.restype = ctypes.c_int
            x11.XFree.argtypes = [ctypes.c_void_p]
            x11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
            x11.XSetErrorHandler.restype = ctypes.c_void_p
            x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
            x11.XSendEvent.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int,
                ctypes.c_long, ctypes.POINTER(_XClientMessageEvent),
            ]
            x11.XSendEvent.restype = ctypes.c_int
            x11.XFlush.argtypes = [ctypes.c_void_p]

            dpy = x11.XOpenDisplay(None)
            if not dpy:
                return
            self._x11 = x11
            self._dpy = dpy
            self._root = x11.XDefaultRootWindow(dpy)
            atom_names = (
                "_NET_CLIENT_LIST",
                "_NET_WM_PID",
                "_NET_WM_NAME",
                "WM_NAME",
                "WM_CLASS",
                "_NET_WM_WINDOW_TYPE",
                "_NET_WM_WINDOW_TYPE_DOCK",
                "_NET_WM_WINDOW_TYPE_DESKTOP",
                "_NET_WM_WINDOW_TYPE_SPLASH",
                "_NET_WM_WINDOW_TYPE_MENU",
                "_NET_WM_WINDOW_TYPE_TOOLTIP",
                "_NET_CLOSE_WINDOW",
                "UTF8_STRING",
            )
            for name in atom_names:
                self._atoms[name] = int(x11.XInternAtom(dpy, name.encode("ascii"), 0))
            self._ignore_types = {
                self._atoms["_NET_WM_WINDOW_TYPE_DOCK"],
                self._atoms["_NET_WM_WINDOW_TYPE_DESKTOP"],
                self._atoms["_NET_WM_WINDOW_TYPE_SPLASH"],
                self._atoms["_NET_WM_WINDOW_TYPE_MENU"],
                self._atoms["_NET_WM_WINDOW_TYPE_TOOLTIP"],
            }
        except (OSError, AttributeError):
            self._x11 = None
            self._dpy = None

    def _get_prop(self, win: int, atom_name: str, req_type: int = 0, max_len: int = 1024):
        atom = self._atoms.get(atom_name, 0)
        if not atom:
            return None, 0, 0
        actual_type = ctypes.c_ulong(0)
        actual_fmt = ctypes.c_int(0)
        nitems = ctypes.c_ulong(0)
        bytes_after = ctypes.c_ulong(0)
        prop = ctypes.c_void_p(0)
        rc = self._x11.XGetWindowProperty(
            self._dpy, win, atom, 0, max_len, 0, req_type,
            ctypes.byref(actual_type), ctypes.byref(actual_fmt),
            ctypes.byref(nitems), ctypes.byref(bytes_after), ctypes.byref(prop),
        )
        if rc != 0 or not prop.value or nitems.value == 0:
            if prop.value:
                self._x11.XFree(prop)
            return None, 0, 0
        try:
            fmt = actual_fmt.value
            count = nitems.value
            if fmt == 32:
                arr = (ctypes.c_ulong * count).from_address(prop.value)
                return [int(arr[i]) for i in range(count)], 32, int(actual_type.value)
            if fmt == 8:
                raw = ctypes.string_at(prop.value, count)
                return raw, 8, int(actual_type.value)
            return None, fmt, int(actual_type.value)
        finally:
            self._x11.XFree(prop)

    def list_windows(self) -> dict[int, list[dict]]:
        """Retorna {pid: [{"xid": int, "title": str, "wm_class": (str, ...)}]}."""
        result: dict[int, list[dict]] = {}
        if not self._dpy or not self._x11:
            return result

        Gdk.error_trap_push()
        prev_handler = self._x11.XSetErrorHandler(ctypes.cast(self._err_cb, ctypes.c_void_p))
        try:
            xids, _fmt, _tp = self._get_prop(self._root, "_NET_CLIENT_LIST", max_len=4096)
            if not xids:
                return result
            for xid in xids:
                try:
                    # Ignora painel, area de trabalho e similares
                    wtypes, _f, _t = self._get_prop(xid, "_NET_WM_WINDOW_TYPE", max_len=16)
                    if wtypes and any(wt in self._ignore_types for wt in wtypes):
                        continue

                    pids, _f, _t = self._get_prop(xid, "_NET_WM_PID", max_len=1)
                    if not pids:
                        continue
                    pid = int(pids[0])
                    if pid <= 1:
                        continue

                    raw_title, _f, _t = self._get_prop(xid, "_NET_WM_NAME", max_len=256)
                    if not raw_title:
                        raw_title, _f, _t = self._get_prop(xid, "WM_NAME", max_len=256)
                    title = ""
                    if isinstance(raw_title, bytes):
                        title = raw_title.rstrip(b"\x00").decode("utf-8", errors="ignore").strip()

                    raw_cls, _f, _t = self._get_prop(xid, "WM_CLASS", max_len=128)
                    wm_classes: tuple[str, ...] = ()
                    if isinstance(raw_cls, bytes):
                        parts = [
                            p.decode("utf-8", errors="ignore").strip()
                            for p in raw_cls.split(b"\x00")
                            if p.strip()
                        ]
                        wm_classes = tuple(parts)

                    result.setdefault(pid, []).append({
                        "xid": int(xid),
                        "title": title,
                        "wm_class": wm_classes,
                    })
                except Exception:
                    continue
            self._x11.XSync(self._dpy, 0)
        except Exception:
            pass
        finally:
            self._x11.XSetErrorHandler(prev_handler)
            Gdk.error_trap_pop_ignored()
        return result

    def close_window(self, xid: int) -> bool:
        """Envia _NET_CLOSE_WINDOW para pedir fechamento gracioso."""
        if not self._dpy or not self._x11 or not xid:
            return False
        atom = self._atoms.get("_NET_CLOSE_WINDOW", 0)
        if not atom:
            return False
        Gdk.error_trap_push()
        prev_handler = self._x11.XSetErrorHandler(ctypes.cast(self._err_cb, ctypes.c_void_p))
        try:
            ev = _XClientMessageEvent()
            ev.type = 33  # ClientMessage
            ev.send_event = 1
            ev.display = self._dpy
            ev.window = int(xid)
            ev.message_type = atom
            ev.format = 32
            ev.data.l[0] = 0
            ev.data.l[1] = 2  # source indication: pager/task manager
            mask = (1 << 20) | (1 << 19)  # SubstructureRedirect | SubstructureNotify
            rc = self._x11.XSendEvent(self._dpy, self._root, 0, mask, ctypes.byref(ev))
            self._x11.XFlush(self._dpy)
            self._x11.XSync(self._dpy, 0)
            return rc != 0
        except Exception:
            return False
        finally:
            self._x11.XSetErrorHandler(prev_handler)
            Gdk.error_trap_pop_ignored()

    def close(self) -> None:
        if self._dpy and self._x11:
            try:
                self._x11.XCloseDisplay(self._dpy)
            except Exception:
                pass
            self._dpy = None


# ---------------------------------------------------------------------------
# Coleta de metricas do sistema (/proc e /sys)
# ---------------------------------------------------------------------------

def _detect_cpu_model() -> str:
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "Processador"


def _detect_cpu_cores() -> tuple[int, int]:
    physical_ids: set[tuple[str, str]] = set()
    logical = 0
    cur_phys = "0"
    cur_core = None
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("processor"):
                    logical += 1
                    cur_phys = "0"
                    cur_core = None
                elif line.startswith("physical id"):
                    cur_phys = line.split(":", 1)[1].strip()
                elif line.startswith("core id"):
                    cur_core = line.split(":", 1)[1].strip()
                    physical_ids.add((cur_phys, cur_core))
    except OSError:
        pass
    logical = logical or _NCPU
    cores = len(physical_ids) if physical_ids else logical
    return cores, logical


def _detect_cpu_caches() -> tuple[str, str]:
    l2 = ""
    l3 = ""
    for path in sorted(glob.glob("/sys/devices/system/cpu/cpu0/cache/index*")):
        lvl = _read_text(os.path.join(path, "level"))
        sz = _read_text(os.path.join(path, "size"))
        if lvl == "2" and sz and not l2:
            l2 = sz
        elif lvl == "3" and sz and not l3:
            l3 = sz
    return l2, l3


def _detect_cpu_max_ghz() -> float:
    for p in (
        "/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq",
        "/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq",
    ):
        txt = _read_text(p)
        if txt.isdigit():
            return int(txt) / 1_000_000.0
    return 0.0


def _detect_primary_disk() -> dict:
    """Detecta a unidade fisica principal (Disco 0)."""
    candidates = []
    try:
        for name in sorted(os.listdir("/sys/block")):
            if name.startswith(("loop", "ram", "zram", "sr", "dm-", "md")):
                continue
            if "boot" in name:
                continue
            base = f"/sys/block/{name}"
            sz_txt = _read_text(os.path.join(base, "size"))
            if not sz_txt.isdigit() or int(sz_txt) == 0:
                continue
            sectors = int(sz_txt)
            cap_gb = (sectors * 512) / (1024 ** 3)
            rot = _read_text(os.path.join(base, "queue", "rotational"))
            kind = "HD" if rot == "1" else "SSD"
            model = _read_text(os.path.join(base, "device", "model"))
            candidates.append({
                "dev": name,
                "cap_gb": cap_gb,
                "kind": kind,
                "model": model or name,
            })
    except OSError:
        pass
    if candidates:
        return candidates[0]
    return {"dev": "", "cap_gb": 0.0, "kind": "SSD", "model": "Disco 0"}


def _read_active_net_stats() -> tuple[str, str, int, int]:
    """Retorna (interface, 'Wi-Fi' | 'Ethernet', rx_bytes, tx_bytes) com uma unica leitura."""
    best_name = ""
    best_kind = "Ethernet"
    best_bytes = -1
    best_rx = 0
    best_tx = 0
    try:
        with open("/proc/net/dev", "r", encoding="ascii", errors="ignore") as fh:
            lines = fh.readlines()[2:]
        for line in lines:
            if ":" not in line:
                continue
            iface, data = line.split(":", 1)
            iface = iface.strip()
            if iface == "lo" or iface.startswith(("virbr", "docker", "veth", "br-")):
                continue
            oper = _read_text(f"/sys/class/net/{iface}/operstate")
            is_wifi = os.path.isdir(f"/sys/class/net/{iface}/wireless")
            kind = "Wi-Fi" if is_wifi else "Ethernet"
            parts = data.split()
            rx = int(parts[0]) if len(parts) > 0 else 0
            tx = int(parts[8]) if len(parts) > 8 else 0
            total = rx + tx
            if oper == "up":
                if best_name == "" or total > best_bytes:
                    best_name = iface
                    best_kind = kind
                    best_bytes = total
                    best_rx = rx
                    best_tx = tx
            elif best_name == "":
                best_name = iface
                best_kind = kind
                best_bytes = total
                best_rx = rx
                best_tx = tx
    except (OSError, ValueError, IndexError):
        pass
    return best_name, best_kind, best_rx, best_tx


class SystemSampler:
    """Coleta barata de metricas globais e historico de 60 segundos."""

    def __init__(self) -> None:
        self.cpu_model = _detect_cpu_model()
        self.cpu_cores, self.cpu_logical = _detect_cpu_cores()
        self.cpu_l2, self.cpu_l3 = _detect_cpu_caches()
        self.cpu_max_ghz = _detect_cpu_max_ghz()
        self.disk_info = _detect_primary_disk()

        self.cpu_hist: deque[float] = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
        self.mem_hist: deque[float] = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
        self.disk_hist: deque[float] = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
        self.net_rx_hist: deque[float] = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)
        self.net_tx_hist: deque[float] = deque([0.0] * HISTORY_LEN, maxlen=HISTORY_LEN)

        self._prev_cpu_total = 0
        self._prev_cpu_idle = 0
        self.cpu_total_jiffies = 0
        self._prev_disk_read = 0
        self._prev_disk_write = 0
        self._prev_disk_io_ms = 0
        self._prev_net_iface = ""
        self._prev_net_rx = 0
        self._prev_net_tx = 0
        self._prev_time = 0.0

        # Ultimos valores calculados
        self.cpu_pct = 0.0
        self.cpu_cur_ghz = 0.0
        self.uptime_s = 0.0
        self.proc_count = 0
        self.thread_count = 0
        self.mem_total_mb = 0.0
        self.mem_used_mb = 0.0
        self.mem_avail_mb = 0.0
        self.mem_cached_mb = 0.0
        self.mem_pct = 0.0
        self.mem_zswap_mb = 0.0
        self.mem_zswapped_mb = 0.0
        self.has_zswap = False
        self.swap_total_mb = 0.0
        self.swap_used_mb = 0.0
        self.disk_pct = 0.0
        self.disk_read_mbs = 0.0
        self.disk_write_mbs = 0.0
        self.net_kind = "Ethernet"
        self.net_iface = ""
        self.net_rx_bps = 0.0
        self.net_tx_bps = 0.0

        # Baseline inicial
        self.sample()

    def _read_cpu_stat(self) -> tuple[int, int]:
        try:
            with open("/proc/stat", "r", encoding="ascii", errors="ignore") as fh:
                line = fh.readline()
            parts = line.split()
            vals = [int(x) for x in parts[1:]]
            total = sum(vals)
            idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
            return total, idle
        except (OSError, ValueError, IndexError):
            return 0, 0

    def _read_cpu_cur_ghz(self) -> float:
        vals = []
        for p in glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq"):
            txt = _read_text(p)
            if txt.isdigit():
                vals.append(int(txt))
        if vals:
            return (sum(vals) / len(vals)) / 1_000_000.0
        # Reserva: /proc/cpuinfo
        mhz = []
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if line.startswith("cpu MHz"):
                        mhz.append(float(line.split(":", 1)[1].strip()))
        except (OSError, ValueError):
            pass
        if mhz:
            return (sum(mhz) / len(mhz)) / 1000.0
        return 0.0

    def _read_meminfo(self) -> None:
        info: dict[str, int] = {}
        try:
            with open("/proc/meminfo", "r", encoding="ascii", errors="ignore") as fh:
                for line in fh:
                    if ":" not in line:
                        continue
                    k, v = line.split(":", 1)
                    parts = v.split()
                    if parts and parts[0].isdigit():
                        info[k] = int(parts[0])
        except OSError:
            return
        total_kb = info.get("MemTotal", 0)
        avail_kb = info.get("MemAvailable", info.get("MemFree", 0))
        used_kb = max(0, total_kb - avail_kb)
        cached_kb = info.get("Cached", 0) + info.get("Buffers", 0)
        self.mem_total_mb = total_kb / 1024.0
        self.mem_avail_mb = avail_kb / 1024.0
        self.mem_used_mb = used_kb / 1024.0
        self.mem_cached_mb = cached_kb / 1024.0
        self.mem_pct = (used_kb / total_kb * 100.0) if total_kb > 0 else 0.0

        self.has_zswap = ("Zswap" in info) or ("Zswapped" in info)
        self.mem_zswap_mb = info.get("Zswap", 0) / 1024.0
        self.mem_zswapped_mb = info.get("Zswapped", 0) / 1024.0

        swap_total_kb = info.get("SwapTotal", 0)
        swap_free_kb = info.get("SwapFree", 0)
        self.swap_total_mb = swap_total_kb / 1024.0
        self.swap_used_mb = max(0, swap_total_kb - swap_free_kb) / 1024.0

    def _read_diskstats(self, dt: float) -> None:
        dev = self.disk_info.get("dev", "")
        if not dev:
            return
        try:
            with open("/proc/diskstats", "r", encoding="ascii", errors="ignore") as fh:
                for line in fh:
                    parts = line.split()
                    if len(parts) >= 13 and parts[2] == dev:
                        r_sec = int(parts[5])
                        w_sec = int(parts[9])
                        io_ms = int(parts[12])
                        if self._prev_time > 0 and dt > 0:
                            dr = max(0, r_sec - self._prev_disk_read) * 512
                            dw = max(0, w_sec - self._prev_disk_write) * 512
                            dio = max(0, io_ms - self._prev_disk_io_ms)
                            self.disk_read_mbs = (dr / (1024 * 1024)) / dt
                            self.disk_write_mbs = (dw / (1024 * 1024)) / dt
                            self.disk_pct = max(0.0, min(100.0, (dio / (dt * 1000.0)) * 100.0))
                        self._prev_disk_read = r_sec
                        self._prev_disk_write = w_sec
                        self._prev_disk_io_ms = io_ms
                        break
        except (OSError, ValueError, IndexError):
            pass

    def _read_net(self, dt: float) -> None:
        iface, kind, rx, tx = _read_active_net_stats()
        self.net_iface = iface
        self.net_kind = kind
        if not iface:
            self.net_rx_bps = 0.0
            self.net_tx_bps = 0.0
            return
        if self._prev_net_iface == iface and self._prev_time > 0 and dt > 0:
            self.net_rx_bps = max(0, rx - self._prev_net_rx) / dt
            self.net_tx_bps = max(0, tx - self._prev_net_tx) / dt
        else:
            self.net_rx_bps = 0.0
            self.net_tx_bps = 0.0
        self._prev_net_iface = iface
        self._prev_net_rx = rx
        self._prev_net_tx = tx

    def sample(self) -> tuple[int, float, float]:
        """Coleta amostra e retorna (cpu_total_jiffies, dt_seconds, now_monotonic)."""
        now = time.monotonic()
        is_first = (self._prev_time == 0.0)
        dt = (now - self._prev_time) if not is_first else 0.0
        valid_dt = (not is_first) and (dt >= 0.25)

        if is_first or valid_dt:
            total, idle = self._read_cpu_stat()
            delta_total = max(0, total - self._prev_cpu_total)
            delta_idle = max(0, idle - self._prev_cpu_idle)
            if valid_dt and delta_total > 0:
                self.cpu_pct = max(0.0, min(100.0, (1.0 - delta_idle / delta_total) * 100.0))
            self._prev_cpu_total = total
            self._prev_cpu_idle = idle
            self.cpu_total_jiffies = total
            self._read_diskstats(dt if valid_dt else 0.0)
            self._read_net(dt if valid_dt else 0.0)
            self._prev_time = now

        self.cpu_cur_ghz = self._read_cpu_cur_ghz()
        self._read_meminfo()

        up_txt = _read_text("/proc/uptime")
        if up_txt:
            try:
                self.uptime_s = float(up_txt.split()[0])
            except (ValueError, IndexError):
                pass

        if valid_dt:
            self.cpu_hist.append(self.cpu_pct)
            self.mem_hist.append(self.mem_pct)
            self.disk_hist.append(self.disk_pct)
            self.net_rx_hist.append(self.net_rx_bps)
            self.net_tx_hist.append(self.net_tx_bps)

        return self.cpu_total_jiffies, (dt if valid_dt else 0.0), now


# ---------------------------------------------------------------------------
# Leitor de processos (/proc/<pid>)
# ---------------------------------------------------------------------------

class ProcessReader:
    """Le /proc direto, calcula deltas de CPU/Disco e mantem cache de usuarios."""

    def __init__(self, app_index: AppIndex) -> None:
        self._app_index = app_index
        self._prev: dict[int, tuple[int, int, int]] = {}  # pid -> (starttime, cpu_jiff, io_bytes)
        self._prev_sys_cpu_total = 0
        self._prev_sys_ts = 0.0
        self._user_cache: dict[int, str] = {}
        self._nucleo: set[int] = set()
        self._volta = 0
        self._cmd_cache: dict[tuple[int, int], tuple[str, tuple[str, ...], str, str, str, object, str]] = {}
        # cmd_cache[(pid, starttime)] = (comm, win_classes, display_cmdline, group_key, friendly_name, icon_obj, exe_name)

    def reset_baseline(self) -> None:
        self._prev.clear()
        self._prev_sys_cpu_total = 0
        self._prev_sys_ts = 0.0

    def count_procs_and_threads(self) -> tuple[int, int]:
        """Contagem barata sem ler statm/io/cmdline/janelas."""
        proc_count = 0
        thread_count = 0
        try:
            entries = os.listdir("/proc")
        except OSError:
            return 0, 0
        for entry in entries:
            if not entry.isdigit():
                continue
            pid = int(entry)
            if pid == 2:
                continue
            try:
                with open(f"/proc/{pid}/stat", "r", encoding="ascii", errors="ignore") as fh:
                    sdata = fh.read()
                rp = sdata.rfind(")")
                if rp == -1:
                    continue
                rest = sdata[rp + 2:].split()
                if len(rest) < 18:
                    continue
                if int(rest[1]) == 2:
                    continue
                proc_count += 1
                thread_count += int(rest[17])
            except (OSError, ValueError, IndexError):
                continue
        return proc_count, thread_count

    def _username(self, uid: int) -> str:
        name = self._user_cache.get(uid)
        if name is not None:
            return name
        try:
            name = pwd.getpwuid(uid).pw_name
        except KeyError:
            name = str(uid)
        self._user_cache[uid] = name
        return name

    def _resolve_cmdline_info(self, pid: int, starttime: int, comm: str, win_classes: tuple[str, ...]):
        ckey = (pid, starttime)
        cached = self._cmd_cache.get(ckey)
        if cached is not None and cached[0] == comm and cached[1] == win_classes:
            return cached[2:]

        raw = b""
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                raw = fh.read(4096)
        except OSError:
            pass

        argv = [p.decode("utf-8", errors="ignore") for p in raw.split(b"\x00") if p]
        if len(argv) == 1 and " -" in argv[0]:
            # Chrome/Electron regravam a linha inteira como um texto so
            inicio, _sep, resto = argv[0].partition(" -")
            argv = [inicio] + ("-" + resto).split()
        caminho = argv[0] if argv and argv[0].startswith("/") else ""
        masked_cmd = _mask_argv(argv) if argv else comm

        # Determina chave do programa (Wine .exe, script Python/bash, ou executavel)
        group_key = comm
        fallback_name = comm
        exe_name = comm

        exe_match = None
        for tok in argv:
            low = tok.lower()
            if low.endswith(".exe"):
                exe_match = os.path.basename(tok.replace("\\", "/"))
                break

        if exe_match:
            group_key = exe_match.lower()
            fallback_name = exe_match
            exe_name = exe_match
        elif argv:
            arg0_base = os.path.basename(argv[0])
            exe_name = arg0_base
            if arg0_base.lower() in _INTERPRETERS:
                script_name = None
                candidatos = argv[1:]
                if "-c" in argv[1:4]:
                    # "python3 -c codigo pasta": o codigo nao e um nome de programa
                    candidatos = [
                        t for t in argv[argv.index("-c") + 2:]
                        if os.path.basename(t).lower() in _SCRIPT_FRIENDLY_NAMES
                    ] or [arg0_base]
                for tok in candidatos:
                    if tok.startswith("-"):
                        continue
                    if tok == "env":
                        continue
                    script_name = os.path.basename(tok)
                    break
                if script_name:
                    stem = script_name[:-3] if script_name.endswith(".py") else script_name
                    group_key = stem.lower()
                    fallback_name = script_name
            else:
                group_key = arg0_base.lower()
                fallback_name = arg0_base

        sys_friendly = _lookup_system_friendly_name(comm, exe_name)
        friendly, icon_obj = self._app_index.match(group_key, win_classes)
        if not friendly and fallback_name.lower() != group_key:
            friendly, icon_obj = self._app_index.match(fallback_name, win_classes)
        if sys_friendly:
            friendly = sys_friendly
        elif not friendly:
            friendly = fallback_name

        # Normaliza agrupamento para apps conhecidos
        if group_key in _SCRIPT_FRIENDLY_NAMES:
            group_key = _SCRIPT_FRIENDLY_NAMES[group_key][0].lower()
        elif friendly and friendly != fallback_name and not sys_friendly:
            group_key = friendly.lower()

        res = (masked_cmd, group_key, friendly, icon_obj, exe_name, caminho)
        self._cmd_cache[ckey] = (comm, win_classes) + res
        return res

    def snapshot(
        self,
        sys_cpu_total: int,
        now: float,
        windows_by_pid: dict[int, list[dict]],
    ) -> tuple[dict[int, dict], int, bool]:
        """Retorna (procs, total_threads, has_valid_pair)."""
        dt_proc = (now - self._prev_sys_ts) if self._prev_sys_ts > 0.0 else 0.0
        delta_cpu_total = max(0, sys_cpu_total - self._prev_sys_cpu_total) if self._prev_sys_ts > 0.0 else 0
        valid_pair = (self._prev_sys_ts > 0.0) and (dt_proc >= 0.25) and (delta_cpu_total > 0)

        procs: dict[int, dict] = {}
        new_prev: dict[int, tuple[int, int, int]] = {}
        total_threads = 0

        try:
            entries = os.listdir("/proc")
        except OSError:
            return procs, 0, False

        # Threads do nucleo nao aparecem: relidas so de vez em quando (poupa CPU)
        self._volta += 1
        if self._volta % 10 == 0:
            self._nucleo.clear()
        else:
            self._nucleo.intersection_update(int(e) for e in entries if e.isdigit())
        nucleo = frozenset(self._nucleo)
        seen_ckeys = set()

        for entry in entries:
            if not entry.isdigit():
                continue
            pid = int(entry)
            if pid == 2 or pid in nucleo:
                continue
            try:
                sdata = _ler_proc(f"/proc/{pid}/stat")
                lp = sdata.find("(")
                rp = sdata.rfind(")")
                if lp == -1 or rp == -1 or rp <= lp:
                    continue
                comm = sdata[lp + 1:rp]
                rest = sdata[rp + 2:].split()
                if len(rest) < 20:
                    continue
                state = rest[0]
                ppid = int(rest[1])
                if ppid == 2:
                    self._nucleo.add(pid)
                    continue
                utime = int(rest[11])
                stime = int(rest[12])
                num_threads = int(rest[17])
                starttime = int(rest[19])
                total_threads += num_threads

                uid = os.stat(f"/proc/{pid}").st_uid

                # Memoria: RSS - shared em /proc/PID/statm
                mem_mb = 0.0
                try:
                    sm = _ler_proc(f"/proc/{pid}/statm").split()
                    if len(sm) >= 3:
                        resident = int(sm[1])
                        shared = int(sm[2])
                        mem_mb = max(0, resident - shared) * _PAGE_SIZE / (1024.0 * 1024.0)
                except (OSError, ValueError):
                    pass

                # Disco: /proc/PID/io (somente legivel pelo dono)
                io_bytes = -1
                if uid == _MY_UID:
                    try:
                        # rchar, wchar, syscr, syscw, read_bytes, write_bytes, ...
                        campos = _ler_proc(f"/proc/{pid}/io").split()
                        io_bytes = int(campos[9]) + int(campos[11])
                    except (OSError, ValueError, IndexError):
                        io_bytes = -1

                cpu_jiff = utime + stime
                cpu_pct = 0.0
                disk_mbs = 0.0
                prev_rec = self._prev.get(pid)
                if valid_pair and prev_rec is not None and prev_rec[0] == starttime:
                    d_cpu = max(0, cpu_jiff - prev_rec[1])
                    cpu_pct = max(0.0, min(100.0, (d_cpu / delta_cpu_total) * 100.0))
                    if io_bytes >= 0 and prev_rec[2] >= 0 and dt_proc > 0:
                        d_io = max(0, io_bytes - prev_rec[2])
                        disk_mbs = (d_io / (1024.0 * 1024.0)) / dt_proc

                new_prev[pid] = (starttime, cpu_jiff, io_bytes)

                wins = windows_by_pid.get(pid, [])
                win_classes: tuple[str, ...] = ()
                if wins:
                    cls_list: list[str] = []
                    for w in wins:
                        cls_list.extend(w.get("wm_class", ()))
                    win_classes = tuple(cls_list)

                masked_cmd, group_key, friendly, icon_obj, exe_name, caminho = self._resolve_cmdline_info(
                    pid, starttime, comm, win_classes
                )
                seen_ckeys.add((pid, starttime))

                procs[pid] = {
                    "pid": pid,
                    "ppid": ppid,
                    "starttime": starttime,
                    "comm": comm,
                    "exe": exe_name,
                    "path": caminho,
                    "state": state,
                    "uid": uid,
                    "user": self._username(uid),
                    "cpu": cpu_pct,
                    "mem": mem_mb,
                    "disk": disk_mbs,
                    "cmd": masked_cmd,
                    "group_key": group_key,
                    "name": friendly,
                    "icon": icon_obj,
                    "windows": wins,
                }
            except (OSError, ValueError, IndexError):
                continue

        if self._prev_sys_ts == 0.0 or dt_proc >= 0.25:
            self._prev = new_prev
            self._prev_sys_cpu_total = sys_cpu_total
            self._prev_sys_ts = now
        if len(self._cmd_cache) > len(seen_ckeys) + 64:
            self._cmd_cache = {k: v for k, v in self._cmd_cache.items() if k in seen_ckeys}

        return procs, total_threads, valid_pair


# ---------------------------------------------------------------------------
# Aplicativos de inicializacao (autostart)
# ---------------------------------------------------------------------------

def _current_desktops() -> set[str]:
    raw = os.environ.get("XDG_CURRENT_DESKTOP", "XFCE")
    return {p.strip().upper() for p in raw.split(":") if p.strip()}


def _parse_desktop_entry(path: str) -> dict[str, str]:
    data: dict[str, str] = {}
    in_entry = False
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                if s.startswith("["):
                    in_entry = (s == "[Desktop Entry]")
                    continue
                if in_entry and "=" in s:
                    k, v = s.split("=", 1)
                    k = k.strip()
                    if k not in data:
                        data[k] = v.strip()
    except OSError:
        pass
    return data


def _desktop_display_name(data: dict[str, str], filename: str) -> str:
    for key in ("Name[pt_BR]", "Name[pt]", "Name"):
        if data.get(key):
            return data[key]
    return filename[:-8] if filename.endswith(".desktop") else filename


def load_autostart_items() -> list[dict]:
    user_dir = os.path.expanduser("~/.config/autostart")
    sys_dir = "/etc/xdg/autostart"
    desktops = _current_desktops()
    files: dict[str, str] = {}

    for d in (sys_dir, user_dir):
        if not os.path.isdir(d):
            continue
        try:
            for fn in sorted(os.listdir(d)):
                if fn.endswith(".desktop"):
                    files[fn] = os.path.join(d, fn)
        except OSError:
            continue

    items: list[dict] = []
    for fn, path in sorted(files.items()):
        data = _parse_desktop_entry(path)
        if not data:
            continue
        only_in = data.get("OnlyShowIn", "")
        if only_in:
            allowed = {x.strip().upper() for x in only_in.split(";") if x.strip()}
            if desktops and not (desktops & allowed):
                continue
        not_in = data.get("NotShowIn", "")
        if not_in:
            denied = {x.strip().upper() for x in not_in.split(";") if x.strip()}
            if desktops and (desktops & denied):
                continue
        try_exec = data.get("TryExec", "")
        if try_exec:
            if os.path.isabs(try_exec):
                if not os.access(try_exec, os.X_OK):
                    continue
            elif shutil.which(try_exec) is None:
                continue

        hidden = data.get("Hidden", "false").lower() == "true"
        name = _desktop_display_name(data, fn)
        exe = data.get("Exec", "")
        icon = data.get("Icon", "")
        items.append({
            "filename": fn,
            "path": path,
            "name": name,
            "enabled": not hidden,
            "exec": exe,
            "icon": icon,
        })
    items.sort(key=lambda x: x["name"].lower())
    return items


def set_autostart_hidden(filename: str, src_path: str, hidden: bool) -> tuple[bool, str]:
    """Grava apenas Hidden=true/false em ~/.config/autostart de forma atomica."""
    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or filename in (".", "..")
        or not filename.endswith(".desktop")
        or os.path.basename(filename) != filename
    ):
        return False, "Nome de arquivo de inicialização inválido."

    user_dir = os.path.expanduser("~/.config/autostart")
    os.makedirs(user_dir, exist_ok=True)
    dst_path = os.path.join(user_dir, filename)
    read_path = dst_path if os.path.isfile(dst_path) else src_path

    try:
        with open(read_path, "r", encoding="utf-8", errors="surrogateescape") as fh:
            lines = fh.readlines()
    except OSError as e:
        return False, f"Não foi possível ler o arquivo de inicialização: {e}"

    target_val = "true" if hidden else "false"
    out_lines: list[str] = []
    in_entry = False
    wrote_hidden = False
    saw_entry = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            if in_entry and not wrote_hidden:
                out_lines.append(f"Hidden={target_val}\n")
                wrote_hidden = True
            in_entry = (stripped == "[Desktop Entry]")
            if in_entry:
                saw_entry = True
            out_lines.append(line)
            continue
        if in_entry and "=" in stripped and stripped.split("=", 1)[0].strip() == "Hidden":
            if not wrote_hidden:
                out_lines.append(f"Hidden={target_val}\n")
                wrote_hidden = True
            continue
        out_lines.append(line)

    if in_entry and not wrote_hidden:
        if out_lines and not out_lines[-1].endswith("\n"):
            out_lines[-1] += "\n"
        out_lines.append(f"Hidden={target_val}\n")
    elif not saw_entry:
        out_lines.insert(0, f"[Desktop Entry]\nHidden={target_val}\n")

    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=".win11-tm-", suffix=".tmp", dir=user_dir)
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.writelines(out_lines)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, dst_path)
        return True, ""
    except OSError as e:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        return False, f"Não foi possível salvar a alteração: {e}"


# ---------------------------------------------------------------------------
# Grafico Cairo (usado nos cartoes mini e no grafico grande de Desempenho)
# ---------------------------------------------------------------------------

def _hex_rgb(hx: str) -> tuple[float, float, float]:
    h = hx.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


class PerfGraph(Gtk.DrawingArea):
    def __init__(self, color_hex: str, mini: bool = False) -> None:
        super().__init__()
        self._r, self._g, self._b = _hex_rgb(color_hex)
        self._mini = mini
        self._values: list[float] = [0.0] * HISTORY_LEN
        self._values2: list[float] | None = None
        self._max_val = 100.0
        if mini:
            self.set_size_request(56, 36)
        else:
            self.set_size_request(280, 180)
        self.connect("draw", self._on_draw)

    def set_data(self, primary, max_val: float = 100.0, secondary=None) -> None:
        self._values = list(primary)
        self._values2 = list(secondary) if secondary is not None else None
        self._max_val = max(1.0, float(max_val))
        self.queue_draw()

    def _on_draw(self, _widget, cr) -> bool:
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        if w <= 2 or h <= 2:
            return False

        # Fundo branco
        cr.set_source_rgb(1.0, 1.0, 1.0)
        cr.rectangle(0, 0, w, h)
        cr.fill()

        # Grade fina
        if not self._mini:
            cr.set_line_width(0.8)
            cr.set_source_rgba(self._r, self._g, self._b, 0.14)
            cols = 10
            rows = 4
            for i in range(1, cols):
                x = w * i / cols
                cr.move_to(x, 0)
                cr.line_to(x, h)
            for j in range(1, rows):
                y = h * j / rows
                cr.move_to(0, y)
                cr.line_to(w, y)
            cr.stroke()

        def _draw_series(vals: list[float], dashed: bool = False) -> None:
            n = len(vals)
            if n < 2:
                return
            step = w / float(n - 1)
            pts = [
                (i * step, h - (max(0.0, min(self._max_val, v)) / self._max_val) * (h - 2) - 1)
                for i, v in enumerate(vals)
            ]
            if not dashed:
                cr.move_to(pts[0][0], h)
                for x, y in pts:
                    cr.line_to(x, y)
                cr.line_to(pts[-1][0], h)
                cr.close_path()
                cr.set_source_rgba(self._r, self._g, self._b, 0.14 if not self._mini else 0.18)
                cr.fill()

            cr.move_to(pts[0][0], pts[0][1])
            for x, y in pts[1:]:
                cr.line_to(x, y)
            cr.set_line_width(1.6 if not self._mini else 1.2)
            cr.set_source_rgba(self._r, self._g, self._b, 0.95 if not dashed else 0.7)
            if dashed:
                cr.set_dash([4.0, 3.0])
            cr.stroke()
            if dashed:
                cr.set_dash([])

        if self._values2 is not None:
            _draw_series(self._values2, dashed=True)
        _draw_series(self._values, dashed=False)

        # Borda externa
        cr.set_line_width(1.0)
        cr.set_source_rgba(self._r, self._g, self._b, 0.55)
        cr.rectangle(0.5, 0.5, w - 1.0, h - 1.0)
        cr.stroke()
        return False


# ---------------------------------------------------------------------------
# Janela principal
# ---------------------------------------------------------------------------

class TaskManagerWindow(Gtk.ApplicationWindow):
    # Colunas da TreeStore de Processos
    PC_KEY = 0
    PC_PID = 1
    PC_START = 2
    PC_IS_GROUP = 3
    PC_NAME = 4
    PC_ICON = 5
    PC_STATUS = 6
    PC_CPU_STR = 7
    PC_CPU_VAL = 8
    PC_CPU_BG = 9
    PC_MEM_STR = 10
    PC_MEM_VAL = 11
    PC_MEM_BG = 12
    PC_DISK_STR = 13
    PC_DISK_VAL = 14
    PC_DISK_BG = 15
    PC_WEIGHT = 16
    PC_IS_HEADER = 17
    PC_CHILD_PIDS = 18  # CSV de pid:starttime para encerrar grupo

    # Colunas da ListStore de Detalhes
    DC_KEY = 0
    DC_PID = 1
    DC_START = 2
    DC_NAME = 3
    DC_PID_STR = 4
    DC_STATUS = 5
    DC_USER = 6
    DC_CPU_STR = 7
    DC_CPU_VAL = 8
    DC_MEM_STR = 9
    DC_MEM_VAL = 10
    DC_CMD = 11

    def __init__(self, app: Gtk.Application, start_page: str = "processos", bench: bool = False) -> None:
        super().__init__(application=app, title=_t("Gerenciador de Tarefas"))
        self.set_icon_name("org.xfce.taskmanager")
        self.set_default_size(860, 560)
        self.set_size_request(640, 420)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.get_style_context().add_class("win11-tm")

        self._bench = bench
        self._start_page = start_page
        self._first_draw_ms = None
        self._timer_id = 0
        self._fast_refresh_id = 0
        self._procs_stale = False
        self._open_dialogs = 0
        self._minimized = False
        self._destroyed = False

        self._app_index = AppIndex()
        self._x11 = X11WindowTracker()
        self._sampler = SystemSampler()
        self._reader = ProcessReader(self._app_index)

        self._last_procs: dict[int, dict] = {}
        self._current_page = "processos"
        self._perf_selected = "cpu"
        self._search_text = ""

        # Estado de ordenacao em Processos (padrao: CPU decrescente)
        self._proc_sort_col = self.PC_CPU_VAL
        self._proc_sort_desc = True
        self._det_sort_col = self.DC_CPU_VAL
        self._det_sort_desc = True

        # Mapa estavel de iters para atualizacao no lugar
        self._proc_iters: dict[str, Gtk.TreeIter] = {}
        self._proc_grp_iters: dict[str, Gtk.TreeIter] = {}
        self._det_iters: dict[str, Gtk.TreeIter] = {}
        self._perf_metric_names: list[str] = []
        self._perf_metric_val_labels: list[Gtk.Label] = []
        self._grupo_aberto = {"__grp__:apps": True, "__grp__:bg": True, "__grp__:sys": False}
        self._ajustando_grupos = False
        self._pending_close_timers: dict[frozenset[tuple[int, int]], int] = {}

        self._apply_css()
        self._build_ui()

        self.connect("window-state-event", self._on_window_state)
        self.connect("key-press-event", self._on_key_press)
        self.connect("destroy", self._on_destroy)

        # Primeira coleta e selecao de pagina
        self._select_page(start_page)
        self._update_all()

        if bench:
            self._draw_sig = self.connect("draw", self._on_bench_draw)
        else:
            self._start_timer()

    def _apply_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.add(root)

        # --- Menu lateral estreito ---
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sidebar.get_style_context().add_class("tm-sidebar")
        sidebar.set_size_request(196, -1)
        sidebar.set_margin_start(6)
        sidebar.set_margin_end(6)
        sidebar.set_margin_top(10)
        sidebar.set_margin_bottom(10)

        self._pages = [
            ("processos", "Processos", "view-list-symbolic"),
            ("desempenho", "Desempenho", "utilities-system-monitor-symbolic"),
            ("inicializacao", "Aplicativos de inicialização", "system-run-symbolic"),
            ("detalhes", "Detalhes", "format-justify-left-symbolic"),
        ]
        self._nav_list = Gtk.ListBox()
        self._nav_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._nav_rows: dict[str, Gtk.ListBoxRow] = {}
        for key, label, icon_name in self._pages:
            row = Gtk.ListBoxRow()
            row._page_key = key
            hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            hb.set_margin_start(4)
            hb.set_margin_end(6)
            hb.set_margin_top(7)
            hb.set_margin_bottom(7)
            ind = Gtk.Box()
            ind.get_style_context().add_class("tm-nav-indicator")
            ind.set_size_request(3, 18)
            ind.set_valign(Gtk.Align.CENTER)
            hb.pack_start(ind, False, False, 0)
            ic = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
            ic.set_pixel_size(16)
            hb.pack_start(ic, False, False, 0)
            lb = Gtk.Label(label=_t(label), xalign=0)
            lb.set_line_wrap(True)
            lb.set_max_width_chars(22)
            hb.pack_start(lb, True, True, 0)
            row.add(hb)
            self._nav_list.add(row)
            self._nav_rows[key] = row

        self._nav_list.connect("row-selected", self._on_nav_selected)
        sidebar.pack_start(self._nav_list, True, True, 0)
        root.pack_start(sidebar, False, False, 0)

        # --- Area principal ---
        main_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        main_col.set_margin_start(4)
        main_col.set_margin_end(10)
        main_col.set_margin_top(8)
        main_col.set_margin_bottom(10)
        root.pack_start(main_col, True, True, 0)

        # Topo: titulo, busca, "Executar nova tarefa"
        topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._title_lbl = Gtk.Label(label=_t("Processos"), xalign=0)
        self._title_lbl.get_style_context().add_class("tm-page-title")
        topbar.pack_start(self._title_lbl, False, False, 2)

        self._search_entry = Gtk.SearchEntry()
        self._search_entry.get_style_context().add_class("tm-search")
        self._search_entry.set_placeholder_text(_t("Digite um nome ou PID para pesquisar"))
        self._search_entry.set_hexpand(True)
        self._search_entry.connect("search-changed", self._on_search_changed)
        topbar.pack_start(self._search_entry, True, True, 8)

        run_btn = Gtk.Button(label=_t("Executar nova tarefa"))
        run_btn.get_style_context().add_class("tm-btn")
        run_btn.connect("clicked", self._on_run_new_task)
        topbar.pack_end(run_btn, False, False, 0)
        main_col.pack_start(topbar, False, False, 0)

        # Cartao branco com cantos de 8 px
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        card.get_style_context().add_class("tm-card-panel")
        main_col.pack_start(card, True, True, 0)

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
        card.pack_start(self._stack, True, True, 0)

        self._stack.add_named(self._build_processos_page(), "processos")
        self._stack.add_named(self._build_desempenho_page(), "desempenho")
        self._stack.add_named(self._build_inicializacao_page(), "inicializacao")
        self._stack.add_named(self._build_detalhes_page(), "detalhes")

        # Barra inferior com acoes contextuais
        self._footer_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._footer_bar.get_style_context().add_class("tm-footer-bar")
        self._footer_bar.set_margin_start(0)
        self._footer_bar.set_margin_end(0)
        self._footer_bar.set_border_width(8)

        self._status_lbl = Gtk.Label(label="", xalign=0)
        self._status_lbl.get_style_context().add_class("tm-status-msg")
        self._footer_bar.pack_start(self._status_lbl, True, True, 4)

        self._autostart_btn = Gtk.Button(label=_t("Desabilitar"))
        self._autostart_btn.get_style_context().add_class("tm-btn")
        self._autostart_btn.set_sensitive(False)
        self._autostart_btn.connect("clicked", self._on_toggle_autostart)
        self._footer_bar.pack_end(self._autostart_btn, False, False, 0)

        self._end_task_btn = Gtk.Button(label=_t("Finalizar tarefa"))
        self._end_task_btn.get_style_context().add_class("tm-btn")
        self._end_task_btn.set_sensitive(False)
        self._end_task_btn.connect("clicked", lambda *_: self._request_end_selected(force=False))
        self._footer_bar.pack_end(self._end_task_btn, False, False, 0)

        card.pack_end(self._footer_bar, False, False, 0)

    # --- Pagina: Processos ---

    def _make_metric_col_header(self, label_text: str):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        val_lbl = Gtk.Label(label="0%")
        val_lbl.get_style_context().add_class("tm-col-hdr-val")
        val_lbl.set_halign(Gtk.Align.END)
        name_lbl = Gtk.Label(label=label_text)
        name_lbl.get_style_context().add_class("tm-col-hdr-lbl")
        name_lbl.set_halign(Gtk.Align.END)
        box.pack_start(val_lbl, False, False, 0)
        box.pack_start(name_lbl, False, False, 0)
        box.show_all()
        return box, val_lbl

    def _build_processos_page(self) -> Gtk.Widget:
        self._proc_store = Gtk.TreeStore(
            str,                      # PC_KEY
            int,                      # PC_PID
            int,                      # PC_START
            bool,                     # PC_IS_GROUP
            str,                      # PC_NAME
            GdkPixbuf.Pixbuf,         # PC_ICON
            str,                      # PC_STATUS
            str,                      # PC_CPU_STR
            float,                    # PC_CPU_VAL
            str,                      # PC_CPU_BG
            str,                      # PC_MEM_STR
            float,                    # PC_MEM_VAL
            str,                      # PC_MEM_BG
            str,                      # PC_DISK_STR
            float,                    # PC_DISK_VAL
            str,                      # PC_DISK_BG
            int,                      # PC_WEIGHT
            bool,                     # PC_IS_HEADER
            str,                      # PC_CHILD_PIDS
        )

        # Cria os 3 grupos fixos
        for gkey, gtitle in (
            ("__grp__:apps", "Aplicativos (0)"),
            ("__grp__:bg", "Processos em segundo plano (0)"),
            ("__grp__:sys", "Processos do sistema (0)"),
        ):
            it = self._proc_store.append(None, [
                gkey, 0, 0, True, gtitle, None, "",
                "", 0.0, None, "", 0.0, None, "", 0.0, None,
                Pango.Weight.SEMIBOLD, True, "",
            ])
            self._proc_grp_iters[gkey] = it

        self._proc_view = Gtk.TreeView(model=self._proc_store)
        self._proc_view.get_style_context().add_class("tm-tree")
        self._proc_view.set_headers_clickable(True)
        self._proc_view.set_enable_search(False)
        self._proc_view.set_rules_hint(False)

        # Coluna Nome (icone 16 px + texto)
        col_name = Gtk.TreeViewColumn(_t("Nome"))
        col_name.set_resizable(True)
        col_name.set_expand(True)
        col_name.set_min_width(180)
        col_name.set_clickable(True)
        r_icon = Gtk.CellRendererPixbuf()
        r_icon.set_padding(2, 1)
        r_name = Gtk.CellRendererText()
        r_name.set_property("ellipsize", Pango.EllipsizeMode.END)
        r_name.set_padding(4, 2)
        col_name.pack_start(r_icon, False)
        col_name.pack_start(r_name, True)
        col_name.add_attribute(r_icon, "pixbuf", self.PC_ICON)
        col_name.add_attribute(r_name, "text", self.PC_NAME)
        col_name.add_attribute(r_name, "weight", self.PC_WEIGHT)
        col_name.connect("clicked", lambda *_: self._toggle_proc_sort(self.PC_NAME))
        self._proc_view.append_column(col_name)

        # Coluna Status
        col_st = Gtk.TreeViewColumn(_t("Status"))
        col_st.set_resizable(True)
        col_st.set_min_width(82)
        col_st.set_clickable(True)
        r_st = Gtk.CellRendererText()
        r_st.set_property("ellipsize", Pango.EllipsizeMode.END)
        col_st.pack_start(r_st, True)
        col_st.add_attribute(r_st, "text", self.PC_STATUS)
        col_st.connect("clicked", lambda *_: self._toggle_proc_sort(self.PC_STATUS))
        self._proc_view.append_column(col_st)

        # Coluna CPU
        cpu_hdr, self._hdr_cpu_lbl = self._make_metric_col_header("CPU")
        col_cpu = Gtk.TreeViewColumn()
        col_cpu.set_widget(cpu_hdr)
        col_cpu.set_min_width(72)
        col_cpu.set_alignment(1.0)
        col_cpu.set_clickable(True)
        r_cpu = Gtk.CellRendererText()
        r_cpu.set_property("xalign", 1.0)
        r_cpu.set_property("foreground", "#1f1f1f")
        r_cpu.set_padding(6, 2)
        col_cpu.pack_start(r_cpu, True)
        col_cpu.add_attribute(r_cpu, "text", self.PC_CPU_STR)
        col_cpu.add_attribute(r_cpu, "cell-background", self.PC_CPU_BG)
        col_cpu.connect("clicked", lambda *_: self._toggle_proc_sort(self.PC_CPU_VAL))
        self._proc_view.append_column(col_cpu)

        # Coluna Memoria
        mem_hdr, self._hdr_mem_lbl = self._make_metric_col_header(_t("Memória"))
        col_mem = Gtk.TreeViewColumn()
        col_mem.set_widget(mem_hdr)
        col_mem.set_min_width(88)
        col_mem.set_alignment(1.0)
        col_mem.set_clickable(True)
        r_mem = Gtk.CellRendererText()
        r_mem.set_property("xalign", 1.0)
        r_mem.set_property("foreground", "#1f1f1f")
        r_mem.set_padding(6, 2)
        col_mem.pack_start(r_mem, True)
        col_mem.add_attribute(r_mem, "text", self.PC_MEM_STR)
        col_mem.add_attribute(r_mem, "cell-background", self.PC_MEM_BG)
        col_mem.connect("clicked", lambda *_: self._toggle_proc_sort(self.PC_MEM_VAL))
        self._proc_view.append_column(col_mem)

        # Coluna Disco
        disk_hdr, self._hdr_disk_lbl = self._make_metric_col_header(_t("Disco"))
        col_disk = Gtk.TreeViewColumn()
        col_disk.set_widget(disk_hdr)
        col_disk.set_min_width(82)
        col_disk.set_alignment(1.0)
        col_disk.set_clickable(True)
        r_disk = Gtk.CellRendererText()
        r_disk.set_property("xalign", 1.0)
        r_disk.set_property("foreground", "#1f1f1f")
        r_disk.set_padding(6, 2)
        col_disk.pack_start(r_disk, True)
        col_disk.add_attribute(r_disk, "text", self.PC_DISK_STR)
        col_disk.add_attribute(r_disk, "cell-background", self.PC_DISK_BG)
        col_disk.connect("clicked", lambda *_: self._toggle_proc_sort(self.PC_DISK_VAL))
        self._proc_view.append_column(col_disk)

        self._proc_view.get_selection().connect("changed", self._on_selection_changed)
        self._proc_view.connect("button-press-event", self._on_proc_button_press)
        self._proc_view.connect("row-expanded", self._on_grupo_alternado, True)
        self._proc_view.connect("row-collapsed", self._on_grupo_alternado, False)
        self._proc_view.connect("map", lambda *_: GLib.idle_add(self._expand_initial_groups))

        self._proc_scroll = Gtk.ScrolledWindow()
        self._proc_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self._proc_scroll.add(self._proc_view)
        return self._proc_scroll

    # --- Pagina: Desempenho ---

    def _build_desempenho_page(self) -> Gtk.Widget:
        pane = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        left.set_size_request(195, -1)
        left.set_margin_start(8)
        left.set_margin_end(8)
        left.set_margin_top(10)
        left.set_margin_bottom(10)

        self._perf_list = Gtk.ListBox()
        self._perf_list.get_style_context().add_class("tm-perf-list")
        self._perf_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._perf_cards: dict[str, dict] = {}

        card_defs = [
            ("cpu", "CPU", "#0067c0"),
            ("mem", "Memória", "#8764b8"),
            ("disk", "Disco 0", "#107c10"),
            ("net", self._sampler.net_kind, "#b45309"),
        ]
        for key, title, color in card_defs:
            row = Gtk.ListBoxRow()
            row._perf_key = key
            hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            mini = PerfGraph(color, mini=True)
            hb.pack_start(mini, False, False, 0)
            tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            tb.set_valign(Gtk.Align.CENTER)
            tl = Gtk.Label(label=title, xalign=0)
            tl.get_style_context().add_class("tm-card-name")
            sl = Gtk.Label(label="", xalign=0)
            sl.get_style_context().add_class("tm-card-sub")
            sl.set_ellipsize(Pango.EllipsizeMode.END)
            tb.pack_start(tl, False, False, 0)
            tb.pack_start(sl, False, False, 0)
            hb.pack_start(tb, True, True, 0)
            row.add(hb)
            self._perf_list.add(row)
            self._perf_cards[key] = {"row": row, "mini": mini, "title": tl, "sub": sl, "color": color}

        self._perf_list.connect("row-selected", self._on_perf_selected)
        left.pack_start(self._perf_list, True, True, 0)
        pane.pack_start(left, False, False, 0)

        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep.get_style_context().add_class("tm-divider")
        pane.pack_start(sep, False, False, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        right.set_margin_start(16)
        right.set_margin_end(16)
        right.set_margin_top(12)
        right.set_margin_bottom(12)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._perf_title_lbl = Gtk.Label(label="CPU", xalign=0)
        self._perf_title_lbl.get_style_context().add_class("tm-perf-title")
        self._perf_model_lbl = Gtk.Label(label="", xalign=1)
        self._perf_model_lbl.get_style_context().add_class("tm-perf-model")
        self._perf_model_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        hdr.pack_start(self._perf_title_lbl, False, False, 0)
        hdr.pack_end(self._perf_model_lbl, True, True, 0)
        right.pack_start(hdr, False, False, 0)

        sub_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._perf_axis_lbl = Gtk.Label(label="% Utilização", xalign=0)
        self._perf_axis_lbl.get_style_context().add_class("tm-metric-lbl")
        self._perf_max_lbl = Gtk.Label(label="100%", xalign=1)
        self._perf_max_lbl.get_style_context().add_class("tm-metric-lbl")
        sub_hdr.pack_start(self._perf_axis_lbl, False, False, 0)
        sub_hdr.pack_end(self._perf_max_lbl, False, False, 0)
        right.pack_start(sub_hdr, False, False, 0)

        self._perf_graph_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._perf_graphs = {
            "cpu": PerfGraph("#0067c0", mini=False),
            "mem": PerfGraph("#8764b8", mini=False),
            "disk": PerfGraph("#107c10", mini=False),
            "net": PerfGraph("#b45309", mini=False),
        }
        self._perf_graph_stack = Gtk.Stack()
        self._perf_graph_stack.set_transition_type(Gtk.StackTransitionType.NONE)
        for k, g in self._perf_graphs.items():
            self._perf_graph_stack.add_named(g, k)
        self._perf_graph_box.pack_start(self._perf_graph_stack, True, True, 0)
        right.pack_start(self._perf_graph_box, True, True, 0)

        self._perf_metrics_grid = Gtk.Grid()
        self._perf_metrics_grid.set_column_spacing(26)
        self._perf_metrics_grid.set_row_spacing(8)
        right.pack_start(self._perf_metrics_grid, False, False, 4)

        pane.pack_start(right, True, True, 0)
        self._perf_list.select_row(self._perf_cards["cpu"]["row"])
        return pane

    # --- Pagina: Aplicativos de inicializacao ---

    def _build_inicializacao_page(self) -> Gtk.Widget:
        self._auto_store = Gtk.ListStore(str, str, str, bool, str)  # name, status, filename, enabled, path
        self._auto_view = Gtk.TreeView(model=self._auto_store)
        self._auto_view.get_style_context().add_class("tm-tree")
        self._auto_view.set_enable_search(False)

        col_n = Gtk.TreeViewColumn("Nome")
        col_n.set_expand(True)
        col_n.set_resizable(True)
        rn = Gtk.CellRendererText()
        rn.set_property("ellipsize", Pango.EllipsizeMode.END)
        rn.set_padding(6, 4)
        col_n.pack_start(rn, True)
        col_n.add_attribute(rn, "text", 0)
        self._auto_view.append_column(col_n)

        col_s = Gtk.TreeViewColumn("Status")
        col_s.set_min_width(120)
        rs = Gtk.CellRendererText()
        rs.set_padding(6, 4)
        col_s.pack_start(rs, True)
        col_s.add_attribute(rs, "text", 1)
        self._auto_view.append_column(col_s)

        self._auto_view.get_selection().connect("changed", self._on_selection_changed)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sc.add(self._auto_view)
        return sc

    # --- Pagina: Detalhes ---

    def _build_detalhes_page(self) -> Gtk.Widget:
        self._det_store = Gtk.ListStore(
            str,    # DC_KEY
            int,    # DC_PID
            int,    # DC_START
            str,    # DC_NAME
            str,    # DC_PID_STR
            str,    # DC_STATUS
            str,    # DC_USER
            str,    # DC_CPU_STR
            float,  # DC_CPU_VAL
            str,    # DC_MEM_STR
            float,  # DC_MEM_VAL
            str,    # DC_CMD
        )
        self._det_view = Gtk.TreeView(model=self._det_store)
        self._det_view.get_style_context().add_class("tm-tree")
        self._det_view.set_headers_clickable(True)
        self._det_view.set_enable_search(False)

        cols = [
            ("Nome", self.DC_NAME, 160, 0.0, False, self.DC_NAME),
            ("PID", self.DC_PID_STR, 64, 1.0, False, self.DC_PID),
            ("Status", self.DC_STATUS, 96, 0.0, False, self.DC_STATUS),
            ("Usuário", self.DC_USER, 88, 0.0, False, self.DC_USER),
            ("CPU", self.DC_CPU_STR, 64, 1.0, False, self.DC_CPU_VAL),
            ("Memória", self.DC_MEM_STR, 84, 1.0, False, self.DC_MEM_VAL),
            ("Linha de comando", self.DC_CMD, 180, 0.0, True, self.DC_CMD),
        ]
        for title, text_col, min_w, xalign, expand, sort_col in cols:
            col = Gtk.TreeViewColumn(title)
            col.set_resizable(True)
            col.set_clickable(True)
            col.set_min_width(min_w)
            col.set_expand(expand)
            r = Gtk.CellRendererText()
            r.set_property("xalign", xalign)
            r.set_property("ellipsize", Pango.EllipsizeMode.END)
            r.set_padding(5, 2)
            col.pack_start(r, True)
            col.add_attribute(r, "text", text_col)
            col.connect("clicked", lambda _c, sc=sort_col: self._toggle_det_sort(sc))
            self._det_view.append_column(col)

        self._det_view.get_selection().connect("changed", self._on_selection_changed)
        self._det_view.connect("button-press-event", self._on_det_button_press)

        self._det_scroll = Gtk.ScrolledWindow()
        self._det_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self._det_scroll.add(self._det_view)
        return self._det_scroll

    # --- Navegacao, atalhos e estado da janela ---

    def _select_page(self, key: str) -> None:
        if key not in self._nav_rows:
            key = "processos"
        self._current_page = key
        self._nav_list.select_row(self._nav_rows[key])
        self._stack.set_visible_child_name(key)

        titles = {k: lbl for k, lbl, _ic in self._pages}
        self._title_lbl.set_text(_t(titles.get(key, "Processos")))

        self._search_entry.set_visible(key in ("processos", "detalhes", "inicializacao"))
        self._end_task_btn.set_visible(key in ("processos", "detalhes"))
        self._autostart_btn.set_visible(key == "inicializacao")
        self._footer_bar.set_visible(key in ("processos", "detalhes", "inicializacao"))

        if key == "inicializacao":
            self._refresh_autostart()
        elif key == "desempenho":
            self._refresh_desempenho()
        elif key == "detalhes":
            if self._procs_stale:
                self._update_all()
            else:
                self._refresh_detalhes(self._last_procs)
        elif key == "processos":
            if self._procs_stale:
                self._update_all()
            else:
                self._refresh_processos(self._last_procs)

        self._on_selection_changed()

    def _focus_active_list(self) -> None:
        if self._current_page == "processos":
            self._proc_view.grab_focus()
        elif self._current_page == "detalhes":
            self._det_view.grab_focus()
        elif self._current_page == "inicializacao":
            self._auto_view.grab_focus()

    def _on_nav_selected(self, _lb, row) -> None:
        if row is None:
            return
        key = getattr(row, "_page_key", "processos")
        if key != self._current_page:
            self._select_page(key)

    def _on_search_changed(self, entry) -> None:
        self._search_text = entry.get_text().strip().lower()
        if self._current_page == "processos":
            self._refresh_processos(self._last_procs)
        elif self._current_page == "detalhes":
            self._refresh_detalhes(self._last_procs)
        elif self._current_page == "inicializacao":
            self._refresh_autostart()

    def _on_window_state(self, _w, event) -> bool:
        is_min = bool(event.new_window_state & Gdk.WindowState.ICONIFIED)
        if is_min != self._minimized:
            self._minimized = is_min
            if is_min:
                self._stop_timer()
            elif not self._bench:
                self._update_all()
                self._start_timer()
        return False

    def _on_key_press(self, _w, event) -> bool:
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        kv = event.keyval
        focus = self.get_focus()
        in_entry = isinstance(focus, Gtk.Entry)

        if ctrl and kv in (Gdk.KEY_f, Gdk.KEY_F):
            if self._search_entry.get_visible():
                self._search_entry.grab_focus()
            return True
        if ctrl and kv in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            keys = [k for k, _l, _i in self._pages]
            idx = keys.index(self._current_page) if self._current_page in keys else 0
            nxt = (idx - 1) % len(keys) if shift or kv == Gdk.KEY_ISO_Left_Tab else (idx + 1) % len(keys)
            self._select_page(keys[nxt])
            return True
        if kv == Gdk.KEY_F5:
            self._update_all()
            return True
        if kv == Gdk.KEY_Escape:
            if self._search_entry.get_text():
                self._search_entry.set_text("")
                return True
        if kv == Gdk.KEY_Delete and not in_entry:
            if self._current_page in ("processos", "detalhes"):
                self._request_end_selected(force=False)
                return True
        return False

    def _on_destroy(self, _w) -> None:
        self._destroyed = True
        self._stop_timer()
        if self._fast_refresh_id != 0:
            try:
                GLib.source_remove(self._fast_refresh_id)
            except Exception:
                pass
            self._fast_refresh_id = 0
        for tid in list(self._pending_close_timers.values()):
            try:
                GLib.source_remove(tid)
            except Exception:
                pass
        self._pending_close_timers.clear()
        self._x11.close()

    def _start_timer(self) -> None:
        if self._timer_id == 0 and not self._minimized and not self._destroyed:
            self._timer_id = GLib.timeout_add(UPDATE_INTERVAL_MS, self._on_timer_tick)

    def _stop_timer(self) -> None:
        if self._timer_id != 0:
            try:
                GLib.source_remove(self._timer_id)
            except Exception:
                pass
            self._timer_id = 0

    def _on_timer_tick(self) -> bool:
        if self._destroyed or self._minimized:
            self._timer_id = 0
            return False
        try:
            self._update_all()
        except Exception:
            pass
        return True

    def _schedule_fast_refresh(self) -> None:
        if self._bench or self._destroyed or self._minimized or self._fast_refresh_id != 0:
            return
        def _tick() -> bool:
            self._fast_refresh_id = 0
            if self._destroyed or self._minimized:
                return False
            if self._current_page in ("processos", "detalhes"):
                self._update_all()
            return False
        self._fast_refresh_id = GLib.timeout_add(400, _tick)

    # --- Loop de atualizacao ---

    def _update_all(self) -> None:
        sys_cpu_total, _dt, now = self._sampler.sample()
        need_procs = self._current_page in ("processos", "detalhes")

        if need_procs:
            windows_by_pid = self._x11.list_windows()
            procs, threads, valid_pair = self._reader.snapshot(sys_cpu_total, now, windows_by_pid)
            self._sampler.proc_count = len(procs)
            self._sampler.thread_count = threads
            self._last_procs = procs
            self._procs_stale = False
            if not valid_pair:
                self._schedule_fast_refresh()
        else:
            proc_count, threads = self._reader.count_procs_and_threads()
            self._reader.reset_baseline()
            self._procs_stale = True
            self._sampler.proc_count = proc_count
            self._sampler.thread_count = threads
            procs = self._last_procs

        # Atualiza somente a pagina visivel (historico continua sendo coletado)
        if self._current_page == "processos":
            self._refresh_processos(procs)
        elif self._current_page == "desempenho":
            self._refresh_desempenho()
        elif self._current_page == "detalhes":
            self._refresh_detalhes(procs)

        self._status_lbl.set_text(
            f"{_t('Processos')}: {self._sampler.proc_count}   •   CPU: {_fmt_pct(self._sampler.cpu_pct)}   •   "
            f"{_t('Memória')}: {_fmt_pct(self._sampler.mem_pct)}"
        )

    # --- Agrupamento e atualizacao no lugar de Processos ---

    @staticmethod
    def _mesma_familia(filho: dict, raiz: dict) -> bool:
        """Auxiliar do programa: mora na pasta dele ou numa pasta com o nome dele."""
        fp = filho["path"]
        if not fp or not raiz["path"]:
            return False
        pasta = os.path.dirname(raiz["path"])
        if pasta and pasta not in _PASTAS_COMUNS and fp.startswith(pasta + "/"):
            return True
        nome = raiz["name"].lower()
        return len(nome) >= 4 and nome in fp.lower().split("/")[:-1]

    def _find_group_root(self, pid: int, procs: dict[int, dict]) -> int:
        """Ancestral mais alto do mesmo programa.

        Sobe ate um limite seguro (sessao, painel, shells, outro usuario) e
        aceita o ancestral quando e o mesmo programa ou quando este processo e
        um auxiliar dele.
        """
        p = procs.get(pid)
        if not p:
            return pid
        melhor = pid
        filho = p
        visited = {pid}
        while True:
            ppid = filho["ppid"]
            if ppid <= 1 or ppid in visited:
                break
            parent = procs.get(ppid)
            if not parent or parent["uid"] != p["uid"]:
                break
            if parent["comm"].lower() in _NEVER_CLIMB or parent["group_key"].lower() in _NEVER_CLIMB:
                break
            visited.add(ppid)
            if (
                parent["group_key"] == p["group_key"]
                or (bool(parent["windows"]) and parent["name"].lower() == p["name"].lower())
                or self._mesma_familia(p, parent)
            ):
                melhor = ppid
            filho = parent
        return melhor

    def _toggle_proc_sort(self, col: int) -> None:
        if self._proc_sort_col == col:
            self._proc_sort_desc = not self._proc_sort_desc
        else:
            self._proc_sort_col = col
            self._proc_sort_desc = col in (self.PC_CPU_VAL, self.PC_MEM_VAL, self.PC_DISK_VAL)
        self._refresh_processos(self._last_procs)

    def _sort_key_for_proc(self, item: dict):
        col = self._proc_sort_col
        if col == self.PC_CPU_VAL:
            return item["cpu"]
        if col == self.PC_MEM_VAL:
            return item["mem"]
        if col == self.PC_DISK_VAL:
            return item["disk"]
        if col == self.PC_STATUS:
            return item["status"].lower()
        return item["name"].lower()

    def _build_proc_groups(self, procs: dict[int, dict]) -> dict[str, list[dict]]:
        q = self._search_text
        buckets: dict[int, list[dict]] = {}
        for pid, p in procs.items():
            root = self._find_group_root(pid, procs)
            buckets.setdefault(root, []).append(p)

        groups: dict[str, list[dict]] = {"__grp__:apps": [], "__grp__:bg": [], "__grp__:sys": []}
        for root_pid, members in buckets.items():
            # Filtro de busca: mantem grupo se qualquer membro casar
            if q:
                matched = [
                    m for m in members
                    if (
                        q in m["name"].lower()
                        or q in m["comm"].lower()
                        or q in m.get("exe", "").lower()
                        or q in str(m["pid"])
                    )
                ]
                if not matched:
                    continue
                display_members = matched if len(matched) < len(members) else members
            else:
                display_members = members

            rep = procs.get(root_pid) or display_members[0]
            has_win = any(bool(m["windows"]) for m in members)
            is_user = rep["uid"] == _MY_UID

            total_cpu = sum(m["cpu"] for m in display_members)
            total_mem = sum(m["mem"] for m in display_members)
            total_disk = sum(m["disk"] for m in display_members)
            if len(display_members) > 1:
                name_disp = f"{rep['name']} ({len(display_members)})"
            else:
                name_disp = rep["name"]

            status_disp = ""
            if any(m["state"] in ("T", "t") for m in display_members):
                status_disp = "Suspenso"
            elif rep["state"] == "Z":
                status_disp = "Zumbi"

            child_rows = []
            if len(display_members) > 1:
                for m in display_members:
                    m_st = "Suspenso" if m["state"] in ("T", "t") else ("Zumbi" if m["state"] == "Z" else "")
                    child_rows.append({
                        "key": f"c:{m['pid']}:{m['starttime']}",
                        "pid": m["pid"],
                        "start": m["starttime"],
                        "name": m["name"] if m["windows"] else f"{m['comm']} ({m['pid']})",
                        "icon": self._app_index.get_pixbuf(m["icon"]),
                        "status": m_st,
                        "cpu": m["cpu"],
                        "mem": m["mem"],
                        "disk": m["disk"],
                        "child_pids": f"{m['pid']}:{m['starttime']}",
                    })
                child_rows.sort(key=self._sort_key_for_proc, reverse=self._proc_sort_desc)

            entry = {
                "key": f"r:{rep['pid']}:{rep['starttime']}",
                "pid": rep["pid"],
                "start": rep["starttime"],
                "name": name_disp,
                "icon": self._app_index.get_pixbuf(rep["icon"]),
                "status": status_disp,
                "cpu": total_cpu,
                "mem": total_mem,
                "disk": total_disk,
                "child_pids": ",".join(f"{m['pid']}:{m['starttime']}" for m in display_members),
                "children": child_rows,
            }

            if has_win and is_user:
                groups["__grp__:apps"].append(entry)
            elif is_user:
                groups["__grp__:bg"].append(entry)
            else:
                groups["__grp__:sys"].append(entry)

        for gkey in groups:
            groups[gkey].sort(key=self._sort_key_for_proc, reverse=self._proc_sort_desc)
        return groups

    def _row_values_for_proc(self, item: dict, is_parent: bool) -> list:
        cpu = min(100.0, max(0.0, item["cpu"]))
        mem = max(0.0, item["mem"])
        disk = max(0.0, item["disk"])
        return [
            item["key"],
            item["pid"],
            item["start"],
            False,
            item["name"],
            item["icon"],
            item["status"],
            _fmt_pct(cpu, 1),
            cpu,
            _tint_cpu(cpu),
            _fmt_mb(mem),
            mem,
            _tint_mem(mem),
            _fmt_mbs(disk),
            disk,
            _tint_disk(disk),
            Pango.Weight.NORMAL,
            False,
            item["child_pids"],
        ]

    def _reconcile_children(self, parent_iter: Gtk.TreeIter, items: list[dict], is_top_group: bool) -> None:
        store = self._proc_store
        existing: dict[str, Gtk.TreeIter] = {}
        it = store.iter_children(parent_iter)
        while it is not None:
            k = store.get_value(it, self.PC_KEY)
            existing[k] = it
            it = store.iter_next(it)

        wanted_keys = {x["key"] for x in items}

        # Remove apenas os que sumiram
        for k, cit in list(existing.items()):
            if k not in wanted_keys:
                # Limpa subfilhos do indice
                sub = store.iter_children(cit)
                while sub is not None:
                    self._proc_iters.pop(store.get_value(sub, self.PC_KEY), None)
                    sub = store.iter_next(sub)
                store.remove(cit)
                existing.pop(k, None)
                self._proc_iters.pop(k, None)

        # Atualiza existentes no lugar / insere novos
        for item in items:
            k = item["key"]
            vals = self._row_values_for_proc(item, is_top_group)
            cit = existing.get(k)
            if cit is not None:
                # Atualiza somente colunas dinamicas (preserva selecao e expansao)
                for col_idx in (
                    self.PC_NAME, self.PC_STATUS,
                    self.PC_CPU_STR, self.PC_CPU_VAL, self.PC_CPU_BG,
                    self.PC_MEM_STR, self.PC_MEM_VAL, self.PC_MEM_BG,
                    self.PC_DISK_STR, self.PC_DISK_VAL, self.PC_DISK_BG,
                    self.PC_CHILD_PIDS,
                ):
                    if store.get_value(cit, col_idx) != vals[col_idx]:
                        store.set_value(cit, col_idx, vals[col_idx])
            else:
                cit = store.append(parent_iter, vals)
                existing[k] = cit
                self._proc_iters[k] = cit

            if is_top_group and (item.get("children") or store.iter_has_child(cit)):
                self._reconcile_children(cit, item.get("children", []), False)

        # Reordena no lugar somente se a ordem mudou
        cur_order: list[str] = []
        it = store.iter_children(parent_iter)
        while it is not None:
            cur_order.append(store.get_value(it, self.PC_KEY))
            it = store.iter_next(it)
        target_order = [x["key"] for x in items]
        if cur_order != target_order and len(cur_order) == len(target_order):
            # TreeStore.reorder nao existe no PyGObject: move so quem saiu do lugar
            it = store.iter_children(parent_iter)
            for k in target_order:
                if it is not None and store.get_value(it, self.PC_KEY) == k:
                    it = store.iter_next(it)
                else:
                    store.move_before(existing[k], it)

    def _expand_initial_groups(self) -> bool:
        """Mantem cada grupo aberto ou fechado como a pessoa deixou.

        O GTK fecha sozinho o grupo que fica vazio (ex.: durante uma busca),
        entao a escolha fica guardada em _grupo_aberto. Na busca, tudo abre.
        """
        if self._destroyed or not self._proc_view.get_mapped():
            return False
        self._ajustando_grupos = True
        try:
            for gkey, git in self._proc_grp_iters.items():
                if not self._proc_store.iter_has_child(git):
                    continue
                path = self._proc_store.get_path(git)
                aberto = bool(self._search_text) or self._grupo_aberto[gkey]
                if aberto and not self._proc_view.row_expanded(path):
                    self._proc_view.expand_row(path, False)
                elif not aberto and self._proc_view.row_expanded(path):
                    self._proc_view.collapse_row(path)
        finally:
            self._ajustando_grupos = False
        return False

    def _on_grupo_alternado(self, _view, it, _path, aberto: bool) -> None:
        if self._ajustando_grupos or self._search_text:
            return
        gkey = self._proc_store.get_value(it, self.PC_KEY)
        if gkey in self._grupo_aberto:
            self._grupo_aberto[gkey] = aberto

    def _refresh_processos(self, procs: dict[int, dict]) -> None:
        # Atualiza cabecalhos com totais globais
        self._hdr_cpu_lbl.set_text(_fmt_pct(self._sampler.cpu_pct))
        self._hdr_mem_lbl.set_text(_fmt_pct(self._sampler.mem_pct))
        self._hdr_disk_lbl.set_text(_fmt_pct(self._sampler.disk_pct))

        groups = self._build_proc_groups(procs)
        labels = {
            "__grp__:apps": f"{_t('Aplicativos')} ({len(groups['__grp__:apps'])})",
            "__grp__:bg": f"{_t('Processos em segundo plano')} ({len(groups['__grp__:bg'])})",
            "__grp__:sys": f"{_t('Processos do sistema')} ({len(groups['__grp__:sys'])})",
        }
        for gkey in ("__grp__:apps", "__grp__:bg", "__grp__:sys"):
            git = self._proc_grp_iters[gkey]
            if self._proc_store.get_value(git, self.PC_NAME) != labels[gkey]:
                self._proc_store.set_value(git, self.PC_NAME, labels[gkey])
            self._ajustando_grupos = True  # fechar por ficar vazio nao e escolha da pessoa
            self._reconcile_children(git, groups[gkey], True)
            self._ajustando_grupos = False
        self._expand_initial_groups()

    # --- Atualizacao de Desempenho ---

    def _on_perf_selected(self, _lb, row) -> None:
        if row is None:
            return
        self._perf_selected = getattr(row, "_perf_key", "cpu")
        self._refresh_desempenho()

    def _set_metrics(self, pairs: list[tuple[str, str]]) -> None:
        names = [lbl for lbl, _val in pairs]
        if names == self._perf_metric_names and len(self._perf_metric_val_labels) == len(pairs):
            for label_widget, (_lbl, val) in zip(self._perf_metric_val_labels, pairs):
                if label_widget.get_text() != val:
                    label_widget.set_text(val)
            return

        for ch in self._perf_metrics_grid.get_children():
            self._perf_metrics_grid.remove(ch)
            ch.destroy()
        self._perf_metric_names = names
        self._perf_metric_val_labels = []
        cols = 3
        for idx, (lbl, val) in enumerate(pairs):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            l1 = Gtk.Label(label=lbl, xalign=0)
            l1.get_style_context().add_class("tm-metric-lbl")
            l2 = Gtk.Label(label=val, xalign=0)
            l2.get_style_context().add_class("tm-metric-val")
            box.pack_start(l1, False, False, 0)
            box.pack_start(l2, False, False, 0)
            self._perf_metrics_grid.attach(box, idx % cols, idx // cols, 1, 1)
            self._perf_metric_val_labels.append(l2)
        self._perf_metrics_grid.show_all()

    def _refresh_desempenho(self) -> None:
        s = self._sampler

        # Atualiza cartoes da esquerda
        self._perf_cards["cpu"]["mini"].set_data(s.cpu_hist, 100.0)
        self._perf_cards["cpu"]["sub"].set_text(
            f"{_fmt_pct(s.cpu_pct)}  {_fmt_pt(s.cpu_cur_ghz, 2)} GHz"
        )

        self._perf_cards["mem"]["mini"].set_data(s.mem_hist, 100.0)
        self._perf_cards["mem"]["sub"].set_text(
            f"{_fmt_gb(s.mem_used_mb / 1024.0)}/{_fmt_gb(s.mem_total_mb / 1024.0)} ({_fmt_pct(s.mem_pct)})"
        )

        self._perf_cards["disk"]["mini"].set_data(s.disk_hist, 100.0)
        self._perf_cards["disk"]["sub"].set_text(
            f"{s.disk_info['kind']}  {_fmt_pct(s.disk_pct)}"
        )

        max_net = max(125_000.0, max(s.net_rx_hist, default=0.0), max(s.net_tx_hist, default=0.0))
        self._perf_cards["net"]["title"].set_text(s.net_kind)
        self._perf_cards["net"]["mini"].set_data(s.net_rx_hist, max_net, s.net_tx_hist)
        self._perf_cards["net"]["sub"].set_text(
            f"R: {_fmt_rate_bits(s.net_rx_bps)} E: {_fmt_rate_bits(s.net_tx_bps)}"
        )

        # Painel direito
        sel = self._perf_selected
        self._perf_graph_stack.set_visible_child_name(sel)

        if sel == "cpu":
            self._perf_title_lbl.set_text("CPU")
            self._perf_model_lbl.set_text(s.cpu_model)
            self._perf_axis_lbl.set_text("% Utilização")
            self._perf_max_lbl.set_text("100%")
            self._perf_graphs["cpu"].set_data(s.cpu_hist, 100.0)
            pairs = [
                ("Utilização", _fmt_pct(s.cpu_pct)),
                ("Velocidade", f"{_fmt_pt(s.cpu_cur_ghz, 2)} GHz"),
                ("Processos", str(s.proc_count)),
                ("Threads", str(s.thread_count)),
                ("Tempo de atividade", _fmt_uptime(s.uptime_s)),
                ("Núcleos", str(s.cpu_cores)),
                ("Processadores lógicos", str(s.cpu_logical)),
            ]
            if s.cpu_max_ghz > 0:
                pairs.append(("Velocidade máxima", f"{_fmt_pt(s.cpu_max_ghz, 2)} GHz"))
            if s.cpu_l2:
                pairs.append(("Cache L2", s.cpu_l2))
            if s.cpu_l3:
                pairs.append(("Cache L3", s.cpu_l3))
            self._set_metrics(pairs)

        elif sel == "mem":
            self._perf_title_lbl.set_text("Memória")
            self._perf_model_lbl.set_text(f"{_fmt_gb(s.mem_total_mb / 1024.0)}")
            self._perf_axis_lbl.set_text("Uso de memória")
            self._perf_max_lbl.set_text(_fmt_gb(s.mem_total_mb / 1024.0))
            self._perf_graphs["mem"].set_data(s.mem_hist, 100.0)
            pairs = [
                ("Em uso", _fmt_gb(s.mem_used_mb / 1024.0)),
                ("Disponível", _fmt_gb(s.mem_avail_mb / 1024.0)),
                ("Em cache", _fmt_mb(s.mem_cached_mb)),
                ("Memória de troca", f"{_fmt_mb(s.swap_used_mb)} / {_fmt_mb(s.swap_total_mb)}"),
            ]
            if s.has_zswap:
                pairs.append(("Memória comprimida", _fmt_mb(s.mem_zswap_mb)))
                pairs.append(("Original comprimido", _fmt_mb(s.mem_zswapped_mb)))
            self._set_metrics(pairs)

        elif sel == "disk":
            di = s.disk_info
            self._perf_title_lbl.set_text("Disco 0")
            self._perf_model_lbl.set_text(di["model"])
            self._perf_axis_lbl.set_text("Tempo de atividade")
            self._perf_max_lbl.set_text("100%")
            self._perf_graphs["disk"].set_data(s.disk_hist, 100.0)
            self._set_metrics([
                ("Tempo de atividade", _fmt_pct(s.disk_pct)),
                ("Velocidade de leitura", _fmt_mbs(s.disk_read_mbs)),
                ("Velocidade de gravação", _fmt_mbs(s.disk_write_mbs)),
                ("Capacidade", _fmt_gb(di["cap_gb"])),
                ("Tipo", di["kind"]),
            ])

        elif sel == "net":
            self._perf_title_lbl.set_text(s.net_kind)
            self._perf_model_lbl.set_text("Interface ativa")
            self._perf_axis_lbl.set_text("Taxa de transferência")
            self._perf_max_lbl.set_text(_fmt_rate_bits(max_net))
            self._perf_graphs["net"].set_data(s.net_rx_hist, max_net, s.net_tx_hist)
            self._set_metrics([
                ("Envio", _fmt_rate_bits(s.net_tx_bps)),
                ("Recebimento", _fmt_rate_bits(s.net_rx_bps)),
            ])

    # --- Aplicativos de inicializacao ---

    def _refresh_autostart(self) -> None:
        items = load_autostart_items()
        q = self._search_text
        if q:
            items = [it for it in items if q in it["name"].lower() or q in it["filename"].lower()]

        sel_fn = None
        model, it = self._auto_view.get_selection().get_selected()
        if it is not None:
            sel_fn = model.get_value(it, 2)

        self._auto_store.clear()
        for item in items:
            row_it = self._auto_store.append([
                item["name"],
                "Habilitado" if item["enabled"] else "Desabilitado",
                item["filename"],
                item["enabled"],
                item["path"],
            ])
            if sel_fn and item["filename"] == sel_fn:
                self._auto_view.get_selection().select_iter(row_it)
        self._on_selection_changed()

    def _on_toggle_autostart(self, _btn) -> None:
        model, it = self._auto_view.get_selection().get_selected()
        if it is None:
            return
        name = model.get_value(it, 0)
        fn = model.get_value(it, 2)
        enabled = model.get_value(it, 3)
        path = model.get_value(it, 4)

        if enabled:
            low = f"{name} {fn}".lower()
            if any(tok in low for tok in _ESSENTIAL_AUTOSTART):
                ok_disable = self._confirm(
                    f"Desabilitar \"{name}\"?",
                    "Este item faz parte do funcionamento normal da sessão. Deseja desabilitar mesmo assim?",
                    ok="Desabilitar",
                    danger=True,
                )
                if self._destroyed or not ok_disable:
                    return

        ok, err = set_autostart_hidden(fn, path, hidden=enabled)
        if not ok:
            self._error("Não foi possível alterar", err)
            return
        self._refresh_autostart()

    # --- Detalhes (atualizacao no lugar) ---

    def _toggle_det_sort(self, col: int) -> None:
        if self._det_sort_col == col:
            self._det_sort_desc = not self._det_sort_desc
        else:
            self._det_sort_col = col
            self._det_sort_desc = col in (self.DC_CPU_VAL, self.DC_MEM_VAL)
        self._refresh_detalhes(self._last_procs)

    def _refresh_detalhes(self, procs: dict[int, dict]) -> None:
        q = self._search_text
        items = []
        for pid, p in procs.items():
            if (
                q
                and q not in p["name"].lower()
                and q not in p["comm"].lower()
                and q not in p.get("exe", "").lower()
                and q not in str(pid)
            ):
                continue
            status = _STATE_LABELS.get(p["state"], "Em execução")
            items.append({
                "key": f"{pid}:{p['starttime']}",
                "pid": pid,
                "start": p["starttime"],
                "name": p["name"],
                "pid_str": str(pid),
                "status": status,
                "user": p["user"],
                "cpu_str": _fmt_pct(p["cpu"], 1),
                "cpu": p["cpu"],
                "mem_str": _fmt_mb(p["mem"]),
                "mem": p["mem"],
                "cmd": p["cmd"],
            })

        col_key_map = {
            self.DC_NAME: lambda x: x["name"].lower(),
            self.DC_PID: lambda x: x["pid"],
            self.DC_STATUS: lambda x: x["status"].lower(),
            self.DC_USER: lambda x: x["user"].lower(),
            self.DC_CPU_VAL: lambda x: x["cpu"],
            self.DC_MEM_VAL: lambda x: x["mem"],
            self.DC_CMD: lambda x: x["cmd"].lower(),
        }
        items.sort(key=col_key_map.get(self._det_sort_col, lambda x: x["cpu"]), reverse=self._det_sort_desc)

        store = self._det_store
        wanted = {x["key"] for x in items}
        for k, it in list(self._det_iters.items()):
            if k not in wanted:
                store.remove(it)
                self._det_iters.pop(k, None)

        for x in items:
            vals = [
                x["key"], x["pid"], x["start"], x["name"], x["pid_str"],
                x["status"], x["user"], x["cpu_str"], x["cpu"],
                x["mem_str"], x["mem"], x["cmd"],
            ]
            it = self._det_iters.get(x["key"])
            if it is not None:
                for idx in (self.DC_NAME, self.DC_STATUS, self.DC_CPU_STR, self.DC_CPU_VAL, self.DC_MEM_STR, self.DC_MEM_VAL, self.DC_CMD):
                    if store.get_value(it, idx) != vals[idx]:
                        store.set_value(it, idx, vals[idx])
            else:
                it = store.append(vals)
                self._det_iters[x["key"]] = it

        # Reordena sem perder selecao
        cur_order = []
        it = store.get_iter_first()
        while it is not None:
            cur_order.append(store.get_value(it, self.DC_KEY))
            it = store.iter_next(it)
        target_order = [x["key"] for x in items]
        if cur_order != target_order and len(cur_order) == len(target_order):
            pos_map = {k: i for i, k in enumerate(cur_order)}
            store.reorder([pos_map[k] for k in target_order])

    # --- Selecao, menu de contexto e acoes ---

    def _selected_target(self) -> tuple[int, int, str, list[tuple[int, int]]] | None:
        if self._current_page == "processos":
            model, it = self._proc_view.get_selection().get_selected()
            if it is None or model.get_value(it, self.PC_IS_HEADER):
                return None
            pid = int(model.get_value(it, self.PC_PID))
            start = int(model.get_value(it, self.PC_START))
            name = str(model.get_value(it, self.PC_NAME))
            raw_pids = str(model.get_value(it, self.PC_CHILD_PIDS) or "")
            targets = []
            for tok in raw_pids.split(","):
                if ":" in tok:
                    a, b = tok.split(":", 1)
                    if a.isdigit() and b.isdigit():
                        targets.append((int(a), int(b)))
            if not targets:
                targets = [(pid, start)]
            return pid, start, name, targets
        if self._current_page == "detalhes":
            model, it = self._det_view.get_selection().get_selected()
            if it is None:
                return None
            pid = int(model.get_value(it, self.DC_PID))
            start = int(model.get_value(it, self.DC_START))
            name = str(model.get_value(it, self.DC_NAME))
            return pid, start, name, [(pid, start)]
        return None

    def _on_selection_changed(self, *_args) -> None:
        if self._current_page in ("processos", "detalhes"):
            self._end_task_btn.set_sensitive(self._selected_target() is not None)
        elif self._current_page == "inicializacao":
            model, it = self._auto_view.get_selection().get_selected()
            if it is None:
                self._autostart_btn.set_sensitive(False)
            else:
                enabled = bool(model.get_value(it, 3))
                self._autostart_btn.set_label("Desabilitar" if enabled else "Habilitar")
                self._autostart_btn.set_sensitive(True)

    def _show_context_menu(self, view: Gtk.TreeView, event, is_proc: bool) -> bool:
        if event.button != 3:
            return False
        hit = view.get_path_at_pos(int(event.x), int(event.y))
        if hit is None:
            return False
        path = hit[0]
        view.get_selection().select_path(path)
        target = self._selected_target()
        if target is None:
            return False

        menu = Gtk.Menu()
        if is_proc:
            it = self._proc_store.get_iter(path)
            if self._proc_store.iter_has_child(it):
                expanded = view.row_expanded(path)
                mi_exp = Gtk.MenuItem(label="Recolher" if expanded else "Expandir")
                mi_exp.connect(
                    "activate",
                    lambda *_: view.collapse_row(path) if expanded else view.expand_row(path, False),
                )
                menu.append(mi_exp)
                menu.append(Gtk.SeparatorMenuItem())

        mi_end = Gtk.MenuItem(label="Finalizar tarefa")
        mi_end.connect("activate", lambda *_: self._request_end_selected(force=False))
        menu.append(mi_end)

        mi_kill = Gtk.MenuItem(label="Forçar encerramento")
        mi_kill.connect("activate", lambda *_: self._request_end_selected(force=True))
        menu.append(mi_kill)

        menu.append(Gtk.SeparatorMenuItem())

        mi_loc = Gtk.MenuItem(label="Abrir local do arquivo")
        mi_loc.connect("activate", lambda *_: self._open_file_location(target[0]))
        menu.append(mi_loc)

        mi_web = Gtk.MenuItem(label="Pesquisar online")
        mi_web.connect("activate", lambda *_: self._search_online(target[2]))
        menu.append(mi_web)

        if is_proc:
            mi_prop = Gtk.MenuItem(label="Propriedades")
            mi_prop.connect("activate", lambda *_: self._open_in_details(target[0]))
            menu.append(mi_prop)

        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def _on_proc_button_press(self, view, event) -> bool:
        return self._show_context_menu(view, event, is_proc=True)

    def _on_det_button_press(self, view, event) -> bool:
        return self._show_context_menu(view, event, is_proc=False)

    def _open_file_location(self, pid: int) -> None:
        try:
            exe = os.readlink(f"/proc/{pid}/exe")
            folder = os.path.dirname(exe)
            if os.path.isdir(folder):
                uri = GLib.filename_to_uri(folder, None)
                Gio.AppInfo.launch_default_for_uri(uri, None)
                return
        except (OSError, GLib.Error):
            pass
        self._error("Não foi possível abrir o local", "Sem permissão para ler o caminho do executável.")

    def _search_online(self, name: str) -> None:
        clean = re.sub(r"\s*\(\d+\)$", "", name).strip()
        from urllib.parse import quote_plus
        url = f"https://www.google.com/search?q={quote_plus(clean)}"
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except Exception as e:
            self._error("Não foi possível abrir o navegador", str(e))

    def _open_in_details(self, pid: int) -> None:
        self._select_page("detalhes")
        self._refresh_detalhes(self._last_procs)
        it = self._det_store.get_iter_first()
        while it is not None:
            if self._det_store.get_value(it, self.DC_PID) == pid:
                self._det_view.get_selection().select_iter(it)
                path = self._det_store.get_path(it)
                if path is not None:
                    self._det_view.scroll_to_cell(path, None, True, 0.5, 0.0)
                break
            it = self._det_store.iter_next(it)

    # --- Encerramento seguro ---

    def _request_end_selected(self, force: bool = False) -> None:
        target = self._selected_target()
        if target is None:
            return
        lead_pid, lead_start, name, targets = target
        p = self._last_procs.get(lead_pid)

        # Verifica dono e processos essenciais (por comm/executavel, nunca nome exibido)
        for pid, _st in targets:
            info = self._last_procs.get(pid)
            nm = info["name"] if info else name
            cm = info["comm"] if info else ""
            ex = info.get("exe", "") if info else ""
            if _is_essential_proc(pid, cm, ex):
                self._error(
                    "Processo essencial",
                    f"\"{nm}\" é essencial para o funcionamento da sessão gráfica e não pode ser finalizado.",
                )
                return
            if info and info["uid"] != _MY_UID:
                self._error("Este processo é do sistema", "Este processo é do sistema e não pode ser finalizado por este usuário.")
                return

        if force:
            ok_force = self._confirm(
                f"Forçar encerramento de \"{name}\"?",
                "Dados não salvos serão perdidos.",
                ok="Forçar encerramento",
                danger=True,
            )
            if self._destroyed or not ok_force:
                return
            self._send_signal_to_targets(targets, signal.SIGKILL)
            self._update_all()
            return

        # Se tiver janela aberta, tenta fechar via _NET_CLOSE_WINDOW primeiro
        win_xids = []
        for pid, _st in targets:
            info = self._last_procs.get(pid)
            if info and info.get("windows"):
                for w in info["windows"]:
                    if w.get("xid"):
                        win_xids.append(w["xid"])

        if win_xids:
            tkey = frozenset(targets)
            if tkey in self._pending_close_timers:
                return
            for xid in win_xids:
                self._x11.close_window(xid)

            def _check_alive() -> bool:
                if self._destroyed:
                    self._pending_close_timers.pop(tkey, None)
                    return False
                if self._open_dialogs > 0:
                    self._pending_close_timers[tkey] = GLib.timeout_add(1000, _check_alive)
                    return False
                self._pending_close_timers.pop(tkey, None)
                still_alive = []
                for pid, st in targets:
                    ok, _msg = _verify_pid_identity(pid, st)
                    if ok:
                        still_alive.append((pid, st))
                com_janela = self._x11.list_windows() if still_alive else {}
                if still_alive and not any(pid in com_janela for pid, _s in still_alive):
                    # As janelas ja fecharam: encerra sem perguntar o que sobrou
                    self._send_signal_to_targets(still_alive, signal.SIGTERM)
                    if not self._destroyed:
                        self._update_all()
                elif still_alive:
                    ok_force = self._confirm(
                        f"\"{name}\" ainda está em execução",
                        "O programa não fechou após o pedido. Deseja forçar o encerramento? Dados não salvos serão perdidos.",
                        ok="Forçar encerramento",
                        danger=True,
                    )
                    if self._destroyed:
                        return False
                    if ok_force:
                        self._send_signal_to_targets(still_alive, signal.SIGKILL)
                        if not self._destroyed:
                            self._update_all()
                return False

            self._pending_close_timers[tkey] = GLib.timeout_add(CLOSE_WAIT_MS, _check_alive)
            return

        # Sem janela: SIGTERM
        self._send_signal_to_targets(targets, signal.SIGTERM)
        self._update_all()

    def _send_signal_to_targets(self, targets: list[tuple[int, int]], sig: int) -> None:
        errors = []
        for pid, st in targets:
            ok, msg = _verify_pid_identity(pid, st)
            if not ok:
                if msg == "Este processo é do sistema.":
                    errors.append(msg)
                continue
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
            except PermissionError:
                errors.append("Este processo é do sistema.")
            except OSError as e:
                errors.append(str(e))
        if errors:
            self._error("Não foi possível finalizar", errors[0])

    # --- Executar nova tarefa ---

    def _on_run_new_task(self, _btn) -> None:
        dlg = Gtk.Dialog(
            title="Executar nova tarefa",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dlg.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        ok_btn = dlg.add_button("Executar", Gtk.ResponseType.OK)
        ok_btn.get_style_context().add_class("tm-btn-primary")
        dlg.set_default_response(Gtk.ResponseType.OK)

        area = dlg.get_content_area()
        area.set_spacing(8)
        area.set_border_width(14)
        area.pack_start(Gtk.Label(label="Digite o nome de um programa ou comando:", xalign=0), False, False, 0)
        entry = Gtk.Entry()
        entry.set_activates_default(True)
        entry.set_size_request(340, -1)
        area.pack_start(entry, False, False, 0)
        dlg.show_all()

        resp = self._run_dialog(dlg, destroy=False)
        raw = entry.get_text().strip()
        dlg.destroy()

        if self._destroyed or resp != Gtk.ResponseType.OK or not raw:
            return
        try:
            args = shlex.split(raw)
        except ValueError as e:
            self._error("Comando inválido", f"Não foi possível interpretar o comando: {e}")
            return
        if not args:
            return
        try:
            novo = subprocess.Popen(
                args,
                shell=False,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            # Recolhe o processo quando ele terminar (evita "Zumbi" na lista)
            GLib.child_watch_add(GLib.PRIORITY_DEFAULT, novo.pid, lambda *_: None)
        except FileNotFoundError:
            self._error("Programa não encontrado", f"O comando \"{args[0]}\" não foi encontrado.")
        except PermissionError:
            self._error("Permissão negada", f"Sem permissão para executar \"{args[0]}\".")
        except OSError as e:
            self._error("Erro ao executar", str(e))

    # --- Dialogos ---

    def _run_dialog(self, dlg: Gtk.Dialog, destroy: bool = True):
        self._open_dialogs += 1
        try:
            return dlg.run()
        finally:
            self._open_dialogs = max(0, self._open_dialogs - 1)
            if destroy:
                try:
                    dlg.destroy()
                except Exception:
                    pass

    def _confirm(self, title: str, text: str, ok: str = "Confirmar", danger: bool = False) -> bool:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.WARNING if danger else Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text=str(title),
        )
        if text:
            dlg.format_secondary_text(str(text))
        dlg.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        btn = dlg.add_button(str(ok), Gtk.ResponseType.YES)
        if danger:
            btn.get_style_context().add_class("destructive-action")
        dlg.set_default_response(Gtk.ResponseType.CANCEL)
        resp = self._run_dialog(dlg)
        if self._destroyed:
            return False
        return resp == Gtk.ResponseType.YES

    def _error(self, title: str, text: str) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=str(title),
        )
        if text:
            dlg.format_secondary_text(str(text))
        self._run_dialog(dlg)
        if self._destroyed:
            return

    # --- Modo --bench ---

    def _on_bench_draw(self, _w, _cr) -> bool:
        if self._first_draw_ms is None:
            self._first_draw_ms = (time.monotonic() - _START_MONO) * 1000.0
            print(f"abertura_ms={int(round(self._first_draw_ms))}", flush=True)
            self.disconnect(self._draw_sig)
            GLib.idle_add(self._run_bench_updates)
        return False

    def _run_bench_updates(self) -> bool:
        times = []
        for _ in range(5):
            t0 = time.monotonic()
            self._update_all()
            times.append((time.monotonic() - t0) * 1000.0)
        avg = sum(times) / len(times)
        mx = max(times)
        print(f"atualizacao_ms media={int(round(avg))} max={int(round(mx))}", flush=True)
        app = self.get_application()
        if app is not None:
            app.quit()
        else:
            self.destroy()
        return False


# ---------------------------------------------------------------------------
# Aplicacao (instancia unica)
# ---------------------------------------------------------------------------

class TaskManagerApp(Gtk.Application):
    def __init__(self, start_page: str = "processos", bench: bool = False) -> None:
        flags = Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        if bench:
            flags |= Gio.ApplicationFlags.NON_UNIQUE
        super().__init__(application_id="local.win11.Tarefas", flags=flags)
        self._start_page = start_page
        self._bench = bench
        self._win: TaskManagerWindow | None = None

    def do_command_line(self, command_line) -> int:
        args = command_line.get_arguments()[1:]
        want_perf = "--desempenho" in args
        want_bench = "--bench" in args or self._bench
        if self._win is None:
            page = "desempenho" if (want_perf or self._start_page == "desempenho") else "processos"
            self._win = TaskManagerWindow(self, start_page=page, bench=want_bench)
        elif want_perf:
            self._win._select_page("desempenho")
        self._win.show_all()
        self._win._select_page(self._win._current_page)
        self._win.present()
        self._win._focus_active_list()
        return 0


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    start_page = "desempenho" if "--desempenho" in argv else "processos"
    bench = "--bench" in argv
    app = TaskManagerApp(start_page=start_page, bench=bench)
    return int(app.run([sys.argv[0]] + list(argv)))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

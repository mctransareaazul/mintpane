#!/usr/bin/env python3
"""Menu Iniciar estilo Windows 11 para XFCE (processo residente leve)."""

import time

_START_TIME = time.monotonic()

from collections import OrderedDict
import ctypes
import fcntl
import os
import signal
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


BENCH_MODE = "--bench" in sys.argv[1:]
BENCH_RESIDENT_MODE = "--bench-residente" in sys.argv[1:]
RESIDENT_MODE = "--residente" in sys.argv[1:]
OPEN_ON_START = "--abrir" in sys.argv[1:]

_BOOT_SCRIPT = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "import win11_start; raise SystemExit(win11_start.main(sys.argv[2:]))"
)

_lock_acquired = False
_lock_file = None
_in_gtk_main = False
_terminate_requested = False


def _runtime_dir() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return runtime
    # Reserva: pasta so do usuario, nunca um nome previsivel em /tmp
    base = os.path.expanduser("~/.cache/win11-start")
    os.makedirs(base, mode=0o700, exist_ok=True)
    return base


def _runtime_file(name: str) -> str:
    return os.path.join(_runtime_dir(), f"win11-start.{name}")


def _pid_file_path() -> str:
    return _runtime_file("residente")


def _cmdline_str(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            raw = fh.read()
    except OSError:
        return ""
    return raw.replace(b"\x00", b" ").decode("utf-8", errors="ignore")


def _is_resident_pid(pid: int) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    cmd = _cmdline_str(pid)
    if not cmd:
        return False
    has_name = ("win11_start" in cmd) or ("win11-start" in cmd)
    return has_name and ("--residente" in cmd)


def _acquire_lock(send_usr1_if_running: bool = False) -> bool:
    """Retorna True se esta instancia deve continuar; False se deve encerrar."""
    global _lock_acquired, _lock_file
    if BENCH_MODE or BENCH_RESIDENT_MODE:
        return True
    path = _pid_file_path()
    try:
        fh = open(path, "a+", encoding="utf-8")
    except OSError:
        return True

    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        try:
            fh.seek(0)
            old_pid = int(fh.read().strip())
        except (OSError, ValueError):
            old_pid = 0
        try:
            fh.close()
        except OSError:
            pass
        if send_usr1_if_running and old_pid and _is_resident_pid(old_pid):
            try:
                os.kill(old_pid, signal.SIGUSR1)
            except OSError:
                pass
        return False

    _lock_file = fh
    _lock_acquired = True
    return True


def _write_pid_file() -> None:
    if BENCH_MODE or BENCH_RESIDENT_MODE or not _lock_acquired or _lock_file is None:
        return
    try:
        _lock_file.seek(0)
        _lock_file.truncate()
        _lock_file.write(str(os.getpid()))
        _lock_file.flush()
    except OSError:
        pass


def _release_lock(remove_file: bool = True) -> None:
    global _lock_acquired, _lock_file
    if BENCH_MODE or BENCH_RESIDENT_MODE or not _lock_acquired:
        return
    fh = _lock_file
    _lock_file = None
    _lock_acquired = False
    if remove_file:
        try:
            path = _pid_file_path()
            if fh is not None:
                fh.seek(0)
                pid_txt = fh.read().strip()
                if pid_txt == str(os.getpid()):
                    os.unlink(path)
        except OSError:
            pass
    if fh is not None:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            fh.close()
        except OSError:
            pass


def _on_early_sigterm(*_args) -> None:
    global _terminate_requested
    _terminate_requested = True
    if not _in_gtk_main:
        _release_lock(remove_file=True)
        os._exit(0)
    try:
        GLib.idle_add(Gtk.main_quit)
    except Exception:
        _release_lock(remove_file=True)
        os._exit(0)


def _process_elapsed_ms() -> float:
    """Tempo em ms desde o inicio do processo via /proc/self/stat."""
    try:
        with open("/proc/self/stat", "r", encoding="ascii") as fh:
            stat_data = fh.read()
        after_comm = stat_data[stat_data.rfind(")") + 2 :].split()
        start_ticks = int(after_comm[19])  # campo 22 (starttime)
        clk_tck = os.sysconf("SC_CLK_TCK")
        start_s = start_ticks / clk_tck
        if hasattr(time, "CLOCK_BOOTTIME"):
            now_s = time.clock_gettime(time.CLOCK_BOOTTIME)
        else:
            with open("/proc/uptime", "r", encoding="ascii") as fh:
                now_s = float(fh.read().split()[0])
        return max(0.0, (now_s - start_s) * 1000.0)
    except (OSError, ValueError, IndexError):
        return (time.monotonic() - _START_TIME) * 1000.0


GdkX11 = None


def _import_gui() -> None:
    global Gdk, GdkPixbuf, GdkX11, Gio, GLib, Gtk, Pango
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk as _Gdk
    from gi.repository import GdkPixbuf as _GdkPixbuf
    from gi.repository import Gio as _Gio
    from gi.repository import GLib as _GLib
    from gi.repository import Gtk as _Gtk
    from gi.repository import Pango as _Pango

    try:
        gi.require_version("GdkX11", "3.0")
        from gi.repository import GdkX11 as _GdkX11

        GdkX11 = _GdkX11
    except (ValueError, ImportError):
        GdkX11 = None

    Gdk = _Gdk
    GdkPixbuf = _GdkPixbuf
    Gio = _Gio
    GLib = _GLib
    Gtk = _Gtk
    Pango = _Pango


class _X11KeyChecker:
    """Conexao X11 ctypes persistente para verificar se a tecla Win esta sozinha."""

    def __init__(self) -> None:
        self._x11 = None
        self._dpy = None
        self._win_codes: set[int] = set()
        self._mapa = ctypes.create_string_buffer(32)
        try:
            x11 = ctypes.CDLL("libX11.so.6")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            x11.XKeysymToKeycode.restype = ctypes.c_ubyte
            x11.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            dpy = x11.XOpenDisplay(None)
            if dpy:
                self._x11 = x11
                self._dpy = dpy
                self._win_codes = {
                    x11.XKeysymToKeycode(dpy, k) for k in (0xFFEB, 0xFFEC)
                } - {0}
        except (OSError, AttributeError):
            self._x11 = None
            self._dpy = None

    def query_state(self) -> str:
        """Retorna 'clear', 'only_win' ou 'other_key'."""
        if not self._dpy or not self._x11 or not self._win_codes:
            return "clear"
        try:
            self._x11.XQueryKeymap(self._dpy, self._mapa)
        except Exception:
            return "clear"
        baixas = {
            i * 8 + b
            for i, v in enumerate(self._mapa.raw)
            for b in range(8)
            if (v >> b) & 1
        }
        if not (baixas & self._win_codes):
            return "clear"
        if baixas - self._win_codes:
            return "other_key"
        return "only_win"

    def close(self) -> None:
        if self._dpy and self._x11:
            try:
                self._x11.XCloseDisplay(self._dpy)
            except Exception:
                pass
            self._dpy = None


WIN_WIDTH = 600
WIN_HEIGHT = 640
TASKBAR_HEIGHT = 44
TASKBAR_GAP = 10
PIN_COLS = 6
PIN_ROWS = 3
MAX_PINNED = PIN_COLS * PIN_ROWS
MAX_RECENT = 6
MAX_SEARCH_RESULTS = 12
ICON_CACHE_MAX = 300
SEARCH_DEBOUNCE_MS = 40
FOCUS_CLOSE_DEBOUNCE_S = 0.350
REFRESH_DELAY_MS = 1500
WIN_POLL_INTERVAL_MS = 12
WIN_POLL_TIMEOUT_S = 5.0
WARMUP_PIN_BATCH = 4

CONFIG_DIR = os.path.expanduser("~/.config/win11-start")
FACE_FILE = os.path.expanduser("~/.face")
PINNED_FILE = os.path.join(CONFIG_DIR, "pinned.json")
SELF_FILE = os.path.abspath(__file__)

_ICON_CACHE: OrderedDict[tuple[str, int], object] = OrderedDict()


def _clear_icon_cache() -> None:
    _ICON_CACHE.clear()


def _snapshot_watched_mtimes() -> dict[str, int]:
    snap: dict[str, int] = {}
    targets = [FACE_FILE, SELF_FILE]
    try:
        for name in os.listdir(CONFIG_DIR):
            targets.append(os.path.join(CONFIG_DIR, name))
    except OSError:
        pass
    for path in targets:
        try:
            st = os.stat(path)
            snap[path] = st.st_mtime_ns
        except OSError:
            pass
    return snap


def _taskbar_centered() -> bool:
    """Le o alinhamento da barra (mesma chave usada em Configuracoes)."""
    import subprocess

    try:
        r = subprocess.run(
            ["xfconf-query", "-c", "xfce4-panel", "-p", "/plugins/plugin-20/expand"],
            capture_output=True,
            text=True,
            timeout=1,
        )
        return r.stdout.strip().lower() != "false"
    except (OSError, subprocess.SubprocessError):
        return True


DEFAULT_PINNED = [
    "google-chrome",
    "firefox",
    "thunar",
    "win11-este-computador",
    "win11-painel-de-controle",
    "libreoffice-writer",
    "libreoffice-calc",
    "org.gnome.Calculator",
    "pix",
    "xfce4-screenshooter",
    "xfce4-taskmanager",
    "mintinstall",
    "win11-programas-e-recursos",
    "org.x.editor",
    "simple-scan",
    "io.github.celluloid_player.Celluloid",
]

# Indice estatico copiado de SUBPAGE_INDEX (settings-lib/app_settings.py)
SETTINGS_INDEX = [
    ("pg_sistema", "tela", "Tela", "resolução monitor brilho hdmi escala orientação"),
    ("pg_sistema", "som", "Som", "volume áudio microfone saída entrada mudo alto-falante"),
    ("pg_sistema", "notificacoes", "Notificações", "alertas avisos não perturbe banner"),
    ("pg_sistema", "energia", "Energia e bateria", "suspender bateria tampa economia energia desligar tela"),
    ("pg_sistema", "armazenamento", "Armazenamento", "disco espaço limpeza lixeira arquivos"),
    ("pg_sistema", "multitarefa", "Multitarefa", "janelas dividir área de trabalho virtual atalhos"),
    ("pg_conta_hora", "recuperacao", "Recuperação", "backup restaurar sistema ponto restauração"),
    ("pg_dispositivos", "bluetooth", "Bluetooth e dispositivos", "parear fone caixa som celular"),
    ("pg_dispositivos", "impressoras", "Impressoras e scanners", "imprimir scanner fila papel"),
    ("pg_dispositivos", "mouse", "Mouse", "ponteiro cursor velocidade botões clique"),
    ("pg_dispositivos", "touchpad", "Touchpad", "toque gestos rolagem notebook"),
    ("pg_dispositivos", "teclado", "Teclado", "abnt2 teclas repetição atalhos"),
    ("pg_dispositivos", "usb", "USB", "pendrive dispositivos conectados portas"),
    ("pg_rede", "wifi", "Wi-Fi", "sem fio redes disponíveis conectar senha"),
    ("pg_rede", "redes_conhecidas", "Gerenciar redes conhecidas", "senhas salvas esquecer rede"),
    ("pg_rede", "propriedades", "Propriedades", "ip dns mac gateway endereço"),
    ("pg_rede", "ethernet", "Ethernet", "cabo rede local lan"),
    ("pg_rede", "aviao", "Modo avião", "desativar rádios sem fio"),
    ("pg_rede", "hotspot", "Hotspot móvel", "compartilhar internet roteador"),
    ("pg_rede", "vpn", "VPN", "rede privada virtual túnel"),
    ("pg_rede", "firewall", "Firewall", "proteção segurança ufw portas"),
    ("pg_rede", "diagnostico", "Diagnóstico de rede", "ping testar conexão internet"),
    ("pg_pessoal", "fundo", "Tela de fundo", "papel de parede foto imagem desktop"),
    ("pg_pessoal", "cores", "Cores", "destaque azul tema claro escuro"),
    ("pg_pessoal", "temas", "Temas", "aparência estilo ícones cursor"),
    ("pg_pessoal", "barra", "Barra de tarefas", "painel ocultar relógio ícones"),
    ("pg_pessoal", "iniciar", "Iniciar", "menu iniciar fixados aplicativos"),
    ("pg_pessoal", "bloqueio", "Tela de bloqueio", "descanso de tela senha bloquear"),
    ("pg_pessoal", "fontes", "Fontes", "letra texto tamanho fonte"),
    ("pg_conta_hora", "suas_informacoes", "Suas informações", "perfil nome foto conta"),
    ("pg_conta_hora", "entrada", "Opções de entrada", "senha alterar bloqueio login"),
    ("pg_conta_hora", "outros_usuarios", "Outros usuários", "família criar adicionar remover conta"),
    ("pg_conta_hora", "data_hora", "Data e hora", "relógio fuso horário automático"),
    ("pg_conta_hora", "idioma", "Idioma e região", "português brasil teclado formato"),
    ("pg_conta_hora", "acessibilidade", "Acessibilidade", "zoom contraste tamanho texto leitor tela"),
    ("pg_conta_hora", "atualizacoes", "Atualizações do sistema", "update segurança pacotes verificar"),
    ("pg_conta_hora", "drivers", "Drivers", "placa de vídeo wifi som hardware"),
]

CSS = b"""
window#win11-start-root {
    background-color: transparent;
}
#win11-start-card {
    background-color: #f3f3f3;
    border: 1px solid #d4d4d4;
    border-radius: 8px;
}
#win11-start-card.no-compositor {
    border-radius: 0px;
}
#start-search {
    background-color: #ffffff;
    border: 1px solid #d0d0d0;
    border-bottom: 2px solid #0067c0;
    border-radius: 4px;
    padding: 7px 12px;
    font-size: 13px;
    color: #1a1a1a;
}
#start-search:focus {
    border-color: #b8b8b8;
    border-bottom: 2px solid #0067c0;
}
#start-search placeholder {
    color: #666666;
    opacity: 1;
}
.section-title {
    font-size: 13px;
    font-weight: 600;
    color: #1a1a1a;
}
.nav-btn {
    background-color: #fbfbfb;
    border: 1px solid #e0e0e0;
    border-radius: 4px;
    padding: 3px 10px;
    font-size: 12px;
    color: #1a1a1a;
}
.nav-btn:hover {
    background-color: #eaeaea;
}
.pin-btn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 6px 2px;
}
.pin-btn:hover {
    background-color: #e6e6e6;
    border-color: #dcdcdc;
}
.pin-label {
    font-size: 10.5px;
    color: #1a1a1a;
}
.recent-btn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 6px 8px;
}
.recent-btn:hover {
    background-color: #e6e6e6;
}
.recent-name {
    font-size: 12px;
    color: #1a1a1a;
}
.recent-sub {
    font-size: 10.5px;
    color: #5f5f5f;
}
.alpha-header {
    font-size: 12px;
    font-weight: 700;
    color: #0067c0;
    padding: 8px 10px 2px 10px;
}
.list-row {
    background-color: transparent;
    border: none;
    border-radius: 5px;
    padding: 5px 8px;
}
.list-row:hover,
.list-row:selected {
    background-color: #e4e4e4;
}
#search-list row:selected {
    background-color: #e0eef9;
}
.result-name {
    font-size: 13px;
    color: #1a1a1a;
}
.result-desc {
    font-size: 11px;
    color: #5f5f5f;
}
#start-footer {
    background-color: #eaeaea;
    border-top: 1px solid #dcdcdc;
    border-bottom-left-radius: 8px;
    border-bottom-right-radius: 8px;
    padding: 8px 20px;
}
#win11-start-card.no-compositor #start-footer {
    border-radius: 0px;
}
.power-btn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 6px 8px;
}
.power-btn:hover {
    background-color: #dcdcdc;
}
.user-name {
    font-size: 12.5px;
    color: #1a1a1a;
}
.empty-hint {
    font-size: 12px;
    color: #666666;
}
scrollbar slider {
    min-width: 5px;
    min-height: 24px;
    border-radius: 3px;
    background-color: #bdbdbd;
}
scrollbar trough {
    background-color: transparent;
}
"""


def _normalize(text: str) -> str:
    if not text:
        return ""
    import unicodedata

    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _desktop_id(raw_id: str) -> str:
    raw = raw_id.strip()
    if not raw.endswith(".desktop"):
        return f"{raw}.desktop"
    return raw


def _load_pinned_ids() -> list[str]:
    import json

    raw = None
    try:
        with open(PINNED_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list):
            raw = data
        elif isinstance(data, dict) and isinstance(data.get("pinned"), list):
            raw = data["pinned"]
    except (OSError, ValueError):
        pass
    if raw is None:
        raw = DEFAULT_PINNED

    result: list[str] = []
    seen: set[str] = set()
    for x in raw:
        if not isinstance(x, str) or not x.strip():
            continue
        did = _desktop_id(x)
        if did not in seen:
            seen.add(did)
            result.append(did)
    return result


def _save_pinned_ids(ids: list[str]) -> None:
    import json

    normalized: list[str] = []
    seen: set[str] = set()
    for x in ids:
        if not isinstance(x, str) or not x.strip():
            continue
        did = _desktop_id(x)
        if did not in seen:
            seen.add(did)
            normalized.append(did)
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(PINNED_FILE, "w", encoding="utf-8") as fh:
            json.dump(normalized, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _resolve_desktop_app(raw_id: str):
    did = _desktop_id(raw_id)
    try:
        info = Gio.DesktopAppInfo.new(did)
    except TypeError:
        info = None
    if info is None:
        return None
    if info.get_is_hidden():
        return None
    return info


def _get_cached_pixbuf(gicon, fallback: str, size: int):
    gkey = None
    if gicon is not None:
        try:
            gkey = gicon.to_string()
        except Exception:
            gkey = None
    key = (gkey or fallback, size)
    pb = _ICON_CACHE.get(key)
    if pb is not None:
        _ICON_CACHE.move_to_end(key)
        return pb

    theme = Gtk.IconTheme.get_default()
    if theme is not None:
        try:
            if gicon is not None:
                info = theme.lookup_by_gicon(gicon, size, Gtk.IconLookupFlags.FORCE_SIZE)
                if info is not None:
                    pb = info.load_icon()
        except Exception:
            pb = None
        if pb is None:
            try:
                pb = theme.load_icon(fallback, size, Gtk.IconLookupFlags.FORCE_SIZE)
            except Exception:
                pb = None

    if pb is not None:
        if len(_ICON_CACHE) >= ICON_CACHE_MAX:
            _ICON_CACHE.popitem(last=False)
        _ICON_CACHE[key] = pb
    return pb


def _make_icon_widget(gicon, fallback: str, size: int):
    pb = _get_cached_pixbuf(gicon, fallback, size)
    if pb is not None:
        img = Gtk.Image.new_from_pixbuf(pb)
        img.set_pixel_size(size)
        return img
    if gicon is not None:
        img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.DND)
    else:
        img = Gtk.Image.new_from_icon_name(fallback, Gtk.IconSize.DND)
    img.set_pixel_size(size)
    return img


def _load_circular_avatar(path: str, size: int):
    if os.path.isfile(path):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size, size, True)
            try:
                import cairo

                surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
                ctx = cairo.Context(surface)
                ctx.arc(size / 2.0, size / 2.0, size / 2.0, 0, 2 * 3.141592653589793)
                ctx.clip()
                ox = (size - pb.get_width()) / 2.0
                oy = (size - pb.get_height()) / 2.0
                Gdk.cairo_set_source_pixbuf(ctx, pb, ox, oy)
                ctx.paint()
                return Gtk.Image.new_from_surface(surface)
            except Exception:
                return Gtk.Image.new_from_pixbuf(pb)
        except Exception:
            pass
    img = Gtk.Image.new_from_icon_name("avatar-default-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
    img.set_pixel_size(size)
    return img


def _launch_app(app_info) -> None:
    try:
        display = Gdk.Display.get_default()
        ctx = display.get_app_launch_context() if display else None
        app_info.launch([], ctx)
    except Exception:
        pass


def _run_cmd_fallback(primary: list[str], fallback: list[str] | None = None) -> None:
    import shutil
    import subprocess

    cmd = primary if shutil.which(primary[0]) else fallback
    if not cmd or not shutil.which(cmd[0]):
        return
    try:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass


def _create_start_menu_window(key_checker: _X11KeyChecker | None = None):
    class StartMenuWindow(Gtk.Window):
        def __init__(self) -> None:
            super().__init__(type=Gtk.WindowType.TOPLEVEL)
            self.set_name("win11-start-root")
            self.set_title("Iniciar")
            self.set_decorated(False)
            self.set_resizable(False)
            self.set_skip_taskbar_hint(True)
            self.set_skip_pager_hint(True)
            self.set_keep_above(True)
            self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
            self.set_default_size(WIN_WIDTH, WIN_HEIGHT)
            self.set_size_request(WIN_WIDTH, WIN_HEIGHT)
            self.add_events(Gdk.EventMask.PROPERTY_CHANGE_MASK)

            # Visual RGBA para cantos arredondados quando ha composicao
            screen = self.get_screen()
            self._composited = False
            if screen is not None and screen.is_composited():
                visual = screen.get_rgba_visual()
                if visual is not None:
                    self.set_visual(visual)
                    self.set_app_paintable(True)
                    self._composited = True

            self._apply_css()

            self._key_checker = key_checker
            self._terminating = False
            self._popup_depth = 0
            self._active_popup = None
            self._dialog_open = False
            self._focus_check_id = 0
            self._search_timeout_id = 0
            self._suppress_search_change = False
            self._refresh_timeout_id = 0
            self._refresh_idle_id = 0
            self._refresh_parts: list = []
            self._popup_geracao = 0
            self._dialog = None
            self._win_wait_id = 0
            self._win_wait_deadline = 0.0
            self._last_focus_close_at = 0.0
            self._closing = False
            self._first_draw_done = False

            self._taskbar_is_centered = _taskbar_centered()
            self._watched_mtimes = _snapshot_watched_mtimes()

            self._pinned_ids: list[str] = _load_pinned_ids()
            self._pinned_set: set[str] = set(self._pinned_ids)
            self._shown_pinned_count = 0

            # Dados carregados no aquecimento em idle (ou apos primeiro draw no --bench)
            self._apps_loaded = False
            self._apps_dirty = False
            self._all_apps: list[dict] = []
            self._all_apps_built = False
            self._recent_loaded = False
            self._search_extra_loaded = False
            self._settings_search_items: list[dict] = []
            self._recent_search_items: list[dict] = []
            self._current_results: list[dict] = []
            self._last_query = ""

            # Maquina de estados do aquecimento
            self._warmup_idle_id = 0
            self._warmup_step_name = "realize"
            self._warmup_pin_idx = 0
            self._warmed_up = False
            self._on_warmup_done = None

            # Monitor de instalacao/remocao de apps
            self._app_monitor = None
            if RESIDENT_MODE and not BENCH_MODE and not BENCH_RESIDENT_MODE:
                try:
                    self._app_monitor = Gio.AppInfoMonitor.get()
                    self._app_monitor.connect("changed", self._on_app_monitor_changed)
                    Gtk.IconTheme.get_default().connect(
                        "changed", self._on_app_monitor_changed
                    )
                except Exception:
                    self._app_monitor = None

            self._build_ui()
            self._position_window()

            self.connect("key-press-event", self._on_key_press)
            self.connect("focus-out-event", self._on_focus_out)
            self.connect("delete-event", self._on_delete)
            self._draw_handler_id = 0

            if BENCH_MODE:
                self._draw_handler_id = self.connect("draw", self._on_first_draw)
                self.show()
                self._search_entry.grab_focus()
            else:
                # Mantem a janela escondida ate pedido de abertura (ou bench-residente)
                self._start_warmup()

        def _apply_css(self) -> None:
            provider = Gtk.CssProvider()
            provider.load_from_data(CSS)
            screen = Gdk.Screen.get_default()
            if screen is not None:
                Gtk.StyleContext.add_provider_for_screen(
                    screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )

        def _ensure_realized_with_mask(self) -> None:
            if not self.get_realized():
                self.realize()
            gdk_win = self.get_window()
            if gdk_win is not None:
                try:
                    gdk_win.set_events(
                        gdk_win.get_events() | Gdk.EventMask.PROPERTY_CHANGE_MASK
                    )
                except Exception:
                    pass

        def _position_window(self) -> None:
            display = Gdk.Display.get_default()
            if display is None:
                self.move(383, 74)
                return
            monitor = None
            try:
                seat = display.get_default_seat()
                if seat is not None:
                    pointer = seat.get_pointer()
                    if pointer is not None:
                        _, px, py = pointer.get_position()
                        monitor = display.get_monitor_at_point(px, py)
            except Exception:
                monitor = None
            if monitor is None:
                monitor = display.get_primary_monitor() or display.get_monitor(0)
            if monitor is None:
                self.move(383, 74)
                return

            geo = monitor.get_geometry()
            work = monitor.get_workarea()
            # Abre junto do botao Iniciar: a esquerda ou no centro, conforme a barra
            if self._taskbar_is_centered:
                x = work.x + (work.width - WIN_WIDTH) // 2
            else:
                x = work.x + TASKBAR_GAP
            if work.y + work.height < geo.y + geo.height:
                y = work.y + work.height - WIN_HEIGHT - TASKBAR_GAP
            else:
                y = geo.y + geo.height - TASKBAR_HEIGHT - WIN_HEIGHT - TASKBAR_GAP

            if x < geo.x:
                x = geo.x
            if y < geo.y:
                y = geo.y
            self.move(int(x), int(y))

        def _build_ui(self) -> None:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            card.set_name("win11-start-card")
            if not self._composited:
                card.get_style_context().add_class("no-compositor")
            self.add(card)

            # Conteudo principal acima do rodape
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            content.set_margin_top(20)
            content.set_margin_start(24)
            content.set_margin_end(24)
            content.set_margin_bottom(10)
            card.pack_start(content, True, True, 0)

            # Campo de pesquisa no topo
            self._search_entry = Gtk.SearchEntry()
            self._search_entry.set_name("start-search")
            self._search_entry.set_placeholder_text(
                _t("Pesquisar aplicativos, configurações e documentos")
            )
            self._search_entry.connect("changed", self._on_search_changed)
            self._search_entry.connect("activate", self._on_search_activate)
            content.pack_start(self._search_entry, False, False, 0)

            # Pilha de paginas (sem animacao pesada)
            self._stack = Gtk.Stack()
            self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
            content.pack_start(self._stack, True, True, 0)

            # Pagina 1: Principal (Fixados + Recomendados)
            self._home_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
            self._stack.add_named(self._home_page, "home")

            # Cabecalho Fixados
            pin_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            pin_title = Gtk.Label(label=_t("Fixados"))
            pin_title.set_xalign(0.0)
            pin_title.get_style_context().add_class("section-title")
            pin_header.pack_start(pin_title, True, True, 0)

            all_btn = Gtk.Button(label=_t("Todos os aplicativos  >"))
            all_btn.get_style_context().add_class("nav-btn")
            all_btn.set_can_focus(False)
            all_btn.connect("clicked", lambda *_: self._show_all_apps())
            pin_header.pack_end(all_btn, False, False, 0)
            self._home_page.pack_start(pin_header, False, False, 0)

            # Grade 6x3 de Fixados
            self._pin_grid = Gtk.Grid()
            self._pin_grid.set_column_homogeneous(True)
            self._pin_grid.set_row_homogeneous(True)
            self._pin_grid.set_column_spacing(4)
            self._pin_grid.set_row_spacing(6)
            self._pin_grid.set_size_request(-1, 250)
            self._home_page.pack_start(self._pin_grid, False, False, 0)
            self._populate_pinned_grid()

            # Cabecalho Recomendados
            rec_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            rec_header.set_margin_top(4)
            rec_title = self._rec_title = Gtk.Label(label=_t("Recomendados"))
            rec_title.set_xalign(0.0)
            rec_title.get_style_context().add_class("section-title")
            rec_header.pack_start(rec_title, True, True, 0)
            self._home_page.pack_start(rec_header, False, False, 0)

            # Grade 2 colunas de Recomendados
            self._recent_grid = Gtk.Grid()
            self._recent_grid.set_column_homogeneous(True)
            self._recent_grid.set_column_spacing(12)
            self._recent_grid.set_row_spacing(6)
            self._home_page.pack_start(self._recent_grid, False, False, 0)

            # Pagina 2: Todos os aplicativos
            self._all_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            self._stack.add_named(self._all_page, "all")

            all_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            all_title = Gtk.Label(label=_t("Todos os aplicativos"))
            all_title.set_xalign(0.0)
            all_title.get_style_context().add_class("section-title")
            all_header.pack_start(all_title, True, True, 0)

            back_btn = Gtk.Button(label=_t("<  Voltar"))
            back_btn.get_style_context().add_class("nav-btn")
            back_btn.set_can_focus(False)
            back_btn.connect("clicked", lambda *_: self._stack.set_visible_child_name("home"))
            all_header.pack_end(back_btn, False, False, 0)
            self._all_page.pack_start(all_header, False, False, 0)

            all_scroll = Gtk.ScrolledWindow()
            all_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            self._all_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            all_scroll.add(self._all_box)
            self._all_page.pack_start(all_scroll, True, True, 0)

            # Pagina 3: Resultados da pesquisa
            self._search_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self._stack.add_named(self._search_page, "search")

            res_title = Gtk.Label(label=_t("Melhores resultados"))
            res_title.set_xalign(0.0)
            res_title.get_style_context().add_class("section-title")
            self._search_page.pack_start(res_title, False, False, 0)

            search_scroll = Gtk.ScrolledWindow()
            search_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            self._search_list = Gtk.ListBox()
            self._search_list.set_name("search-list")
            self._search_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
            self._search_list.connect("row-activated", self._on_search_row_activated)
            search_scroll.add(self._search_list)
            self._search_page.pack_start(search_scroll, True, True, 0)

            # Rodape: avatar + nome do usuario | botao de energia
            footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            footer.set_name("start-footer")

            user_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            avatar = _load_circular_avatar(FACE_FILE, 30)
            user_box.pack_start(avatar, False, False, 0)

            real_name = GLib.get_real_name()
            if not real_name or real_name.lower() == "unknown":
                real_name = GLib.get_user_name()
            user_lbl = Gtk.Label(label=real_name)
            user_lbl.get_style_context().add_class("user-name")
            user_box.pack_start(user_lbl, False, False, 0)
            footer.pack_start(user_box, False, False, 0)

            power_btn = Gtk.Button()
            power_btn.get_style_context().add_class("power-btn")
            power_btn.set_tooltip_text(_t("Energia"))
            power_btn.set_can_focus(False)
            power_img = Gtk.Image.new_from_icon_name(
                "system-shutdown-symbolic", Gtk.IconSize.MENU
            )
            power_img.set_pixel_size(18)
            power_btn.add(power_img)
            power_btn.connect("clicked", self._on_power_clicked)
            footer.pack_end(power_btn, False, False, 0)

            card.pack_end(footer, False, False, 0)

            self._stack.set_visible_child_name("home")
            # Mostra todos os filhos sem mapear a janela toplevel
            card.show_all()

        # ---------- Aquecimento em idle ----------
        def _start_warmup(self) -> None:
            if self._warmup_idle_id or self._warmed_up:
                return
            self._warmup_step_name = "realize"
            self._warmup_pin_idx = 0
            self._warmup_idle_id = GLib.idle_add(self._warmup_step, priority=GLib.PRIORITY_LOW)

        def _warmup_step(self) -> bool:
            if self._terminating:
                self._warmup_idle_id = 0
                return False

            step = self._warmup_step_name
            if step == "realize":
                self._ensure_realized_with_mask()
                self._warmup_step_name = "apps"
                return True

            if step == "apps":
                self._ensure_apps_loaded()
                self._warmup_step_name = "settings_search"
                return True

            if step == "settings_search":
                self._ensure_settings_search_loaded()
                self._warmup_step_name = "recent_search"
                return True

            if step == "recent_search":
                self._load_recent_search_items()
                self._search_extra_loaded = True
                self._warmup_step_name = "recent_grid"
                return True

            if step == "recent_grid":
                self._populate_recent()
                self._warmup_step_name = "pin_icons"
                return True

            if step == "pin_icons":
                end = min(self._warmup_pin_idx + WARMUP_PIN_BATCH, len(self._pinned_ids))
                for raw_id in self._pinned_ids[self._warmup_pin_idx : end]:
                    info = _resolve_desktop_app(raw_id)
                    if info is not None:
                        _get_cached_pixbuf(info.get_icon(), "application-x-executable", 32)
                self._warmup_pin_idx = end
                if self._warmup_pin_idx >= len(self._pinned_ids):
                    self._warmup_step_name = "done"
                return True

            self._warmup_idle_id = 0
            self._warmed_up = True
            cb = self._on_warmup_done
            self._on_warmup_done = None
            if cb is not None:
                cb()
            return False

        # ---------- Controle de abertura/fechamento e Win sozinha ----------
        def request_toggle(self) -> None:
            if self._terminating:
                return
            if self._win_wait_id:
                # Sinais repetidos durante a espera sao ignorados
                return
            if self._key_checker is None:
                self._do_toggle()
                return
            state = self._key_checker.query_state()
            if state == "clear":
                self._do_toggle()
            elif state == "only_win":
                self._win_wait_deadline = time.monotonic() + WIN_POLL_TIMEOUT_S
                self._win_wait_id = GLib.timeout_add(
                    WIN_POLL_INTERVAL_MS, self._poll_win_release
                )
            # "other_key" -> cancela

        def _poll_win_release(self) -> bool:
            if self._terminating or self._key_checker is None:
                self._win_wait_id = 0
                return False
            if time.monotonic() >= self._win_wait_deadline:
                self._win_wait_id = 0
                return False
            state = self._key_checker.query_state()
            if state == "only_win":
                return True
            self._win_wait_id = 0
            if state == "clear":
                self._do_toggle()
            return False

        def _do_toggle(self) -> None:
            if self.get_visible():
                self._close_app()
            else:
                if (time.monotonic() - self._last_focus_close_at) < FOCUS_CLOSE_DEBOUNCE_S:
                    return
                self._open_window()

        def _open_window(self) -> None:
            self._cancel_refresh_timer()
            self._cancel_search_timeout()
            if self._focus_check_id:
                GLib.source_remove(self._focus_check_id)
                self._focus_check_id = 0

            self._closing = False
            self._popup_depth = 0
            self._dialog_open = False
            self._active_popup = None

            self._suppress_search_change = True
            self._search_entry.set_text("")
            self._suppress_search_change = False
            self._last_query = ""
            self._current_results = []
            self._stack.set_visible_child_name("home")

            self._position_window()
            self._ensure_realized_with_mask()
            self.show()

            gdk_win = self.get_window()
            ts = Gdk.CURRENT_TIME
            if (
                gdk_win is not None
                and GdkX11 is not None
                and isinstance(gdk_win, GdkX11.X11Window)
            ):
                try:
                    gdk_win.set_events(
                        gdk_win.get_events() | Gdk.EventMask.PROPERTY_CHANGE_MASK
                    )
                    ts = GdkX11.x11_get_server_time(gdk_win)
                    gdk_win.set_user_time(ts)
                except Exception:
                    ts = Gdk.CURRENT_TIME

            if ts != Gdk.CURRENT_TIME:
                self.present_with_time(ts)
            else:
                self.present()
            self._search_entry.grab_focus()

        # ---------- Atualizacao pos-fechamento ----------
        def _on_app_monitor_changed(self, _monitor) -> None:
            self._apps_dirty = True
            # Escondido: ja deixa pronto, para o programa novo aparecer na 1a abertura
            if not self.get_visible():
                self._schedule_refresh()

        def _schedule_refresh(self) -> None:
            self._cancel_refresh_timer()
            if not RESIDENT_MODE or BENCH_MODE or BENCH_RESIDENT_MODE or self._terminating:
                return
            self._refresh_timeout_id = GLib.timeout_add(
                REFRESH_DELAY_MS, self._on_refresh_timeout
            )

        def _cancel_refresh_timer(self) -> None:
            if self._refresh_timeout_id:
                GLib.source_remove(self._refresh_timeout_id)
                self._refresh_timeout_id = 0
            if self._refresh_idle_id:
                GLib.source_remove(self._refresh_idle_id)
                self._refresh_idle_id = 0

        def _on_refresh_timeout(self) -> bool:
            self._refresh_timeout_id = 0
            if self.get_visible() or self._terminating:
                return False
            self._refresh_idle_id = GLib.idle_add(
                self._run_refresh_idle, priority=GLib.PRIORITY_LOW
            )
            return False

        def _run_refresh_idle(self) -> bool:
            self._refresh_idle_id = 0
            if self.get_visible() or self._terminating:
                return False

            if _snapshot_watched_mtimes() != self._watched_mtimes:
                self._reexec_resident()
                return False

            # Uma parte por vez: entre elas o menu atende a tecla Win na hora
            partes = [self._refresh_taskbar, self._refresh_recents]
            if self._apps_dirty:
                partes += [self._refresh_apps, self._refresh_pins]
            self._refresh_parts = partes
            self._refresh_idle_id = GLib.timeout_add(40, self._run_refresh_part)
            return False

        def _run_refresh_part(self) -> bool:
            if self.get_visible() or self._terminating or not self._refresh_parts:
                self._refresh_idle_id = 0
                return False
            self._refresh_parts.pop(0)()
            if self._refresh_parts:
                return True
            self._refresh_idle_id = 0
            return False

        def _refresh_taskbar(self) -> None:
            self._taskbar_is_centered = _taskbar_centered()

        def _refresh_recents(self) -> None:
            self._recent_loaded = False
            self._populate_recent()
            self._load_recent_search_items()

        def _refresh_apps(self) -> None:
            # A lista "Todos" e refeita so quando a pessoa a abrir
            _clear_icon_cache()
            self._apps_loaded = False
            self._all_apps_built = False
            for child in self._all_box.get_children():
                self._all_box.remove(child)
            self._ensure_apps_loaded()

        def _refresh_pins(self) -> None:
            # So agora a mudanca esta toda aplicada (se reabrir antes, refaz depois)
            self._apps_dirty = False
            self._pinned_ids = _load_pinned_ids()
            self._pinned_set = set(self._pinned_ids)
            self._populate_pinned_grid()

        def _reexec_resident(self) -> None:
            self._terminating = True
            self.cancel_timers()
            if self._key_checker is not None:
                self._key_checker.close()
            _release_lock(remove_file=False)
            lib_dir = os.path.dirname(SELF_FILE)
            argv = [sys.executable, "-c", _BOOT_SCRIPT, lib_dir, "--residente"]
            # Ate o novo processo instalar o tratador, um USR1 o encerraria.
            # "Ignorar" sobrevive ao execv.
            signal.signal(signal.SIGUSR1, signal.SIG_IGN)
            try:
                os.execv(sys.executable, argv)
            except OSError:
                os._exit(1)

        def cancel_timers(self) -> None:
            self._cancel_refresh_timer()
            self._cancel_search_timeout()
            if self._focus_check_id:
                GLib.source_remove(self._focus_check_id)
                self._focus_check_id = 0
            if self._win_wait_id:
                GLib.source_remove(self._win_wait_id)
                self._win_wait_id = 0
            if self._warmup_idle_id:
                GLib.source_remove(self._warmup_idle_id)
                self._warmup_idle_id = 0

        # ---------- Fixados ----------
        def _populate_pinned_grid(self) -> None:
            for child in self._pin_grid.get_children():
                self._pin_grid.remove(child)

            shown = 0
            for raw_id in self._pinned_ids:
                if shown >= MAX_PINNED:
                    break
                info = _resolve_desktop_app(raw_id)
                if info is None:
                    continue
                sid = _desktop_id(info.get_id() or raw_id)
                btn = self._create_pin_button(sid, info)
                col = shown % PIN_COLS
                row = shown // PIN_COLS
                self._pin_grid.attach(btn, col, row, 1, 1)
                shown += 1

            self._shown_pinned_count = shown
            if shown == 0:
                hint = Gtk.Label(label="Nenhum aplicativo fixado.")
                hint.get_style_context().add_class("empty-hint")
                self._pin_grid.attach(hint, 0, 0, PIN_COLS, 1)

            self._pin_grid.show_all()

        def _create_pin_button(self, sid: str, info):
            btn = Gtk.Button()
            btn.get_style_context().add_class("pin-btn")
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.set_can_focus(False)
            name = info.get_display_name() or info.get_name() or sid
            btn.set_tooltip_text(name)

            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            vbox.set_halign(Gtk.Align.CENTER)
            vbox.set_valign(Gtk.Align.START)

            img = _make_icon_widget(info.get_icon(), "application-x-executable", 32)
            vbox.pack_start(img, False, False, 0)

            lbl = Gtk.Label(label=name)
            lbl.get_style_context().add_class("pin-label")
            lbl.set_line_wrap(True)
            lbl.set_line_wrap_mode(Pango.WrapMode.WORD)
            lbl.set_lines(2)
            lbl.set_max_width_chars(13)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_justify(Gtk.Justification.CENTER)
            lbl.set_xalign(0.5)
            lbl.set_yalign(0.0)
            if hasattr(Pango, "attr_insert_hyphens_new"):
                attrs = Pango.AttrList()
                attrs.insert(Pango.attr_insert_hyphens_new(False))
                lbl.set_attributes(attrs)
            vbox.pack_start(lbl, False, False, 0)

            btn.add(vbox)
            btn.connect("clicked", lambda *_: self._open_and_close(info))
            btn.connect("button-press-event", self._on_app_button_press, sid, info)
            return btn

        def _show_pinned_full_notice(self) -> None:
            self._dialog_open = True
            dlg = Gtk.MessageDialog(
                transient_for=self,
                flags=Gtk.DialogFlags.MODAL,
                message_type=Gtk.MessageType.INFO,
                buttons=Gtk.ButtonsType.OK,
                text="Limite de fixados atingido",
            )
            dlg.format_secondary_text(
                f"Já existem {MAX_PINNED} aplicativos fixados. "
                "Desafixe um aplicativo antes de fixar outro."
            )

            def _on_response(dialog, _response_id):
                self._dialog = None
                dialog.destroy()
                self._dialog_open = False
                if not self._closing and self.get_visible():
                    self.present()
                    self._search_entry.grab_focus()

            self._dialog = dlg
            dlg.connect("response", _on_response)
            dlg.show_all()

        def _toggle_pin(self, sid: str) -> None:
            did = _desktop_id(sid)
            if did in self._pinned_set:
                self._pinned_ids = [x for x in self._pinned_ids if x != did]
                self._pinned_set.discard(did)
            else:
                self._pinned_ids = [
                    x for x in self._pinned_ids if _resolve_desktop_app(x) is not None
                ]
                self._pinned_set = set(self._pinned_ids)
                if len(self._pinned_ids) >= MAX_PINNED:
                    self._show_pinned_full_notice()
                    return
                self._pinned_ids.append(did)
                self._pinned_set.add(did)
            _save_pinned_ids(self._pinned_ids)
            self._watched_mtimes = _snapshot_watched_mtimes()
            self._populate_pinned_grid()

        # ---------- Recomendados ----------
        def _populate_recent(self) -> None:
            for child in self._recent_grid.get_children():
                self._recent_grid.remove(child)

            self._recent_loaded = True
            show_rec = True
            try:
                import json

                with open(os.path.join(CONFIG_DIR, "settings.json"), encoding="utf-8") as fh:
                    if json.load(fh).get("show_recommended", True) is False:
                        show_rec = False
            except (OSError, ValueError, AttributeError):
                pass

            if not show_rec:
                self._rec_title.hide()
                return
            self._rec_title.show()

            try:
                mgr = Gtk.RecentManager.get_default()
                items = mgr.get_items()
            except Exception:
                items = []

            items.sort(key=lambda it: it.get_modified(), reverse=True)
            found = []
            for it in items:
                if len(found) >= MAX_RECENT:
                    break
                uri = it.get_uri()
                if not uri or not uri.startswith("file://"):
                    continue
                try:
                    path, _ = GLib.filename_from_uri(uri)
                except GLib.Error:
                    continue
                if not path or not os.path.exists(path):
                    continue
                found.append((it, uri, path))

            if not found:
                hint = Gtk.Label(label=_t("Nenhum arquivo recente."))
                hint.set_xalign(0.0)
                hint.get_style_context().add_class("empty-hint")
                self._recent_grid.attach(hint, 0, 0, 2, 1)
                self._recent_grid.show_all()
                return

            for idx, (it, uri, path) in enumerate(found):
                name = it.get_display_name() or os.path.basename(path)
                parent = os.path.basename(os.path.dirname(path)) or path
                btn = Gtk.Button()
                btn.get_style_context().add_class("recent-btn")
                btn.set_relief(Gtk.ReliefStyle.NONE)
                btn.set_can_focus(False)
                btn.set_tooltip_text(path)

                row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                img = _make_icon_widget(it.get_gicon(), "text-x-generic", 28)
                row_box.pack_start(img, False, False, 0)

                txt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                txt_box.set_valign(Gtk.Align.CENTER)
                n_lbl = Gtk.Label(label=name)
                n_lbl.set_xalign(0.0)
                n_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                n_lbl.get_style_context().add_class("recent-name")
                txt_box.pack_start(n_lbl, False, False, 0)

                s_lbl = Gtk.Label(label=parent)
                s_lbl.set_xalign(0.0)
                s_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                s_lbl.get_style_context().add_class("recent-sub")
                txt_box.pack_start(s_lbl, False, False, 0)

                row_box.pack_start(txt_box, True, True, 0)
                btn.add(row_box)
                btn.connect("clicked", lambda _b, u=uri: self._open_uri_and_close(u))
                self._recent_grid.attach(btn, idx % 2, idx // 2, 1, 1)

            self._recent_grid.show_all()

        def _populate_recent_idle(self) -> bool:
            if self._recent_loaded or self._closing or self._terminating:
                return False
            self._populate_recent()
            return False

        # ---------- Indice de apps & Todos os aplicativos ----------
        def _ensure_apps_loaded(self) -> None:
            if self._apps_loaded:
                return
            self._apps_loaded = True
            entries = []
            seen = set()
            for info in Gio.AppInfo.get_all():
                if not isinstance(info, Gio.DesktopAppInfo):
                    continue
                if not info.should_show():
                    continue
                raw_id = info.get_id() or ""
                sid = _desktop_id(raw_id) if raw_id.strip() else ""
                if not sid or sid in seen:
                    continue
                seen.add(sid)
                name = info.get_display_name() or info.get_name() or sid
                desc = info.get_description() or ""
                try:
                    kws = " ".join(info.get_keywords() or [])
                except Exception:
                    kws = ""
                entries.append(
                    {
                        "id": sid,
                        "info": info,
                        "name": name,
                        "desc": desc,
                        "norm_name": _normalize(name),
                        "norm_kw": _normalize(kws),
                        "norm_desc": _normalize(desc),
                    }
                )
            entries.sort(key=lambda e: e["norm_name"])
            self._all_apps = entries

        def _load_all_apps_idle(self) -> bool:
            if self._closing or self._terminating:
                return False
            self._ensure_apps_loaded()
            return False

        def _build_all_apps_view(self) -> None:
            if self._all_apps_built:
                return
            self._ensure_apps_loaded()
            self._all_apps_built = True

            last_letter = None
            for entry in self._all_apps:
                first = entry["norm_name"][:1].upper() if entry["norm_name"] else "#"
                if not first.isalpha():
                    first = "#"
                if first != last_letter:
                    last_letter = first
                    hdr = Gtk.Label(label=first)
                    hdr.set_xalign(0.0)
                    hdr.get_style_context().add_class("alpha-header")
                    self._all_box.pack_start(hdr, False, False, 0)

                btn = Gtk.Button()
                btn.get_style_context().add_class("list-row")
                btn.set_relief(Gtk.ReliefStyle.NONE)
                btn.set_can_focus(False)

                hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                img = _make_icon_widget(
                    entry["info"].get_icon(), "application-x-executable", 24
                )
                hb.pack_start(img, False, False, 0)

                lbl = Gtk.Label(label=entry["name"])
                lbl.set_xalign(0.0)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                lbl.get_style_context().add_class("result-name")
                hb.pack_start(lbl, True, True, 0)

                btn.add(hb)
                info = entry["info"]
                sid = entry["id"]
                btn.connect("clicked", lambda _b, i=info: self._open_and_close(i))
                btn.connect("button-press-event", self._on_app_button_press, sid, info)
                self._all_box.pack_start(btn, False, False, 0)

            self._all_box.show_all()

        def _show_all_apps(self) -> None:
            self._build_all_apps_view()
            self._stack.set_visible_child_name("all")

        # ---------- Pesquisa ----------
        def _ensure_settings_search_loaded(self) -> None:
            if self._settings_search_items:
                return
            self._settings_search_items = [
                {
                    "target": f"{mod}:{key}",
                    "title": title,
                    "norm_title": _normalize(title),
                    "norm_kw": _normalize(kws),
                }
                for mod, key, title, kws in SETTINGS_INDEX
            ]

        def _load_recent_search_items(self) -> None:
            rec_items = []
            try:
                mgr = Gtk.RecentManager.get_default()
                items = mgr.get_items()
                items.sort(key=lambda it: it.get_modified(), reverse=True)
                seen_uris = set()
                for it in items:
                    uri = it.get_uri()
                    if not uri or not uri.startswith("file://") or uri in seen_uris:
                        continue
                    seen_uris.add(uri)
                    try:
                        path, _ = GLib.filename_from_uri(uri)
                    except GLib.Error:
                        continue
                    name = it.get_display_name() or os.path.basename(path)
                    if not name:
                        continue
                    rec_items.append(
                        {
                            "uri": uri,
                            "path": path,
                            "name": name,
                            "parent": os.path.basename(os.path.dirname(path)) or path,
                            "gicon": it.get_gicon(),
                            "norm_name": _normalize(name),
                        }
                    )
            except Exception:
                pass
            self._recent_search_items = rec_items

        def _cancel_search_timeout(self) -> None:
            if self._search_timeout_id:
                GLib.source_remove(self._search_timeout_id)
                self._search_timeout_id = 0

        def _run_pending_search(self) -> bool:
            self._search_timeout_id = 0
            self._run_search(self._search_entry.get_text().strip())
            return False

        def _run_search(self, query: str) -> None:
            self._last_query = query
            if not query:
                self._current_results = []
                self._stack.set_visible_child_name("home")
                return

            self._ensure_apps_loaded()
            if not self._search_extra_loaded:
                self._search_extra_loaded = True
                self._ensure_settings_search_loaded()
                self._load_recent_search_items()

            norm_q = _normalize(query)

            scored = []
            for e in self._all_apps:
                if e["norm_name"].startswith(norm_q):
                    score = 0
                elif norm_q in e["norm_name"]:
                    score = 1
                elif norm_q in e["norm_kw"]:
                    score = 2
                elif norm_q in e["norm_desc"]:
                    score = 3
                else:
                    continue
                # Entre nomes parecidos ("Gerenciador de ..."), o fixado vem primeiro
                fixado = 0 if _desktop_id(e["id"]) in self._pinned_set else 1
                scored.append((score, 0, fixado, e["norm_name"], "app", e))

            for s in self._settings_search_items:
                if s["norm_title"].startswith(norm_q):
                    score = 0
                elif norm_q in s["norm_title"]:
                    score = 1
                elif norm_q in s["norm_kw"]:
                    score = 2
                else:
                    continue
                scored.append((score, 1, 0, s["norm_title"], "setting", s))

            for d in self._recent_search_items:
                if d["norm_name"].startswith(norm_q):
                    score = 0
                elif norm_q in d["norm_name"]:
                    score = 1
                else:
                    continue
                scored.append((score, 2, 0, d["norm_name"], "doc", d))

            scored.sort(key=lambda item: item[:4])

            # os.path.exists apenas nos itens que realmente vao aparecer (max 12)
            shown_items = []
            for _score, _kord, _fix, _key, kind, e in scored:
                if len(shown_items) >= MAX_SEARCH_RESULTS:
                    break
                if kind == "doc" and not os.path.exists(e["path"]):
                    continue
                shown_items.append((kind, e))

            for child in self._search_list.get_children():
                self._search_list.remove(child)

            self._current_results = []
            if shown_items:
                for kind, e in shown_items:
                    row = Gtk.ListBoxRow()
                    hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                    hb.set_margin_top(6)
                    hb.set_margin_bottom(6)
                    hb.set_margin_start(8)
                    hb.set_margin_end(8)

                    if kind == "app":
                        img = _make_icon_widget(
                            e["info"].get_icon(), "application-x-executable", 28
                        )
                        hb.pack_start(img, False, False, 0)

                        vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                        n_lbl = Gtk.Label(label=e["name"])
                        n_lbl.set_xalign(0.0)
                        n_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                        n_lbl.get_style_context().add_class("result-name")
                        vb.pack_start(n_lbl, False, False, 0)
                        if e["desc"]:
                            d_lbl = Gtk.Label(label=e["desc"])
                            d_lbl.set_xalign(0.0)
                            d_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                            d_lbl.get_style_context().add_class("result-desc")
                            vb.pack_start(d_lbl, False, False, 0)

                        hb.pack_start(vb, True, True, 0)

                        ebox = Gtk.EventBox()
                        ebox.set_visible_window(False)
                        ebox.add(hb)
                        ebox.connect(
                            "button-press-event",
                            self._on_app_button_press,
                            e["id"],
                            e["info"],
                        )
                        row.add(ebox)
                        self._search_list.add(row)
                        self._current_results.append({"kind": "app", "info": e["info"]})
                    elif kind == "setting":
                        img = _make_icon_widget(None, "preferences-system", 28)
                        hb.pack_start(img, False, False, 0)

                        vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                        n_lbl = Gtk.Label(label=e["title"])
                        n_lbl.set_xalign(0.0)
                        n_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                        n_lbl.get_style_context().add_class("result-name")
                        vb.pack_start(n_lbl, False, False, 0)
                        d_lbl = Gtk.Label(label="Configurações")
                        d_lbl.set_xalign(0.0)
                        d_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                        d_lbl.get_style_context().add_class("result-desc")
                        vb.pack_start(d_lbl, False, False, 0)
                        hb.pack_start(vb, True, True, 0)

                        row.add(hb)
                        self._search_list.add(row)
                        self._current_results.append(
                            {"kind": "setting", "target": e["target"]}
                        )
                    else:
                        img = _make_icon_widget(e["gicon"], "text-x-generic", 28)
                        hb.pack_start(img, False, False, 0)

                        vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                        n_lbl = Gtk.Label(label=e["name"])
                        n_lbl.set_xalign(0.0)
                        n_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                        n_lbl.get_style_context().add_class("result-name")
                        vb.pack_start(n_lbl, False, False, 0)
                        d_lbl = Gtk.Label(label=f"Documento recente · {e['parent']}")
                        d_lbl.set_xalign(0.0)
                        d_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                        d_lbl.get_style_context().add_class("result-desc")
                        vb.pack_start(d_lbl, False, False, 0)
                        hb.pack_start(vb, True, True, 0)

                        row.add(hb)
                        self._search_list.add(row)
                        self._current_results.append({"kind": "doc", "uri": e["uri"]})
            else:
                row = Gtk.ListBoxRow()
                hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
                hb.set_margin_top(10)
                hb.set_margin_bottom(10)
                hb.set_margin_start(10)
                hb.set_margin_end(10)

                img = Gtk.Image.new_from_icon_name(
                    "system-search-symbolic", Gtk.IconSize.LARGE_TOOLBAR
                )
                img.set_pixel_size(24)
                hb.pack_start(img, False, False, 0)

                vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                n_lbl = Gtk.Label(label=f'Pesquisar na Web: "{query}"')
                n_lbl.set_xalign(0.0)
                n_lbl.get_style_context().add_class("result-name")
                vb.pack_start(n_lbl, False, False, 0)
                d_lbl = Gtk.Label(label="Abrir no navegador padrão")
                d_lbl.set_xalign(0.0)
                d_lbl.get_style_context().add_class("result-desc")
                vb.pack_start(d_lbl, False, False, 0)
                hb.pack_start(vb, True, True, 0)

                row.add(hb)
                self._search_list.add(row)
                self._current_results.append({"kind": "web", "query": query})

            self._search_list.show_all()
            first_row = self._search_list.get_row_at_index(0)
            if first_row is not None:
                self._search_list.select_row(first_row)
            self._stack.set_visible_child_name("search")

        def _on_search_changed(self, entry) -> None:
            if self._suppress_search_change:
                return
            self._cancel_search_timeout()
            query = entry.get_text().strip()
            if not query:
                self._run_search("")
                return
            self._search_timeout_id = GLib.timeout_add(
                SEARCH_DEBOUNCE_MS, self._run_pending_search
            )

        def _activate_result_index(self, idx: int) -> None:
            if 0 <= idx < len(self._current_results):
                item = self._current_results[idx]
                if item["kind"] == "app":
                    self._open_and_close(item["info"])
                elif item["kind"] == "setting":
                    self._close_app()
                    _run_cmd_fallback(["win11-settings", item["target"]])
                elif item["kind"] == "doc":
                    self._open_uri_and_close(item["uri"])
                elif item["kind"] == "web":
                    import urllib.parse

                    url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(
                        item["query"]
                    )
                    self._open_uri_and_close(url)

        def _on_search_activate(self, entry) -> None:
            self._cancel_search_timeout()
            query = entry.get_text().strip()
            if not query:
                return
            if query != self._last_query or not self._current_results:
                self._run_search(query)
            row = self._search_list.get_selected_row()
            idx = row.get_index() if row is not None else 0
            self._activate_result_index(idx)

        def _on_search_row_activated(self, _listbox, row) -> None:
            self._activate_result_index(row.get_index())

        def _move_search_selection(self, delta: int) -> None:
            if not self._current_results:
                return
            cur = self._search_list.get_selected_row()
            idx = cur.get_index() if cur is not None else -1
            new_idx = max(0, min(len(self._current_results) - 1, idx + delta))
            row = self._search_list.get_row_at_index(new_idx)
            if row is not None:
                self._search_list.select_row(row)
                row.grab_focus()
                self._search_entry.grab_focus_without_selecting()
                self._search_entry.set_position(-1)

        # ---------- Menus (contexto e energia) ----------
        def _track_popup_menu(self, menu) -> None:
            self._active_popup = menu
            self._popup_depth += 1
            geracao = self._popup_geracao

            def _on_deactivate(_m):
                if self._active_popup is menu:
                    self._active_popup = None

                def _release():
                    menu.destroy()
                    if geracao != self._popup_geracao:
                        return False  # o menu Iniciar ja fechou depois deste popup
                    self._popup_depth = max(0, self._popup_depth - 1)
                    if (
                        self._popup_depth == 0
                        and not self._dialog_open
                        and not self._closing
                        and self.get_visible()
                    ):
                        if not self.is_active():
                            self._close_app(reason="focus-out")
                        else:
                            self._search_entry.grab_focus()
                    return False

                GLib.timeout_add(120, _release)

            menu.connect("deactivate", _on_deactivate)

        def _on_app_button_press(self, _widget, event, sid: str, info) -> bool:
            if event.button != 3:
                return False
            menu = Gtk.Menu()
            open_item = Gtk.MenuItem(label="Abrir")
            open_item.connect("activate", lambda *_: self._open_and_close(info))
            menu.append(open_item)

            if sid in self._pinned_set:
                pin_item = Gtk.MenuItem(label="Desafixar do Iniciar")
            else:
                pin_item = Gtk.MenuItem(label="Fixar no Iniciar")
            pin_item.connect("activate", lambda *_: self._toggle_pin(sid))
            menu.append(pin_item)

            menu.show_all()
            self._track_popup_menu(menu)
            menu.popup_at_pointer(event)
            return True

        def _on_power_clicked(self, button) -> None:
            menu = Gtk.Menu()

            lock_item = Gtk.MenuItem(label=_t("Bloquear"))
            lock_item.connect("activate", lambda *_: self._power_action("lock"))
            menu.append(lock_item)

            suspend_item = Gtk.MenuItem(label=_t("Suspender"))
            suspend_item.connect("activate", lambda *_: self._power_action("suspend"))
            menu.append(suspend_item)

            menu.append(Gtk.SeparatorMenuItem())

            reboot_item = Gtk.MenuItem(label=_t("Reiniciar"))
            reboot_item.connect("activate", lambda *_: self._confirm_power("reboot"))
            menu.append(reboot_item)

            off_item = Gtk.MenuItem(label=_t("Desligar"))
            off_item.connect("activate", lambda *_: self._confirm_power("poweroff"))
            menu.append(off_item)

            menu.show_all()
            self._track_popup_menu(menu)
            menu.popup_at_widget(
                button, Gdk.Gravity.NORTH_EAST, Gdk.Gravity.SOUTH_EAST, None
            )

        def _confirm_power(self, action: str) -> None:
            if action == "reboot":
                title = _t("Reiniciar o computador?")
                detail = _t("Os programas abertos serão encerrados.")
                confirm_label = _t("Reiniciar")
            else:
                title = _t("Desligar o computador?")
                detail = _t("Os programas abertos serão encerrados.")
                confirm_label = _t("Desligar")

            self._dialog_open = True
            dlg = Gtk.MessageDialog(
                transient_for=self,
                flags=Gtk.DialogFlags.MODAL,
                message_type=Gtk.MessageType.QUESTION,
                buttons=Gtk.ButtonsType.NONE,
                text=title,
            )
            dlg.format_secondary_text(detail)
            dlg.add_button("Cancelar", Gtk.ResponseType.CANCEL)
            dlg.add_button(confirm_label, Gtk.ResponseType.OK)
            dlg.set_default_response(Gtk.ResponseType.CANCEL)

            def _on_response(dialog, response_id):
                self._dialog = None
                dialog.destroy()
                self._dialog_open = False
                if response_id == Gtk.ResponseType.OK:
                    self._power_action(action)
                elif not self._closing and self.get_visible():
                    self.present()
                    self._search_entry.grab_focus()

            self._dialog = dlg
            dlg.connect("response", _on_response)
            dlg.show_all()

        def _power_action(self, action: str) -> None:
            self._close_app()
            if action == "lock":
                _run_cmd_fallback(["xflock4"])
            elif action == "suspend":
                _run_cmd_fallback(
                    ["systemctl", "suspend"], ["xfce4-session-logout", "--suspend"]
                )
            elif action == "reboot":
                _run_cmd_fallback(
                    ["xfce4-session-logout", "--reboot"], ["systemctl", "reboot"]
                )
            elif action == "poweroff":
                _run_cmd_fallback(
                    ["xfce4-session-logout", "--halt"], ["systemctl", "poweroff"]
                )

        # ---------- Eventos de janela e teclado ----------
        def _on_key_press(self, _widget, event) -> bool:
            keyval = event.keyval
            if keyval == Gdk.KEY_Escape:
                self._close_app()
                return True

            if self._stack.get_visible_child_name() == "search":
                if keyval == Gdk.KEY_Down:
                    self._move_search_selection(1)
                    return True
                if keyval == Gdk.KEY_Up:
                    self._move_search_selection(-1)
                    return True
                if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                    self._on_search_activate(self._search_entry)
                    return True

            # Digitar em qualquer lugar foca o campo de pesquisa
            state = event.state & (
                Gdk.ModifierType.CONTROL_MASK
                | Gdk.ModifierType.MOD1_MASK
                | Gdk.ModifierType.SUPER_MASK
            )
            if not state and not self._search_entry.has_focus():
                ch = Gdk.keyval_to_unicode(keyval)
                if ch and chr(ch).isprintable():
                    self._search_entry.grab_focus()
                    cur = self._search_entry.get_text()
                    self._search_entry.set_text(cur + chr(ch))
                    self._search_entry.set_position(-1)
                    return True
            return False

        def _on_focus_out(self, _widget, _event) -> bool:
            if (
                BENCH_MODE
                or BENCH_RESIDENT_MODE
                or not self.get_visible()
                or self._popup_depth > 0
                or self._dialog_open
                or self._closing
            ):
                return False
            if self._focus_check_id:
                GLib.source_remove(self._focus_check_id)
            self._focus_check_id = GLib.timeout_add(90, self._deferred_focus_check)
            return False

        def _deferred_focus_check(self) -> bool:
            self._focus_check_id = 0
            if (
                self._closing
                or not self.get_visible()
                or self._popup_depth > 0
                or self._dialog_open
            ):
                return False
            if not self.is_active():
                self._close_app(reason="focus-out")
            return False

        def _on_delete(self, *_args) -> bool:
            self._close_app()
            return True

        def _open_and_close(self, info) -> None:
            _launch_app(info)
            self._close_app()

        def _open_uri_and_close(self, uri: str) -> None:
            try:
                Gio.AppInfo.launch_default_for_uri(uri, None)
            except Exception:
                pass
            self._close_app()

        def _close_app(self, reason: str = "") -> None:
            if self._closing:
                return
            if not BENCH_MODE and not self.get_visible():
                return
            self._closing = True
            if reason == "focus-out":
                self._last_focus_close_at = time.monotonic()
            self._cancel_search_timeout()
            if self._focus_check_id:
                GLib.source_remove(self._focus_check_id)
                self._focus_check_id = 0
            if self._active_popup is not None:
                popup = self._active_popup
                self._active_popup = None
                try:
                    popup.popdown()
                except Exception:
                    pass
            self._popup_depth = 0
            self._popup_geracao += 1
            self._dialog_open = False
            if self._dialog is not None:
                dialogo = self._dialog
                self._dialog = None
                dialogo.destroy()

            if BENCH_MODE:
                _release_lock(remove_file=True)
                Gtk.main_quit()
                return

            self.hide()
            self._closing = False
            self._schedule_refresh()

        def _on_first_draw(self, *_args) -> bool:
            if self._first_draw_done:
                return False
            self._first_draw_done = True
            if self._draw_handler_id:
                self.disconnect(self._draw_handler_id)
                self._draw_handler_id = 0
            if BENCH_MODE:
                elapsed_ms = _process_elapsed_ms()
                print(f"{elapsed_ms:.1f}", flush=True)
                GLib.idle_add(self._close_app)
                return False
            GLib.idle_add(self._populate_recent_idle)
            GLib.idle_add(self._load_all_apps_idle)
            return False

        # ---------- Benchmark residente ----------
        def run_bench_resident(self) -> None:
            open_times: list[float] = []
            search_times: list[tuple[str, float]] = []
            queries = ["a", "ca", "cal", "con", "fire"]

            def _do_one_open(idx: int) -> bool:
                if idx >= 5:
                    for q in queries:
                        t0 = time.monotonic()
                        self._run_search(q)
                        search_times.append((q, (time.monotonic() - t0) * 1000.0))
                    self._close_app()
                    open_str = ", ".join(f"{t:.1f}" for t in open_times)
                    open_avg = sum(open_times) / len(open_times) if open_times else 0.0
                    search_str = ", ".join(f"{q}={t:.1f}" for q, t in search_times)
                    search_avg = (
                        sum(t for _, t in search_times) / len(search_times)
                        if search_times
                        else 0.0
                    )
                    print(f"aberturas_ms: [{open_str}] media={open_avg:.1f}ms", flush=True)
                    print(f"buscas_ms: [{search_str}] media={search_avg:.1f}ms", flush=True)
                    Gtk.main_quit()
                    return False

                handler_id = [0]
                t0 = time.monotonic()

                def _on_draw(*_args) -> bool:
                    if handler_id[0]:
                        self.disconnect(handler_id[0])
                        handler_id[0] = 0
                        open_times.append((time.monotonic() - t0) * 1000.0)
                        self._close_app()
                        GLib.timeout_add(30, _do_one_open, idx + 1)
                    return False

                handler_id[0] = self.connect("draw", _on_draw)
                self._open_window()
                return False

            def _after_warmup() -> None:
                GLib.timeout_add(30, _do_one_open, 0)

            if self._warmed_up:
                _after_warmup()
            else:
                self._on_warmup_done = _after_warmup

    return StartMenuWindow()


def main(argv: list[str] | None = None) -> int:
    global BENCH_MODE, BENCH_RESIDENT_MODE, RESIDENT_MODE, OPEN_ON_START
    global _in_gtk_main, _terminate_requested

    args = sys.argv[1:] if argv is None else list(argv)
    BENCH_MODE = "--bench" in args
    BENCH_RESIDENT_MODE = "--bench-residente" in args
    RESIDENT_MODE = ("--residente" in args) or (not BENCH_MODE and not BENCH_RESIDENT_MODE)
    OPEN_ON_START = "--abrir" in args

    if not _acquire_lock(send_usr1_if_running=OPEN_ON_START):
        return 0

    signal.signal(signal.SIGTERM, _on_early_sigterm)
    signal.signal(signal.SIGINT, _on_early_sigterm)

    _import_gui()
    if _terminate_requested:
        _release_lock(remove_file=True)
        return 0

    key_checker = _X11KeyChecker() if RESIDENT_MODE else None
    win = _create_start_menu_window(key_checker=key_checker)
    if _terminate_requested:
        if key_checker is not None:
            key_checker.close()
        _release_lock(remove_file=True)
        return 0

    def _quit_clean(*_args) -> bool:
        global _terminate_requested
        _terminate_requested = True
        win._terminating = True
        win.cancel_timers()
        if key_checker is not None:
            key_checker.close()
        _release_lock(remove_file=True)
        if _in_gtk_main:
            Gtk.main_quit()
        return False

    if RESIDENT_MODE:
        def _on_sigusr1(*_args) -> bool:
            win.request_toggle()
            return True

        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, _on_sigusr1)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _quit_clean)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _quit_clean)

        display = Gdk.Display.get_default()
        if display is not None:
            try:
                display.connect("closed", _quit_clean)
            except Exception:
                pass

        # Grava o PID somente depois de instalar os tratadores
        _write_pid_file()

        if OPEN_ON_START:
            GLib.idle_add(lambda: (win.request_toggle(), False)[1])
    elif BENCH_RESIDENT_MODE:
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _quit_clean)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _quit_clean)
        win.run_bench_resident()

    _in_gtk_main = True
    if _terminate_requested:
        if key_checker is not None:
            key_checker.close()
        _release_lock(remove_file=True)
        return 0
    try:
        Gtk.main()
    finally:
        _in_gtk_main = False
        win.cancel_timers()
        if key_checker is not None:
            key_checker.close()
        _release_lock(remove_file=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

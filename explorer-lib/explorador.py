#!/usr/bin/env python3
"""Explorador de Arquivos estilo Windows 11 (GTK 3 / PyGObject)."""
from __future__ import annotations

import ctypes
import gc
import hashlib
import json
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import unquote, urlparse

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

import arquivos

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

# --- Constantes e URIs virtuais ---
URI_INICIO = "inicio:///"
URI_COMPUTADOR = "computer:///"
URI_DISCO_C = "win11-c:///"
URI_LIXEIRA = "trash:///"
URI_REDE = "network:///"

MODO_EXTRA = "extra"
MODO_GRANDES = "grandes"
MODO_MEDIOS = "medios"
MODO_LISTA = "lista"
MODO_DETALHES = "detalhes"

TAM_ICONE = {
    MODO_EXTRA: 128,
    MODO_GRANDES: 96,
    MODO_MEDIOS: 48,
    MODO_LISTA: 24,
    MODO_DETALHES: 16,
}

ORD_NOME = 0
ORD_DATA = 1
ORD_TIPO = 2
ORD_TAMANHO = 3

# Colunas do ListStore
COL_NOME = 0
COL_DATA_TXT = 1
COL_TIPO = 2
COL_TAMANHO_TXT = 3
COL_PIXBUF = 4
COL_GICON = 5
COL_URI = 6
COL_ITEM = 7
COL_SENSITIVE = 8

CONFIG_PATH = os.path.expanduser("~/.config/win11-explorer/config.json")
THUMB_CACHE_DIR = os.path.expanduser("~/.cache/thumbnails/large")
THUMB_MAX_BYTES = 20 * 1024 * 1024

EXTS_COMPACTADOS = {
    ".zip", ".tar", ".gz", ".tgz", ".bz2", ".tbz2", ".xz", ".txz",
    ".7z", ".rar", ".cab", ".iso", ".jar", ".zst",
}
EXTS_EXECUTAVEIS = {
    ".sh", ".bash", ".zsh", ".py", ".pl", ".rb", ".appimage",
    ".run", ".bin", ".exe", ".msi", ".bat", ".cmd",
}

CSS = b"""
.exp { background: #f3f3f3; color: #1b1b1b; }
.exp .exp-conteudo, .exp .exp-conteudo flowbox, .exp .exp-conteudo iconview,
.exp .exp-conteudo treeview { background: #ffffff; color: #1b1b1b; }
.exp .exp-lateral, .exp .exp-lateral list { background: #f9f9f9; }
.exp .exp-lateral row { padding: 3px 8px 3px 16px; min-height: 22px; }
.exp .exp-lateral row.exp-titulo { padding: 4px 8px; }
.exp .exp-lateral row.exp-titulo:hover { background: transparent; }
.exp .exp-lateral row:hover { background: #eeeeee; }
.exp .exp-lateral row:selected { background: #e2e2e2; color: #1b1b1b; }
.exp .exp-lateral row.exp-disco { padding-left: 30px; }
.exp .exp-tabs { background: #e8e8e8; padding: 4px 6px 0 6px; }
.exp .exp-tab { background: #dfdfdf; border: 1px solid #d0d0d0; border-bottom: none;
                border-radius: 6px 6px 0 0; padding: 2px 6px 2px 10px; }
.exp .exp-tab.ativa { background: #ffffff; border-color: #c8c8c8; }
.exp .exp-tab button, .exp .exp-tab button:focus { border: none; box-shadow: none; outline: none; background: transparent; padding: 0 2px; min-width: 18px; min-height: 18px; }
.exp .exp-nav { background: #f9f9f9; padding: 4px 8px; }
.exp .exp-endereco { background: #ffffff; border: 1px solid #e0e0e0; border-radius: 4px;
                     padding: 2px 8px; min-height: 28px; }
.exp .exp-endereco:focus-within { border-color: #0067c0; }
.exp .exp-migalha { padding: 1px 4px; border-radius: 3px; min-height: 20px; }
.exp .exp-migalha:hover { background: #eaeaea; }
.exp .exp-comandos { background: #f3f3f3; padding: 4px 8px; }
.exp .exp-comandos button { padding: 3px 8px; border-radius: 4px; }
.exp .exp-comandos button:hover { background: #e5e5e5; }
.exp .exp-secao { font-weight: 600; color: #1b1b1b; }
.exp .exp-info { color: #5d5d5d; font-size: 90%; }
.exp .exp-status { background: #f3f3f3; padding: 3px 10px; color: #444444; font-size: 92%; }
.exp .exp-vazio { color: #666666; font-size: 105%; }
.exp flowboxchild { padding: 8px; border-radius: 4px; }
.exp flowboxchild:hover { background: #e9f3fc; }
.exp flowboxchild:selected { background: #cfe5f9; color: #1b1b1b; }
.exp progressbar trough { min-height: 13px; border-radius: 0; background: #e6e6e6; border: 1px solid #bcbcbc; }
.exp progressbar progress { min-height: 13px; border-radius: 0; background: #26a0da; border: none; }
.exp progressbar.cheio progress { background: #da2626; }
.exp .exp-dim { color: #777777; }
"""

TARGET_URI_LIST = Gtk.TargetEntry.new("text/uri-list", 0, 0)
ATOM_GNOME_COPIED = Gdk.Atom.intern("x-special/gnome-copied-files", False)
ATOM_URI_LIST = Gdk.Atom.intern("text/uri-list", False)


# --- Utilitários ---
def _espaco(caminho: str):
    try:
        s = os.statvfs(caminho)
        total = s.f_blocks * s.f_frsize
        return (total, s.f_bavail * s.f_frsize) if total else None
    except OSError:
        return None


def _tamanho_dispositivo(dev: str) -> int:
    try:
        with open(f"/sys/class/block/{os.path.basename(os.path.realpath(dev))}/size") as f:
            return int(f.read()) * 512
    except (OSError, ValueError, TypeError):
        return 0


def _pastas_padrao():
    D = GLib.UserDirectory
    itens = [
        ("Área de Trabalho", "user-desktop", D.DIRECTORY_DESKTOP),
        ("Downloads", "folder-download", D.DIRECTORY_DOWNLOAD),
        ("Documentos", "folder-documents", D.DIRECTORY_DOCUMENTS),
        ("Imagens", "folder-pictures", D.DIRECTORY_PICTURES),
        ("Músicas", "folder-music", D.DIRECTORY_MUSIC),
        ("Vídeos", "folder-videos", D.DIRECTORY_VIDEOS),
    ]
    res = []
    for nome, icone, d in itens:
        cam = GLib.get_user_special_dir(d)
        if cam and os.path.isdir(cam):
            res.append((nome, icone, cam))
    return res


def _chave_nome(nome: str) -> tuple:
    """Ordem natural, como no Windows: 'Foto 2' antes de 'Foto 10'."""
    partes = re.split(r"([0-9]+)", (nome or "").casefold())
    return tuple((0, int(p), "") if i % 2 else (1, 0, p) for i, p in enumerate(partes) if p)


def _rolagem_horizontal(filho: Gtk.Widget) -> Gtk.ScrolledWindow:
    """Conteudo largo demais rola para o fim em vez de alargar a janela."""
    sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vscrollbar_policy=Gtk.PolicyType.NEVER)
    sw.set_shadow_type(Gtk.ShadowType.NONE)
    sw.add(filho)
    adj = sw.get_hadjustment()
    adj.connect("changed", lambda a: a.set_value(a.get_upper() - a.get_page_size()))
    return sw


def _normalizar_uri(alvo: str | None) -> str:
    if not alvo:
        return URI_COMPUTADOR
    alvo = alvo.strip()
    if alvo in (URI_INICIO, URI_COMPUTADOR, URI_DISCO_C, URI_LIXEIRA, URI_REDE):
        return alvo
    if "://" in alvo:
        return alvo
    return Gio.File.new_for_path(os.path.abspath(os.path.expanduser(alvo))).get_uri()


def _nome_uri(uri: str) -> str:
    if uri == URI_INICIO:
        return _t("Início")
    if uri == URI_COMPUTADOR:
        return _t("Este Computador")
    if uri == URI_DISCO_C:
        return _t("Disco Local (C:)")
    if uri == URI_LIXEIRA:
        return _t("Lixeira")
    if uri == URI_REDE:
        return _t("Rede")
    gf = Gio.File.new_for_uri(uri)
    path = gf.get_path()
    if path == "/":
        return "Windows"
    if path == "/home":
        return _t("Usuários")
    if path:
        return os.path.basename(path.rstrip("/")) or path
    nome = gf.get_basename()
    return unquote(nome) if nome else uri


def _tamanho_kb_txt(bytes_val: int) -> str:
    if bytes_val <= 0:
        return "0 KB"
    kb = max(1, (bytes_val + 1023) // 1024)
    return f"{kb:,}".replace(",", ".") + " KB"


def _epoch_txt(ts: float | int | None) -> str:
    if not ts:
        return "—"
    try:
        return time.strftime("%d/%m/%Y %H:%M", time.localtime(ts))
    except (OSError, OverflowError, ValueError):
        return "—"


def _erro_pt(erro) -> tuple[str, str]:
    """Converte GLib.Error ou Exception em mensagem simples em português."""
    if isinstance(erro, GLib.Error):
        quark = Gio.io_error_quark()
        if erro.matches(quark, Gio.IOErrorEnum.PERMISSION_DENIED):
            return ("Sem permissão", "Você não tem permissão para acessar esta pasta.")
        if erro.matches(quark, Gio.IOErrorEnum.NOT_FOUND):
            return ("Não encontrado", "O arquivo ou pasta não existe mais.")
        if erro.matches(quark, Gio.IOErrorEnum.NOT_MOUNTED):
            return ("Não montado", "Este local ainda não está montado.")
        if erro.matches(quark, Gio.IOErrorEnum.FAILED_HANDLED):
            return ("", "")
        msg = erro.message or str(erro)
        if "Permission denied" in msg or "Permissão negada" in msg:
            return ("Sem permissão", "Você não tem permissão para acessar esta pasta.")
        return ("Erro", msg)
    msg = str(erro)
    if "Permission denied" in msg or "Permissão negada" in msg:
        return ("Sem permissão", "Você não tem permissão para acessar esta pasta.")
    return ("Erro", msg)


def _eh_erro_sem_permissao(erro) -> bool:
    if isinstance(erro, GLib.Error) and erro.matches(
        Gio.io_error_quark(), Gio.IOErrorEnum.PERMISSION_DENIED
    ):
        return True
    s = str(erro).lower()
    return "permission denied" in s or "permissão negada" in s or "sem permissão" in s


def _eh_erro_lixeira_nao_suportada(erros: list) -> bool:
    for e in erros:
        s = str(e).lower()
        if ("lixeira" in s or "trash" in s) and (
            "suport" in s or "not supported" in s or "indispon" in s
        ):
            return True
    return False


def _terminal_cmd(pasta: str) -> list[str] | None:
    for exe, args in (
        ("xfce4-terminal", ["--working-directory", pasta]),
        ("gnome-terminal", ["--working-directory", pasta]),
        ("mate-terminal", ["--working-directory", pasta]),
        ("konsole", ["--workdir", pasta]),
        ("x-terminal-emulator", []),
        ("xterm", []),
    ):
        if shutil.which(exe):
            return [exe, *args]
    return None


def _carregar_config() -> dict:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {"pastas": {}}


def _salvar_config(cfg: dict) -> None:
    pasta = os.path.dirname(CONFIG_PATH)
    tmp_path = None
    try:
        os.makedirs(pasta, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=pasta)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, CONFIG_PATH)
        tmp_path = None
    except OSError:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _modo_padrao_pasta(uri: str) -> str:
    gf = Gio.File.new_for_uri(uri)
    path = gf.get_path()
    if path:
        pics = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
        vids = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS)
        for base in (pics, vids):
            if base and os.path.normpath(path) == os.path.normpath(base):
                return MODO_GRANDES
    return MODO_DETALHES


# --- Cache de ícones e miniaturas (1 única thread) ---
class _CacheIcones:
    def __init__(self):
        self._theme = Gtk.IconTheme.get_default()
        self._cache: dict[tuple[str, int], GdkPixbuf.Pixbuf] = {}

    def obter(self, gicon: Gio.Icon | None, size: int, pasta: bool = False) -> GdkPixbuf.Pixbuf:
        if gicon is not None:
            chave = (gicon.to_string() or "", size)
        else:
            chave = ("folder" if pasta else "text-x-generic", size)
        pb = self._cache.get(chave)
        if pb is not None:
            return pb
        try:
            if gicon is not None:
                info = self._theme.lookup_by_gicon(gicon, size, Gtk.IconLookupFlags.FORCE_SIZE)
                if info is not None:
                    pb = info.load_icon()
        except GLib.Error:
            pb = None
        if pb is None:
            fallback = "folder" if pasta else "text-x-generic"
            try:
                pb = self._theme.load_icon(fallback, size, Gtk.IconLookupFlags.FORCE_SIZE)
            except GLib.Error:
                pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, size, size)
                pb.fill(0x00000000)
        if len(self._cache) > 512:
            self._cache.clear()
        self._cache[chave] = pb
        return pb


class _Miniaturizador:
    """Thread única para gerar miniaturas de imagens locais (<= 20 MB)."""

    def __init__(self):
        self._fila: queue.LifoQueue = queue.LifoQueue()
        self._em_andamento: set[str] = set()
        self._lock = threading.Lock()
        self._iniciada = False

    def _garantir_thread(self):
        if self._iniciada:
            return
        self._iniciada = True
        t = threading.Thread(target=self._loop, daemon=True, name="win11-thumbs")
        t.start()

    def pedir(self, uri: str, path: str, thumb_path: str | None, mtime: int, size: int,
              token: int, ao_pronto):
        self._garantir_thread()
        chave = f"{uri}|{size}|{token}"
        with self._lock:
            if chave in self._em_andamento:
                return
            self._em_andamento.add(chave)
        self._fila.put((uri, path, thumb_path, mtime, size, token, chave, ao_pronto))

    def encerrar(self):
        self.limpar_pendentes()
        if self._iniciada:
            self._fila.put(None)

    def limpar_pendentes(self):
        while True:
            try:
                item = self._fila.get_nowait()
                if item is None:
                    continue
                with self._lock:
                    self._em_andamento.discard(item[6])
            except queue.Empty:
                break

    def _loop(self):
        while True:
            pedido = self._fila.get()
            if pedido is None:  # janela fechada
                return
            uri, path, thumb_path, mtime, size, token, chave, ao_pronto = pedido
            pedido = None
            try:
                pb = self._carregar_ou_gerar(uri, path, thumb_path, mtime, size)
                if pb is not None:
                    GLib.idle_add(ao_pronto, uri, pb, token)
            finally:
                with self._lock:
                    self._em_andamento.discard(chave)

    def _carregar_ou_gerar(self, uri: str, path: str, thumb_path: str | None,
                           mtime: int, size: int) -> GdkPixbuf.Pixbuf | None:
        md5 = hashlib.md5(uri.encode("utf-8")).hexdigest()
        cache_path = os.path.join(THUMB_CACHE_DIR, f"{md5}.png")

        # 1. thumbnail::path existente
        for candidato in (thumb_path, cache_path):
            if candidato and os.path.isfile(candidato):
                try:
                    return GdkPixbuf.Pixbuf.new_from_file_at_scale(candidato, size, size, True)
                except GLib.Error:
                    pass

        # 2. Gerar para imagem local <= 20 MB
        try:
            st = os.stat(path)
            if not stat.S_ISREG(st.st_mode) or st.st_size > THUMB_MAX_BYTES:
                return None
            pb_full = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 256, 256, True)
        except (OSError, GLib.Error):
            return None

        # Salvar cache em ~/.cache/thumbnails/large
        tmp_path = None
        try:
            os.makedirs(THUMB_CACHE_DIR, mode=0o700, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(prefix=".thumb-", suffix=".png", dir=THUMB_CACHE_DIR)
            os.close(fd)
            pb_full.savev(
                tmp_path,
                "png",
                ["tEXt::Thumb::URI", "tEXt::Thumb::MTime"],
                [uri, str(int(mtime))],
            )
            os.replace(tmp_path, cache_path)
            tmp_path = None
        except (OSError, GLib.Error):
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        try:
            return pb_full.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR) if (
                max(pb_full.get_width(), pb_full.get_height()) != size
            ) else pb_full
        except GLib.Error:
            return None


# --- Estado de cada aba ---
class Aba:
    def __init__(self, uri: str = URI_COMPUTADOR):
        self.uri = _normalizar_uri(uri)
        self.historico: list[str] = [self.uri]
        self.indice_hist = 0
        self.em_pesquisa = False
        self.texto_pesquisa = ""
        self.uri_pesquisa_base = ""
        self.selecionar_apos_carregar: str | None = None
        self.rolagem_salva = 0.0
        self.selecao_salva: set[str] = set()
        self.lbl_titulo: Gtk.Label | None = None
        self.box_tab: Gtk.Box | None = None
        self.btn_fechar: Gtk.Button | None = None


# --- Janela de Propriedades ---
class JanelaPropriedades(Gtk.Window):
    def __init__(self, parent: Gtk.Window, itens: list, disco_info: dict | None = None):
        super().__init__(transient_for=parent, destroy_with_parent=True)
        self.get_style_context().add_class("exp")
        self.set_default_size(400, 440)
        self.set_resizable(False)
        self._cancel = Gio.Cancellable()
        self.connect("destroy", lambda _w: self._cancel.cancel())

        if disco_info:
            titulo = f"Propriedades de {disco_info['nome']}"
        elif len(itens) == 1:
            titulo = f"Propriedades de {itens[0].nome}"
        else:
            titulo = f"Propriedades ({len(itens)} itens)"
        self.set_title(titulo)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        self.add(vbox)

        nb = Gtk.Notebook()
        vbox.pack_start(nb, True, True, 0)

        # Aba Geral
        nb.append_page(self._aba_geral(itens, disco_info), Gtk.Label(label="Geral"))

        # Aba Segurança (para item único ou pasta local)
        if not disco_info and len(itens) == 1:
            nb.append_page(self._aba_seguranca(itens[0]), Gtk.Label(label="Segurança"))

        btn_box = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        btn_ok = Gtk.Button(label="OK")
        btn_ok.set_size_request(80, -1)
        btn_ok.connect("clicked", lambda _b: self.destroy())
        btn_box.pack_start(btn_ok, False, False, 0)
        vbox.pack_start(btn_box, False, False, 0)

        self.show_all()

    def _linha(self, grid: Gtk.Grid, row: int, rotulo: str, valor: str) -> Gtk.Label:
        lb_r = Gtk.Label(label=rotulo, xalign=0)
        lb_r.get_style_context().add_class("exp-info")
        lb_v = Gtk.Label(label=valor, xalign=0, selectable=True, wrap=True,
                         ellipsize=Pango.EllipsizeMode.MIDDLE)
        lb_v.set_max_width_chars(36)
        grid.attach(lb_r, 0, row, 1, 1)
        grid.attach(lb_v, 1, row, 1, 1)
        return lb_v

    def _aba_geral(self, itens: list, disco_info: dict | None) -> Gtk.Widget:
        grid = Gtk.Grid(column_spacing=12, row_spacing=8, margin=14)
        row = 0

        if disco_info:
            cab = Gtk.Box(spacing=12)
            img = Gtk.Image.new_from_icon_name(disco_info["icone"], Gtk.IconSize.DIALOG)
            img.set_pixel_size(48)
            cab.pack_start(img, False, False, 0)
            lb = Gtk.Label(label=disco_info["nome"], xalign=0)
            lb.get_style_context().add_class("exp-secao")
            cab.pack_start(lb, True, True, 0)
            grid.attach(cab, 0, row, 2, 1)
            row += 1
            grid.attach(Gtk.Separator(), 0, row, 2, 1)
            row += 1
            self._linha(grid, row, "Tipo:", disco_info.get("tipo", "Disco Local"))
            row += 1
            if disco_info.get("caminho"):
                self._linha(grid, row, "Local:", disco_info["caminho"])
                row += 1
            if disco_info.get("espaco"):
                total, livre = disco_info["espaco"]
                usado = max(0, total - livre)
                self._linha(grid, row, "Espaço usado:", arquivos.tamanho_txt(usado))
                row += 1
                self._linha(grid, row, "Espaço livre:", arquivos.tamanho_txt(livre))
                row += 1
                self._linha(grid, row, "Capacidade:", arquivos.tamanho_txt(total))
                row += 1
                barra = Gtk.ProgressBar(fraction=(usado / total) if total else 0.0)
                if total and (usado / total) >= 0.9:
                    barra.get_style_context().add_class("cheio")
                grid.attach(barra, 0, row, 2, 1)
                row += 1
            return grid

        if len(itens) == 1:
            it = itens[0]
            cab = Gtk.Box(spacing=12)
            img = Gtk.Image.new_from_gicon(it.icone, Gtk.IconSize.DIALOG) if it.icone else (
                Gtk.Image.new_from_icon_name("folder" if it.pasta else "text-x-generic", Gtk.IconSize.DIALOG)
            )
            img.set_pixel_size(48)
            cab.pack_start(img, False, False, 0)
            lb_nome = Gtk.Label(label=it.nome, xalign=0, selectable=True, wrap=True)
            lb_nome.get_style_context().add_class("exp-secao")
            cab.pack_start(lb_nome, True, True, 0)
            grid.attach(cab, 0, row, 2, 1)
            row += 1
            grid.attach(Gtk.Separator(), 0, row, 2, 1)
            row += 1

            self._linha(grid, row, "Tipo:", it.tipo_txt or ("Pasta de arquivos" if it.pasta else "Arquivo"))
            row += 1
            pai = it.gfile.get_parent()
            local_txt = (pai.get_path() or pai.get_uri()) if pai else "—"
            if it.gfile.has_uri_scheme("trash") and it.info and it.info.has_attribute("trash::orig-path"):
                local_txt = "Lixeira (estava em " + os.path.dirname(
                    it.info.get_attribute_as_string("trash::orig-path") or "") + ")"
            self._linha(grid, row, "Local:", local_txt)
            row += 1

            lb_tam = self._linha(grid, row, "Tamanho:", "Calculando..." if it.pasta else (
                f"{arquivos.tamanho_txt(it.tamanho)} ({it.tamanho:,} bytes)".replace(",", ".")
            ))
            row += 1

            if it.pasta:
                def _ao_parcial(tam_bytes, n_arquivos=0, n_pastas=0, concluido=False):
                    if self._cancel.is_cancelled():
                        return
                    txt = f"{arquivos.tamanho_txt(tam_bytes)}"
                    if n_arquivos or n_pastas or concluido:
                        txt += f" ({n_arquivos} arquivos, {n_pastas} pastas)"
                    lb_tam.set_text(txt)
                try:
                    arquivos.propriedades_pasta(it.gfile, self._cancel, _ao_parcial)
                except Exception:
                    lb_tam.set_text("—")

            grid.attach(Gtk.Separator(), 0, row, 2, 1)
            row += 1

            criado = None
            acessado = None
            somente_leitura = False
            try:
                info = it.gfile.query_info(
                    "time::created,time::access,time::modified,access::can-write",
                    Gio.FileQueryInfoFlags.NONE,
                    None,
                )
                if info.has_attribute("time::created"):
                    criado = info.get_attribute_uint64("time::created")
                if info.has_attribute("time::access"):
                    acessado = info.get_attribute_uint64("time::access")
                if info.has_attribute("access::can-write"):
                    somente_leitura = not info.get_attribute_boolean("access::can-write")
            except GLib.Error:
                pass

            self._linha(grid, row, "Criado em:", _epoch_txt(criado))
            row += 1
            self._linha(grid, row, "Modificado em:", arquivos.data_txt(it.info) if it.info else _epoch_txt(it.modificado))
            row += 1
            self._linha(grid, row, "Acessado em:", _epoch_txt(acessado))
            row += 1

            grid.attach(Gtk.Separator(), 0, row, 2, 1)
            row += 1
            chk_ro = Gtk.CheckButton(label="Somente leitura", active=somente_leitura)
            chk_ro.set_sensitive(False)
            grid.attach(chk_ro, 0, row, 2, 1)
        else:
            n_pastas = sum(1 for i in itens if i.pasta)
            n_arqs = len(itens) - n_pastas
            tam_total = sum(i.tamanho for i in itens if not i.pasta)
            self._linha(grid, row, "Itens:", f"{n_arqs} arquivos, {n_pastas} pastas")
            row += 1
            self._linha(grid, row, "Tamanho:", arquivos.tamanho_txt(tam_total))
        return grid

    def _aba_seguranca(self, it) -> Gtk.Widget:
        grid = Gtk.Grid(column_spacing=12, row_spacing=8, margin=14)
        dono = "—"
        grupo = "—"
        modo_txt = "—"
        try:
            info = it.gfile.query_info(
                "owner::user,owner::group,unix::mode",
                Gio.FileQueryInfoFlags.NONE,
                None,
            )
            if info.has_attribute("owner::user"):
                dono = info.get_attribute_string("owner::user") or "—"
            if info.has_attribute("owner::group"):
                grupo = info.get_attribute_string("owner::group") or "—"
            if info.has_attribute("unix::mode"):
                mode = info.get_attribute_uint32("unix::mode")
                modo_txt = f"{stat.filemode(mode)} ({oct(stat.S_IMODE(mode))})"
        except GLib.Error:
            pass
        self._linha(grid, 0, "Proprietário:", dono)
        self._linha(grid, 1, "Grupo:", grupo)
        self._linha(grid, 2, "Permissões:", modo_txt)
        lb_nota = Gtk.Label(
            label="Exibição somente leitura das permissões do sistema.",
            xalign=0,
            wrap=True,
        )
        lb_nota.get_style_context().add_class("exp-info")
        lb_nota.set_margin_top(10)
        grid.attach(lb_nota, 0, 3, 2, 1)
        return grid


# --- Janela de Conflito ---
def _perguntar_conflito(parent: Gtk.Window, origem, destino, responder) -> None:
    d = Gtk.Dialog(
        title="Substituir ou ignorar arquivos",
        transient_for=parent,
        modal=True,
        destroy_with_parent=True,
    )
    d.get_style_context().add_class("exp")
    d.set_default_size(440, -1)
    d.add_button("Substituir", 1)
    d.add_button("Ignorar", 2)
    d.add_button("Manter ambos", 3)
    d.add_button("Cancelar", Gtk.ResponseType.CANCEL)

    nome_orig = origem.get_basename() if isinstance(origem, Gio.File) else os.path.basename(str(origem))
    nome_dest = destino.get_basename() if isinstance(destino, Gio.File) else os.path.basename(str(destino))

    box = d.get_content_area()
    box.set_spacing(10)
    box.set_margin_start(16)
    box.set_margin_end(16)
    box.set_margin_top(14)
    box.set_margin_bottom(10)

    lb_tit = Gtk.Label(label=f'O destino já contém um arquivo chamado "{nome_dest}".', xalign=0, wrap=True)
    lb_tit.get_style_context().add_class("exp-secao")
    box.pack_start(lb_tit, False, False, 0)

    lb_sub = Gtk.Label(label=f"Origem: {nome_orig}", xalign=0, wrap=True)
    lb_sub.get_style_context().add_class("exp-info")
    box.pack_start(lb_sub, False, False, 0)

    chk = Gtk.CheckButton(label="Fazer isso para todos os conflitos")
    box.pack_start(chk, False, False, 4)

    d.show_all()
    resp = d.run()
    para_todos = chk.get_active()
    d.destroy()

    mapa = {
        1: "substituir",
        2: "ignorar",
        3: "manter_ambos",
    }
    responder(mapa.get(resp, "cancelar"), para_todos)


# --- Área de transferência do processo (compatível com outros programas) ---
class _AreaTransferencia:
    """Dono da seleção CLIPBOARD. O PyGObject não expõe gtk_clipboard_set_with_data."""

    def __init__(self):
        self.recortados: set[str] = set()
        self._acao = ""
        self._uris: list[str] = []
        self._limite = 0
        self._w = Gtk.Invisible()
        self._w.realize()
        for info, alvo in enumerate(("x-special/gnome-copied-files", "text/uri-list", "UTF8_STRING"), 1):
            Gtk.selection_add_target(self._w, Gdk.SELECTION_CLIPBOARD, Gdk.Atom.intern(alvo, False), info)
        self._w.connect("selection-get", self._entregar)
        self._w.connect("selection-clear-event", self._perdeu)

    @property
    def ativa(self) -> bool:
        return bool(self._uris)

    def definir(self, acao: str, uris: list[str]):
        if not Gtk.selection_owner_set(self._w, Gdk.SELECTION_CLIPBOARD, Gtk.get_current_event_time()):
            return
        self.manter()
        self._acao, self._uris = acao, list(uris)
        self.recortados = set(uris) if acao == "cut" else set()
        self._redesenhar()

    def limpar(self):
        """Esvazia, mas só se ainda formos os donos (outro programa pode ter copiado algo)."""
        if self._uris:
            Gtk.selection_owner_set(None, Gdk.SELECTION_CLIPBOARD, Gdk.CURRENT_TIME)
            self._perdeu()

    def _entregar(self, _w, dados, info, _hora):
        if info == 1:
            dados.set(ATOM_GNOME_COPIED, 8, (self._acao + "\n" + "\n".join(self._uris)).encode("utf-8"))
        elif info == 2:
            dados.set(ATOM_URI_LIST, 8, ("\r\n".join(self._uris) + "\r\n").encode("utf-8"))
        else:
            nomes = [Gio.File.new_for_uri(u).get_path() or u for u in self._uris]
            dados.set_text("\n".join(nomes), -1)

    def _perdeu(self, *_a):
        self._acao, self._uris, self.recortados = "", [], set()
        self._redesenhar()
        talvez_sair()
        return True

    def _redesenhar(self):
        for w in Gtk.Window.list_toplevels():
            if isinstance(w, JanelaExplorador) and w.get_realized():
                w._atualizar_esmaecidos()

    def esperar(self):
        """Última janela fechada: guarda o que foi copiado por até 10 min para colar em outro lugar."""
        if not self._limite:
            self._limite = GLib.timeout_add_seconds(600, self._expirou)

    def _expirou(self):
        self._limite = 0
        self.limpar()
        return False

    def manter(self):
        """Voltou a ser usada: cancela o prazo de expirar."""
        if self._limite:
            GLib.source_remove(self._limite)
            self._limite = 0


_area: _AreaTransferencia | None = None
_residente = False
_servico = None


def area_transferencia() -> _AreaTransferencia:
    global _area
    if _area is None:
        _area = _AreaTransferencia()
    return _area


def _devolver_memoria():
    """Processo residente: devolve ao sistema o que a janela fechada usava."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
    global _residente
    if _residente and _servico is not None and not _servico.pendentes and not (_area and _area.ativa) and _memoria_propria_mb() > 70:
        _residente = False  # sem janelas, encerra; o D-Bus abre de novo quando precisar
        talvez_sair()
        _residente = True
    return False


def _memoria_propria_mb() -> int:
    try:
        with open("/proc/self/statm") as f:
            _t, res, comp = f.read().split()[:3]
        return (int(res) - int(comp)) * os.sysconf("SC_PAGE_SIZE") // 1048576
    except (OSError, ValueError):
        return 0


def talvez_sair(fechando: Gtk.Window | None = None):
    """Encerra o processo quando não há janela nem algo copiado para entregar."""
    if _residente:
        return  # atende a Área de Trabalho e outros programas pelo D-Bus
    for w in Gtk.Window.list_toplevels():
        if w is not fechando and isinstance(w, (JanelaExplorador, JanelaPropriedades)) and w.get_visible():
            return
    if _area is not None and _area.ativa:
        _area.esperar()
    elif Gtk.main_level():
        Gtk.main_quit()


# --- Janela Principal ---
class JanelaExplorador(Gtk.Window):
    def __init__(self, uri_inicial: str = URI_COMPUTADOR, selecionar_uri: str | None = None):
        super().__init__(title="Este Computador")
        self.get_style_context().add_class("exp")
        self.set_default_size(1000, 620)
        self.set_icon_name("system-file-manager")
        self.set_position(Gtk.WindowPosition.CENTER)

        self._config = _carregar_config()
        self._cache_icones = _CacheIcones()
        self._thumbs = _Miniaturizador()
        self._thumbs_agendado = 0
        self._thumbs_pedidos: set[tuple[str, int, int]] = set()
        self._refs_uri: dict[str, Gtk.TreeIter] = {}
        self._monitor_vol = Gio.VolumeMonitor.get()
        self._vol_agendado = 0
        self._pasta_monitor: Gio.FileMonitor | None = None
        self._monitor_agendado = 0
        self._cancel_lista: Gio.Cancellable | None = None
        self._geracao = 0
        self.apos_listar = None  # chamada uma vez, ao terminar a proxima listagem

        self._tarefas_ativas: list[arquivos.Tarefa] = []
        self._recent_mgr = Gtk.RecentManager.get_default()

        self._abas: list[Aba] = []
        self._aba_atual: Aba | None = None

        self._modo_atual = MODO_DETALHES
        self._ordenar_por = ORD_NOME
        self._crescente = True
        self._ordenacao_pausada = False
        self._mostrar_ocultos = False
        self._chk_ocultos_itens: list[Gtk.CheckMenuItem] = []
        self._itens_carregados: list = []
        self._chaves_nome: dict[str, tuple] = {}
        self._uris_arrastados: list[str] = []
        self._pasta_sem_permissao = False
        self._erro_listagem: str | None = None
        self._press_sel_path: tuple[str, Gtk.TreePath] | None = None
        self._arrastando = False

        self.connect("delete-event", self._ao_fechar)
        self.connect("key-press-event", self._ao_tecla)

        self._vol_sinais = [
            self._monitor_vol.connect(sinal, self._volumes_mudaram)
            for sinal in ("volume-added", "volume-removed", "mount-added", "mount-removed", "mount-changed")
        ]

        self._montar_ui()
        self.get_child().show_all()  # Gtk.Stack so troca para telas ja visiveis
        self._atualizar_lateral()

        self._nova_aba(uri_inicial, selecionar_uri=selecionar_uri)

    # --- Construção da interface ---
    def _montar_ui(self):
        raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(raiz)

        # 1) Linha de abas
        tabs_bar = Gtk.Box(spacing=4)
        tabs_bar.get_style_context().add_class("exp-tabs")
        self._tabs_box = Gtk.Box(spacing=4)
        self._tabs_rol = _rolagem_horizontal(self._tabs_box)
        self._tabs_rol.set_propagate_natural_width(True)
        tabs_bar.pack_start(self._tabs_rol, False, True, 0)
        btn_nova_aba = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU)
        btn_nova_aba.set_relief(Gtk.ReliefStyle.NONE)
        btn_nova_aba.set_tooltip_text("Nova aba (Ctrl+T)")
        btn_nova_aba.connect("clicked", lambda _b: self._nova_aba(self._aba_atual.uri if self._aba_atual else URI_COMPUTADOR))
        tabs_bar.pack_start(btn_nova_aba, False, False, 0)
        raiz.pack_start(tabs_bar, False, False, 0)

        # Barra de navegação
        nav = Gtk.Box(spacing=4)
        nav.get_style_context().add_class("exp-nav")
        self._btn_voltar = self._btn_icone("go-previous-symbolic", "Voltar (Alt+←)", self._voltar)
        self._btn_avancar = self._btn_icone("go-next-symbolic", "Avançar (Alt+→)", self._avancar)
        self._btn_acima = self._btn_icone("go-up-symbolic", "Subir uma pasta (Alt+↑)", self._acima)
        self._btn_atualizar = self._btn_icone("view-refresh-symbolic", "Atualizar (F5)", lambda: self._recarregar(preservar=True))
        for b in (self._btn_voltar, self._btn_avancar, self._btn_acima, self._btn_atualizar):
            nav.pack_start(b, False, False, 0)

        # Barra de endereço (migalhas <-> campo de texto)
        self._endereco_frame = Gtk.Box(spacing=4)
        self._endereco_frame.get_style_context().add_class("exp-endereco")
        self._endereco_stack = Gtk.Stack()

        self._migalhas_ev = Gtk.EventBox()
        self._migalhas_ev.set_above_child(False)
        self._migalhas_ev.connect("button-press-event", self._clicar_endereco_vazio)
        self._migalhas_box = Gtk.Box(spacing=2)
        self._migalhas_ev.add(_rolagem_horizontal(self._migalhas_box))
        self._endereco_stack.add_named(self._migalhas_ev, "migalhas")

        self._entry_endereco = Gtk.Entry()
        self._entry_endereco.set_has_frame(False)
        self._entry_endereco.connect("activate", self._endereco_confirmar)
        self._entry_endereco.connect("focus-out-event", lambda _w, _e: self._mostrar_migalhas())
        self._entry_endereco.connect("key-press-event", self._endereco_tecla)
        self._endereco_stack.add_named(self._entry_endereco, "texto")

        self._endereco_frame.pack_start(self._endereco_stack, True, True, 0)
        nav.pack_start(self._endereco_frame, True, True, 4)

        # Caixa de pesquisa
        self._entry_pesquisa = Gtk.SearchEntry()
        self._entry_pesquisa.set_size_request(220, -1)
        self._entry_pesquisa.set_placeholder_text("Pesquisar")
        self._entry_pesquisa.connect("activate", self._iniciar_pesquisa)
        self._entry_pesquisa.connect("search-changed", self._pesquisa_alterada)
        nav.pack_start(self._entry_pesquisa, False, False, 0)

        raiz.pack_start(nav, False, False, 0)
        raiz.pack_start(Gtk.Separator(), False, False, 0)

        # 2) Barra de comandos (alterna entre normal e Lixeira)
        self._cmd_stack = Gtk.Stack()
        self._cmd_stack.add_named(self._montar_comandos_normal(), "normal")
        self._cmd_stack.add_named(self._montar_comandos_lixeira(), "lixeira")
        raiz.pack_start(self._cmd_stack, False, False, 0)
        raiz.pack_start(Gtk.Separator(), False, False, 0)

        # Corpo: painel esquerdo + área principal
        corpo = Gtk.Box()
        raiz.pack_start(corpo, True, True, 0)

        self._lateral_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._lateral_box.set_size_request(210, -1)
        self._lateral_box.get_style_context().add_class("exp-lateral")
        self._lateral_lista = Gtk.ListBox()
        self._lateral_lista.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._lateral_lista.connect("row-activated", self._lateral_ativada)
        rol_lat = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        rol_lat.add(self._lateral_lista)
        self._lateral_box.pack_start(rol_lat, True, True, 0)
        corpo.pack_start(self._lateral_box, False, False, 0)
        corpo.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

        # Stack de telas da área principal
        self._conteudo_ev = Gtk.EventBox()
        self._conteudo_ev.get_style_context().add_class("exp-conteudo")
        self._conteudo_stack = Gtk.Stack()
        self._conteudo_ev.add(self._conteudo_stack)
        corpo.pack_start(self._conteudo_ev, True, True, 0)

        self._conteudo_stack.add_named(self._montar_tela_inicio(), "inicio")
        self._conteudo_stack.add_named(self._montar_tela_computador(), "computador")
        self._conteudo_stack.add_named(self._montar_tela_disco_c(), "disco_c")
        self._conteudo_stack.add_named(self._montar_tela_pasta(), "pasta")

        # Barra de status
        raiz.pack_start(Gtk.Separator(), False, False, 0)
        status_box = Gtk.Box(spacing=12)
        status_box.get_style_context().add_class("exp-status")
        self._lbl_status = Gtk.Label(label="", xalign=0)
        status_box.pack_start(self._lbl_status, True, True, 0)
        raiz.pack_start(status_box, False, False, 0)

        self._atualizar_botoes_comando()

    def _btn_icone(self, icone: str, dica: str, acao) -> Gtk.Button:
        b = Gtk.Button.new_from_icon_name(icone, Gtk.IconSize.BUTTON)
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.set_tooltip_text(dica)
        b.connect("clicked", lambda _b: acao())
        return b

    def _montar_comandos_normal(self) -> Gtk.Widget:
        bar = Gtk.Box(spacing=4)
        bar.get_style_context().add_class("exp-comandos")

        # Novo
        btn_novo = Gtk.MenuButton()
        btn_novo.set_relief(Gtk.ReliefStyle.NONE)
        bx_novo = Gtk.Box(spacing=4)
        bx_novo.pack_start(Gtk.Image.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU), False, False, 0)
        bx_novo.pack_start(Gtk.Label(label="Novo"), False, False, 0)
        btn_novo.add(bx_novo)
        menu_novo = Gtk.Menu()
        self._add_menu_item(menu_novo, "Pasta", self._criar_pasta, "Ctrl+Shift+N")
        self._add_menu_item(menu_novo, "Documento de texto", self._criar_texto)
        self._mi_novo_atalho = self._add_menu_item(menu_novo, "Atalho", self._criar_atalho)
        menu_novo.show_all()
        btn_novo.set_popup(menu_novo)
        self._btn_novo = btn_novo
        bar.pack_start(btn_novo, False, False, 0)
        bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4)

        # Ações rápidas (ícone + dica)
        self._btn_recortar = self._btn_icone("edit-cut-symbolic", "Recortar (Ctrl+X)", self._recortar)
        self._btn_copiar = self._btn_icone("edit-copy-symbolic", "Copiar (Ctrl+C)", self._copiar)
        self._btn_colar = self._btn_icone("edit-paste-symbolic", "Colar (Ctrl+V)", self._colar)
        self._btn_renomear = self._btn_icone("document-edit-symbolic", "Renomear (F2)", self._renomear_selecionado)
        self._btn_excluir = self._btn_icone("user-trash-symbolic", "Excluir (Del)", self._excluir_para_lixeira)
        for b in (self._btn_recortar, self._btn_copiar, self._btn_colar, self._btn_renomear, self._btn_excluir):
            bar.pack_start(b, False, False, 0)
        bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4)

        # Classificar
        btn_class = Gtk.MenuButton()
        btn_class.set_relief(Gtk.ReliefStyle.NONE)
        bx_c = Gtk.Box(spacing=4)
        bx_c.pack_start(Gtk.Image.new_from_icon_name("view-sort-ascending-symbolic", Gtk.IconSize.MENU), False, False, 0)
        bx_c.pack_start(Gtk.Label(label="Classificar"), False, False, 0)
        btn_class.add(bx_c)
        btn_class.set_popup(self._menu_classificar())
        bar.pack_start(btn_class, False, False, 0)

        # Exibir
        btn_exib = Gtk.MenuButton()
        btn_exib.set_relief(Gtk.ReliefStyle.NONE)
        bx_e = Gtk.Box(spacing=4)
        bx_e.pack_start(Gtk.Image.new_from_icon_name("view-grid-symbolic", Gtk.IconSize.MENU), False, False, 0)
        bx_e.pack_start(Gtk.Label(label="Exibir"), False, False, 0)
        btn_exib.add(bx_e)
        btn_exib.set_popup(self._menu_exibir())
        bar.pack_start(btn_exib, False, False, 0)

        # "..."
        btn_mais = Gtk.MenuButton()
        btn_mais.set_relief(Gtk.ReliefStyle.NONE)
        btn_mais.set_tooltip_text("Mais opções")
        btn_mais.add(Gtk.Label(label="•••"))
        menu_mais = Gtk.Menu()
        self._add_menu_item(menu_mais, "Selecionar tudo", self._selecionar_tudo, "Ctrl+A")
        self._add_menu_item(menu_mais, "Propriedades", self._abrir_propriedades, "Alt+Enter")
        self._add_menu_item(menu_mais, "Abrir no Terminal", self._abrir_terminal)
        menu_mais.show_all()
        btn_mais.set_popup(menu_mais)
        bar.pack_start(btn_mais, False, False, 0)

        return bar

    def _montar_comandos_lixeira(self) -> Gtk.Widget:
        bar = Gtk.Box(spacing=6)
        bar.get_style_context().add_class("exp-comandos")

        btn_esv = Gtk.Button(label="Esvaziar Lixeira")
        btn_esv.set_relief(Gtk.ReliefStyle.NONE)
        btn_esv.connect("clicked", lambda _b: self._esvaziar_lixeira())
        bar.pack_start(btn_esv, False, False, 0)

        btn_rest_todos = Gtk.Button(label="Restaurar todos")
        btn_rest_todos.set_relief(Gtk.ReliefStyle.NONE)
        btn_rest_todos.connect("clicked", lambda _b: self._restaurar_itens(self._itens_carregados))
        bar.pack_start(btn_rest_todos, False, False, 0)

        btn_rest_sel = Gtk.Button(label="Restaurar selecionados")
        btn_rest_sel.set_relief(Gtk.ReliefStyle.NONE)
        btn_rest_sel.connect("clicked", lambda _b: self._restaurar_itens(self._obter_selecionados()))
        bar.pack_start(btn_rest_sel, False, False, 0)

        bar.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 4)

        btn_exib = Gtk.MenuButton()
        btn_exib.set_relief(Gtk.ReliefStyle.NONE)
        btn_exib.add(Gtk.Label(label="Exibir"))
        btn_exib.set_popup(self._menu_exibir())
        bar.pack_start(btn_exib, False, False, 0)

        return bar

    def _menu_classificar(self) -> Gtk.Menu:
        m = Gtk.Menu()
        for label, col in (
            ("Nome", ORD_NOME),
            ("Data de modificação", ORD_DATA),
            ("Tipo", ORD_TIPO),
            ("Tamanho", ORD_TAMANHO),
        ):
            self._add_menu_item(m, label, lambda c=col: self._definir_ordenacao(c, self._crescente))
        m.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(m, "Crescente", lambda: self._definir_ordenacao(self._ordenar_por, True))
        self._add_menu_item(m, "Decrescente", lambda: self._definir_ordenacao(self._ordenar_por, False))
        m.show_all()
        return m

    def _menu_exibir(self) -> Gtk.Menu:
        m = Gtk.Menu()
        for label, modo in (
            ("Ícones extra grandes", MODO_EXTRA),
            ("Ícones grandes", MODO_GRANDES),
            ("Ícones médios", MODO_MEDIOS),
            ("Lista", MODO_LISTA),
            ("Detalhes", MODO_DETALHES),
        ):
            self._add_menu_item(m, label, lambda md=modo: self._definir_modo_exibicao(md))
        m.append(Gtk.SeparatorMenuItem())
        chk = Gtk.CheckMenuItem(label="Itens ocultos")
        chk.set_active(self._mostrar_ocultos)
        chk.connect("toggled", self._alternar_ocultos_menu)
        self._chk_ocultos_itens.append(chk)
        chk.connect("destroy", lambda c: self._chk_ocultos_itens.remove(c) if c in self._chk_ocultos_itens else None)
        m.append(chk)
        m.show_all()
        return m

    def _add_menu_item(self, menu: Gtk.Menu, label: str, acao, atalho: str | None = None):
        txt = f"{label}" + (f"   ({atalho})" if atalho else "")
        it = Gtk.MenuItem(label=txt)
        it.connect("activate", lambda _i: acao())
        menu.append(it)
        return it

    # --- Tela Início ---
    def _montar_tela_inicio(self) -> Gtk.Widget:
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        cont = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=16)
        cont.get_style_context().add_class("exp-conteudo")

        lb_fix = Gtk.Label(label="Pastas fixadas", xalign=0)
        lb_fix.get_style_context().add_class("exp-secao")
        cont.pack_start(lb_fix, False, False, 0)

        self._fb_inicio_pastas = self._criar_grade()
        cont.pack_start(self._fb_inicio_pastas, False, False, 0)

        lb_rec = Gtk.Label(label="Recentes", xalign=0)
        lb_rec.get_style_context().add_class("exp-secao")
        lb_rec.set_margin_top(14)
        cont.pack_start(lb_rec, False, False, 0)

        self._recentes_list = Gtk.ListBox()
        self._recentes_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._recentes_list.connect("row-activated", self._recente_ativado)
        cont.pack_start(self._recentes_list, False, False, 0)

        rol.add(cont)
        return rol

    def _popular_inicio(self):
        for c in self._fb_inicio_pastas.get_children():
            c.destroy()
        for nome, icone, cam in _pastas_padrao():
            uri = Gio.File.new_for_path(cam).get_uri()
            self._fb_inicio_pastas.add(
                self._criar_cartao(icone, nome, lambda u=uri: self.navegar(u))
            )
        self._fb_inicio_pastas.show_all()

        for c in self._recentes_list.get_children():
            c.destroy()
        itens = self._recent_mgr.get_items()
        itens.sort(key=lambda r: r.get_visited(), reverse=True)
        count = 0
        for r in itens:
            uri = r.get_uri()
            if not uri.startswith("file://"):
                continue
            gf = Gio.File.new_for_uri(uri)
            path = gf.get_path()
            if not path or not os.path.isfile(path):
                continue
            row = Gtk.ListBoxRow()
            row.uri = uri
            box = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4, margin_start=6, margin_end=6)
            gicon = r.get_gicon()
            img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.MENU) if gicon else (
                Gtk.Image.new_from_icon_name("text-x-generic", Gtk.IconSize.MENU)
            )
            box.pack_start(img, False, False, 0)
            lb_nome = Gtk.Label(label=r.get_display_name(), xalign=0, ellipsize=Pango.EllipsizeMode.END)
            box.pack_start(lb_nome, True, True, 0)
            lb_loc = Gtk.Label(label=os.path.dirname(path).replace(os.path.expanduser("~") + "/", ""), xalign=1, ellipsize=Pango.EllipsizeMode.MIDDLE)
            lb_loc.get_style_context().add_class("exp-info")
            box.pack_start(lb_loc, False, False, 0)
            row.add(box)
            self._recentes_list.add(row)
            count += 1
            if count >= 25:
                break
        if count == 0:
            lb = Gtk.Label(label="Nenhum arquivo recente.", xalign=0, margin=8)
            lb.get_style_context().add_class("exp-info")
            self._recentes_list.add(lb)
        self._recentes_list.show_all()

    def _recente_ativado(self, _lb, row):
        uri = getattr(row, "uri", None)
        if not uri:
            return
        gf = Gio.File.new_for_uri(uri)
        path = gf.get_path()
        if path and os.path.isdir(path):
            self.navegar(uri)
        else:
            self._abrir_arquivo_seguro(gf)

    # --- Tela Este Computador ---
    def _montar_tela_computador(self) -> Gtk.Widget:
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        cont = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=16)
        cont.get_style_context().add_class("exp-conteudo")

        pastas = _pastas_padrao()
        self._titulo_ec_pastas = Gtk.Label(label=f"Pastas ({len(pastas)})", xalign=0)
        self._titulo_ec_pastas.get_style_context().add_class("exp-secao")
        cont.pack_start(self._titulo_ec_pastas, False, False, 0)

        self._fb_ec_pastas = self._criar_grade()
        for nome, icone, cam in pastas:
            uri = Gio.File.new_for_path(cam).get_uri()
            self._fb_ec_pastas.add(self._criar_cartao(icone, nome, lambda u=uri: self.navegar(u)))
        cont.pack_start(self._fb_ec_pastas, False, False, 0)

        self._titulo_ec_discos = Gtk.Label(label="Dispositivos e unidades", xalign=0)
        self._titulo_ec_discos.get_style_context().add_class("exp-secao")
        self._titulo_ec_discos.set_margin_top(14)
        cont.pack_start(self._titulo_ec_discos, False, False, 0)

        self._fb_ec_discos = self._criar_grade()
        cont.pack_start(self._fb_ec_discos, False, False, 0)

        rol.add(cont)
        return rol

    # --- Tela Disco Local (C:) ---
    def _montar_tela_disco_c(self) -> Gtk.Widget:
        rol = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        cont = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=16)
        cont.get_style_context().add_class("exp-conteudo")
        fb = self._criar_grade()
        prog = os.path.expanduser("~/.local/bin/win11-programs-features")
        fb.add(self._criar_cartao(
            "folder",
            "Arquivos de Programas",
            lambda: self._executar_externo([prog]),
            "Programas instalados",
        ))
        usuarios = os.path.dirname(os.path.expanduser("~"))
        fb.add(self._criar_cartao(
            "folder",
            "Usuários",
            lambda: self.navegar(Gio.File.new_for_path(usuarios).get_uri()),
            "Pastas de cada pessoa",
        ))
        fb.add(self._criar_cartao(
            "folder",
            "Windows",
            lambda: self.navegar(Gio.File.new_for_path("/").get_uri()),
            "Arquivos do sistema",
        ))
        cont.pack_start(fb, False, False, 0)
        rol.add(cont)
        return rol

    def _criar_grade(self) -> Gtk.FlowBox:
        fb = Gtk.FlowBox(
            homogeneous=True,
            min_children_per_line=3,
            max_children_per_line=4,
            column_spacing=8,
            row_spacing=4,
            activate_on_single_click=False,
        )
        fb.set_selection_mode(Gtk.SelectionMode.SINGLE)
        fb.connect("child-activated", lambda _f, c: c.acao())
        fb.connect("button-press-event", self._botao_direito_disco)
        return fb

    def _criar_cartao(self, icone: str, nome: str, acao, info: str | None = None,
                      fracao: float | None = None, ejetar=None, disco_info: dict | None = None):
        filho = Gtk.FlowBoxChild()
        filho.acao = acao
        filho.ejetar = ejetar
        filho.disco_info = disco_info
        cx = Gtk.Box(spacing=10)
        img = Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.DIALOG)
        img.set_pixel_size(48)
        cx.pack_start(img, False, False, 0)
        tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
        tx.pack_start(Gtk.Label(label=nome, xalign=0, ellipsize=Pango.EllipsizeMode.END), False, False, 0)
        if fracao is not None:
            barra = Gtk.ProgressBar(fraction=fracao)
            if fracao >= 0.9:
                barra.get_style_context().add_class("cheio")
            tx.pack_start(barra, False, False, 0)
        if info:
            lb = Gtk.Label(label=info, xalign=0, ellipsize=Pango.EllipsizeMode.END)
            lb.get_style_context().add_class("exp-info")
            tx.pack_start(lb, False, False, 0)
        cx.pack_start(tx, True, True, 0)
        filho.add(cx)
        return filho

    # --- Tela de Pastas / Lixeira / Rede / Pesquisa ---
    def _montar_tela_pasta(self) -> Gtk.Widget:
        self._store = Gtk.ListStore(
            str,               # COL_NOME
            str,               # COL_DATA_TXT
            str,               # COL_TIPO
            str,               # COL_TAMANHO_TXT
            GdkPixbuf.Pixbuf,  # COL_PIXBUF
            object,            # COL_GICON
            str,               # COL_URI
            object,            # COL_ITEM
            bool,              # COL_SENSITIVE
        )
        self._store.set_sort_func(COL_NOME, self._cmp_itens, ORD_NOME)
        self._store.set_sort_func(COL_DATA_TXT, self._cmp_itens, ORD_DATA)
        self._store.set_sort_func(COL_TIPO, self._cmp_itens, ORD_TIPO)
        self._store.set_sort_func(COL_TAMANHO_TXT, self._cmp_itens, ORD_TAMANHO)
        self._store.set_sort_column_id(COL_NOME, Gtk.SortType.ASCENDING)
        self._store.connect("sort-column-changed", self._ao_ordenacao_alterada)

        # TreeView (Detalhes)
        self._tree = Gtk.TreeView(model=self._store)
        self._tree.set_headers_clickable(True)
        self._tree.set_rubber_banding(True)
        self._tree.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self._tree.get_selection().connect("changed", lambda _s: self._atualizar_status_e_botoes())
        self._tree.connect("row-activated", self._tree_ativada)

        # Coluna Nome (ícone + texto)
        col_nome = Gtk.TreeViewColumn("Nome")
        col_nome.set_resizable(True)
        col_nome.set_expand(True)
        col_nome.set_sort_column_id(COL_NOME)
        r_pix = Gtk.CellRendererPixbuf()
        r_pix.set_fixed_size(28, 24)  # nao herda a largura do modo de icones grandes
        col_nome.pack_start(r_pix, False)
        col_nome.add_attribute(r_pix, "pixbuf", COL_PIXBUF)
        col_nome.add_attribute(r_pix, "sensitive", COL_SENSITIVE)
        r_txt = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        col_nome.pack_start(r_txt, True)
        col_nome.add_attribute(r_txt, "text", COL_NOME)
        col_nome.add_attribute(r_txt, "sensitive", COL_SENSITIVE)
        self._tree.append_column(col_nome)

        # Coluna Data de modificação
        r_data = Gtk.CellRendererText()
        col_data = Gtk.TreeViewColumn("Data de modificação", r_data, text=COL_DATA_TXT, sensitive=COL_SENSITIVE)
        col_data.set_resizable(True)
        col_data.set_min_width(150)
        col_data.set_sort_column_id(COL_DATA_TXT)
        self._tree.append_column(col_data)

        # Coluna Tipo
        r_tipo = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        col_tipo = Gtk.TreeViewColumn("Tipo", r_tipo, text=COL_TIPO, sensitive=COL_SENSITIVE)
        col_tipo.set_resizable(True)
        col_tipo.set_min_width(210)
        col_tipo.set_sort_column_id(COL_TIPO)
        self._tree.append_column(col_tipo)

        # Coluna Tamanho
        r_tam = Gtk.CellRendererText(xalign=1.0)
        col_tam = Gtk.TreeViewColumn("Tamanho", r_tam, text=COL_TAMANHO_TXT, sensitive=COL_SENSITIVE)
        col_tam.set_resizable(True)
        col_tam.set_min_width(95)
        col_tam.set_alignment(1.0)
        col_tam.set_sort_column_id(COL_TAMANHO_TXT)
        self._tree.append_column(col_tam)

        self._rol_tree = Gtk.ScrolledWindow()
        self._rol_tree.add(self._tree)

        # IconView (Ícones extra grandes, grandes, médios, Lista)
        self._icon_view = Gtk.IconView(model=self._store)
        self._icon_view.set_selection_mode(Gtk.SelectionMode.MULTIPLE)
        self._icon_view.set_pixbuf_column(COL_PIXBUF)
        self._icon_view.set_text_column(COL_NOME)
        for renderer in self._icon_view.get_cells():
            self._icon_view.add_attribute(renderer, "sensitive", COL_SENSITIVE)
        self._icon_view.connect("selection-changed", lambda _iv: self._atualizar_status_e_botoes())
        self._icon_view.connect("item-activated", self._icon_ativado)

        self._rol_icon = Gtk.ScrolledWindow()
        self._rol_icon.add(self._icon_view)

        for sw in (self._rol_tree, self._rol_icon):
            vadj = sw.get_vadjustment()
            vadj.connect("value-changed", lambda _a: self._agendar_miniaturas_visiveis())
            vadj.connect("changed", lambda _a: self._agendar_miniaturas_visiveis())

        # Drag & drop nas duas views (button-press conectado após drag_source_set)
        for w, btn_press in (
            (self._tree, self._tree_botao_direito),
            (self._icon_view, self._icon_botao_direito),
        ):
            w.drag_source_set(
                Gdk.ModifierType.BUTTON1_MASK,
                [TARGET_URI_LIST],
                Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
            )
            w.drag_dest_set(
                Gtk.DestDefaults.ALL,
                [TARGET_URI_LIST],
                Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
            )
            w.connect("drag-begin", self._dnd_begin)
            w.connect("drag-end", self._dnd_end)
            w.connect("drag-data-get", self._dnd_get)
            w.connect("drag-data-received", self._dnd_received)
            w.connect("button-press-event", btn_press)
            w.connect("button-release-event", self._view_button_release)

        # Mensagem de pasta vazia / sem permissão
        self._lbl_vazio = Gtk.Label(label="Esta pasta está vazia.", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self._lbl_vazio.get_style_context().add_class("exp-vazio")

        self._pasta_stack = Gtk.Stack()
        self._pasta_stack.add_named(self._rol_tree, "detalhes")
        self._pasta_stack.add_named(self._rol_icon, "icones")
        self._pasta_stack.add_named(self._lbl_vazio, "vazio")
        return self._pasta_stack

    def _cmp_itens(self, model, iter_a, iter_b, col_tipo):
        it_a = model.get_value(iter_a, COL_ITEM)
        it_b = model.get_value(iter_b, COL_ITEM)
        if it_a is None or it_b is None:
            return 0

        # Descobre ordem atual para manter pastas sempre primeiro
        _, order = model.get_sort_column_id()
        fator = -1 if order == Gtk.SortType.DESCENDING else 1

        if it_a.pasta != it_b.pasta:
            return (-1 if it_a.pasta else 1) * fator

        if col_tipo == ORD_DATA:
            cmp = (it_a.modificado > it_b.modificado) - (it_a.modificado < it_b.modificado)
            if cmp != 0:
                return cmp
        elif col_tipo == ORD_TIPO:
            ta = (it_a.tipo_txt or "").casefold()
            tb = (it_b.tipo_txt or "").casefold()
            if ta != tb:
                return -1 if ta < tb else 1
        elif col_tipo == ORD_TAMANHO:
            if not it_a.pasta and not it_b.pasta:
                sa, sb = it_a.tamanho, it_b.tamanho
                if sa != sb:
                    return -1 if sa < sb else 1

        na = self._chave(it_a.nome)
        nb = self._chave(it_b.nome)
        return -1 if na < nb else (1 if na > nb else 0)

    def _chave(self, nome: str) -> tuple:
        ch = self._chaves_nome.get(nome)
        if ch is None:
            ch = self._chaves_nome[nome] = _chave_nome(nome)
        return ch

    # --- Painel esquerdo e discos ---
    def _coletar_discos(self) -> list[dict]:
        discos = [{
            "nome": "Disco Local (C:)",
            "icone": "drive-harddisk-root",
            "uri": URI_DISCO_C,
            "caminho": "/",
            "espaco": _espaco("/"),
            "ejetar": None,
            "volume": None,
            "tipo": "Disco Local",
        }]
        letras = iter("DEFGHIJKLMNOPQRSTUVWXYZ")
        for v in self._monitor_vol.get_volumes():
            dev = v.get_identifier("unix-device")
            rotulo = v.get_identifier("label")
            m = v.get_mount()
            eh_disco = bool(dev and dev.startswith("/dev/") and not dev.startswith("/dev/bus/"))
            d = v.get_drive()
            removivel = bool(d and (d.is_removable() or d.can_eject()))
            optico = bool(eh_disco and os.path.basename(dev).startswith("sr"))
            nome = rotulo or (v.get_name() if not eh_disco else "Unidade USB" if removivel else "Disco Local")
            if eh_disco:
                nome = f"{nome} ({next(letras, '?')}:)"
            icone = (
                "drive-optical" if optico else
                "drive-removable-media" if eh_disco and removivel else
                "drive-harddisk" if eh_disco else "phone"
            )
            ejetar = (lambda v=v, m=m: self._ejetar_volume(v, m)) if removivel or (m and m.can_unmount()) else None
            cam = m.get_root().get_path() if m else None
            uri = m.get_root().get_uri() if m else None
            discos.append({
                "nome": nome,
                "icone": icone,
                "uri": uri,
                "caminho": cam,
                "espaco": _espaco(cam) if cam else None,
                "ejetar": ejetar,
                "volume": v,
                "tamanho_dev": _tamanho_dispositivo(dev) if eh_disco else 0,
                "tipo": "Unidade óptica" if optico else ("Unidade removível" if removivel else "Disco Local"),
            })
        return discos

    def _atualizar_lateral(self):
        for c in self._lateral_lista.get_children():
            c.destroy()
        self._lateral_destinos: dict[int, dict] = {}
        discos = self._coletar_discos()

        def add_item(nome: str, icone: str, uri: str | None, disco: dict | None = None, indent: bool = False):
            row = Gtk.ListBoxRow()
            if indent:
                row.get_style_context().add_class("exp-disco")
            bx = Gtk.Box(spacing=8)
            bx.pack_start(Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.MENU), False, False, 0)
            bx.pack_start(Gtk.Label(label=nome, xalign=0, ellipsize=Pango.EllipsizeMode.END), True, True, 0)
            row.add(bx)

            # Permitir soltar arquivos no painel esquerdo
            if uri and uri not in (URI_INICIO, URI_COMPUTADOR, URI_DISCO_C, URI_REDE):
                row.drag_dest_set(
                    Gtk.DestDefaults.ALL,
                    [TARGET_URI_LIST],
                    Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
                )
                row.connect("drag-data-received", self._dnd_lateral_received, uri)

            row.connect("button-press-event", self._lateral_botao_direito, disco)
            self._lateral_lista.add(row)
            idx = row.get_index()
            self._lateral_destinos[idx] = {"uri": uri, "disco": disco}

        add_item(_t("Início"), "go-home-symbolic", URI_INICIO)
        for nome, icone, cam in _pastas_padrao():
            add_item(nome, f"{icone}-symbolic", Gio.File.new_for_path(cam).get_uri())

        add_item(_t("Este Computador"), "computer-symbolic", URI_COMPUTADOR)
        for d in discos:
            add_item(d["nome"], d["icone"], d["uri"], disco=d, indent=True)

        add_item(_t("Rede"), "network-workgroup-symbolic", URI_REDE)
        add_item(_t("Lixeira"), "user-trash-symbolic", URI_LIXEIRA)

        self._lateral_lista.show_all()
        self._sincronizar_lateral_selecao()
        self._popular_discos_ec(discos)

    def _popular_discos_ec(self, discos: list[dict]):
        for c in self._fb_ec_discos.get_children():
            c.destroy()
        for d in discos:
            if d["uri"] and d["espaco"]:
                total, livre = d["espaco"]
                info = f"{arquivos.tamanho_txt(livre)} livres de {arquivos.tamanho_txt(total)}"
                frac = 1 - livre / total
                acao = lambda u=d["uri"]: self.navegar(u)
            elif d["uri"]:
                info = None
                frac = None
                acao = lambda u=d["uri"]: self.navegar(u)
            else:
                tam = d.get("tamanho_dev", 0)
                info = f"{arquivos.tamanho_txt(tam)} no total" if tam else "Clique duas vezes"
                frac = None
                v = d["volume"]
                acao = lambda vol=v: self._montar_volume(vol)
            self._fb_ec_discos.add(
                self._criar_cartao(d["icone"], d["nome"], acao, info, frac, d["ejetar"], disco_info=d)
            )
        self._titulo_ec_discos.set_text(f"Dispositivos e unidades ({len(discos)})")
        self._fb_ec_discos.show_all()

    def _sincronizar_lateral_selecao(self):
        if not self._aba_atual:
            return
        alvo = self._aba_atual.uri
        self._lateral_lista.unselect_all()
        for idx, info in self._lateral_destinos.items():
            if info["uri"] == alvo:
                row = self._lateral_lista.get_row_at_index(idx)
                if row:
                    self._lateral_lista.select_row(row)
                return

    def _lateral_ativada(self, _lista, row):
        info = self._lateral_destinos.get(row.get_index())
        if not info:
            return
        if info["uri"]:
            self.navegar(info["uri"])
        elif info["disco"] and info["disco"].get("volume"):
            self._montar_volume(info["disco"]["volume"])

    def _lateral_botao_direito(self, _row, ev, disco):
        if ev.button != 3 or not disco:
            return False
        m = Gtk.Menu()
        if disco["uri"]:
            self._add_menu_item(m, "Abrir", lambda: self.navegar(disco["uri"]))
        elif disco.get("volume"):
            self._add_menu_item(m, "Abrir", lambda: self._montar_volume(disco["volume"]))
        if disco.get("ejetar"):
            self._add_menu_item(m, "Ejetar", disco["ejetar"])
        self._add_menu_item(m, "Propriedades", lambda: JanelaPropriedades(self, [], disco_info=disco))
        m.show_all()
        m.popup_at_pointer(ev)
        return True

    def _volumes_mudaram(self, *_a):
        if not self._vol_agendado:
            self._vol_agendado = GLib.timeout_add(300, self._exec_volumes_mudaram)

    def _exec_volumes_mudaram(self):
        self._vol_agendado = 0
        self._atualizar_lateral()
        return False

    def _montar_volume(self, volume: Gio.Volume):
        def pronto(v, res):
            try:
                v.mount_finish(res)
            except GLib.Error as e:
                tit, msg = _erro_pt(e)
                if tit:
                    self._erro(tit, msg)
                return
            m = v.get_mount()
            if m:
                self.navegar(m.get_root().get_uri())
        volume.mount(Gio.MountMountFlags.NONE, Gtk.MountOperation(parent=self), None, pronto)

    def _ejetar_volume(self, volume: Gio.Volume, mount: Gio.Mount | None):
        op = Gtk.MountOperation(parent=self)
        raiz = mount.get_root().get_uri() if mount else None

        def pronto(alvo, res, fim):
            try:
                getattr(alvo, fim)(res)
                if raiz and self._aba_atual and self._aba_atual.uri.startswith(raiz):
                    self.navegar(URI_COMPUTADOR)
                self._lbl_status.set_text("Já é seguro remover o dispositivo.")
            except GLib.Error as e:
                tit, msg = _erro_pt(e)
                if tit:
                    self._erro(tit, msg)

        if volume.can_eject():
            volume.eject_with_operation(Gio.MountUnmountFlags.NONE, op, None, pronto, "eject_with_operation_finish")
        elif mount:
            mount.unmount_with_operation(Gio.MountUnmountFlags.NONE, op, None, pronto, "unmount_with_operation_finish")

    # --- Gerenciamento de Abas ---
    def _nova_aba(self, uri: str = URI_COMPUTADOR, selecionar_uri: str | None = None):
        aba = Aba(uri)
        aba.selecionar_apos_carregar = selecionar_uri

        bx = Gtk.Box(spacing=4)
        bx.get_style_context().add_class("exp-tab")
        btn_sel = Gtk.Button()
        btn_sel.set_relief(Gtk.ReliefStyle.NONE)
        lbl = Gtk.Label(label=_nome_uri(aba.uri), ellipsize=Pango.EllipsizeMode.END)
        lbl.set_max_width_chars(18)
        btn_sel.add(lbl)
        btn_sel.connect("clicked", lambda _b, a=aba: self._ativar_aba(a))

        btn_fechar = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        btn_fechar.set_relief(Gtk.ReliefStyle.NONE)
        btn_fechar.set_tooltip_text("Fechar aba (Ctrl+W)")
        btn_fechar.connect("clicked", lambda _b, a=aba: self._fechar_aba(a))

        bx.pack_start(btn_sel, False, False, 0)
        bx.pack_start(btn_fechar, False, False, 0)
        bx.show_all()

        aba.lbl_titulo = lbl
        aba.box_tab = bx
        aba.btn_fechar = btn_fechar
        self._abas.append(aba)
        self._tabs_box.pack_start(bx, False, False, 0)
        self._ativar_aba(aba)

    def _ativar_aba(self, aba: Aba):
        if self._aba_atual:
            self._aba_atual.box_tab.get_style_context().remove_class("ativa")
        self._aba_atual = aba
        aba.box_tab.get_style_context().add_class("ativa")
        self._carregar_aba(aba)

    def _fechar_aba(self, aba: Aba | None = None):
        aba = aba or self._aba_atual
        if not aba:
            return
        if len(self._abas) == 1:
            self._solicitar_fechar()
            return
        idx = self._abas.index(aba)
        self._abas.remove(aba)
        self._tabs_box.remove(aba.box_tab)
        if aba is self._aba_atual:
            self._ativar_aba(self._abas[max(0, idx - 1)])

    # --- Navegação e Endereço ---
    def navegar(self, uri: str, gravar_historico: bool = True, selecionar_uri: str | None = None):
        if not self._aba_atual:
            return
        uri = _normalizar_uri(uri)
        aba = self._aba_atual
        aba.em_pesquisa = False
        aba.texto_pesquisa = ""
        aba.selecionar_apos_carregar = selecionar_uri
        if gravar_historico and uri != aba.uri:
            aba.historico = aba.historico[: aba.indice_hist + 1]
            aba.historico.append(uri)
            aba.indice_hist = len(aba.historico) - 1
        aba.uri = uri
        self._carregar_aba(aba)

    def _voltar(self):
        aba = self._aba_atual
        if not aba:
            return
        if aba.em_pesquisa:
            aba.em_pesquisa = False
            self._entry_pesquisa.set_text("")
            self._carregar_aba(aba)
            return
        if aba.indice_hist > 0:
            aba.indice_hist -= 1
            aba.uri = aba.historico[aba.indice_hist]
            self._carregar_aba(aba)

    def _avancar(self):
        aba = self._aba_atual
        if aba and aba.indice_hist + 1 < len(aba.historico):
            aba.indice_hist += 1
            aba.uri = aba.historico[aba.indice_hist]
            aba.em_pesquisa = False
            self._carregar_aba(aba)

    def _acima(self):
        aba = self._aba_atual
        if not aba:
            return
        if aba.em_pesquisa:
            self._voltar()
            return
        if aba.uri == URI_DISCO_C:
            self.navegar(URI_COMPUTADOR)
            return
        if aba.uri in (URI_INICIO, URI_COMPUTADOR, URI_LIXEIRA, URI_REDE):
            return
        gf = Gio.File.new_for_uri(aba.uri)
        pai = gf.get_parent()
        if pai:
            self.navegar(pai.get_uri())
        else:
            self.navegar(URI_COMPUTADOR)

    def _recarregar(self, preservar: bool = False):
        if not self._aba_atual:
            return
        if (
            preservar
            and self._cancel_lista is None  # recarga em andamento: mantem a selecao ja guardada
            and self._aba_atual.uri not in (URI_INICIO, URI_COMPUTADOR, URI_DISCO_C)
        ):
            self._aba_atual.selecao_salva = {it.gfile.get_uri() for it in self._obter_selecionados()}
            self._aba_atual.rolagem_salva = self._obter_rolagem()
        self._carregar_aba(self._aba_atual)

    def _atualizar_migalhas(self, aba: Aba):
        for c in self._migalhas_box.get_children():
            c.destroy()

        partes: list[tuple[str, str]] = []
        if aba.em_pesquisa:
            partes.append((_nome_uri(aba.uri_pesquisa_base), aba.uri_pesquisa_base))
            partes.append((f'Pesquisa: "{aba.texto_pesquisa}"', aba.uri))
        elif aba.uri == URI_INICIO:
            partes.append(("Início", URI_INICIO))
        elif aba.uri == URI_COMPUTADOR:
            partes.append(("Este Computador", URI_COMPUTADOR))
        elif aba.uri == URI_DISCO_C:
            partes.append(("Este Computador", URI_COMPUTADOR))
            partes.append(("Disco Local (C:)", URI_DISCO_C))
        elif aba.uri == URI_LIXEIRA:
            partes.append(("Lixeira", URI_LIXEIRA))
        elif aba.uri == URI_REDE:
            partes.append(("Rede", URI_REDE))
        else:
            gf = Gio.File.new_for_uri(aba.uri)
            cadeia = []
            cur = gf
            while cur is not None:
                cadeia.append(cur)
                cur = cur.get_parent()
            cadeia.reverse()
            # Dentro da pasta pessoal, como no Windows: Este Computador > Documentos > ...
            casa = os.path.expanduser("~")
            atual = gf.get_path() or ""
            if atual == casa or atual.startswith(casa + "/"):
                partes.append(("Este Computador", URI_COMPUTADOR))
                cadeia = [n for n in cadeia if (n.get_path() or "").startswith(casa + "/")] or [gf]
            for node in cadeia:
                path = node.get_path()
                nome = "Windows (C:)" if path == "/" else "Usuários" if path == "/home" else (
                    os.path.basename(path.rstrip("/")) if path else unquote(node.get_basename() or node.get_uri())
                )
                partes.append((nome, node.get_uri()))

        for idx, (nome, target_uri) in enumerate(partes):
            if idx > 0:
                sep = Gtk.Label(label="›")
                sep.get_style_context().add_class("exp-info")
                self._migalhas_box.pack_start(sep, False, False, 1)
            btn = Gtk.Button(label=nome)
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("exp-migalha")
            btn.connect("clicked", lambda _b, u=target_uri: self.navegar(u))
            self._migalhas_box.pack_start(btn, False, False, 0)

        self._migalhas_box.show_all()
        self._mostrar_migalhas()

    def _mostrar_migalhas(self):
        self._endereco_stack.set_visible_child_name("migalhas")

    def _focar_endereco(self):
        if not self._aba_atual:
            return
        uri = self._aba_atual.uri
        if uri.startswith("file://"):
            txt = Gio.File.new_for_uri(uri).get_path() or uri
        else:
            txt = uri
        self._entry_endereco.set_text(txt)
        self._endereco_stack.set_visible_child_name("texto")
        self._entry_endereco.grab_focus()
        self._entry_endereco.select_region(0, -1)

    def _clicar_endereco_vazio(self, _w, ev):
        if ev.button == 1:
            self._focar_endereco()
            return True
        return False

    def _endereco_confirmar(self, entry: Gtk.Entry):
        txt = entry.get_text().strip()
        self._mostrar_migalhas()
        if txt:
            self.navegar(txt)

    def _endereco_tecla(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self._mostrar_migalhas()
            return True
        return False

    # --- Carregamento de conteúdo ---
    def _cancelar_listagem(self):
        self.apos_listar = None
        if self._cancel_lista is not None:
            self._cancel_lista.cancel()
            self._cancel_lista = None
        if self._pasta_monitor is not None:
            self._pasta_monitor.cancel()
            self._pasta_monitor = None
        if self._monitor_agendado:
            GLib.source_remove(self._monitor_agendado)
            self._monitor_agendado = 0
        if self._thumbs_agendado:
            GLib.source_remove(self._thumbs_agendado)
            self._thumbs_agendado = 0
        self._thumbs.limpar_pendentes()
        self._thumbs_pedidos.clear()

    def _carregar_aba(self, aba: Aba):
        self._cancelar_listagem()
        self._geracao += 1
        gen = self._geracao

        titulo = f'Pesquisa: "{aba.texto_pesquisa}"' if aba.em_pesquisa else _nome_uri(aba.uri)
        self.set_title(titulo)
        if aba.lbl_titulo:
            aba.lbl_titulo.set_text(titulo)

        self._btn_voltar.set_sensitive(aba.indice_hist > 0 or aba.em_pesquisa)
        self._btn_avancar.set_sensitive(aba.indice_hist + 1 < len(aba.historico))
        self._btn_acima.set_sensitive(aba.uri not in (URI_INICIO, URI_COMPUTADOR, URI_LIXEIRA, URI_REDE) or aba.em_pesquisa)
        texto_caixa = aba.texto_pesquisa if aba.em_pesquisa else ""
        if self._entry_pesquisa.get_text().strip() != texto_caixa:
            self._entry_pesquisa.set_text(texto_caixa)
        self._entry_pesquisa.set_placeholder_text(f"Pesquisar em {_nome_uri(aba.uri)}")

        self._atualizar_migalhas(aba)
        self._sincronizar_lateral_selecao()

        # Barra de comandos
        self._cmd_stack.set_visible_child_name("lixeira" if aba.uri == URI_LIXEIRA and not aba.em_pesquisa else "normal")

        if aba.uri == URI_INICIO and not aba.em_pesquisa:
            self._conteudo_stack.set_visible_child_name("inicio")
            self._popular_inicio()
            self._lbl_status.set_text("Início")
            self._atualizar_botoes_comando()
            return

        if aba.uri == URI_COMPUTADOR and not aba.em_pesquisa:
            self._conteudo_stack.set_visible_child_name("computador")
            self._atualizar_lateral()
            self._lbl_status.set_text("Este Computador")
            self._atualizar_botoes_comando()
            return

        if aba.uri == URI_DISCO_C and not aba.em_pesquisa:
            self._conteudo_stack.set_visible_child_name("disco_c")
            self._lbl_status.set_text("Disco Local (C:)")
            self._atualizar_botoes_comando()
            return

        # Pasta / Lixeira / Rede / Pesquisa
        self._conteudo_stack.set_visible_child_name("pasta")
        self._aplicar_config_pasta(aba.uri)
        self._store.clear()
        self._refs_uri.clear()
        self._chaves_nome.clear()
        self._itens_carregados = []
        self._pasta_sem_permissao = False
        self._erro_listagem = None
        # Desliga ordenação durante o preenchimento; religa em _ao_fim_listagem
        self._ordenacao_pausada = True
        self._store.set_sort_column_id(
            Gtk.TREE_SORTABLE_UNSORTED_SORT_COLUMN_ID,
            Gtk.SortType.ASCENDING,
        )
        self._ordenacao_pausada = False
        self._atualizar_status_e_botoes()

        self._cancel_lista = Gio.Cancellable()
        cancel = self._cancel_lista

        if aba.em_pesquisa:
            gf = Gio.File.new_for_uri(aba.uri_pesquisa_base)
            arquivos.pesquisar(
                gf,
                aba.texto_pesquisa,
                cancel,
                lambda lote, g=gen: self._ao_lote(lote, g),
                lambda erro, g=gen: self._ao_fim_listagem(erro, g),
            )
        else:
            gf = Gio.File.new_for_uri(aba.uri)

            def listar():
                self._iniciar_monitor_pasta(gf, gen)
                arquivos.listar(
                    gf,
                    cancel,
                    lambda lote, g=gen: self._ao_lote(lote, g),
                    lambda erro, g=gen: self._ao_fim_listagem(erro, g),
                )

            def montado(f, res):
                if gen != self._geracao:
                    return
                try:
                    f.mount_enclosing_volume_finish(res)
                except GLib.Error as e:
                    if not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ALREADY_MOUNTED):
                        self._ao_fim_listagem(_erro_pt(e)[1] or "Não foi possível conectar.", gen)
                        return
                listar()

            if gf.get_uri_scheme() in ("smb", "sftp", "ftp", "ftps", "dav", "davs", "nfs", "afp"):
                gf.mount_enclosing_volume(
                    Gio.MountMountFlags.NONE, Gtk.MountOperation(parent=self), cancel, montado
                )
            else:
                listar()

    def _iniciar_monitor_pasta(self, gf: Gio.File, gen: int):
        try:
            mon = gf.monitor_directory(Gio.FileMonitorFlags.NONE, None)
            mon.connect("changed", self._pasta_mudou, gen)
            self._pasta_monitor = mon
        except GLib.Error:
            self._pasta_monitor = None

    def _pasta_mudou(self, _mon, f, _other, ev, gen: int):
        if gen != self._geracao:
            return
        if ev in (Gio.FileMonitorEvent.CHANGED, Gio.FileMonitorEvent.ATTRIBUTE_CHANGED):
            return  # gravacao em curso; CHANGES_DONE_HINT avisa quando termina
        if f is not None and (f.get_basename() or "").startswith(".~copiando-"):
            return
        if not self._monitor_agendado:
            self._monitor_agendado = GLib.timeout_add(300, self._exec_monitor_recarregar, gen)

    def _exec_monitor_recarregar(self, gen: int):
        if self._tarefas_ativas or self._arrastando:
            return True  # tenta de novo quando a copia/arraste terminar
        self._monitor_agendado = 0
        if gen == self._geracao and self._aba_atual and not self._aba_atual.em_pesquisa:
            self._recarregar(preservar=True)
        return False

    def _ao_lote(self, lote: list, gen: int):
        if gen != self._geracao:
            return False
        size = TAM_ICONE[self._modo_atual]
        selecionar = self._aba_atual.selecionar_apos_carregar if self._aba_atual else None
        salva = self._aba_atual.selecao_salva if self._aba_atual else set()

        na_lixeira = bool(self._aba_atual and self._aba_atual.uri == URI_LIXEIRA)
        for it in lote:
            if it.oculto and not self._mostrar_ocultos and not na_lixeira:
                continue
            nome_exib = it.nome
            if it.nome.endswith(".desktop") and not it.pasta:
                nome_exib = it.nome[:-8]  # como o Windows esconde o .lnk
                caminho = it.gfile.get_path()
                try:
                    atalho = Gio.DesktopAppInfo.new_from_filename(caminho) if caminho else None
                except TypeError:
                    atalho = None
                if atalho is not None and atalho.get_icon() is not None:
                    it.icone = atalho.get_icon()
            self._itens_carregados.append(it)
            uri = it.gfile.get_uri()
            pb = self._cache_icones.obter(it.icone, size, it.pasta)
            data_str = arquivos.data_txt(it.info) if it.info else _epoch_txt(it.modificado)
            tam_str = "" if it.pasta else _tamanho_kb_txt(it.tamanho)
            sens = uri not in area_transferencia().recortados
            it_row = self._store.append([
                nome_exib,
                data_str,
                it.tipo_txt or ("Pasta de arquivos" if it.pasta else "Arquivo"),
                tam_str,
                pb,
                it.icone,
                uri,
                it,
                sens,
            ])
            row_path = self._store.get_path(it_row)
            # O iter do ListStore continua valido ate o clear(), que tambem limpa este mapa
            self._refs_uri[uri] = it_row

            if (selecionar and uri == selecionar) or uri in salva:
                if row_path is not None:
                    self._selecionar_path(row_path)

        if self._itens_carregados:
            self._mostrar_view_ativa()
            self._agendar_miniaturas_visiveis()
        self._atualizar_status_e_botoes()
        return False

    def _agendar_miniaturas_visiveis(self):
        if self._modo_atual == MODO_DETALHES or TAM_ICONE[self._modo_atual] < 48:
            return
        if self._thumbs_agendado:
            GLib.source_remove(self._thumbs_agendado)
        self._thumbs_agendado = GLib.timeout_add(150, self._pedir_miniaturas_visiveis)

    def _pedir_miniaturas_visiveis(self):
        self._thumbs_agendado = 0
        size = TAM_ICONE[self._modo_atual]
        if size < 48 or self._conteudo_stack.get_visible_child_name() != "pasta":
            return False
        if not self._itens_carregados:
            return False
        gen = self._geracao

        if self._modo_atual == MODO_DETALHES:
            return False
        vis = self._icon_view.get_visible_range()
        if not vis:
            return False
        start_path, end_path = vis
        start_idx = start_path.get_indices()[0]
        end_idx = end_path.get_indices()[0]
        folga = max(1, end_idx - start_idx + 1)

        n_total = len(self._store)
        lo = max(0, start_idx - folga)
        hi = min(n_total - 1, end_idx + folga)

        for idx in range(lo, hi + 1):
            p = Gtk.TreePath.new_from_indices([idx])
            try:
                it_iter = self._store.get_iter(p)
            except ValueError:
                continue
            item = self._store.get_value(it_iter, COL_ITEM)
            uri = self._store.get_value(it_iter, COL_URI)
            if item and uri and not item.pasta and uri.startswith("file://"):
                self._pedir_miniatura_se_imagem(item, uri, size, gen)
        return False

    def _pedir_miniatura_se_imagem(self, it, uri: str, size: int, gen: int):
        chave = (uri, size, gen)
        if chave in self._thumbs_pedidos:
            return
        info = it.info
        if info is None:
            return
        ct = info.get_content_type() or ""
        if not ct.startswith("image/"):
            return
        if it.tamanho > THUMB_MAX_BYTES:
            return
        path = it.gfile.get_path()
        if not path:
            return
        self._thumbs_pedidos.add(chave)
        thumb_path = info.get_attribute_byte_string("thumbnail::path") if info.has_attribute("thumbnail::path") else None
        self._thumbs.pedir(uri, path, thumb_path, int(it.modificado or 0), size, gen, self._ao_miniatura_pronta)

    def _ao_miniatura_pronta(self, uri: str, pb: GdkPixbuf.Pixbuf, gen: int):
        if gen != self._geracao:
            return False
        tam = TAM_ICONE[self._modo_atual]
        if tam < 48 or max(pb.get_width(), pb.get_height()) != tam:
            return False  # miniatura pedida para outro modo de exibicao
        it_iter = self._refs_uri.get(uri)
        if it_iter is None:
            return False
        self._store.set_value(it_iter, COL_PIXBUF, pb)
        return False

    def _ao_fim_listagem(self, erro, gen: int):
        if gen != self._geracao:
            return False
        self._cancel_lista = None
        # Religa a ordenação após o preenchimento em lotes
        self._aplicar_ordenacao_store()
        if erro is not None:
            if _eh_erro_sem_permissao(erro):
                self._pasta_sem_permissao = True
                self._lbl_vazio.set_text("Você não tem permissão para acessar esta pasta.")
            else:
                _, msg = _erro_pt(erro)
                self._erro_listagem = msg
                self._lbl_vazio.set_text(msg or "Não foi possível abrir esta pasta.")
            self._pasta_stack.set_visible_child_name("vazio")
        elif not self._itens_carregados:
            self._lbl_vazio.set_text(
                "Nenhum item encontrado." if (self._aba_atual and self._aba_atual.em_pesquisa)
                else "Esta pasta está vazia."
            )
            self._pasta_stack.set_visible_child_name("vazio")
        else:
            self._mostrar_view_ativa()
            self._agendar_miniaturas_visiveis()

        if self._aba_atual:
            if self._aba_atual.rolagem_salva:
                GLib.idle_add(self._aplicar_rolagem, self._aba_atual.rolagem_salva)
            self._aba_atual.selecionar_apos_carregar = None
            self._aba_atual.selecao_salva = set()
            self._aba_atual.rolagem_salva = 0.0

        self._atualizar_status_e_botoes()
        depois, self.apos_listar = self.apos_listar, None
        if depois is not None and erro is None:
            depois()
        return False

    # --- Exibição e Ordenação (salvas por pasta) ---
    def _config_pasta(self, uri: str) -> dict:
        pastas = self._config.get("pastas", {})
        return pastas.get(uri, {})

    def _salvar_config_pasta(self, uri: str):
        if uri in (URI_INICIO, URI_COMPUTADOR, URI_DISCO_C):
            return
        self._config.setdefault("pastas", {})[uri] = {
            "modo": self._modo_atual,
            "ordenar_por": self._ordenar_por,
            "crescente": self._crescente,
            "ocultos": self._mostrar_ocultos,
        }
        _salvar_config(self._config)

    def _aplicar_config_pasta(self, uri: str):
        cfg = self._config_pasta(uri)
        self._modo_atual = cfg.get("modo", _modo_padrao_pasta(uri))
        self._ordenar_por = cfg.get("ordenar_por", ORD_NOME)
        self._crescente = cfg.get("crescente", True)
        self._mostrar_ocultos = cfg.get("ocultos", False)
        self._sincronizar_checks_ocultos()
        self._aplicar_ordenacao_store()
        self._configurar_icon_view()
        self._mostrar_view_ativa()

    def _configurar_icon_view(self):
        modo = self._modo_atual
        if modo == MODO_LISTA:
            self._icon_view.set_item_orientation(Gtk.Orientation.HORIZONTAL)
            self._icon_view.set_item_width(220)
            self._icon_view.set_columns(-1)
        elif modo == MODO_MEDIOS:
            self._icon_view.set_item_orientation(Gtk.Orientation.VERTICAL)
            self._icon_view.set_item_width(104)
            self._icon_view.set_columns(-1)
        elif modo == MODO_GRANDES:
            self._icon_view.set_item_orientation(Gtk.Orientation.VERTICAL)
            self._icon_view.set_item_width(136)
            self._icon_view.set_columns(-1)
        elif modo == MODO_EXTRA:
            self._icon_view.set_item_orientation(Gtk.Orientation.VERTICAL)
            self._icon_view.set_item_width(172)
            self._icon_view.set_columns(-1)

    def _mostrar_view_ativa(self):
        if self._modo_atual == MODO_DETALHES:
            self._pasta_stack.set_visible_child_name("detalhes")
        else:
            self._pasta_stack.set_visible_child_name("icones")

    def _aplicar_ordenacao_store(self):
        mapa = {
            ORD_NOME: COL_NOME,
            ORD_DATA: COL_DATA_TXT,
            ORD_TIPO: COL_TIPO,
            ORD_TAMANHO: COL_TAMANHO_TXT,
        }
        col = mapa.get(self._ordenar_por, COL_NOME)
        order = Gtk.SortType.ASCENDING if self._crescente else Gtk.SortType.DESCENDING
        self._ordenacao_pausada = True
        self._store.set_sort_column_id(col, order)
        self._ordenacao_pausada = False

    def _ao_ordenacao_alterada(self, model):
        if self._ordenacao_pausada:
            return
        col_id, order = model.get_sort_column_id()
        if col_id is None or col_id < 0:
            return
        mapa = {
            COL_NOME: ORD_NOME,
            COL_DATA_TXT: ORD_DATA,
            COL_TIPO: ORD_TIPO,
            COL_TAMANHO_TXT: ORD_TAMANHO,
        }
        novo_ord = mapa.get(col_id, ORD_NOME)
        nova_cresc = (order != Gtk.SortType.DESCENDING)
        if novo_ord != self._ordenar_por or nova_cresc != self._crescente:
            self._ordenar_por = novo_ord
            self._crescente = nova_cresc
            if self._aba_atual:
                self._salvar_config_pasta(self._aba_atual.uri)

    def _definir_modo_exibicao(self, modo: str):
        self._modo_atual = modo
        self._thumbs.limpar_pendentes()
        self._thumbs_pedidos.clear()
        self._configurar_icon_view()
        if self._aba_atual:
            self._salvar_config_pasta(self._aba_atual.uri)
            # Re-renderizar ícones no novo tamanho
            size = TAM_ICONE[modo]
            it_iter = self._store.get_iter_first()
            while it_iter is not None:
                item = self._store.get_value(it_iter, COL_ITEM)
                if item:
                    pb = self._cache_icones.obter(item.icone, size, item.pasta)
                    self._store.set_value(it_iter, COL_PIXBUF, pb)
                it_iter = self._store.iter_next(it_iter)
            self._mostrar_view_ativa()
            self._agendar_miniaturas_visiveis()

    def _definir_ordenacao(self, col: int, crescente: bool):
        self._ordenar_por = col
        self._crescente = crescente
        self._aplicar_ordenacao_store()
        if self._aba_atual:
            self._salvar_config_pasta(self._aba_atual.uri)

    def _sincronizar_checks_ocultos(self):
        for chk in list(self._chk_ocultos_itens):
            if chk.get_active() != self._mostrar_ocultos:
                chk.set_active(self._mostrar_ocultos)

    def _alternar_ocultos(self):
        self._mostrar_ocultos = not self._mostrar_ocultos
        self._sincronizar_checks_ocultos()
        if self._aba_atual:
            self._salvar_config_pasta(self._aba_atual.uri)
            self._recarregar(preservar=True)

    def _alternar_ocultos_menu(self, chk: Gtk.CheckMenuItem):
        novo = chk.get_active()
        if novo != self._mostrar_ocultos:
            self._mostrar_ocultos = novo
            self._sincronizar_checks_ocultos()
            if self._aba_atual:
                self._salvar_config_pasta(self._aba_atual.uri)
                self._recarregar(preservar=True)

    # --- Pesquisa ---
    def _iniciar_pesquisa(self, entry: Gtk.SearchEntry):
        texto = entry.get_text().strip()
        if not texto or not self._aba_atual:
            return
        if self._aba_atual.uri in (URI_INICIO, URI_COMPUTADOR, URI_DISCO_C):
            base = Gio.File.new_for_path(os.path.expanduser("~")).get_uri()
        else:
            base = self._aba_atual.uri_pesquisa_base if self._aba_atual.em_pesquisa else self._aba_atual.uri
        self._aba_atual.em_pesquisa = True
        self._aba_atual.texto_pesquisa = texto
        self._aba_atual.uri_pesquisa_base = base
        self._carregar_aba(self._aba_atual)

    def _pesquisa_alterada(self, entry: Gtk.SearchEntry):
        if not entry.get_text().strip() and self._aba_atual and self._aba_atual.em_pesquisa:
            self._voltar()

    # --- Seleção e rolagem ---
    def _obter_selecionados(self) -> list:
        if self._conteudo_stack.get_visible_child_name() != "pasta":
            return []
        if self._modo_atual == MODO_DETALHES:
            model, paths = self._tree.get_selection().get_selected_rows()
        else:
            model = self._store
            paths = self._icon_view.get_selected_items()
        itens = []
        for p in paths:
            it_iter = model.get_iter(p)
            item = model.get_value(it_iter, COL_ITEM)
            if item is not None:
                itens.append(item)
        return itens

    def _selecionar_path(self, path: Gtk.TreePath):
        if self._modo_atual == MODO_DETALHES:
            self._tree.get_selection().select_path(path)
        else:
            self._icon_view.select_path(path)

    def _selecionar_tudo(self):
        if self._conteudo_stack.get_visible_child_name() != "pasta":
            return
        if self._modo_atual == MODO_DETALHES:
            self._tree.get_selection().select_all()
        else:
            self._icon_view.select_all()

    def _obter_rolagem(self) -> float:
        sw = self._rol_tree if self._modo_atual == MODO_DETALHES else self._rol_icon
        return sw.get_vadjustment().get_value()

    def _aplicar_rolagem(self, val: float):
        sw = self._rol_tree if self._modo_atual == MODO_DETALHES else self._rol_icon
        sw.get_vadjustment().set_value(val)
        return False

    def _atualizar_status_e_botoes(self):
        if self._conteudo_stack.get_visible_child_name() == "pasta":
            total = len(self._itens_carregados)
            sel = self._obter_selecionados()
            txt = f"{total} {'item' if total == 1 else 'itens'}"
            if sel:
                tam = sum(i.tamanho for i in sel if not i.pasta)
                txt += f" | {len(sel)} {'selecionado' if len(sel) == 1 else 'selecionados'}"
                if tam > 0:
                    txt += f" {arquivos.tamanho_txt(tam)}"
            self._lbl_status.set_text(txt)
        self._atualizar_botoes_comando()

    def _pasta_gravavel(self) -> bool:
        if not self._aba_atual or self._aba_atual.em_pesquisa:
            return False
        return self._aba_atual.uri not in (URI_INICIO, URI_COMPUTADOR, URI_DISCO_C, URI_LIXEIRA, URI_REDE)

    def _atualizar_botoes_comando(self):
        em_pasta = self._conteudo_stack.get_visible_child_name() == "pasta"
        uri = self._aba_atual.uri if self._aba_atual else ""
        pode_escrever = em_pasta and self._pasta_gravavel()
        sel = self._obter_selecionados()
        tem_sel = len(sel) > 0
        self._btn_novo.set_sensitive(pode_escrever)
        self._mi_novo_atalho.set_sensitive(pode_escrever and tem_sel)
        self._btn_colar.set_sensitive(pode_escrever)
        self._btn_copiar.set_sensitive(tem_sel)
        self._btn_recortar.set_sensitive(tem_sel and uri != URI_LIXEIRA)
        self._btn_renomear.set_sensitive(len(sel) == 1 and uri != URI_LIXEIRA)
        self._btn_excluir.set_sensitive(tem_sel)

    # --- Abrir itens (seguro) ---
    def _tree_ativada(self, _tv, path, _col):
        it_iter = self._store.get_iter(path)
        item = self._store.get_value(it_iter, COL_ITEM)
        if item:
            self._ativar_item(item)

    def _icon_ativado(self, _iv, path):
        it_iter = self._store.get_iter(path)
        item = self._store.get_value(it_iter, COL_ITEM)
        if item:
            self._ativar_item(item)

    def _ativar_item(self, item):
        if self._aba_atual and self._aba_atual.uri == URI_LIXEIRA:
            JanelaPropriedades(self, [item])
            return
        if item.pasta or item.info.get_file_type() in (Gio.FileType.SHORTCUT, Gio.FileType.MOUNTABLE):
            alvo = item.alvo_uri or item.gfile.get_uri()
            self.navegar(alvo)
            return
        self._abrir_arquivo_seguro(item.gfile, item.alvo_uri)

    def _abrir_arquivo_seguro(self, gf: Gio.File, alvo_uri: str | None = None):
        uri = alvo_uri or gf.get_uri()
        gf_alvo = Gio.File.new_for_uri(uri) if uri else gf
        path = gf_alvo.get_path() or gf.get_path()

        if path and os.path.isfile(path):
            _, ext = os.path.splitext(path)
            # .desktop: só se confiável
            if ext.lower() == ".desktop":
                if self._desktop_confiavel(gf_alvo, path):
                    try:
                        info = Gio.DesktopAppInfo.new_from_filename(path)
                        if info:
                            info.launch([], None)
                            return
                    except Exception as e:
                        self._erro("Não foi possível abrir o atalho", str(e))
                        return
                self._erro(
                    "Atalho não confiável",
                    "Este arquivo .desktop não está marcado como confiável e não foi executado.",
                )
                return

            # Executável nunca roda sozinho; programas Windows vão para o win11-abrir-programa
            if ext.lower() in (".exe", ".msi", ".bat", ".lnk"):
                abridor = os.path.expanduser("~/.local/bin/win11-abrir-programa")
                if os.path.isfile(abridor) and os.access(abridor, os.X_OK):
                    self._executar_externo([abridor, path])
                    return

            if self._eh_executavel(path, ext):
                self._aviso(
                    "Execução bloqueada",
                    f'Por segurança, o arquivo "{os.path.basename(path)}" não é executado automaticamente.',
                )
                return

        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as e:
            self._erro("Não foi possível abrir", e.message)

    def _desktop_confiavel(self, gf: Gio.File, path: str) -> bool:
        try:
            if not os.access(path, os.X_OK):
                return False
            chave = "metadata::xfce-exe-checksum"
            info = gf.query_info(f"metadata::trusted,{chave}", Gio.FileQueryInfoFlags.NONE, None)
            if info.get_attribute_string("metadata::trusted") == "true":
                return True
            # Mesma regra da área de trabalho do XFCE: vale só se o conteúdo não mudou
            soma = info.get_attribute_string(chave)
            if soma:
                with open(path, "rb") as f:
                    return hashlib.sha256(f.read()).hexdigest() == soma
            return False
        except (OSError, GLib.Error):
            return False

    def _eh_executavel(self, path: str, ext: str) -> bool:
        if ext.lower() in EXTS_EXECUTAVEIS:
            return True
        if not os.access(path, os.X_OK):
            return False
        try:
            with open(path, "rb") as f:
                cab = f.read(4)
            return cab == b"\x7fELF" or cab.startswith(b"#!")
        except OSError:
            return False

    def _executar_externo(self, cmd: list[str]):
        try:
            subprocess.Popen(
                cmd,
                shell=False,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            self._erro("Não foi possível abrir", str(e))

    def _abrir_terminal(self):
        pasta = os.path.expanduser("~")
        if self._aba_atual and self._aba_atual.uri.startswith("file://"):
            p = Gio.File.new_for_uri(self._aba_atual.uri).get_path()
            if p and os.path.isdir(p):
                pasta = p
        cmd = _terminal_cmd(pasta)
        if not cmd:
            self._erro("Terminal não encontrado", "Nenhum emulador de terminal foi encontrado no sistema.")
            return
        self._executar_externo(cmd)

    # --- Operações de arquivo (delegadas a arquivos.py) ---
    def _executar_tarefa(self, tipo: str, origens: list, destino=None,
                         confirmar_perm: bool = False, limpar_clipboard: bool = False):
        if not origens:
            return
        tarefa = arquivos.Tarefa(tipo, origens, destino)
        self._tarefas_ativas.append(tarefa)

        estado = {"dialog": None, "pb": None, "lb": None, "fechou": False, "timer_id": 0, "perguntando": False}

        def mostrar_progresso():
            if estado["perguntando"]:
                return True  # nao cobre a pergunta de conflito
            estado["timer_id"] = 0
            if estado["fechou"] or estado["dialog"] is not None:
                return False
            d = Gtk.Dialog(
                title={
                    "copiar": "Copiando", "mover": "Movendo", "excluir": "Excluindo",
                    "lixeira": "Enviando para a Lixeira", "restaurar": "Restaurando",
                }.get(tipo, tipo),
                transient_for=self,
                modal=False,
                destroy_with_parent=True,
            )
            d.get_style_context().add_class("exp")
            d.set_default_size(380, -1)
            btn_cancel = d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
            btn_cancel.connect("clicked", lambda _b: tarefa.cancelar())
            d.connect("delete-event", lambda _w, _e: (tarefa.cancelar(), True)[1])
            box = d.get_content_area()
            box.set_spacing(8)
            box.set_margin_start(14)
            box.set_margin_end(14)
            box.set_margin_top(12)
            box.set_margin_bottom(8)
            lb = Gtk.Label(label="Preparando...", xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
            pb = Gtk.ProgressBar(show_text=True)
            box.pack_start(lb, False, False, 0)
            box.pack_start(pb, False, False, 0)
            d.show_all()
            estado["dialog"] = d
            estado["pb"] = pb
            estado["lb"] = lb
            return False

        estado["timer_id"] = GLib.timeout_add(500, mostrar_progresso)

        def ao_progresso(feitos, total, atual=""):
            def _upd():
                if estado["dialog"] is not None:
                    frac = (feitos / total) if total and total > 0 else 0.0
                    estado["pb"].set_fraction(min(1.0, max(0.0, frac)))
                    if total:
                        estado["pb"].set_text(f"{arquivos.tamanho_txt(feitos)} / {arquivos.tamanho_txt(total)}")
                    if atual:
                        estado["lb"].set_text(str(atual))
                return False
            GLib.idle_add(_upd)

        def ao_conflito(origem, dest, responder):
            estado["perguntando"] = True
            if estado["dialog"] is not None:
                estado["dialog"].hide()
            try:
                _perguntar_conflito(self, origem, dest, responder)
            finally:
                estado["perguntando"] = False
                if estado["dialog"] is not None:
                    estado["dialog"].show()

        def ao_fim(feitos, erros, cancelado):
            def _fim():
                estado["fechou"] = True
                if estado["timer_id"]:
                    GLib.source_remove(estado["timer_id"])
                    estado["timer_id"] = 0
                if estado["dialog"] is not None:
                    estado["dialog"].destroy()
                    estado["dialog"] = None
                if tarefa in self._tarefas_ativas:
                    self._tarefas_ativas.remove(tarefa)
                if limpar_clipboard and not cancelado and feitos:
                    area_transferencia().limpar()
                if erros:
                    if tarefa.sem_lixeira and not cancelado:
                        if self._confirmar(
                            "Lixeira não disponível",
                            f"{len(tarefa.sem_lixeira)} item(ns) estão num disco sem Lixeira. "
                            "Deseja excluir permanentemente?",
                        ):
                            # so os que falharam por falta de Lixeira; nunca os cancelados
                            self._executar_tarefa("excluir", list(tarefa.sem_lixeira), None, confirmar_perm=True)
                    else:
                        self._erro("Alguns itens falharam", "\n".join(str(e) for e in erros[:10]))
                self._recarregar(preservar=True)
                return False
            GLib.idle_add(_fim)

        tarefa.iniciar(ao_progresso, ao_conflito, ao_fim)

    def _criar_pasta(self):
        if not self._pasta_gravavel():
            return
        try:
            nova = arquivos.criar_pasta(Gio.File.new_for_uri(self._aba_atual.uri))
            nova = self._pedir_nome(nova, nova.get_basename(), True)
            uri = nova.get_uri()
            self._recarregar(preservar=False)
            if uri:
                self._aba_atual.selecionar_apos_carregar = uri
        except Exception as e:
            self._erro("Não foi possível criar a pasta", str(e))

    def _criar_texto(self):
        if not self._pasta_gravavel():
            return
        try:
            novo = arquivos.criar_texto(Gio.File.new_for_uri(self._aba_atual.uri))
            novo = self._pedir_nome(novo, novo.get_basename(), False)
            uri = novo.get_uri()
            self._recarregar(preservar=False)
            if uri:
                self._aba_atual.selecionar_apos_carregar = uri
        except Exception as e:
            self._erro("Não foi possível criar o arquivo", str(e))

    def _criar_atalho(self):
        sel = self._obter_selecionados()
        if not sel:
            self._aviso("Nenhum item selecionado", "Selecione ao menos um item para criar um atalho.")
            return
        erros = []
        for it in sel:
            try:
                arquivos.criar_atalho(it.gfile)
            except Exception as e:
                erros.append(f"{it.nome}: {e}")
        if erros:
            self._erro("Não foi possível criar o atalho", "\n".join(erros))
        self._recarregar(preservar=True)

    def _renomear_selecionado(self):
        sel = self._obter_selecionados()
        if len(sel) != 1:
            return
        antes = sel[0].gfile
        novo = self._pedir_nome(antes, sel[0].nome, sel[0].pasta)
        if novo is not antes:
            self._recarregar(preservar=True)
            if self._aba_atual:
                self._aba_atual.selecionar_apos_carregar = novo.get_uri()

    def _pedir_nome(self, gfile: Gio.File, nome_atual: str, pasta: bool) -> Gio.File:
        """Pergunta o nome e renomeia; devolve o arquivo resultante (ou o mesmo)."""
        oculta = ".desktop" if nome_atual.endswith(".desktop") and not pasta else ""
        nome_exib = nome_atual[: len(nome_atual) - len(oculta)]
        d = Gtk.Dialog(
            title="Renomear",
            transient_for=self,
            modal=True,
            destroy_with_parent=True,
        )
        d.get_style_context().add_class("exp")
        d.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        d.add_button("Renomear", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        box = d.get_content_area()
        box.set_spacing(8)
        box.set_margin_start(14)
        box.set_margin_end(14)
        box.set_margin_top(12)
        box.set_margin_bottom(8)
        box.pack_start(Gtk.Label(label="Novo nome:", xalign=0), False, False, 0)
        entry = Gtk.Entry(text=nome_exib, activates_default=True)
        entry.set_width_chars(36)
        box.pack_start(entry, False, False, 0)
        base, _ext = os.path.splitext(nome_exib)
        d.show_all()
        entry.select_region(0, len(base) if (not pasta and base) else -1)
        resp = d.run()
        novo = entry.get_text()
        d.destroy()
        if resp != Gtk.ResponseType.OK or not novo.strip() or novo == nome_exib:
            return gfile
        try:
            return arquivos.renomear(gfile, novo.strip() + oculta)
        except Exception as e:
            self._erro("Não foi possível renomear", str(e))
            return gfile

    def _excluir_para_lixeira(self):
        sel = self._obter_selecionados()
        if not sel:
            return
        if self._aba_atual and self._aba_atual.uri == URI_LIXEIRA:
            self._excluir_permanente()
            return
        self._executar_tarefa("lixeira", [i.gfile for i in sel])

    def _excluir_permanente(self):
        sel = self._obter_selecionados()
        if not sel:
            return
        if len(sel) == 1:
            msg = f'Deseja excluir permanentemente "{sel[0].nome}"?'
        else:
            msg = f"Deseja excluir permanentemente {len(sel)} itens selecionados?"
        if self._confirmar("Excluir permanentemente", msg):
            self._executar_tarefa("excluir", [i.gfile for i in sel], confirmar_perm=True)

    def _esvaziar_lixeira(self):
        aba = self._aba_atual
        if not aba or aba.uri != URI_LIXEIRA or aba.em_pesquisa or self._cancel_lista is not None:
            return
        # nunca apaga nada que nao esteja na Lixeira
        itens = [i.gfile for i in self._itens_carregados if i.gfile.has_uri_scheme("trash")]
        if not itens:
            return
        if self._confirmar("Esvaziar Lixeira", "Deseja excluir permanentemente todos os itens da Lixeira?"):
            self._executar_tarefa("excluir", itens, confirmar_perm=True)

    def _restaurar_itens(self, itens: list):
        if not itens:
            return
        self._executar_tarefa("restaurar", [i.gfile for i in itens])

    def _desfazer(self):
        def _worker():
            try:
                res = arquivos.desfazer()
                if isinstance(res, tuple) and len(res) == 2:
                    ok, msg = bool(res[0]), str(res[1] or "")
                else:
                    ok, msg = True, ""
            except Exception as e:
                ok, msg = False, str(e)

            def _concluido():
                if ok:
                    if msg:
                        self._lbl_status.set_text(msg)
                    self._recarregar(preservar=True)
                else:
                    self._aviso("Não foi possível desfazer", msg or "Operação não pode ser desfeita.")
                return False

            GLib.idle_add(_concluido)

        threading.Thread(target=_worker, daemon=True, name="win11-desfazer").start()

    # --- Área de transferência (compatível com outros programas) ---
    def _definir_clipboard(self, acao: str, uris: list[str]):
        area_transferencia().definir(acao, uris)

    def _atualizar_esmaecidos(self):
        it_iter = self._store.get_iter_first()
        while it_iter is not None:
            uri = self._store.get_value(it_iter, COL_URI)
            self._store.set_value(it_iter, COL_SENSITIVE, uri not in area_transferencia().recortados)
            it_iter = self._store.iter_next(it_iter)

    def _copiar(self):
        sel = self._obter_selecionados()
        if not sel:
            return
        self._definir_clipboard("copy", [i.gfile.get_uri() for i in sel])

    def _recortar(self):
        sel = self._obter_selecionados()
        if not sel:
            return
        self._definir_clipboard("cut", [i.gfile.get_uri() for i in sel])

    def _colar(self):
        if not self._pasta_gravavel():
            return
        dest = Gio.File.new_for_uri(self._aba_atual.uri)
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        data = cb.wait_for_contents(ATOM_GNOME_COPIED)
        acao = "copy"
        uris: list[str] = []
        if data is not None:
            linhas = [l.strip() for l in data.get_data().decode("utf-8", errors="ignore").splitlines() if l.strip()]
            if linhas and linhas[0] in ("copy", "cut"):
                acao = linhas[0]
                uris = linhas[1:]
        if not uris:
            uris = cb.wait_for_uris() or []
        if not uris:
            return
        origens = [Gio.File.new_for_uri(u) for u in uris]
        tipo = "mover" if acao == "cut" else "copiar"
        self._executar_tarefa(tipo, origens, dest, limpar_clipboard=(acao == "cut"))

    def _copiar_como_caminho(self):
        sel = self._obter_selecionados()
        if not sel:
            return
        caminhos = [i.gfile.get_path() or i.gfile.get_uri() for i in sel]
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        cb.set_text("\n".join(caminhos), -1)

    # --- Drag & Drop ---
    def _dnd_begin(self, _widget, _ctx):
        self._arrastando = True
        self._uris_arrastados = [i.gfile.get_uri() for i in self._obter_selecionados()]
        self._press_sel_path = None

    def _view_button_release(self, widget, ev):
        if ev.button == 1 and self._press_sel_path is not None:
            origem, path = self._press_sel_path
            self._press_sel_path = None
            if not self._arrastando:
                if origem == "desmarcar":
                    if widget is self._tree:
                        self._tree.get_selection().unselect_path(path)
                    else:
                        self._icon_view.unselect_path(path)
                elif origem == "tree" and widget is self._tree:
                    sel = self._tree.get_selection()
                    sel.unselect_all()
                    sel.select_path(path)
                elif origem == "icon" and widget is self._icon_view:
                    self._icon_view.unselect_all()
                    self._icon_view.select_path(path)
            self._arrastando = False
        return False

    def _dnd_end(self, _widget, _ctx):
        self._arrastando = False
        self._uris_arrastados = []

    def _dnd_get(self, _widget, _ctx, sel_data, _info, _time):
        if self._uris_arrastados:
            sel_data.set_uris(self._uris_arrastados)

    def _teclas_agora(self) -> Gdk.ModifierType:
        """Ctrl/Shift no instante em que soltou (lido na hora, nao depois)."""
        return self.get_window().get_device_position(
            Gdk.Display.get_default().get_default_seat().get_pointer()
        )[3]

    def _soltar(self, uris: list[str], destino: Gio.File, mods: Gdk.ModifierType):
        """Regra do Windows: mesmo disco move, outro disco copia; Ctrl copia, Shift move."""
        origens = [Gio.File.new_for_uri(u) for u in uris]
        origens = [o for o in origens if not o.equal(destino)]  # soltou sobre ele mesmo
        if not origens:
            return
        if mods & Gdk.ModifierType.CONTROL_MASK:
            self._executar_tarefa("copiar", origens, destino)
            return
        # soltar na mesma pasta de onde saiu nao faz nada
        origens = [o for o in origens if not (o.get_parent() and o.get_parent().equal(destino))]
        if not origens:
            return
        mover = bool(mods & Gdk.ModifierType.SHIFT_MASK) or all(
            arquivos._mesmo_disco(o, destino) for o in origens
        )
        self._executar_tarefa("mover" if mover else "copiar", origens, destino)

    def _dnd_received(self, widget, ctx, x, y, sel_data, _info, time_):
        if not self._pasta_gravavel():
            Gtk.drag_finish(ctx, False, False, time_)
            return
        uris = sel_data.get_uris()
        if not uris:
            Gtk.drag_finish(ctx, False, False, time_)
            return

        destino = Gio.File.new_for_uri(self._aba_atual.uri)
        path = None
        if isinstance(widget, Gtk.TreeView):
            dest_info = widget.get_dest_row_at_pos(int(x), int(y))
            if dest_info is not None:
                cand_path, pos = dest_info
                if pos in (
                    Gtk.TreeViewDropPosition.INTO_OR_BEFORE,
                    Gtk.TreeViewDropPosition.INTO_OR_AFTER,
                ):
                    path = cand_path
        elif isinstance(widget, Gtk.IconView):
            # aceita coordenadas do widget (get_path_at_pos ignoraria a rolagem)
            alvo = widget.get_dest_item_at_pos(int(x), int(y))
            if alvo is not None and alvo[1] == Gtk.IconViewDropPosition.DROP_INTO:
                path = alvo[0]

        if path is not None:
            try:
                it_iter = self._store.get_iter(path)
                item = self._store.get_value(it_iter, COL_ITEM) if it_iter is not None else None
                if item is not None and item.pasta:
                    destino = Gio.File.new_for_uri(item.alvo_uri) if item.alvo_uri else item.gfile
            except ValueError:
                pass

        GLib.idle_add(self._soltar, uris, destino, self._teclas_agora())
        Gtk.drag_finish(ctx, True, False, time_)

    def _dnd_lateral_received(self, _widget, ctx, _x, _y, sel_data, _info, time_, dest_uri: str):
        uris = sel_data.get_uris()
        if not uris:
            Gtk.drag_finish(ctx, False, False, time_)
            return
        if dest_uri == URI_LIXEIRA:
            self._executar_tarefa("lixeira", [Gio.File.new_for_uri(u) for u in uris])
            Gtk.drag_finish(ctx, True, False, time_)
            return
        GLib.idle_add(self._soltar, uris, Gio.File.new_for_uri(dest_uri), self._teclas_agora())
        Gtk.drag_finish(ctx, True, False, time_)

    # --- Menus de contexto ---
    def _botao_direito_disco(self, fb: Gtk.FlowBox, ev):
        if ev.button != 3:
            return False
        c = fb.get_child_at_pos(int(ev.x), int(ev.y))
        if c is None:
            return False
        fb.select_child(c)
        m = Gtk.Menu()
        self._add_menu_item(m, "Abrir", c.acao)
        if getattr(c, "ejetar", None):
            self._add_menu_item(m, "Ejetar", c.ejetar)
        disco_info = getattr(c, "disco_info", None)
        if disco_info:
            self._add_menu_item(m, "Propriedades", lambda: JanelaPropriedades(self, [], disco_info=disco_info))
        m.show_all()
        m.popup_at_pointer(ev)
        return True

    def _tree_botao_direito(self, tv: Gtk.TreeView, ev):
        if ev.window != tv.get_bin_window():
            return False  # clique no cabecalho das colunas
        if ev.button == 3:
            res = tv.get_path_at_pos(int(ev.x), int(ev.y))
            if res is not None:
                path = res[0]
                sel = tv.get_selection()
                if not sel.path_is_selected(path):
                    sel.unselect_all()
                    sel.select_path(path)
                self._menu_item_contexto(ev)
            else:
                self._menu_fundo_contexto(ev)
            return True
        if ev.button == 1 and ev.type == Gdk.EventType.BUTTON_PRESS:
            mods = ev.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK)
            if not mods:
                res = tv.get_path_at_pos(int(ev.x), int(ev.y))
                if res is not None:
                    path = res[0]
                    sel = tv.get_selection()
                    if sel.path_is_selected(path) and sel.count_selected_rows() > 1:
                        self._press_sel_path = ("tree", path)
                        self._arrastando = False
                        tv.grab_focus()
                        return True
            elif mods == Gdk.ModifierType.CONTROL_MASK:
                res = tv.get_path_at_pos(int(ev.x), int(ev.y))
                if res is not None:
                    sel = tv.get_selection()
                    # Ctrl: seleciona ao apertar; so desmarca ao soltar sem arrastar
                    self._press_sel_path = ("desmarcar", res[0]) if sel.path_is_selected(res[0]) else None
                    self._arrastando = False
                    sel.select_path(res[0])
                    tv.grab_focus()
                    return True
            self._press_sel_path = None
        return False

    def _icon_botao_direito(self, iv: Gtk.IconView, ev):
        if ev.button == 3:
            path = iv.get_path_at_pos(int(ev.x), int(ev.y))
            if path is not None:
                if not iv.path_is_selected(path):
                    iv.unselect_all()
                    iv.select_path(path)
                self._menu_item_contexto(ev)
            else:
                self._menu_fundo_contexto(ev)
            return True
        if ev.button == 1 and ev.type == Gdk.EventType.BUTTON_PRESS:
            mods = ev.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK)
            if not mods:
                path = iv.get_path_at_pos(int(ev.x), int(ev.y))
                if path is not None and iv.path_is_selected(path) and len(iv.get_selected_items()) > 1:
                    self._press_sel_path = ("icon", path)
                    self._arrastando = False
                    iv.grab_focus()
                    return True
            elif mods == Gdk.ModifierType.CONTROL_MASK:
                path = iv.get_path_at_pos(int(ev.x), int(ev.y))
                if path is not None:
                    self._press_sel_path = ("desmarcar", path) if iv.path_is_selected(path) else None
                    self._arrastando = False
                    iv.select_path(path)
                    iv.grab_focus()
                    return True
            self._press_sel_path = None
        return False

    def _menu_item_contexto(self, ev):
        sel = self._obter_selecionados()
        if not sel:
            return
        m = Gtk.Menu()
        if self._aba_atual and self._aba_atual.uri == URI_LIXEIRA:
            self._add_menu_item(m, "Restaurar", lambda: self._restaurar_itens(sel))
            self._add_menu_item(m, "Excluir permanentemente", self._excluir_permanente)
            m.append(Gtk.SeparatorMenuItem())
            self._add_menu_item(m, "Propriedades", self._abrir_propriedades)
            m.show_all()
            m.popup_at_pointer(ev)
            return

        it0 = sel[0]
        self._add_menu_item(m, "Abrir", lambda: self._ativar_item(it0))

        # Abrir com
        if len(sel) == 1 and not it0.pasta:
            sub_abrir = Gtk.Menu()
            ct = it0.info.get_content_type() if it0.info else None
            if ct:
                for app in Gio.AppInfo.get_recommended_for_type(ct)[:6]:
                    mi = Gtk.MenuItem(label=app.get_display_name())
                    mi.connect("activate", lambda _i, a=app, g=it0.gfile: self._abrir_com_app(a, g))
                    sub_abrir.append(mi)
                sub_abrir.append(Gtk.SeparatorMenuItem())
            self._add_menu_item(sub_abrir, "Escolher outro aplicativo...", lambda: self._escolher_app(it0))
            mi_ac = Gtk.MenuItem(label="Abrir com")
            mi_ac.set_submenu(sub_abrir)
            m.append(mi_ac)

        # Extrair Tudo (arquivos compactados)
        if len(sel) == 1 and not it0.pasta:
            _, ext = os.path.splitext(it0.nome)
            if ext.lower() in EXTS_COMPACTADOS:
                self._add_menu_item(m, "Extrair Tudo...", lambda: self._extrair_tudo(it0))

        m.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(m, "Recortar", self._recortar)
        self._add_menu_item(m, "Copiar", self._copiar)
        self._add_menu_item(m, "Criar atalho", self._criar_atalho)
        self._add_menu_item(m, "Excluir", self._excluir_para_lixeira)
        if len(sel) == 1:
            self._add_menu_item(m, "Renomear", self._renomear_selecionado)
        m.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(m, "Compactar...", lambda: self._compactar(sel))
        self._add_menu_item(m, "Copiar como caminho", self._copiar_como_caminho)
        m.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(m, "Propriedades", self._abrir_propriedades)
        m.show_all()
        m.popup_at_pointer(ev)

    def _menu_fundo_contexto(self, ev):
        m = Gtk.Menu()
        mi_ex = Gtk.MenuItem(label="Exibir")
        mi_ex.set_submenu(self._menu_exibir())
        m.append(mi_ex)

        mi_cl = Gtk.MenuItem(label="Classificar por")
        mi_cl.set_submenu(self._menu_classificar())
        m.append(mi_cl)

        self._add_menu_item(m, "Atualizar", lambda: self._recarregar(preservar=True))
        m.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(m, "Colar", self._colar)

        sub_novo = Gtk.Menu()
        self._add_menu_item(sub_novo, "Pasta", self._criar_pasta)
        self._add_menu_item(sub_novo, "Documento de texto", self._criar_texto)
        mi_novo = Gtk.MenuItem(label="Novo")
        mi_novo.set_submenu(sub_novo)
        m.append(mi_novo)

        m.append(Gtk.SeparatorMenuItem())
        self._add_menu_item(m, "Abrir no Terminal", self._abrir_terminal)
        self._add_menu_item(m, "Propriedades", self._abrir_propriedades_pasta_atual)
        m.connect("selection-done", lambda w: GLib.idle_add(w.destroy))
        m.show_all()
        m.popup_at_pointer(ev)

    def _abrir_com_app(self, app: Gio.AppInfo, gf: Gio.File):
        try:
            app.launch([gf], None)
        except GLib.Error as e:
            self._erro("Não foi possível abrir", e.message)

    def _escolher_app(self, it):
        ct = it.info.get_content_type() if it.info else "application/octet-stream"
        d = Gtk.AppChooserDialog.new_for_content_type(self, Gtk.DialogFlags.MODAL, ct)
        if d.run() == Gtk.ResponseType.OK:
            app = d.get_app_info()
            if app:
                self._abrir_com_app(app, it.gfile)
        d.destroy()

    def _extrair_tudo(self, it):
        path = it.gfile.get_path()
        if not path:
            return
        if not shutil.which("file-roller"):
            self._erro("Compactador não encontrado", "O programa file-roller não está instalado.")
            return
        self._executar_externo(["file-roller", "--extract-here", path])

    def _compactar(self, itens: list):
        paths = [i.gfile.get_path() for i in itens if i.gfile.get_path()]
        if not paths:
            return
        if not shutil.which("file-roller"):
            self._erro("Compactador não encontrado", "O programa file-roller não está instalado.")
            return
        self._executar_externo(["file-roller", "--add", *paths])

    def _abrir_propriedades(self):
        sel = self._obter_selecionados()
        if sel:
            JanelaPropriedades(self, sel)
        else:
            self._abrir_propriedades_pasta_atual()

    def _abrir_propriedades_pasta_atual(self):
        if not self._aba_atual or self._aba_atual.uri in (URI_INICIO, URI_COMPUTADOR, URI_DISCO_C):
            return
        gf = Gio.File.new_for_uri(self._aba_atual.uri)
        try:
            info = gf.query_info(
                "standard::display-name,standard::icon,standard::content-type,time::modified",
                Gio.FileQueryInfoFlags.NONE,
                None,
            )
            it = arquivos.Item(
                nome=info.get_display_name() or _nome_uri(self._aba_atual.uri),
                gfile=gf,
                info=info,
                pasta=True,
                oculto=False,
                tamanho=0,
                modificado=info.get_attribute_uint64("time::modified") if info.has_attribute("time::modified") else 0,
                tipo_txt="Pasta de arquivos",
                icone=info.get_icon(),
                alvo_uri=None,
            )
            JanelaPropriedades(self, [it])
        except GLib.Error as e:
            self._erro("Erro", e.message)

    # --- Teclas de atalho ---
    def _ao_tecla(self, _w, ev):
        key = ev.keyval
        state = ev.state
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(state & Gdk.ModifierType.MOD1_MASK)

        foco = self.get_focus()
        em_texto = isinstance(foco, (Gtk.Entry, Gtk.SearchEntry))

        if ctrl and key in (Gdk.KEY_l, Gdk.KEY_L):
            self._focar_endereco()
            return True
        if ctrl and key in (Gdk.KEY_f, Gdk.KEY_F):
            self._entry_pesquisa.grab_focus()
            return True
        if ctrl and key in (Gdk.KEY_t, Gdk.KEY_T):
            self._nova_aba(self._aba_atual.uri if self._aba_atual else URI_COMPUTADOR)
            return True
        if ctrl and key in (Gdk.KEY_w, Gdk.KEY_W):
            self._fechar_aba()
            return True
        if ctrl and key in (Gdk.KEY_n, Gdk.KEY_N) and not shift:
            abrir_janela([self._aba_atual.uri] if self._aba_atual else [])
            return True
        if ctrl and shift and key in (Gdk.KEY_N, Gdk.KEY_n):
            self._criar_pasta()
            return True
        if ctrl and key in (Gdk.KEY_h, Gdk.KEY_H):
            self._alternar_ocultos()
            return True
        if key == Gdk.KEY_F5:
            self._recarregar(preservar=True)
            return True
        if alt and key == Gdk.KEY_Left:
            self._voltar()
            return True
        if alt and key == Gdk.KEY_Right:
            self._avancar()
            return True
        if alt and key == Gdk.KEY_Up:
            self._acima()
            return True
        if alt and key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._abrir_propriedades()
            return True

        if em_texto:
            return False

        if key == Gdk.KEY_F2:
            self._renomear_selecionado()
            return True
        if key == Gdk.KEY_Delete:
            if shift:
                self._excluir_permanente()
            else:
                self._excluir_para_lixeira()
            return True
        if ctrl and key in (Gdk.KEY_c, Gdk.KEY_C):
            self._copiar()
            return True
        if ctrl and key in (Gdk.KEY_x, Gdk.KEY_X):
            self._recortar()
            return True
        if ctrl and key in (Gdk.KEY_v, Gdk.KEY_V):
            self._colar()
            return True
        if ctrl and key in (Gdk.KEY_z, Gdk.KEY_Z):
            self._desfazer()
            return True
        if ctrl and key in (Gdk.KEY_a, Gdk.KEY_A):
            self._selecionar_tudo()
            return True
        if key == Gdk.KEY_BackSpace:
            self._voltar()
            return True
        return False

    # --- Diálogos auxiliares e fechamento ---
    def _confirmar(self, titulo: str, texto: str) -> bool:
        d = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=titulo,
        )
        d.get_style_context().add_class("exp")
        d.format_secondary_text(texto)
        resp = d.run()
        d.destroy()
        return resp == Gtk.ResponseType.YES

    def _aviso(self, titulo: str, texto: str):
        d = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK,
            text=titulo,
        )
        d.get_style_context().add_class("exp")
        d.format_secondary_text(texto)
        d.run()
        d.destroy()

    def _erro(self, titulo: str, texto: str):
        d = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=titulo,
        )
        d.get_style_context().add_class("exp")
        d.format_secondary_text(texto)
        d.run()
        d.destroy()

    def _solicitar_fechar(self):
        if self._tarefas_ativas:
            self._aviso(
                "Operação em andamento",
                "Ainda há uma tarefa de arquivo em execução. Aguarde concluir ou cancele antes de fechar.",
            )
            return True
        self._cancelar_listagem()
        for hid in self._vol_sinais:
            try:
                self._monitor_vol.disconnect(hid)
            except Exception:
                pass
        self._vol_sinais.clear()
        if self._vol_agendado:
            GLib.source_remove(self._vol_agendado)
            self._vol_agendado = 0
        self._thumbs.encerrar()
        self._store.clear()
        self._refs_uri.clear()
        self._itens_carregados = []
        self._chaves_nome.clear()
        self.destroy()
        GLib.timeout_add(1500, _devolver_memoria)
        talvez_sair(self)
        return False

    def _ao_fechar(self, _w, _ev):
        return self._solicitar_fechar()


def _hora_x11(win: Gtk.Window) -> int:
    """Hora do servidor X, para a janela nova vir para a frente com foco."""
    try:
        gi.require_version("GdkX11", "3.0")
        from gi.repository import GdkX11
        gw = win.get_window()
        # sem PROPERTY_CHANGE a consulta abaixo esperaria para sempre
        gw.set_events(gw.get_events() | Gdk.EventMask.PROPERTY_CHANGE_MASK)
        return GdkX11.x11_get_server_time(gw)
    except Exception:
        return Gdk.CURRENT_TIME


def abrir_janela(argv: list[str], inicio_id: str = "") -> JanelaExplorador:
    """Abre uma janela para '[--select] <caminho ou uri>'."""
    uri_inicial = URI_COMPUTADOR
    selecionar_uri = None
    args = list(argv)
    if len(args) >= 2 and args[0] == "--select":
        selecionar_uri = _normalizar_uri(args[1])
        pai = Gio.File.new_for_uri(selecionar_uri).get_parent()
        uri_inicial = pai.get_uri() if pai else URI_COMPUTADOR
    elif args:
        uri_inicial = _normalizar_uri(args[0])
        gf = Gio.File.new_for_uri(uri_inicial)
        caminho = gf.get_path()
        if caminho and os.path.isfile(caminho):  # recebeu um arquivo: mostra a pasta dele
            selecionar_uri = uri_inicial
            uri_inicial = gf.get_parent().get_uri()
    area_transferencia().manter()
    win = JanelaExplorador(uri_inicial, selecionar_uri=selecionar_uri)
    if inicio_id:
        win.set_startup_id(inicio_id)
    win.show_all()
    win.present_with_time(_hora_x11(win))
    return win


def preparar():
    GLib.set_prgname("win11-explorer")
    Gtk.init([])
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(),
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def main(argv: list[str] | None = None, app: Gio.Application | None = None, so_servico: bool = False):
    """app: instancia unica registrada pelo lancador; outras chamadas chegam pela acao 'abrir'."""
    global _residente, _servico
    preparar()
    if app is not None:
        app.connect("abrir-janela", lambda _a, args, sid: abrir_janela(list(args), sid) and None)
        import servico
        _servico = servico.Servico(app.get_dbus_connection())
        _residente = True
    if not so_servico:
        abrir_janela(sys.argv[1:] if argv is None else argv, os.environ.get("DESKTOP_STARTUP_ID", ""))
    Gtk.main()


if __name__ == "__main__":
    main()

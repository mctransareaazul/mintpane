#!/usr/bin/env python3
"""
Configurações — Interface unificada no estilo visual Windows 11 (GTK 3).
As telas internas são importadas sob demanda via open_subpage(modulo, chave)
seguindo o contrato em CONTRATO.md.
"""
import os
import sys
import shutil
import importlib
import subprocess
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GdkPixbuf, Gio, GLib, Pango

import ui
import remover_app
import tarefa_longa
import win11_backend as bk
try:
    from i18n import t as _t
except ImportError:
    def _t(texto):
        return texto


CSS = b"""
window.win11-settings,
window.win11-settings > box {
    background-color: #f3f3f3;
    background-image: none;
}
.win11-sidebar {
    background-color: #f3f3f3;
    background-image: none;
}
.win11-sidebar scrolledwindow,
.win11-sidebar viewport,
.win11-sidebar list {
    background-color: #f3f3f3;
    background-image: none;
    border: none;
    box-shadow: none;
}
.win11-sidebar list row {
    background-color: transparent;
    background-image: none;
    border: none;
    border-radius: 4px;
    padding: 2px 4px;
    margin: 1px 0;
    color: #1f1f1f;
}
.win11-sidebar list row:hover {
    background-color: #ececec;
}
.win11-sidebar list row:selected,
.win11-sidebar list row:selected:hover {
    background-color: #eaeaea;
    color: #1f1f1f;
}
.nav-indicator {
    background-color: transparent;
    border-radius: 2px;
}
.win11-sidebar list row:selected .nav-indicator {
    background-color: #0067c0;
}
entry.sidebar-search {
    background-color: #ffffff;
    border: 1px solid #e5e5e5;
    border-bottom: 1px solid #8a8a8a;
    border-radius: 4px;
    padding: 5px 8px;
    box-shadow: none;
}
entry.sidebar-search:focus {
    border-bottom: 2px solid #0067c0;
}
scrolledwindow.win11-content,
scrolledwindow.win11-content > viewport,
viewport.win11-viewport,
.win11-content-box {
    background-color: #f3f3f3;
    background-image: none;
    border: none;
    box-shadow: none;
}
.win11-content-box {
    padding: 20px 24px 20px 24px;
}
.win11-divider {
    background-color: #e5e5e5;
    min-width: 1px;
}
.page-title {
    font-size: 26px;
    font-weight: 600;
    color: #1f1f1f;
}
.page-subtitle {
    font-size: 13px;
    color: #5f5f5f;
}
.section-title {
    font-size: 14px;
    font-weight: 600;
    color: #1f1f1f;
}
.card-title {
    font-size: 14px;
    font-weight: 600;
    color: #1f1f1f;
}
.card-subtitle {
    font-size: 12px;
    color: #5f5f5f;
}
.loading-label {
    font-size: 13px;
    color: #5f5f5f;
}
.subpage-parent-hint {
    font-size: 11px;
    color: #5f5f5f;
}
frame.settings-card,
button.settings-card {
    background-color: #ffffff;
    background-image: none;
    border: 1px solid #e5e5e5;
    border-radius: 4px;
    box-shadow: none;
    padding: 0;
    margin: 0;
}
frame.settings-card > border {
    border: none;
    padding: 0;
}
button.settings-card:hover {
    background-color: #f9f9f9;
    border-color: #d6d6d6;
}
button.settings-card:active {
    background-color: #f2f2f2;
}
button.win11-btn {
    background-color: #ffffff;
    background-image: none;
    border: 1px solid #d4d4d4;
    border-radius: 4px;
    padding: 5px 12px;
    color: #1f1f1f;
    box-shadow: none;
}
button.win11-btn:hover {
    background-color: #eaeaea;
    border-color: #0067c0;
}
button.win11-btn-primary {
    background-color: #0067c0;
    background-image: none;
    border: 1px solid #005a9e;
    color: #ffffff;
}
button.win11-btn-primary:hover {
    background-color: #005a9e;
    border-color: #004e8c;
}
button.win11-btn-danger {
    background-color: #c42b1c;
    background-image: none;
    border: 1px solid #a82215;
    color: #ffffff;
}
button.win11-btn-danger:hover {
    background-color: #a82215;
    border-color: #8f1c11;
}
button.breadcrumb-btn {
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
    padding: 2px 4px;
    color: #5f5f5f;
    font-size: 20px;
    font-weight: 600;
}
button.breadcrumb-btn:hover {
    color: #0067c0;
    background-color: transparent;
}
.breadcrumb-sep {
    font-size: 20px;
    color: #8a8a8a;
    padding: 0 2px;
}
.breadcrumb-current {
    font-size: 20px;
    font-weight: 600;
    color: #1f1f1f;
}
button.back-btn {
    background-color: transparent;
    background-image: none;
    border: none;
    border-radius: 4px;
    box-shadow: none;
    padding: 4px 8px;
    color: #1f1f1f;
}
button.back-btn:hover {
    background-color: #e5e5e5;
}
list.apps-list,
list.apps-list row {
    background-color: #ffffff;
    border-bottom: 1px solid #efefef;
}
list.apps-list row:hover {
    background-color: #f7f9fc;
}
"""

# Índice estático de subtelas para busca na barra lateral (SEM importar os módulos!)
# (modulo, chave, pagina_pai, titulo, icone, palavras_chave)
SUBPAGE_INDEX = [
    # Sistema
    ("pg_sistema", "tela", "Sistema", "Tela", "video-display", "resolução monitor brilho hdmi escala orientação"),
    ("pg_sistema", "som", "Sistema", "Som", "audio-volume-high", "volume áudio microfone saída entrada mudo alto-falante"),
    ("pg_sistema", "notificacoes", "Sistema", "Notificações", "preferences-system-notifications", "alertas avisos não perturbe banner"),
    ("pg_sistema", "energia", "Sistema", "Energia e bateria", "battery", "suspender bateria tampa economia energia desligar tela"),
    ("pg_sistema", "armazenamento", "Sistema", "Armazenamento", "drive-harddisk", "disco espaço limpeza lixeira arquivos"),
    ("pg_sistema", "multitarefa", "Sistema", "Multitarefa", "preferences-system-windows", "janelas dividir área de trabalho virtual atalhos"),
    ("pg_conta_hora", "recuperacao", "Sistema", "Recuperação", "system-reboot", "backup restaurar sistema ponto restauração"),
    # Bluetooth e dispositivos
    ("pg_dispositivos", "bluetooth", "Bluetooth e dispositivos", "Bluetooth e dispositivos", "bluetooth", "parear fone caixa som celular"),
    ("pg_dispositivos", "impressoras", "Bluetooth e dispositivos", "Impressoras e scanners", "printer", "imprimir scanner fila papel"),
    ("pg_dispositivos", "mouse", "Bluetooth e dispositivos", "Mouse", "input-mouse", "ponteiro cursor velocidade botões clique"),
    ("pg_dispositivos", "touchpad", "Bluetooth e dispositivos", "Touchpad", "input-touchpad", "toque gestos rolagem notebook"),
    ("pg_dispositivos", "teclado", "Bluetooth e dispositivos", "Teclado", "input-keyboard", "abnt2 teclas repetição atalhos"),
    ("pg_dispositivos", "usb", "Bluetooth e dispositivos", "USB", "drive-removable-media", "pendrive dispositivos conectados portas"),
    # Rede e internet
    ("pg_rede", "wifi", "Rede e internet", "Wi-Fi", "network-wireless", "sem fio redes disponíveis conectar senha"),
    ("pg_rede", "redes_conhecidas", "Rede e internet", "Gerenciar redes conhecidas", "network-wireless", "senhas salvas esquecer rede"),
    ("pg_rede", "propriedades", "Rede e internet", "Propriedades", "network-workgroup", "ip dns mac gateway endereço"),
    ("pg_rede", "ethernet", "Rede e internet", "Ethernet", "network-wired", "cabo rede local lan"),
    ("pg_rede", "aviao", "Rede e internet", "Modo avião", "airplane-mode", "desativar rádios sem fio"),
    ("pg_rede", "hotspot", "Rede e internet", "Hotspot móvel", "network-wireless-hotspot", "compartilhar internet roteador"),
    ("pg_rede", "vpn", "Rede e internet", "VPN", "network-vpn", "rede privada virtual túnel"),
    ("pg_rede", "firewall", "Rede e internet", "Firewall", "security-high", "proteção segurança ufw portas"),
    ("pg_rede", "diagnostico", "Rede e internet", "Diagnóstico de rede", "network-transmit-receive", "ping testar conexão internet"),
    # Personalização
    ("pg_pessoal", "fundo", "Personalização", "Tela de fundo", "preferences-desktop-wallpaper", "papel de parede foto imagem desktop"),
    ("pg_pessoal", "cores", "Personalização", "Cores", "preferences-desktop-color", "destaque azul tema claro escuro"),
    ("pg_pessoal", "temas", "Personalização", "Temas", "preferences-desktop-theme", "aparência estilo ícones cursor"),
    ("pg_pessoal", "barra", "Personalização", "Barra de tarefas", "preferences-desktop", "painel ocultar relógio ícones"),
    ("pg_pessoal", "iniciar", "Personalização", "Iniciar", "view-app-grid", "menu iniciar fixados aplicativos"),
    ("pg_pessoal", "bloqueio", "Personalização", "Tela de bloqueio", "system-lock-screen", "descanso de tela senha bloquear"),
    ("pg_pessoal", "fontes", "Personalização", "Fontes", "preferences-desktop-font", "letra texto tamanho fonte"),
    # Contas
    ("pg_conta_hora", "suas_informacoes", "Contas", "Suas informações", "avatar-default", "perfil nome foto conta"),
    ("pg_conta_hora", "entrada", "Contas", "Opções de entrada", "dialog-password", "senha alterar bloqueio login"),
    ("pg_conta_hora", "outros_usuarios", "Contas", "Outros usuários", "system-users", "família criar adicionar remover conta"),
    # Hora e idioma
    ("pg_conta_hora", "data_hora", "Hora e idioma", "Data e hora", "preferences-system-time", "relógio fuso horário automático"),
    ("pg_conta_hora", "idioma", "Hora e idioma", "Idioma e região", "preferences-desktop-locale", "português brasil teclado formato"),
    # Acessibilidade
    ("pg_conta_hora", "acessibilidade", "Acessibilidade", "Acessibilidade", "preferences-desktop-accessibility", "zoom contraste tamanho texto leitor tela"),
    # Atualização do Sistema
    ("pg_conta_hora", "atualizacoes", "Atualização do Sistema", "Atualizações do sistema", "system-software-update", "update segurança pacotes verificar"),
    ("pg_conta_hora", "drivers", "Atualização do Sistema", "Drivers", "drive-harddisk", "placa de vídeo wifi som hardware"),
]

_DEFAULT_APP_CATEGORIES = [
    ("Navegador da Web", "Aplicativo padrão para abrir links e sites", "web-browser", ("x-scheme-handler/http", "x-scheme-handler/https")),
    ("E-mail", "Aplicativo padrão para abrir endereços de e-mail", "mail-client", ("x-scheme-handler/mailto",)),
    ("Música", "Reprodutor padrão de arquivos de áudio", "audio-x-generic", ("audio/mpeg",)),
    ("Vídeo", "Reprodutor padrão de arquivos de vídeo", "video-x-generic", ("video/mp4",)),
    ("Fotos", "Visualizador padrão de imagens", "image-x-generic", ("image/jpeg",)),
    ("Editor de texto", "Aplicativo padrão para abrir arquivos de texto", "text-x-generic", ("text/plain",)),
]


def _safe_icon_image(icon_value, size=26):
    if icon_value and os.path.isabs(icon_value) and os.path.isfile(icon_value):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_value, size, size, True)
            return Gtk.Image.new_from_pixbuf(pb)
        except Exception:
            pass
    ic = Gtk.Image.new_from_icon_name(icon_value or "application-x-executable", Gtk.IconSize.LARGE_TOOLBAR)
    ic.set_pixel_size(size)
    return ic


def _subpage_parent_for(modulo, chave):
    for m, k, parent, title, _icon, _kw in SUBPAGE_INDEX:
        if m == modulo and k == chave:
            return parent, title
    return None, chave.replace("_", " ").capitalize()


class Win11SettingsApp(Gtk.Window):
    def __init__(self, initial_target=None):
        super().__init__(title=_t("Configurações"))
        self.set_default_size(980, 640)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name("preferences-system")
        self.get_style_context().add_class("win11-settings")

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

        self._page_token = 0
        self._current_page_name = "Sistema"
        self._current_subpage = None
        self._history = []
        self._suppress_nav = False

        # (label, icon, builder, search_keywords)
        self.nav_items = [
            ("Sistema", "computer", self.build_sistema, "tela resolução monitor hdmi som volume áudio notificações energia brilho bateria armazenamento multitarefa tarefas recuperação"),
            ("Bluetooth e dispositivos", "bluetooth", self.build_dispositivos, "hardware gerenciador dispositivos impressora mouse touchpad teclado usb"),
            ("Rede e internet", "network-wireless", self.build_rede, "wifi wi-fi cabo ethernet avião hotspot vpn firewall diagnóstico internet conexão"),
            ("Personalização", "preferences-desktop-wallpaper", self.build_personalizacao, "papel de parede fundo tema cores fontes barra de tarefas iniciar bloqueio lixeira este computador"),
            ("Aplicativos", "system-software-install", self.build_aplicativos, "programas instalar desinstalar apps flatpak pacotes padrão navegador email música vídeo fotos texto loja"),
            ("Contas", "system-users", self.build_contas, "usuário senha administrador família conta informações entrada login"),
            ("Hora e idioma", "preferences-system-time", self.build_hora, "data hora relógio fuso idioma região português"),
            ("Acessibilidade", "preferences-desktop-accessibility", self.build_acessibilidade, "zoom contraste alto contraste leitor tela teclado virtual acessibilidade"),
            ("Atualização do Sistema", "system-software-update", self.build_atualizacao, "update segurança drivers vídeo atualizar"),
            ("Sobre", "dialog-information", self.build_sobre, "sobre pc sistema linux mint versão processador cpu ram memória disco"),
        ]

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.add(root)

        # Left Sidebar (uniform #f3f3f3 from top to bottom)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sidebar.get_style_context().add_class("win11-sidebar")
        sidebar.set_size_request(255, -1)
        sidebar.set_margin_start(12)
        sidebar.set_margin_end(12)
        sidebar.set_margin_top(16)
        sidebar.set_margin_bottom(14)

        prof = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        prof.set_margin_start(4)
        face_path = os.path.expanduser("~/.face")
        pimg = _safe_icon_image(face_path if os.path.isfile(face_path) else "avatar-default", 38)
        ptxt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        uname = os.environ.get("USER", "Usuário").capitalize()
        ul = Gtk.Label(label=uname, xalign=0)
        ul.get_style_context().add_class("card-title")
        us = Gtk.Label(label=_t("Conta Local"), xalign=0)
        us.get_style_context().add_class("card-subtitle")
        ptxt.pack_start(ul, False, False, 0)
        ptxt.pack_start(us, False, False, 0)
        prof.pack_start(pimg, False, False, 0)
        prof.pack_start(ptxt, True, True, 0)
        sidebar.pack_start(prof, False, False, 0)

        self.nav_search = Gtk.SearchEntry()
        self.nav_search.get_style_context().add_class("sidebar-search")
        self.nav_search.set_placeholder_text(_t("Localizar uma configuração"))
        self.nav_search.connect("search-changed", self._on_nav_search_changed)
        sidebar.pack_start(self.nav_search, False, False, 2)

        self.nav_list = Gtk.ListBox()
        self.nav_list.set_selection_mode(Gtk.SelectionMode.SINGLE)

        for idx, (label, icon, _builder, keywords) in enumerate(self.nav_items):
            row = Gtk.ListBoxRow()
            row.is_subpage = False
            row.idx = idx
            disp_label = _t(label)
            row.search_text = f"{label} {disp_label} {keywords}".lower()
            hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            hb.set_margin_start(4)
            hb.set_margin_end(8)
            hb.set_margin_top(6)
            hb.set_margin_bottom(6)

            indicator = Gtk.Box()
            indicator.get_style_context().add_class("nav-indicator")
            indicator.set_size_request(3, 18)
            indicator.set_valign(Gtk.Align.CENTER)
            hb.pack_start(indicator, False, False, 0)

            ic = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU)
            ic.set_pixel_size(18)
            lb = Gtk.Label(label=disp_label, xalign=0)
            lb.set_ellipsize(Pango.EllipsizeMode.END)
            hb.pack_start(ic, False, False, 0)
            hb.pack_start(lb, True, True, 0)
            row.add(hb)
            self.nav_list.add(row)

        # Subpage search rows (static index, no module imports!)
        for modulo, chave, parent_label, title, icon, keywords in SUBPAGE_INDEX:
            row = Gtk.ListBoxRow()
            row.is_subpage = True
            row.modulo = modulo
            row.chave = chave
            row.parent_label = parent_label
            disp_title = _t(title)
            disp_parent = _t(parent_label)
            row.search_text = f"{title} {disp_title} {parent_label} {disp_parent} {keywords}".lower()
            hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            hb.set_margin_start(14)
            hb.set_margin_end(8)
            hb.set_margin_top(4)
            hb.set_margin_bottom(4)

            ic = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU)
            ic.set_pixel_size(16)
            tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            tl = Gtk.Label(label=disp_title, xalign=0)
            tl.set_ellipsize(Pango.EllipsizeMode.END)
            pl = Gtk.Label(label=disp_parent, xalign=0)
            pl.get_style_context().add_class("subpage-parent-hint")
            pl.set_ellipsize(Pango.EllipsizeMode.END)
            tb.pack_start(tl, False, False, 0)
            tb.pack_start(pl, False, False, 0)
            hb.pack_start(ic, False, False, 0)
            hb.pack_start(tb, True, True, 0)
            row.add(hb)
            self.nav_list.add(row)

        self.nav_list.set_filter_func(self._nav_filter_func)
        self.nav_list.connect("row-selected", self.on_nav)
        self.nav_list.connect("row-activated", self._on_nav_activated)

        nscroll = Gtk.ScrolledWindow()
        nscroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        nscroll.add(self.nav_list)
        sidebar.pack_start(nscroll, True, True, 0)

        sidebar_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        sidebar_wrap.get_style_context().add_class("win11-sidebar")
        sidebar_wrap.pack_start(sidebar, True, True, 0)
        root.pack_start(sidebar_wrap, False, False, 0)

        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep.get_style_context().add_class("win11-divider")
        root.pack_start(sep, False, False, 0)

        # Right Scrollable Area (use padding on page_box and paint viewport #f3f3f3)
        self.content_scroll = Gtk.ScrolledWindow()
        self.content_scroll.get_style_context().add_class("win11-content")
        self.content_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.page_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.page_box.get_style_context().add_class("win11-content-box")
        self.content_scroll.add(self.page_box)
        vp = self.content_scroll.get_child()
        if vp is not None:
            vp.get_style_context().add_class("win11-viewport")
        root.pack_start(self.content_scroll, True, True, 0)

        # Impede fechar durante instalação/remoção em andamento (preserva hook de vídeo de pg_sistema)
        self.connect("delete-event", self._on_delete_event)

        # Alt+Left goes back
        self.connect("key-press-event", self._on_key_press)

        if initial_target:
            self._open_initial_target(initial_target)
        else:
            first_row = self.nav_list.get_row_at_index(0)
            if first_row is not None:
                self.nav_list.select_row(first_row)

    def _on_delete_event(self, _widget, _event):
        if tarefa_longa.ativa():
            ui.info(
                self,
                "Operação em andamento",
                "Aguarde: há uma instalação ou remoção em andamento.",
            )
            return True
        return False

    def _on_key_press(self, _widget, event):
        if (event.state & Gdk.ModifierType.MOD1_MASK) and event.keyval == Gdk.KEY_Left:
            if self._current_subpage is not None or self._history:
                self._go_back()
                return True
        return False

    def _open_initial_target(self, target):
        target = str(target).strip()
        if ":" in target:
            modulo, chave = target.split(":", 1)
            modulo = modulo.strip()
            chave = chave.strip()
            parent_label, _title = _subpage_parent_for(modulo, chave)
            if parent_label:
                self._highlight_nav_by_name(parent_label)
                self._current_page_name = parent_label
            self.open_subpage(modulo, chave)
            return

        low = target.lower()
        for idx, (label, _icon, _builder, _kw) in enumerate(self.nav_items):
            if label.lower() == low:
                row = self.nav_list.get_row_at_index(idx)
                if row is not None:
                    self.nav_list.select_row(row)
                return
        for idx, (label, _icon, _builder, _kw) in enumerate(self.nav_items):
            if low in label.lower():
                row = self.nav_list.get_row_at_index(idx)
                if row is not None:
                    self.nav_list.select_row(row)
                return
        first_row = self.nav_list.get_row_at_index(0)
        if first_row is not None:
            self.nav_list.select_row(first_row)

    def _nav_filter_func(self, row):
        q = self.nav_search.get_text().strip().lower()
        if not q:
            return not getattr(row, "is_subpage", False)
        return q in row.search_text

    def _on_nav_search_changed(self, _entry):
        self.nav_list.invalidate_filter()

    def _highlight_nav_by_name(self, name):
        for idx, (label, _icon, _builder, _kw) in enumerate(self.nav_items):
            if label == name:
                row = self.nav_list.get_row_at_index(idx)
                if row is not None:
                    self._suppress_nav = True
                    try:
                        self.nav_list.select_row(row)
                    finally:
                        self._suppress_nav = False
                return

    def select_page_by_name(self, name):
        for idx, (label, _icon, _builder, _kw) in enumerate(self.nav_items):
            if label == name:
                self._history.clear()
                self._current_subpage = None
                self._current_page_name = label
                row = self.nav_list.get_row_at_index(idx)
                if row is not None:
                    self._suppress_nav = True
                    try:
                        self.nav_list.select_row(row)
                    finally:
                        self._suppress_nav = False
                self.nav_items[idx][2]()
                self.page_box.show_all()
                return

    def _mark_dead_recursive(self, widget):
        widget._win11_dead = True
        if isinstance(widget, Gtk.Container):
            for ch in widget.get_children():
                self._mark_dead_recursive(ch)

    def _reset_page_box(self):
        self._page_token += 1
        for c in self.page_box.get_children():
            self._mark_dead_recursive(c)
            self.page_box.remove(c)
            c.destroy()
        ui.devolver_memoria()
        return self._page_token

    def clear_page(self, title, subtitle):
        self._current_subpage = None
        token = self._reset_page_box()
        tl = Gtk.Label(label=_t(title), xalign=0)
        tl.get_style_context().add_class("page-title")
        sl = Gtk.Label(label=_t(subtitle), xalign=0)
        sl.get_style_context().add_class("page-subtitle")
        sl.set_margin_bottom(6)
        self.page_box.pack_start(tl, False, False, 0)
        self.page_box.pack_start(sl, False, False, 0)
        return token

    def _build_breadcrumb(self, parent_label, current_title):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        bar.set_margin_bottom(4)

        back_btn = Gtk.Button()
        back_btn.get_style_context().add_class("back-btn")
        back_btn.set_relief(Gtk.ReliefStyle.NONE)
        back_btn.set_tooltip_text(_t("Voltar (Alt+Esquerda)"))
        back_img = Gtk.Image.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.MENU)
        back_btn.add(back_img)
        back_btn.connect("clicked", lambda *_: self._go_back())
        bar.pack_start(back_btn, False, False, 0)

        parent_btn = Gtk.Button(label=_t(parent_label))
        parent_btn.get_style_context().add_class("breadcrumb-btn")
        parent_btn.set_relief(Gtk.ReliefStyle.NONE)
        parent_btn.connect("clicked", lambda *_: self.select_page_by_name(parent_label))
        bar.pack_start(parent_btn, False, False, 0)

        sep = Gtk.Label(label="›")
        sep.get_style_context().add_class("breadcrumb-sep")
        bar.pack_start(sep, False, False, 0)

        cur_lbl = Gtk.Label(label=_t(current_title), xalign=0)
        cur_lbl.get_style_context().add_class("breadcrumb-current")
        cur_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        bar.pack_start(cur_lbl, True, True, 0)
        return bar

    def _go_back(self):
        if self._history:
            prev_kind, prev_arg = self._history.pop()
            if prev_kind == "subpage":
                modulo, chave = prev_arg
                self.open_subpage(modulo, chave, _push_history=False)
                return
            if prev_kind == "page":
                self.select_page_by_name(prev_arg)
                return
        self.select_page_by_name(self._current_page_name)

    def reload_page(self):
        """Recarrega a tela atual (seja subpágina ou página principal)."""
        if self._current_subpage is not None:
            modulo, chave = self._current_subpage
            self.open_subpage(modulo, chave, _push_history=False)
        else:
            self.select_page_by_name(self._current_page_name)

    def open_subpage(self, modulo, chave, _push_history=True):
        """Abre uma subpágina de settings-lib/<modulo>.py via import preguiçoso."""
        if _push_history:
            if self._current_subpage is not None:
                if self._current_subpage != (modulo, chave):
                    self._history.append(("subpage", self._current_subpage))
            else:
                self._history.append(("page", self._current_page_name))

        parent_label, fallback_title = _subpage_parent_for(modulo, chave)
        if not parent_label:
            parent_label = self._current_page_name
        else:
            self._current_page_name = parent_label
            self._highlight_nav_by_name(parent_label)

        self._reset_page_box()
        self._current_subpage = (modulo, chave)

        try:
            mod = importlib.import_module(modulo)
            pages = getattr(mod, "PAGES", {})
            if chave not in pages:
                raise KeyError(f"Tela '{chave}' não encontrada em '{modulo}'.")
            title, subtitle, build_fn = pages[chave]
        except Exception as e:
            bc = self._build_breadcrumb(parent_label, fallback_title)
            self.page_box.pack_start(bc, False, False, 0)
            self.page_box.pack_start(
                ui.make_card(
                    "Não foi possível abrir esta tela",
                    f"Ocorreu um problema ao carregar '{fallback_title}': {e}",
                    "dialog-warning",
                ),
                False, False, 0,
            )
            self.page_box.pack_start(
                ui.button("Voltar", lambda *_: self._go_back()),
                False, False, 4,
            )
            self.page_box.show_all()
            return

        bc = self._build_breadcrumb(parent_label, title)
        self.page_box.pack_start(bc, False, False, 0)
        if subtitle:
            sl = Gtk.Label(label=subtitle, xalign=0)
            sl.get_style_context().add_class("page-subtitle")
            sl.set_margin_bottom(6)
            self.page_box.pack_start(sl, False, False, 0)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.page_box.pack_start(body, True, True, 0)

        try:
            build_fn(self, body)
        except Exception as e:
            for c in body.get_children():
                self._mark_dead_recursive(c)
                body.remove(c)
                c.destroy()
            body.pack_start(
                ui.make_card(
                    "Erro ao exibir esta tela",
                    str(e),
                    "dialog-error",
                ),
                False, False, 0,
            )
        self.page_box.show_all()

    def _on_nav_activated(self, lb, row):
        if row is None or self._suppress_nav:
            return
        if self._current_subpage is not None and not getattr(row, "is_subpage", False) and row == lb.get_selected_row():
            self.on_nav(lb, row)

    def on_nav(self, _lb, row):
        if row is None or self._suppress_nav:
            return
        if getattr(row, "is_subpage", False):
            self.open_subpage(row.modulo, row.chave)
            return
        self._history.clear()
        self._current_subpage = None
        label, _icon, builder, _kw = self.nav_items[row.idx]
        self._current_page_name = label
        builder()
        self.page_box.show_all()

    def launch(self, cmd):
        try:
            subprocess.Popen(list(cmd), start_new_session=True)
        except (FileNotFoundError, OSError) as e:
            ui.error(self, "Não foi possível abrir o utilitário", str(e))

    def _sub_card(self, title, subtitle, icon, modulo, chave):
        return ui.make_card(
            _t(title),
            _t(subtitle),
            icon,
            on_click=lambda *_: self.open_subpage(modulo, chave),
        )

    # --- 1. SISTEMA ---
    def build_sistema(self):
        self.clear_page("Sistema", "Tela, som, notificações, energia, armazenamento e sobre")

        quick_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.page_box.pack_start(quick_box, False, False, 0)

        self.page_box.pack_start(ui.section(_t("Configurações do sistema")), False, False, 0)
        cards = [
            ("Tela", "Monitores, brilho, escala e resolução", "video-display", "pg_sistema", "tela"),
            ("Som", "Volume, dispositivos de saída e microfone", "audio-volume-high", "pg_sistema", "som"),
            ("Notificações", "Alertas de aplicativos e não perturbe", "preferences-system-notifications", "pg_sistema", "notificacoes"),
            ("Energia e bateria", "Suspensão, brilho e economia de energia", "battery", "pg_sistema", "energia"),
            ("Armazenamento", "Espaço em disco, limpeza e arquivos temporários", "drive-harddisk", "pg_sistema", "armazenamento"),
            ("Multitarefa", "Janelas, áreas de trabalho virtuais e ajustes", "preferences-system-windows", "pg_sistema", "multitarefa"),
        ]
        for t, s, ic, mod, key in cards:
            self.page_box.pack_start(self._sub_card(t, s, ic, mod, key), False, False, 0)

        self.page_box.pack_start(
            ui.make_card(
                _t("Solução de problemas"),
                _t("Abrir o Gerenciador de Tarefas para ver processos e uso de memória"),
                "utilities-system-monitor",
                on_click=lambda *_: self.launch([os.path.expanduser("~/.local/bin/win11-tarefas")]),
            ),
            False, False, 0,
        )
        self.page_box.pack_start(
            self._sub_card(
                "Recuperação",
                "Backup e restauração do sistema",
                "system-reboot",
                "pg_conta_hora",
                "recuperacao",
            ),
            False, False, 0,
        )
        self.page_box.pack_start(
            ui.make_card(
                _t("Sobre"),
                _t("Especificações do dispositivo e informações do sistema"),
                "dialog-information",
                on_click=lambda *_: self.select_page_by_name("Sobre"),
            ),
            False, False, 0,
        )

        def _work():
            vol, muted = bk.get_volume()
            bl = bk.get_brightness()
            return vol, muted, bl

        def _done(res, _err):
            if not ui.alive(quick_box) or res is None:
                return
            vol, muted, bl = res
            quick_box.pack_start(
                ui.slider_row(
                    _t("Volume rápido"),
                    _t("Silenciado") if muted else _t("Ajuste o volume principal"),
                    "multimedia-volume-control",
                    vol,
                    0,
                    100,
                    2,
                    lambda v: bk.set_volume(v)[0] == 0,
                ),
                False, False, 0,
            )
            if bl is not None:
                pct, _cur, _mx = bl
                quick_box.pack_start(
                    ui.slider_row(
                        _t("Brilho da tela"),
                        _t("Ajuste rápido do brilho do monitor"),
                        "display-brightness",
                        max(5, pct),
                        5,
                        100,
                        5,
                        lambda v: bk.set_brightness(v)[0] == 0,
                    ),
                    False, False, 0,
                )
            quick_box.show_all()

        ui.run_bg(_work, _done)

    # --- 2. BLUETOOTH E DISPOSITIVOS ---
    def build_dispositivos(self):
        self.clear_page(
            "Bluetooth e dispositivos",
            "Gerenciador de Dispositivos, Bluetooth, impressoras, mouse e teclado",
        )

        cards = [
            ("Bluetooth", "Parear fones, caixas de som e celulares", "bluetooth", "pg_dispositivos", "bluetooth"),
            ("Impressoras e scanners", "Adicionar e gerenciar impressoras", "printer", "pg_dispositivos", "impressoras"),
            ("Mouse", "Velocidade do ponteiro e botões", "input-mouse", "pg_dispositivos", "mouse"),
            ("Touchpad", "Toque para clicar, rolagem e gestos", "input-touchpad", "pg_dispositivos", "touchpad"),
            ("Teclado", "Idioma ABNT2, repetição e atalhos", "input-keyboard", "pg_dispositivos", "teclado"),
            ("USB", "Dispositivos e portas USB conectadas", "drive-removable-media", "pg_dispositivos", "usb"),
        ]
        for t, s, ic, mod, key in cards:
            self.page_box.pack_start(self._sub_card(t, s, ic, mod, key), False, False, 0)

        self.page_box.pack_start(ui.section("Gerenciador de Dispositivos (Hardware conectado)"), False, False, 0)
        tree_container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tree_container.pack_start(ui.loading("Carregando dispositivos de hardware..."), False, False, 0)
        self.page_box.pack_start(tree_container, False, False, 4)

        def _done(tree_data, _err):
            if not ui.alive(tree_container):
                return
            for c in tree_container.get_children():
                tree_container.remove(c)
                c.destroy()
            if not tree_data:
                tree_container.pack_start(
                    ui.make_card("Sem informações", "Não foi possível ler os dispositivos.", "dialog-warning"),
                    False, False, 0,
                )
                tree_container.show_all()
                return
            store = Gtk.TreeStore(str)
            for cat, items in tree_data.items():
                parent = store.append(None, [f"{cat} ({len(items)})"])
                for item in (items or ["Nenhum dispositivo detectado"]):
                    store.append(parent, [item])
            tv = Gtk.TreeView(model=store)
            tv.set_headers_visible(False)
            col = Gtk.TreeViewColumn("Dispositivos", Gtk.CellRendererText(), text=0)
            tv.append_column(col)
            tv.expand_all()

            tscroll = Gtk.ScrolledWindow()
            tscroll.set_min_content_height(210)
            tscroll.set_shadow_type(Gtk.ShadowType.ETCHED_IN)
            tscroll.add(tv)
            tree_container.pack_start(tscroll, False, False, 0)
            tree_container.show_all()

        ui.run_bg(bk.get_device_manager_tree, _done)

    # --- 3. REDE E INTERNET ---
    def build_rede(self):
        self.clear_page("Rede e internet", "Wi-Fi, Ethernet, VPN, firewall e diagnóstico de rede")

        cards = [
            ("Wi-Fi", "Conectar a redes sem fio e ligar/desligar o rádio", "network-wireless", "pg_rede", "wifi"),
            ("Gerenciar redes conhecidas", "Redes salvas e conexão automática", "network-wireless", "pg_rede", "redes_conhecidas"),
            ("Propriedades", "Endereço IP, DNS, gateway e detalhes da conexão", "network-workgroup", "pg_rede", "propriedades"),
            ("Ethernet", "Configurações da conexão por cabo", "network-wired", "pg_rede", "ethernet"),
            ("Modo avião", "Interromper todas as conexões sem fio", "airplane-mode", "pg_rede", "aviao"),
            ("Hotspot móvel", "Compartilhar sua conexão com outros dispositivos", "network-wireless-hotspot", "pg_rede", "hotspot"),
            ("VPN", "Redes privadas virtuais", "network-vpn", "pg_rede", "vpn"),
            ("Firewall", "Proteção de rede do computador", "security-high", "pg_rede", "firewall"),
            ("Diagnóstico de rede", "Testar conectividade com o roteador e internet", "network-transmit-receive", "pg_rede", "diagnostico"),
        ]
        for t, s, ic, mod, key in cards:
            self.page_box.pack_start(self._sub_card(t, s, ic, mod, key), False, False, 0)

    # --- 4. PERSONALIZAÇÃO ---
    def build_personalizacao(self):
        self.clear_page("Personalização", "Tela de fundo, cores, temas, barra de tarefas e ícones")

        cards = [
            ("Tela de fundo", "Papel de parede e imagens do computador", "preferences-desktop-wallpaper", "pg_pessoal", "fundo"),
            ("Cores", "Cor de destaque e modo claro ou escuro", "preferences-desktop-color", "pg_pessoal", "cores"),
            ("Temas", "Estilo visual, ícones e cursor do mouse", "preferences-desktop-theme", "pg_pessoal", "temas"),
            ("Barra de tarefas", "Tamanho, posição, comportamento e ícones", "preferences-desktop", "pg_pessoal", "barra"),
            ("Iniciar", "Preferências do Menu Iniciar", "view-app-grid", "pg_pessoal", "iniciar"),
            ("Tela de bloqueio", "Descanso de tela e bloqueio automático", "system-lock-screen", "pg_pessoal", "bloqueio"),
            ("Fontes", "Estilo e tamanho do texto do sistema", "preferences-desktop-font", "pg_pessoal", "fontes"),
        ]
        for t, s, ic, mod, key in cards:
            self.page_box.pack_start(self._sub_card(t, s, ic, mod, key), False, False, 0)

        self.page_box.pack_start(ui.section("Ícones da área de trabalho"), False, False, 0)
        toggles_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.page_box.pack_start(toggles_box, False, False, 0)

        src_desktop = os.path.expanduser("~/.local/share/applications/win11-este-computador.desktop")

        def _work():
            rc, out, _ = ui.run(["xdg-user-dir", "DESKTOP"])
            desktop_dir = out.strip() if (rc == 0 and out.strip()) else os.path.expanduser("~/Desktop")
            dst_desktop = os.path.join(desktop_dir, "Este Computador.desktop")
            return (
                desktop_dir,
                dst_desktop,
                os.path.isfile(dst_desktop),
                bk.get_desktop_icon_visible("show-trash"),
            )

        def _done(res, _err):
            if not ui.alive(toggles_box) or res is None:
                return
            desktop_dir, dst_desktop, show_pc, show_trash = res

            def _toggle_este_computador(st):
                if st:
                    if not os.path.isfile(src_desktop):
                        raise RuntimeError('Atalho de origem "win11-este-computador.desktop" não encontrado.')
                    os.makedirs(desktop_dir, exist_ok=True)
                    shutil.copyfile(src_desktop, dst_desktop)
                    os.chmod(dst_desktop, 0o755)
                    return True
                if not os.path.exists(dst_desktop):
                    return True
                if not os.path.isfile(src_desktop):
                    raise RuntimeError('Não foi possível confirmar a origem de "Este Computador.desktop".')
                our_exec = None
                dst_exec = None
                with open(src_desktop, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if line.startswith("Exec="):
                            our_exec = line.strip()
                            break
                with open(dst_desktop, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if line.startswith("Exec="):
                            dst_exec = line.strip()
                            break
                if not our_exec or dst_exec != our_exec:
                    raise RuntimeError('O arquivo "Este Computador.desktop" na Área de Trabalho não pertence ao sistema e não foi removido.')
                os.remove(dst_desktop)
                return True

            toggles_box.pack_start(
                ui.switch_row(
                    'Mostrar "Este Computador"',
                    "Exibir o ícone de computador na área de trabalho",
                    "computer",
                    show_pc,
                    _toggle_este_computador,
                ),
                False, False, 0,
            )
            toggles_box.pack_start(
                ui.switch_row(
                    'Mostrar "Lixeira"',
                    "Exibir o ícone da Lixeira na área de trabalho",
                    "user-trash",
                    show_trash,
                    lambda st: bk.set_desktop_icon_visible("show-trash", st)[0] == 0,
                ),
                False, False, 0,
            )
            toggles_box.show_all()

        ui.run_bg(_work, _done)

    # --- 5. APLICATIVOS (Lista instalada + Programas padrão + Loja) ---
    def build_aplicativos(self):
        self.clear_page("Aplicativos", "Aplicativos instalados, programas padrão e Loja de Aplicativos")

        self.page_box.pack_start(
            ui.make_card(
                "Loja de Aplicativos",
                "Procurar e instalar novos programas com segurança",
                "system-software-install",
                on_click=lambda *_: self.launch(["mintinstall"]),
            ),
            False, False, 0,
        )

        self.page_box.pack_start(ui.section("Programas padrão"), False, False, 0)
        self._build_default_apps_section(self.page_box)

        self.page_box.pack_start(ui.section("Aplicativos instalados"), False, False, 0)
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Carregando aplicativos...")
        self.page_box.pack_start(search, False, False, 2)

        lb = Gtk.ListBox()
        lb.get_style_context().add_class("apps-list")
        lb.set_selection_mode(Gtk.SelectionMode.NONE)

        loading_row = Gtk.ListBoxRow()
        loading_w = ui.loading("Carregando aplicativos...")
        loading_w.set_margin_start(12)
        loading_w.set_margin_top(12)
        loading_w.set_margin_bottom(12)
        loading_row.add(loading_w)
        lb.add(loading_row)

        ascroll = Gtk.ScrolledWindow()
        ascroll.set_min_content_height(320)
        ascroll.set_shadow_type(Gtk.ShadowType.ETCHED_IN)
        ascroll.add(lb)
        self.page_box.pack_start(ascroll, True, True, 4)

        empty_lbl = Gtk.Label(label="Nenhum aplicativo encontrado.", xalign=0.5)
        empty_lbl.get_style_context().add_class("loading-label")
        empty_lbl.set_margin_top(6)
        empty_lbl.set_no_show_all(True)
        self.page_box.pack_start(empty_lbl, False, False, 0)

        def _load():
            def _done(apps, _err):
                if not ui.alive(lb):
                    return
                for ch in lb.get_children():
                    lb.remove(ch)
                    ch.destroy()
                if not apps:
                    empty_lbl.show()
                    search.set_placeholder_text("Nenhum aplicativo encontrado")
                    return
                search.set_placeholder_text(f"Pesquisar entre {len(apps)} aplicativos instalados...")
                for app in apps:
                    row = Gtk.ListBoxRow()
                    row.search_text = f"{app['name']} {app['comment']} {app['id']}".lower()
                    hb = Gtk.Box(spacing=10)
                    hb.set_margin_start(10)
                    hb.set_margin_end(10)
                    hb.set_margin_top(6)
                    hb.set_margin_bottom(6)
                    hb.pack_start(_safe_icon_image(app["icon"], 26), False, False, 0)
                    tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
                    nl = Gtk.Label(label=app["name"], xalign=0)
                    nl.get_style_context().add_class("card-title")
                    nl.set_ellipsize(Pango.EllipsizeMode.END)
                    dl = Gtk.Label(label=app["comment"] or app["type"], xalign=0)
                    dl.get_style_context().add_class("card-subtitle")
                    dl.set_ellipsize(Pango.EllipsizeMode.END)
                    tb.pack_start(nl, False, False, 0)
                    tb.pack_start(dl, False, False, 0)
                    hb.pack_start(tb, True, True, 0)

                    if not remover_app.is_essential_app(app):
                        rm = ui.button(
                            "Desinstalar",
                            lambda b, a=app: remover_app.uninstall_app(self, b, a, on_done=_load),
                        )
                        hb.pack_end(rm, False, False, 0)

                    row.add(hb)
                    lb.add(row)

                def _filter_func(row):
                    q = search.get_text().strip().lower()
                    if not q:
                        return True
                    return q in getattr(row, "search_text", "")

                lb.set_filter_func(_filter_func)
                lb.show_all()

                def _on_search(_e):
                    lb.invalidate_filter()
                    any_vis = any(_filter_func(r) for r in lb.get_children())
                    if any_vis:
                        empty_lbl.hide()
                    else:
                        empty_lbl.show()

                if not getattr(search, "_win11_connected", False):
                    search.connect("search-changed", _on_search)
                    search._win11_connected = True
                else:
                    _on_search(None)

            ui.run_bg(bk.get_installed_apps, _done)

        _load()

    def _build_default_apps_section(self, container):
        for label, subtitle, icon, mimes in _DEFAULT_APP_CATEGORIES:
            primary_mime = mimes[0]
            try:
                all_infos = Gio.AppInfo.get_all_for_type(primary_mime) or []
                current_info = Gio.AppInfo.get_default_for_type(primary_mime, False)
            except Exception:
                all_infos = []
                current_info = None

            info_map = {}
            options = []
            seen = set()
            for ai in all_infos:
                aid = ai.get_id()
                if not aid or aid in seen:
                    continue
                seen.add(aid)
                info_map[aid] = ai
                options.append((aid, ai.get_display_name() or ai.get_name() or aid))

            active_id = current_info.get_id() if current_info is not None else None
            if not options:
                container.pack_start(
                    ui.make_card(label, "Nenhum aplicativo compatível encontrado", icon),
                    False, False, 0,
                )
                continue

            def _make_setter(imap, mime_tuple):
                def _set(new_id):
                    ai = imap.get(new_id)
                    if ai is None:
                        raise RuntimeError("Aplicativo selecionado não encontrado.")
                    for m in mime_tuple:
                        ai.set_as_default_for_type(m)
                    return True
                return _set

            container.pack_start(
                ui.combo_row(
                    label,
                    subtitle,
                    icon,
                    options,
                    active_id,
                    _make_setter(info_map, mimes),
                ),
                False, False, 0,
            )

    # --- 6. CONTAS ---
    def build_contas(self):
        self.clear_page("Contas", "Suas informações, opções de entrada e outros usuários")

        cards = [
            ("Suas informações", "Nome, foto e tipo da conta local", "avatar-default", "pg_conta_hora", "suas_informacoes"),
            ("Opções de entrada", "Alterar senha e opções de login", "dialog-password", "pg_conta_hora", "entrada"),
            ("Família e outros usuários", "Adicionar ou gerenciar contas neste computador", "system-users", "pg_conta_hora", "outros_usuarios"),
        ]
        for t, s, ic, mod, key in cards:
            self.page_box.pack_start(self._sub_card(t, s, ic, mod, key), False, False, 0)

    # --- 7. HORA E IDIOMA ---
    def build_hora(self):
        self.clear_page("Hora e idioma", "Relógio, fuso horário, idioma e região")

        cards = [
            ("Data e hora", "Relógio, fuso horário e sincronização automática", "preferences-system-time", "pg_conta_hora", "data_hora"),
            ("Idioma e região", "Idioma de exibição e formato regional", "preferences-desktop-locale", "pg_conta_hora", "idioma"),
        ]
        for t, s, ic, mod, key in cards:
            self.page_box.pack_start(self._sub_card(t, s, ic, mod, key), False, False, 0)

    # --- 8. ACESSIBILIDADE ---
    def build_acessibilidade(self):
        self.clear_page("Acessibilidade", "Opções visuais, de teclado e facilidade de uso")

        self.page_box.pack_start(
            self._sub_card(
                "Acessibilidade",
                "Tamanho do texto, contraste, zoom e recursos de apoio",
                "preferences-desktop-accessibility",
                "pg_conta_hora",
                "acessibilidade",
            ),
            False, False, 0,
        )

    # --- 9. ATUALIZAÇÃO DO SISTEMA ---
    def build_atualizacao(self):
        self.clear_page("Atualização do Sistema", "Atualizações de segurança e drivers de hardware")

        cards = [
            ("Atualizações do sistema", "Verificar e instalar atualizações disponíveis", "system-software-update", "pg_conta_hora", "atualizacoes"),
            ("Drivers", "Drivers de placa de vídeo, Wi-Fi e som", "drive-harddisk", "pg_conta_hora", "drivers"),
        ]
        for t, s, ic, mod, key in cards:
            self.page_box.pack_start(self._sub_card(t, s, ic, mod, key), False, False, 0)

    # --- 10. SOBRE ---
    def build_sobre(self):
        self.clear_page("Sobre", "Informações reais do sistema operacional e especificações do dispositivo")
        info = bk.get_system_info()

        self.page_box.pack_start(ui.section("Especificações do sistema"), False, False, 0)
        self.page_box.pack_start(ui.make_card("Sistema operacional", info["os"], "computer"), False, False, 0)
        self.page_box.pack_start(ui.make_card("Edição visual", f"Edição visual: {info['visual_edition']}", "preferences-desktop-theme"), False, False, 0)
        self.page_box.pack_start(ui.make_card("Kernel", info["kernel"], "dialog-information"), False, False, 0)

        self.page_box.pack_start(ui.section("Especificações do dispositivo"), False, False, 0)
        self.page_box.pack_start(ui.make_card("Nome do dispositivo", info["hostname"], "network-workgroup"), False, False, 0)
        self.page_box.pack_start(ui.make_card("Processador", info["cpu"], "cpu"), False, False, 0)
        self.page_box.pack_start(ui.make_card("RAM instalada", info["ram"], "drive-harddisk"), False, False, 0)
        self.page_box.pack_start(ui.make_card("Armazenamento", info["disk"], "drive-harddisk"), False, False, 0)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    target = argv[0] if argv else None
    win = Win11SettingsApp(initial_target=target)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()

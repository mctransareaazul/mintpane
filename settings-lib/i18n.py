#!/usr/bin/env python3
"""Base leve de internacionalização (PT-BR padrão + EN) sem dependências externas."""
import os

_EN = {
    # Power menu
    "Opções do computador": "Computer options",
    "Escolha o que deseja fazer": "Choose what you want to do",
    "Gerenciador de Tarefas": "Task Manager",
    "Mostra e encerra programas abertos (Ctrl+Shift+Esc)": "View and close running programs (Ctrl+Shift+Esc)",
    "Desligar": "Shut down",
    "Fecha todos os programas e desliga o PC": "Close all programs and turn off the PC",
    "Desligar o computador? Todos os programas abertos serão fechados.": "Shut down the computer? All open programs will be closed.",
    "Reiniciar": "Restart",
    "Reinicia o computador agora": "Restart the computer now",
    "Reiniciar o computador? Todos os programas abertos serão fechados.": "Restart the computer? All open programs will be closed.",
    "Suspender": "Sleep",
    "Mantém a sessão aberta em baixo consumo": "Keep your session open in low-power mode",
    "Bloquear tela": "Lock screen",
    "Protege sua sessão com a senha": "Protect your session with your password",
    "Bloquear": "Lock",
    "Sair da sessão": "Sign out",
    "Encerra sua sessão atual do usuário": "End your current user session",
    "Sair da sessão atual? Alterações não salvas podem ser perdidas.": "Sign out of the current session? Unsaved changes may be lost.",
    "Cancelar": "Cancel",
    "Energia": "Power",
    # Settings (main window)
    "Configurações": "Settings",
    "Conta Local": "Local Account",
    "Localizar uma configuração": "Find a setting",
    "Voltar (Alt+Esquerda)": "Back (Alt+Left)",
    "Sistema": "System",
    "Bluetooth e dispositivos": "Bluetooth & devices",
    "Rede e internet": "Network & internet",
    "Personalização": "Personalization",
    "Aplicativos": "Apps",
    "Contas": "Accounts",
    "Hora e idioma": "Time & language",
    "Acessibilidade": "Accessibility",
    "Atualização": "Updates",
    "Atualização do Sistema": "System Updates",
    "Sobre": "About",
    "Tela, som, notificações, energia, armazenamento e sobre": "Display, sound, notifications, power, storage and about",
    "Configurações do sistema": "System settings",
    "Tela": "Display",
    "Monitores, brilho, escala e resolução": "Monitors, brightness, scale and resolution",
    "Som": "Sound",
    "Volume, dispositivos de saída e microfone": "Volume, output devices and microphone",
    "Notificações": "Notifications",
    "Alertas de aplicativos e não perturbe": "App alerts and do not disturb",
    "Energia e bateria": "Power & battery",
    "Suspensão, brilho e economia de energia": "Sleep, brightness and power saving",
    "Armazenamento": "Storage",
    "Espaço em disco, limpeza e arquivos temporários": "Disk space, cleanup and temporary files",
    "Multitarefa": "Multitasking",
    "Janelas, áreas de trabalho virtuais e ajustes": "Windows, virtual desktops and layout settings",
    "Solução de problemas": "Troubleshoot",
    "Abrir o Gerenciador de Tarefas para ver processos e uso de memória": "Open Task Manager to view processes and memory usage",
    "Recuperação": "Recovery",
    "Backup e restauração do sistema": "System backup and restore",
    "Especificações do dispositivo e informações do sistema": "Device specifications and system information",
    "Volume rápido": "Quick volume",
    "Ajuste o volume principal": "Adjust main volume",
    "Silenciado": "Muted",
    "Brilho": "Brightness",
    "Ajuste o brilho da tela": "Adjust screen brightness",
    "Brilho da tela": "Screen brightness",
    "Ajuste rápido do brilho do monitor": "Quick monitor brightness adjustment",
    "Gerenciador de Dispositivos (Hardware conectado)": "Device Manager (Connected hardware)",
    "Sem informações": "No information",
    "Não foi possível ler os dispositivos.": "Could not read devices.",
    "Ícones da área de trabalho": "Desktop icons",
    "Programas padrão": "Default apps",
    "Aplicativos instalados": "Installed apps",
    "Carregando aplicativos...": "Loading apps...",
    "Nenhum aplicativo encontrado.": "No apps found.",
    "Nenhum aplicativo encontrado": "No apps found",
    "Nenhum aplicativo compatível encontrado": "No compatible app found",
    "Especificações do sistema": "System specifications",
    "Sistema operacional": "Operating system",
    "Edição visual": "Visual edition",
    "Kernel": "Kernel",
    "Especificações do dispositivo": "Device specifications",
    "Nome do dispositivo": "Device name",
    "Processador": "Processor",
    "RAM instalada": "Installed RAM",
    # Start menu
    "Pesquisar aplicativos, configurações e documentos": "Search apps, settings, and documents",
    "Fixados": "Pinned",
    "Recomendados": "Recommended",
    "Todos os aplicativos": "All apps",
    "Todos os aplicativos  >": "All apps  >",
    "<  Voltar": "<  Back",
    "Melhores resultados": "Best match",
    "Reiniciar o computador?": "Restart the computer?",
    "Desligar o computador?": "Shut down the computer?",
    "Os programas abertos serão encerrados.": "Open programs will be closed.",
    # File Explorer
    "Início": "Home",
    "Este Computador": "This PC",
    "Disco Local (C:)": "Local Disk (C:)",
    "Lixeira": "Recycle Bin",
    "Rede": "Network",
    "Novo": "New",
    "Exibir": "View",
    "Novo  ": "New  ",
    "Exibir  ": "View  ",
    # Task Manager
    "Processos": "Processes",
    "Desempenho": "Performance",
    "Aplicativos de inicialização": "Startup apps",
    "Detalhes": "Details",
    "Executar nova tarefa": "Run new task",
    "Desabilitar": "Disable",
    "Habilitar": "Enable",
    "Finalizar tarefa": "End task",
    "Nome": "Name",
    "Status": "Status",
    "% Utilização": "% Utilization",
    "Digite o nome de um programa ou comando:": "Type the name of a program or command:",
    "Usuários": "Users",
    "Usuário": "User",
    "Memória": "Memory",
    "Disco": "Disk",
    "Linha de comando": "Command line",
    "Digite um nome ou PID para pesquisar": "Type a name or PID to search",
    "Nenhum arquivo recente.": "No recent files.",
    "Processos em segundo plano": "Background processes",
    "Processos do sistema": "System processes",
}


def detectar_idioma():
    """Retorna 'en' quando o ambiente pede inglês; caso contrário 'pt_BR'."""
    for var in ("WIN11_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(var) or "").strip().lower()
        if not val or val in ("c", "posix"):
            continue
        if val.startswith("pt"):
            return "pt_BR"
        if val.startswith("en"):
            return "en"
    return "pt_BR"


def t(texto, lang=None):
    """Traduz texto em PT-BR para o idioma ativo (fallback: texto original)."""
    idioma = lang or detectar_idioma()
    if idioma == "en":
        return _EN.get(texto, texto)
    return texto

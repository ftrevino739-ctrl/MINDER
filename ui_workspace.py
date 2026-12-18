"""Sectioned desktop shell. Widgets stay on the Qt thread; slow work does not."""
from __future__ import annotations

import html
import threading

from PyQt6.QtCore import Qt, pyqtSignal, QObject
from PyQt6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

SECTIONS: tuple[tuple[str, str], ...] = (
    ("inicio", "Inicio"),
    ("chat", "Chat"),
    ("voz", "Voz"),
    ("proveedores", "Proveedores"),
    ("herramientas", "Herramientas"),
    ("skills", "Skills"),
    ("memoria", "Memoria"),
    ("historial", "Historial"),
    ("ajustes", "Ajustes"),
    ("diagnostico", "Diagnóstico"),
)

_TITLES = dict(SECTIONS)

_STATE_ES = {
    "LISTENING": "Escuchando",
    "SPEAKING": "Hablando",
    "THINKING": "Procesando",
    "MUTED": "Micrófono en silencio",
    "SLEEPING": "En reposo",
    "INITIALISING": "Iniciando",
}


def state_label(state: str) -> str:
    return _STATE_ES.get((state or "").upper(), state or "—")


class Workspace(QObject):
    diag_ready = pyqtSignal(object)
    gemini_ready = pyqtSignal(object)

    def __init__(self, window, hud_stack: QWidget):
        super().__init__(window)
        from ui import C
        self.window = window
        self._C = C
        self.stack = QWidget()
        self.stack.setObjectName("minderWorkspace")
        self.stack.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.stack.setAutoFillBackground(True)
        self.stack.setStyleSheet(
            f"QWidget#minderWorkspace {{ background: {C.BG}; }}"
        )
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        outer = QVBoxLayout(self.stack)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.pages = QWidget()
        self._stack = QStackedWidget()
        outer.addWidget(self._stack)
        self._index: dict[str, int] = {}
        self._buttons_bound = False
        self._chat = None
        self._composer = None
        self._live = None
        self._provider = None
        self._voice = None
        self._tools = None
        self._skills = None
        self._memory = None
        self._history = None
        self._diag = None
        self._recent: list[str] = []
        self._store = None
        self._build_inicio(hud_stack)
        self._build_chat()
        self._build_voz()
        self._build_proveedores()
        self._build_herramientas()
        self._build_skills()
        self._build_memoria()
        self._build_historial()
        self._build_ajustes()
        self._build_diagnostico()
        self.diag_ready.connect(self._show_diag)
        self.gemini_ready.connect(self._show_gemini_probe)
        self.show("chat")

    def _store_for(self):
        if self._store is None:
            from core.conversation_store import ConversationStore
            self._store = ConversationStore()
        return self._store

    def _page(self, key: str) -> QWidget:
        page = QWidget()
        page.setObjectName(f"page_{key}")
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        page.setStyleSheet(f"QWidget#page_{key} {{ background: {self._C.BG}; }}")
        self._index[key] = self._stack.addWidget(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)
        return page

    def _card(self, parent_layout: QVBoxLayout) -> QVBoxLayout:
        C = self._C
        frame = QFrame()
        frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        frame.setStyleSheet(
            f"QFrame {{ background: {C.PANEL}; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; border-radius: 12px; }}"
        )
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        parent_layout.addWidget(frame)
        return lay

    def _btn(self, text: str, slot, icon: str = "", *, danger: bool = False) -> QPushButton:
        from ui import _ui_font
        C = self._C
        button = QPushButton(text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFont(_ui_font(9, True))
        button.setMinimumHeight(36)
        if icon:
            from ui_icons import qicon
            button.setIcon(qicon(icon, C.RED if danger else C.TEXT, 16))
        fill = "#3a242c" if danger else C.PANEL2
        edge = C.RED if danger else C.BORDER
        ink = C.RED if danger else C.TEXT
        button.setStyleSheet(f"""
            QPushButton {{
                background: {fill};
                color: {ink};
                border: 1px solid {edge};
                border-radius: 8px;
                padding: 4px 10px;
                text-align: left;
            }}
            QPushButton:hover {{
                border-color: {C.PRI};
                color: {C.WHITE};
            }}
            QPushButton:disabled {{
                color: {C.TEXT_DIM};
                border-color: {C.PANEL};
            }}
        """)
        button.clicked.connect(lambda _checked=False, fn=slot: fn())
        return button

    def _text(self, text: str, *, dim: bool = False, wrap: bool = True) -> QLabel:
        from ui import _ui_font
        C = self._C
        label = QLabel(text)
        label.setFont(_ui_font(9, not dim))
        label.setWordWrap(wrap)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        color = C.TEXT_DIM if dim else C.TEXT
        label.setStyleSheet(f"color: {color}; background: transparent;")
        return label

    def _scroll(self, layout: QVBoxLayout) -> QVBoxLayout:
        C = self._C
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(
            f"QScrollArea {{ background: {C.BG}; border: none; }}"
        )
        scroll.viewport().setStyleSheet(f"background: {C.BG};")
        host = QWidget()
        host.setObjectName("minderScrollHost")
        host.setStyleSheet(f"QWidget#minderScrollHost {{ background: {C.BG}; }}")
        inner = QVBoxLayout(host)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(8)
        scroll.setWidget(host)
        layout.addWidget(scroll, stretch=1)
        return inner

    def _build_inicio(self, hud_stack: QWidget) -> None:
        from ui import MetricBar, C
        page = QWidget()
        page.setObjectName("page_inicio")
        self._index["inicio"] = self._stack.addWidget(page)
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        page.setStyleSheet(f"QWidget#page_inicio {{ background: {C.BG}; }}")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        hud_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay.addWidget(hud_stack, stretch=1)
        metrics = QHBoxLayout()
        metrics.setSpacing(6)
        self.window._bar_cpu = MetricBar("CPU", C.PRI)
        self.window._bar_mem = MetricBar("RAM", C.ACC2)
        self.window._bar_net = MetricBar("NET", C.GREEN)
        self.window._bar_gpu = MetricBar("GPU", C.ACC)
        self.window._bar_tmp = MetricBar("TMP", "#ff6688")
        for bar in (self.window._bar_cpu, self.window._bar_mem, self.window._bar_net,
                    self.window._bar_gpu, self.window._bar_tmp):
            bar.setMinimumWidth(48)
            metrics.addWidget(bar)
        lay.addLayout(metrics)
        card = self._card(lay)
        self.window._uptime_lbl = self._text("Tiempo en marcha  —")
        self.window._proc_lbl = self._text("Procesos  —", dim=True)
        self._provider = self._text("Leyendo proveedores…", dim=True)
        card.addWidget(self.window._uptime_lbl)
        card.addWidget(self.window._proc_lbl)
        card.addWidget(self._provider)
        row = QHBoxLayout()
        row.addWidget(self._btn("Abrir chat", lambda: self.show("chat")))
        row.addWidget(self._btn("Proveedores", lambda: self.show("proveedores")))
        row.addWidget(self._btn("Diagnóstico", lambda: self.show("diagnostico")))
        lay.addLayout(row)

    def _field_css(self) -> str:
        C = self._C
        return (
            f"background: {C.PANEL2}; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; border-radius: 8px; "
            f"padding: 6px 10px; selection-background-color: {C.PRI_GHO};"
        )

    def _build_chat(self) -> None:
        page = self._page("chat")
        self._conn_line = self._text("Iniciando")
        page.layout().addWidget(self._conn_line)
        self._chat_status = self._text("Leyendo el proveedor activo…", dim=True)
        page.layout().addWidget(self._chat_status)
        self._live = self._text("", dim=True)
        self._live.hide()
        page.layout().addWidget(self._live)
        self._chat = QTextEdit()
        self._chat.setReadOnly(True)
        self._chat.setObjectName("minderChatTranscript")
        self._chat.setStyleSheet(
            "QTextEdit#minderChatTranscript {"
            f"background: {self._C.PANEL}; color: {self._C.TEXT};"
            f"border: 1px solid {self._C.BORDER}; border-radius: 12px; padding: 12px; }}"
        )
        self._chat.setPlaceholderText("La conversación aparece aquí. Las acciones verificadas van aparte.")
        page.layout().addWidget(self._chat, stretch=1)
        row = QHBoxLayout()
        self._composer = QLineEdit()
        self._composer.setPlaceholderText("Escribe para continuar la conversación…")
        self._composer.setMinimumHeight(40)
        self._composer.setStyleSheet(self._field_css())
        self._composer.returnPressed.connect(self._send_chat)
        row.addWidget(self._composer, stretch=1)
        send = self._btn("Enviar mensaje", self._send_chat, "send")
        send.setMinimumWidth(96)
        row.addWidget(send)
        stop = self._btn("Detener respuesta", self.window._do_interrupt, "stop")
        stop.setMinimumWidth(96)
        row.addWidget(stop)
        page.layout().addLayout(row)
        extra = QHBoxLayout()
        extra.addWidget(self._btn("Nueva conversación", self._new_thread, "plus"))
        extra.addWidget(self._btn("Continuar esta conversación en el modelo", self._continue_thread))
        extra.addWidget(self._btn("Reintentar mensajes en espera", self._retry_pending, "send"))
        extra.addStretch()
        page.layout().addLayout(extra)

    def _build_voz(self) -> None:
        page = self._page("voz")
        inner = self._scroll(page.layout())
        inner.addWidget(self._text("Voz"))
        self._voice = self._text("", dim=True)
        inner.addWidget(self._voice)
        inner.addWidget(self._text(
            "Push-to-talk, detener y la interrupción automática usan la configuración real. "
            "La interrupción automática sigue apagada hasta que la enciendas. "
            "La prueba de micrófono y de bocinas está en el panel de dispositivos. "
            "Este equipo no certifica tu hardware.",
            dim=True,
        ))
        inner.addWidget(self._btn("Silenciar o activar el micrófono", self._toggle_mute, "mic"))
        inner.addWidget(self._btn("Activar o apagar push-to-talk", self._toggle_ptt))
        inner.addWidget(self._btn("Activar o apagar la interrupción automática", self._toggle_barge))
        inner.addWidget(self._btn("Detener lo que se está diciendo", self.window._do_interrupt, "stop"))
        inner.addWidget(self._btn("Elegir micrófono, bocinas y probarlos", self.window._open_audio_devices, "mic_on"))
        inner.addWidget(self._btn("Elegir reconocimiento y voz", lambda: self.window._open_providers()))
        inner.addStretch()

    def _build_proveedores(self) -> None:
        page = self._page("proveedores")
        inner = self._scroll(page.layout())
        inner.addWidget(self._text("Google Gemini"))
        gemini = self._card(inner)
        gemini.addWidget(self._text(
            "Gemini Live mantiene la conversación en tiempo real. "
            "Gemini como modelo de texto responde dentro del sistema de proveedores. "
            "Son dos motores distintos. Guardar la clave no cambia el motor."
        ))
        gemini.addWidget(self._text("Clave API de Google Gemini"))
        gemini.addWidget(self._text(
            "Pega la clave de Google AI Studio. Después de guardarla solo verás que existe, no el valor.",
            dim=True,
        ))
        self._gem_status = self._text("Sin clave guardada", dim=True)
        gemini.addWidget(self._gem_status)
        self._gem_key = QLineEdit()
        self._gem_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._gem_key.setPlaceholderText("Clave nueva")
        self._gem_key.setMinimumHeight(36)
        self._gem_key.setStyleSheet(self._field_css())
        gemini.addWidget(self._gem_key)
        gemini.addWidget(self._btn("Mostrar u ocultar la clave que estás escribiendo", self._toggle_gemini_echo))
        key_row = QHBoxLayout()
        key_row.addWidget(self._btn("Guardar clave de Gemini", self._save_gemini, "save"))
        key_row.addWidget(self._btn("Probar conexión de Gemini", self._probe_gemini, "link"))
        gemini.addLayout(key_row)
        key_row2 = QHBoxLayout()
        key_row2.addWidget(self._btn("Cambiar clave", self._focus_gemini_key))
        key_row2.addWidget(self._btn("Eliminar clave de Gemini", self._delete_gemini, "trash", danger=True))
        gemini.addLayout(key_row2)
        gemini.addWidget(self._btn("Usar Gemini Live en la conversación", lambda: self._choose_gemini("live")))
        gemini.addWidget(self._btn("Usar Gemini como modelo de texto", lambda: self._choose_gemini("text")))
        self._gem_result = self._text("Todavía no se ha probado la conexión.", dim=True)
        gemini.addWidget(self._gem_result)
        inner.addWidget(self._text(
            "El resto de proveedores se asigna abajo. La lista de modelos en vivo y la prueba "
            "de otros servicios siguen en el panel completo.",
            dim=True,
        ))
        self._prov_body = self._text("", dim=True)
        inner.addWidget(self._prov_body)
        inner.addWidget(self._text(
            "Elige un servicio y asígnalo. Conversación reconecta la sesión y lo dice en el registro. "
            "Programación y otras tareas cambian en la siguiente petición, sin tocar la voz. "
            "Gemini API es opcional y no es Gemini Live. Ollama y LM Studio no piden clave. "
            "Un endpoint propio se escribe en el panel completo. MINDER no cambia de proveedor solo.",
            dim=True,
        ))
        picks = QHBoxLayout()
        for label, service_id in (
            ("Ollama", "openai_compat@ollama"),
            ("LM Studio", "openai_compat@lmstudio"),
            ("OpenAI", "openai_compat@openai_api"),
            ("Anthropic", "anthropic"),
            ("Gemini", "openai_compat@gemini"),
            ("Grok", "openai_compat@xai"),
        ):
            picks.addWidget(self._btn(
                label, lambda _sid=service_id: self._select_service(_sid),
            ))
        inner.addLayout(picks)
        picks2 = QHBoxLayout()
        for label, service_id in (
            ("Groq", "openai_compat@groq"),
            ("OpenRouter", "openai_compat@openrouter"),
            ("DeepSeek", "openai_compat@deepseek"),
            ("Mistral", "openai_compat@mistral"),
            ("Cerebras", "openai_compat@cerebras"),
            ("Together", "openai_compat@together"),
            ("Fireworks", "openai_compat@fireworks"),
            ("Hugging Face", "openai_compat@huggingface"),
        ):
            picks2.addWidget(self._btn(
                label, lambda _sid=service_id: self._select_service(_sid),
            ))
        inner.addLayout(picks2)
        self._prov_combo = QComboBox()
        self._prov_combo.setMinimumHeight(36)
        self._prov_combo.setStyleSheet(self._field_css())
        inner.addWidget(self._prov_combo)
        row = QHBoxLayout()
        row.addWidget(self._btn("Usar en conversación", lambda: self._assign_role("conversation")))
        row.addWidget(self._btn("Usar para programar", lambda: self._assign_role("coding")))
        row.addWidget(self._btn("Usar para otras tareas", lambda: self._assign_role("tasks")))
        inner.addLayout(row)
        model_row = QHBoxLayout()
        self._model_edit = QLineEdit()
        self._model_edit.setPlaceholderText("Nombre del modelo, si ya lo conoces")
        self._model_edit.setMinimumHeight(36)
        self._model_edit.setStyleSheet(self._field_css())
        model_row.addWidget(self._model_edit, stretch=1)
        model_row.addWidget(self._btn("Guardar modelo", self._save_model))
        inner.addLayout(model_row)
        inner.addWidget(self._text(
            "Guardar el nombre no consulta al proveedor ni comprueba que exista. "
            "La lista real, la clave y la prueba de conexión están en el panel.",
            dim=True,
        ))
        inner.addWidget(self._btn("Panel completo: claves, modelos y prueba", self.window._open_providers))
        inner.addWidget(self._btn("Actualizar estado", self._refresh_providers))
        self._fill_provider_choices()
        inner.addStretch()

    def _build_herramientas(self) -> None:
        page = self._page("herramientas")
        inner = self._scroll(page.layout())
        inner.addWidget(self._text("Herramientas"))
        inner.addWidget(self._text(
            "Pedir una herramienta no la ejecuta. El modelo tiene que llamarla y, "
            "si es sensible, tú la confirmas. El registro ACT es el resultado que la app observó.",
            dim=True,
        ))
        self._tools = inner
        self._tool_host = QVBoxLayout()
        inner.addLayout(self._tool_host)
        inner.addStretch()
        self._fill_tools()

    def _build_skills(self) -> None:
        page = self._page("skills")
        inner = self._scroll(page.layout())
        inner.addWidget(self._text("Skills y extensiones"))
        inner.addWidget(self._text(
            "Una skill nueva queda apagada. Activarla guarda el hash del archivo que revisaste. "
            "Si el archivo cambia, hay que aprobarlo otra vez.",
            dim=True,
        ))
        self._skills = QVBoxLayout()
        inner.addLayout(self._skills)
        inner.addWidget(self._btn("Abrir el gestor (revisar, activar o quitar)", self.window._open_plugin_manager))
        inner.addWidget(self._btn("Ajustes de skills", self.window._open_plugin_settings))
        inner.addWidget(self._btn("Volver a leer skills", self._fill_skills))
        inner.addStretch()

    def _build_memoria(self) -> None:
        page = self._page("memoria")
        inner = self._scroll(page.layout())
        inner.addWidget(self._text("Memoria"))
        inner.addWidget(self._text(
            "La conversación, la nota corta y la memoria persistente son cosas distintas. "
            "Las claves no se guardan aquí.",
            dim=True,
        ))
        self._mem_query = QLineEdit()
        self._mem_query.setPlaceholderText("Buscar en lo recordado")
        self._mem_query.setMinimumHeight(36)
        self._mem_query.setStyleSheet(self._field_css())
        self._mem_query.returnPressed.connect(self._fill_memory)
        inner.addWidget(self._mem_query)
        inner.addWidget(self._btn("Buscar en la memoria", self._fill_memory, "search"))
        form = QHBoxLayout()
        self._mem_cat = QLineEdit()
        self._mem_cat.setPlaceholderText("categoría: preferences, notes…")
        self._mem_key = QLineEdit()
        self._mem_key.setPlaceholderText("clave")
        self._mem_val = QLineEdit()
        self._mem_val.setPlaceholderText("qué quieres recordar")
        form.addWidget(self._mem_cat)
        form.addWidget(self._mem_key)
        form.addWidget(self._mem_val, stretch=1)
        inner.addLayout(form)
        row = QHBoxLayout()
        row.addWidget(self._btn("Guardar en memoria persistente", self._remember))
        row.addWidget(self._btn("Olvidar esa clave", self._forget))
        inner.addLayout(row)
        short = QHBoxLayout()
        self._short_text = QLineEdit()
        self._short_text.setPlaceholderText("Nota corta, caduca en una hora")
        short.addWidget(self._short_text, stretch=1)
        short.addWidget(self._btn("Guardar nota corta", self._remember_short))
        short.addWidget(self._btn("Vaciar notas cortas", self._clear_short))
        inner.addLayout(short)
        self._memory = QVBoxLayout()
        inner.addLayout(self._memory)
        inner.addStretch()

    def _build_historial(self) -> None:
        page = self._page("historial")
        inner = self._scroll(page.layout())
        inner.addWidget(self._text("Historial"))
        inner.addWidget(self._text(
            "Abrir un hilo lo muestra en el chat. Continuar en el modelo envía el contexto como un mensaje visible.",
            dim=True,
        ))
        inner.addWidget(self._btn("Actualizar", self._fill_history))
        self._history = QVBoxLayout()
        inner.addLayout(self._history)
        inner.addStretch()

    def _build_ajustes(self) -> None:
        page = self._page("ajustes")
        inner = self._scroll(page.layout())
        inner.addWidget(self._text("Configuración"))
        inner.addWidget(self._btn("Nombre, color y voz", self.window._open_customize))
        inner.addWidget(self._btn("Dispositivos de audio", self.window._open_audio_devices))
        inner.addWidget(self._btn("Inicio automático", self.window._toggle_autostart))
        inner.addWidget(self._btn("Pantalla completa", self.window._toggle_fullscreen))
        inner.addWidget(self._btn("Control remoto", self.window._open_remote))
        inner.addWidget(self._btn("Estilo del avatar", self.window._toggle_hud_style))
        inner.addStretch()

    def _build_diagnostico(self) -> None:
        page = self._page("diagnostico")
        inner = self._scroll(page.layout())
        inner.addWidget(self._text("Diagnóstico del sistema"))
        inner.addWidget(self._text(
            "No abre el micrófono, no llama a un proveedor y no muestra claves.",
            dim=True,
        ))
        inner.addWidget(self._btn("Ejecutar diagnóstico", self._run_diag))
        self._diag = self._text("Aún no se ha ejecutado.", dim=True)
        inner.addWidget(self._diag)
        self._errors = self._text("Sin errores recientes en esta sesión.", dim=True)
        inner.addWidget(self._errors)
        inner.addStretch()

    def show(self, key: str) -> None:
        if key not in self._index:
            return
        self._stack.setCurrentIndex(self._index[key])
        title = _TITLES.get(key, key)
        if hasattr(self.window, "_sub_lbl"):
            self.window._sub_lbl.setText(title)
        for name, button in getattr(self.window, "_nav_buttons", {}).items():
            button.setChecked(name == key)
        try:
            self.window.hud.set_animation_active(key == "inicio")
        except Exception:
            pass
        if key == "inicio":
            self._refresh_providers()
        elif key == "voz":
            self._refresh_voice()
        elif key == "proveedores":
            self._refresh_providers()
            self._refresh_gemini()
        elif key == "skills":
            self._fill_skills()
        elif key == "memoria":
            self._fill_memory()
        elif key == "historial":
            self._fill_history()
        elif key == "chat":
            self._load_chat()
            self._refresh_providers()

    def set_state(self, state: str) -> None:
        self._talk = state
        if self._voice is not None and self._stack.currentIndex() == self._index.get("voz"):
            self._refresh_voice()

    def set_connection(self, phase: str, detail: str = "") -> None:
        from core.connection_status import label as connection_label
        self._conn_phase = phase
        self._conn_detail = detail
        if getattr(self, "_conn_line", None) is not None:
            extra = f" — {detail}" if detail else ""
            self._conn_line.setText(connection_label(phase) + extra)
        if getattr(self, "_gem_status", None) is not None and self._stack.currentIndex() == self._index.get("proveedores"):
            self._refresh_gemini()

    def _retry_pending(self) -> None:
        callback = getattr(self.window, "on_retry_pending", None)
        if callback is None:
            self.window._log.append_log("SYS: La sesión todavía no puede reenviar. El texto sigue guardado.")
            return
        callback()

    def _toggle_gemini_echo(self) -> None:
        field = self._gem_key
        hidden = field.echoMode() == QLineEdit.EchoMode.Password
        field.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)

    def _focus_gemini_key(self) -> None:
        self._gem_key.clear()
        self._gem_key.setFocus()
        self._gem_result.setText("Escribe la clave nueva y pulsa Guardar clave de Gemini.")

    def _save_gemini(self) -> None:
        from core.gemini_setup import save_gemini_key, uses_saved_gemini_key
        try:
            message = save_gemini_key(self._gem_key.text())
        except Exception as exc:
            self.window._log.append_log(f"ERR: Gemini — {exc}")
            return
        self._gem_key.clear()
        self.window._log.append_log("SYS: " + message)
        self._refresh_gemini()
        if uses_saved_gemini_key():
            self.window._log.append_log(
                "SYS: La clave nueva se usará al reconectar. No se cambió de proveedor."
            )
            self.window._on_providers_applied()

    def _delete_gemini(self) -> None:
        from core.gemini_setup import delete_gemini_key
        try:
            message = delete_gemini_key()
        except Exception as exc:
            self.window._log.append_log(f"ERR: Gemini — {type(exc).__name__}")
            return
        self._gem_key.clear()
        self.window._log.append_log("SYS: " + message)
        self._refresh_gemini()

    def _choose_gemini(self, which: str) -> None:
        from core.gemini_setup import choose_engine
        try:
            result = choose_engine(which)
        except Exception as exc:
            self.window._log.append_log(f"ERR: Gemini — {exc}")
            return
        self.window._log.append_log("SYS: " + result["message"])
        self._refresh_gemini()
        self._refresh_providers()
        if result.get("reconnect"):
            self.window._on_providers_applied()

    def _probe_gemini(self) -> None:
        typed = self._gem_key.text().strip()
        self._gem_result.setText("Probando la clave fuera de la ventana…")

        def work() -> None:
            try:
                from core.gemini_setup import probe_gemini_key
                result = probe_gemini_key(key=typed or None)
            except Exception as exc:
                result = {
                    "ok": False,
                    "code": "provider",
                    "message": f"No se pudo probar: {type(exc).__name__}",
                }
            self.gemini_ready.emit(result)

        threading.Thread(target=work, daemon=True, name="gemini-probe").start()

    def _show_gemini_probe(self, result: object) -> None:
        if not isinstance(result, dict) or self._gem_result is None:
            return
        self._gem_result.setText(str(result.get("message") or "Sin resultado."))
        self._refresh_gemini()

    def _refresh_gemini(self) -> None:
        if getattr(self, "_gem_status", None) is None:
            return
        try:
            from core.gemini_setup import key_state
            state = key_state()
        except Exception as exc:
            self._gem_status.setText(f"No se pudo leer Gemini ({type(exc).__name__}).")
            return
        self._gem_status.setText(f"{state['hint']}. Motor activo: {state['engine']}.")

    def set_live(self, text: str) -> None:
        if self._live is None:
            return
        clean = " ".join((text or "").split())
        if not clean:
            self._live.hide()
            return
        self._live.setText("Generando: " + clean[-500:])
        self._live.show()

    def clear_live(self) -> None:
        if self._live is not None:
            self._live.hide()
            self._live.setText("")

    def note_line(self, text: str) -> None:
        from core.transcript import classify_line, line_body
        kind = classify_line(text, getattr(self.window, "_assistant_name", "MINDER"))
        if kind == "system":
            low = (text or "").lower()
            if low.startswith("err") or " error" in low or low.startswith("sys: interrupted"):
                self._recent.append(text.strip())
                self._recent = self._recent[-8:]
                if self._errors is not None:
                    self._errors.setText("Reciente:\n" + "\n".join(self._recent))
            return
        body = line_body(text)
        self._append_bubble(kind, body)
        try:
            self._store_for().append(kind, body)
        except Exception as exc:
            self._recent.append(f"ERR: historial no guardado — {type(exc).__name__}")

    def _append_bubble(self, kind: str, body: str) -> None:
        if self._chat is None:
            return
        C = self._C
        title = {"user": "Tú", "assistant": "MINDER", "action": "Acción verificada"}.get(kind, kind)
        color = {"user": C.WHITE, "assistant": C.PRI, "action": C.ACC2}.get(kind, C.TEXT_MED)
        safe = html.escape(body).replace("\n", "<br>")
        self._chat.append(
            f"<p style='margin:8px 0 0 0'><span style='color:{color}; font-weight:600'>{title}</span><br>"
            f"<span style='color:{C.TEXT}'>{safe}</span></p>"
        )

    def _load_chat(self) -> None:
        if self._chat is None or getattr(self, "_chat_loaded", False):
            return
        self._chat_loaded = True
        try:
            rows = self._store_for().messages()
        except Exception:
            return
        self._chat.clear()
        for row in rows:
            self._append_bubble(row["role"], row["text"])

    def _send_chat(self) -> None:
        text = self._composer.text().strip() if self._composer is not None else ""
        if not text:
            return
        self._composer.clear()
        self.window._input.setText(text)
        self.window._send()
        self.show("chat")

    def _new_thread(self) -> None:
        try:
            self._store_for().new_thread()
        except Exception as exc:
            self.window._log.append_log(f"ERR: no se pudo abrir otra conversación — {exc}")
            return
        if self._chat is not None:
            self._chat.clear()
        self._chat_loaded = True
        self.window._log.append_log("SYS: Nueva conversación. El modelo no olvida su sesión viva hasta que se reconecte.")

    def _continue_thread(self) -> None:
        try:
            prompt = self._store_for().continuation_prompt()
        except Exception as exc:
            self.window._log.append_log(f"ERR: no se pudo leer el historial — {exc}")
            return
        if not prompt:
            self.window._log.append_log("SYS: Esta conversación todavía no tiene turnos guardados.")
            return
        self.window._input.setText(prompt)
        self.window._send()

    def _refresh_providers(self) -> None:
        from core.session_status import describe_providers
        text = describe_providers()
        if self._provider is not None:
            self._provider.setText(text)
        if getattr(self, "_prov_body", None) is not None:
            self._prov_body.setText(text)
        if getattr(self, "_chat_status", None) is not None:
            self._chat_status.setText("  ·  ".join(text.splitlines()[:4]))

    def _fill_provider_choices(self) -> None:
        combo = getattr(self, "_prov_combo", None)
        if combo is None:
            return
        combo.clear()
        try:
            from core.provider_roles import selectable_llms
            rows = selectable_llms()
        except Exception as exc:
            combo.addItem(f"Catálogo no disponible ({type(exc).__name__})", "")
            return
        for row in rows:
            where = "en esta máquina" if row["local"] else "en la nube"
            combo.addItem(f"{row['label']}  ·  {where}", row["id"])

    def _select_service(self, service_id: str) -> None:
        combo = getattr(self, "_prov_combo", None)
        if combo is None:
            return
        index = combo.findData(service_id)
        if index < 0:
            self.window._log.append_log("SYS: Ese servicio no está en el catálogo usable.")
            return
        combo.setCurrentIndex(index)

    def _assign_role(self, role: str) -> None:
        from core.provider_roles import assign_role
        service_id = ""
        if getattr(self, "_prov_combo", None) is not None:
            service_id = str(self._prov_combo.currentData() or "")
        try:
            result = assign_role(role, service_id)
        except Exception as exc:
            self.window._log.append_log(f"ERR: proveedor — {exc}")
            return
        self.window._log.append_log("SYS: " + result["message"])
        self._refresh_providers()
        if result.get("reconnect"):
            self.window._on_providers_applied()

    def _save_model(self) -> None:
        from core.provider_roles import set_model
        service_id = ""
        if getattr(self, "_prov_combo", None) is not None:
            service_id = str(self._prov_combo.currentData() or "")
        model = self._model_edit.text() if getattr(self, "_model_edit", None) is not None else ""
        try:
            result = set_model(service_id, model)
        except Exception as exc:
            self.window._log.append_log(f"ERR: modelo — {exc}")
            return
        self.window._log.append_log("SYS: " + result["message"])
        self._model_edit.clear()
        self._refresh_providers()
        if result.get("reconnect"):
            self.window._on_providers_applied()

    def _refresh_voice(self) -> None:
        if self._voice is None:
            return
        try:
            from memory.config_manager import get_barge_in_enabled, get_push_to_talk_enabled
            ptt = "activo" if get_push_to_talk_enabled() else "apagado"
            barge = "activa (experimental)" if get_barge_in_enabled() else "apagada"
        except Exception as exc:
            self._voice.setText(f"No se pudo leer la voz: {type(exc).__name__}")
            return
        mic = "en silencio" if getattr(self.window, "_muted", False) else "activo"
        state = state_label(getattr(self.window.hud, "state", ""))
        engines = ""
        try:
            from core.session_status import active_providers
            info = active_providers()
            engines = (
                f"\nVoz a texto: {info.get('stt') or 'sin elegir'}"
                f"\nTexto a voz: {info.get('tts') or 'sin elegir'}"
            )
        except Exception:
            engines = ""
        self._voice.setText(
            f"Estado: {state}\nMicrófono: {mic}\nPush-to-talk: {ptt}\n"
            f"Interrupción automática: {barge}{engines}"
        )

    def _toggle_mute(self) -> None:
        self.window._toggle_mute()
        self._refresh_voice()

    def _toggle_ptt(self) -> None:
        self.window._toggle_ptt()
        self._refresh_voice()

    def _toggle_barge(self) -> None:
        self.window._toggle_barge_in()
        self._refresh_voice()

    def _clear_box(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _fill_tools(self) -> None:
        from pathlib import Path
        from core.surface_catalog import action_catalog, inline_tool_catalog
        root = Path(__file__).resolve().parent
        rows = inline_tool_catalog(root / "main.py") + action_catalog(root / "actions")
        if not rows:
            self._tool_host.addWidget(self._text("No se encontró ninguna herramienta.", dim=True))
            return

        def group_of(name: str) -> str:
            low = name.lower()
            if "browser" in low:
                return "Navegador"
            if "file" in low or "desktop" in low:
                return "Archivos"
            if "code" in low or low.startswith("dev"):
                return "Programación"
            if any(token in low for token in ("computer", "system", "setting", "open_app", "game")):
                return "Sistema"
            return "Otras acciones"

        rows.sort(key=lambda row: (group_of(row["name"]), row["name"]))
        current = ""
        for row in rows:
            name = row["name"]
            group = group_of(name)
            if group != current:
                current = group
                self._tool_host.addWidget(self._text(group))
            self._tool_host.addWidget(self._text(f"{name} — {row['description'][:180]}", dim=True))
            self._tool_host.addWidget(self._btn(
                f"Preguntar cómo usar {name}",
                lambda _c=False, tool=name: self._ask_tool(tool),
            ))

    def _ask_tool(self, name: str) -> None:
        self.window._input.setText(
            f"Explícame en español de México cuándo usarías la herramienta {name} "
            f"y qué datos necesitas. No la ejecutes todavía."
        )
        self.window._send()

    def _fill_skills(self) -> None:
        if self._skills is None:
            return
        self._clear_box(self._skills)
        from pathlib import Path
        from core.surface_catalog import plugin_catalog
        try:
            from memory.config_manager import get_plugin_enabled
        except Exception:
            get_plugin_enabled = None
        rows = plugin_catalog(Path(__file__).resolve().parent / "plugins")
        if not rows:
            self._skills.addWidget(self._text(
                "No hay skills instaladas. El gestor sigue siendo el lugar para revisar una que agregues.",
                dim=True,
            ))
            return
        for row in rows:
            enabled = False
            if row["valid"] and get_plugin_enabled is not None:
                try:
                    enabled = bool(get_plugin_enabled(row["name"], row["source_sha256"]))
                except Exception:
                    enabled = False
            state = "activa para este archivo" if enabled else "apagada"
            detail = row["description"] or row["error"] or "sin descripción"
            sha = (row["source_sha256"] or "")[:12]
            self._skills.addWidget(self._text(
                f"{row['name']} · {state} · {sha}\n{detail[:240]}"
            ))

    def _fill_memory(self) -> None:
        if self._memory is None:
            return
        self._clear_box(self._memory)
        try:
            from memory.memory_manager import all_entries_for_ui
            rows = all_entries_for_ui()
        except Exception as exc:
            self._memory.addWidget(self._text(f"No se pudo leer la memoria: {exc}", dim=True))
            rows = []
        try:
            from memory.short_term import active_notes
            notes = active_notes()
        except Exception as exc:
            notes = []
            self._memory.addWidget(self._text(f"Notas cortas no disponibles: {exc}", dim=True))
        query = ""
        if getattr(self, "_mem_query", None) is not None:
            query = self._mem_query.text().strip().lower()
        if query:
            notes = [note for note in notes if query in note.get("text", "").lower()]
            rows = [row for row in rows if query in f"{row.get('category','')} {row.get('key','')} {row.get('value','')}".lower()]
        self._memory.addWidget(self._text(f"Notas cortas vigentes: {len(notes)}"))
        for note in notes:
            self._memory.addWidget(self._text(f"corta · {note['text']}", dim=True))
            self._memory.addWidget(self._btn(
                "Olvidar nota corta",
                lambda _c=False, note_id=note["id"]: self._forget_one_short(note_id),
            ))
        self._memory.addWidget(self._text(f"Memoria persistente: {len(rows)}"))
        for row in rows[:40]:
            self._memory.addWidget(self._text(
                f"{row['category']} / {row['key']}: {row['value']}"
            ))

    def _remember(self) -> None:
        from memory.memory_manager import remember
        category = self._mem_cat.text().strip() or "notes"
        key = self._mem_key.text().strip()
        value = self._mem_val.text().strip()
        if not key or not value:
            self.window._log.append_log("SYS: Falta la clave o el valor para recordar.")
            return
        try:
            message = remember(key, value, category)
        except Exception as exc:
            self.window._log.append_log(f"ERR: memoria — {exc}")
            return
        self.window._log.append_log(f"SYS: {message}")
        self._mem_val.clear()
        self._fill_memory()

    def _forget(self) -> None:
        from memory.memory_manager import forget
        category = self._mem_cat.text().strip() or "notes"
        key = self._mem_key.text().strip()
        if not key:
            self.window._log.append_log("SYS: Escribe la clave que quieres olvidar.")
            return
        try:
            message = forget(key, category)
        except Exception as exc:
            self.window._log.append_log(f"ERR: memoria — {exc}")
            return
        self.window._log.append_log(f"SYS: {message}")
        self._fill_memory()

    def _remember_short(self) -> None:
        from memory.short_term import remember_short
        text = self._short_text.text().strip()
        try:
            message = remember_short(text)
        except Exception as exc:
            self.window._log.append_log(f"ERR: nota corta — {exc}")
            return
        self.window._log.append_log(f"SYS: {message}")
        self._short_text.clear()
        self._fill_memory()

    def _clear_short(self) -> None:
        from memory.short_term import clear_short
        self.window._log.append_log(f"SYS: {clear_short()}")
        self._fill_memory()

    def _forget_one_short(self, note_id: str) -> None:
        from memory.short_term import forget_short
        self.window._log.append_log(f"SYS: {forget_short(note_id)}")
        self._fill_memory()

    def _fill_history(self) -> None:
        if self._history is None:
            return
        self._clear_box(self._history)
        try:
            rows = self._store_for().threads()
        except Exception as exc:
            self._history.addWidget(self._text(f"No se pudo leer el historial: {exc}", dim=True))
            return
        if not rows:
            self._history.addWidget(self._text("Todavía no hay conversaciones.", dim=True))
            return
        for row in rows:
            mark = " · activa" if row["active"] else ""
            preview = row.get("preview") or "Sin vista previa"
            when = (row.get("updated") or "")[:16].replace("T", " ")
            self._history.addWidget(self._text(
                f"{row['title']}{mark} · {when} · {row['count']} mensajes"
            ))
            self._history.addWidget(self._text(preview, dim=True))
            self._history.addWidget(self._btn(
                "Abrir en el chat",
                lambda _c=False, thread_id=row["id"]: self._open_thread(thread_id),
            ))
            self._history.addWidget(self._btn(
                "Eliminar esta conversación",
                lambda _c=False, thread_id=row["id"]: self._delete_thread(thread_id),
                "trash",
                danger=True,
            ))

    def _open_thread(self, thread_id: str) -> None:
        store = self._store_for()
        if not store.activate(thread_id):
            self.window._log.append_log("SYS: Esa conversación ya no está.")
            return
        if self._chat is not None:
            self._chat.clear()
            for row in store.messages(thread_id):
                self._append_bubble(row["role"], row["text"])
        self._chat_loaded = True
        self.show("chat")

    def _delete_thread(self, thread_id: str) -> None:
        store = self._store_for()
        if not store.delete_thread(thread_id):
            self.window._log.append_log("SYS: Esa conversación ya no está.")
            return
        self.window._log.append_log("SYS: Conversación eliminada del historial local.")
        self._chat_loaded = False
        self._fill_history()

    def _run_diag(self) -> None:
        if self._diag is not None:
            self._diag.setText("Revisando…")

        def work() -> None:
            try:
                from core.diagnostics_report import snapshot
                rows = snapshot()
            except Exception as exc:
                rows = [{"status": "WARN", "label": "Diagnóstico", "detail": str(exc)}]
            self.diag_ready.emit(rows)

        threading.Thread(target=work, daemon=True, name="minder-diag").start()

    def _show_diag(self, rows: object) -> None:
        if self._diag is None:
            return
        lines = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            lines.append(f"[{row.get('status', '?')}] {row.get('label', '')}: {row.get('detail', '')}")
        self._diag.setText("\n".join(lines) or "Sin datos.")

"""Headless startup smoke test for the actual MINDER Qt desktop window.

This test constructs the real HUD and main window, pumps Qt events, and checks a
thread-safe state update. It does not connect providers, open audio devices,
record from a microphone, access a camera, read personal memory or contact the
network. Audio and memory panels use empty fixtures.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main() -> int:
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))

    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication, QLabel, QPushButton
    from ui import (
        AudioDeviceOverlay, ClipboardPanel, ConfirmBanner, CustomizeOverlay,
        JarvisUI, MemoryOverlay, PluginManagerOverlay, PluginSettingsOverlay,
        ProvidersOverlay, RemoteKeyOverlay, _CameraPreview,
    )

    ui = None
    app = None
    try:
        ui = JarvisUI(str(root / "core" / "face_model.obj"))
        app = QApplication.instance()
        if app is None or app is not ui._app:
            raise RuntimeError("MINDER did not retain its single QApplication instance")

        window = ui._win
        app.processEvents()

        # The message composer must not discard a draft if the session callback
        # is absent or refuses the send. A successful queue clears it exactly once.
        sent_text = []
        original_text_callback = window.on_text_command
        window.on_text_command = None
        window._input.setText("keep this draft")
        window._send()
        if window._input.text() != "keep this draft":
            raise RuntimeError("Composer cleared text while no session callback existed")

        window.on_text_command = lambda value: sent_text.append(value) or True
        window._send()
        if sent_text != ["keep this draft"] or window._input.text():
            raise RuntimeError("Composer did not deliver and clear a queued text request")
        window.on_text_command = lambda _value: False
        window._input.setText("preserve when not queued")
        window._send()
        if window._input.text() != "preserve when not queued":
            raise RuntimeError("Composer cleared text after a rejected send")
        window.on_text_command = original_text_callback

        # The microphone control and HUD must describe actual HEARING support,
        # not just whether the mute flag is off.
        ui.set_audio_input_available(False)
        app.processEvents()
        if window._mute_btn.isEnabled():
            raise RuntimeError("Microphone control stayed enabled without HEARING")
        if window._mute_btn.text().strip() != "HEARING UNAVAILABLE":
            raise RuntimeError("Microphone control falsely claimed an active microphone")
        if window._ptt_btn.isEnabled():
            raise RuntimeError("Push-to-talk stayed enabled without HEARING")
        if window._wake_btn.isEnabled():
            raise RuntimeError("Wake word stayed enabled without HEARING")
        if window.hud.state != "HEARING OFF":
            raise RuntimeError("HUD falsely showed LISTENING without speech recognition")
        ui.set_audio_input_available(True)
        app.processEvents()
        if (
            not window._mute_btn.isEnabled()
            or not window._ptt_btn.isEnabled()
            or not window._wake_btn.isEnabled()
            or window.hud.state != "LISTENING"
        ):
            raise RuntimeError(
                "Voice controls and HUD did not restore when HEARING returned"
            )

        if not window.isVisible():
            raise RuntimeError("MINDER main window did not become visible")
        if not window.windowTitle().startswith("MINDER"):
            raise RuntimeError(f"Unexpected window title: {window.windowTitle()!r}")
        if window.hud is None or window.centralWidget() is None:
            raise RuntimeError("MINDER HUD or central window content was not constructed")

        # A skill toggle must rebuild the model's tool declarations, not reopen
        # the microphone/speaker streams under the misleading "audio device" label.
        skill_reconnects = []
        audio_reconnects = []
        ui.on_skills_change = lambda: skill_reconnects.append("skills")
        ui.on_audio_device_change = lambda: audio_reconnects.append("audio")
        window._on_skills_changed()
        if skill_reconnects != ["skills"] or audio_reconnects:
            raise RuntimeError(
                "Skill changes did not use the dedicated session-reconnect callback"
            )
        ui.on_skills_change = None
        ui.on_audio_device_change = None

        transcript = getattr(window, "_log", None)

        if transcript is None:
            raise RuntimeError("MINDER transcript widget was not constructed")
        if transcript.objectName() != "minderGlassTranscript":
            raise RuntimeError("Transcript is missing its Liquid Glass identity")
        if not transcript.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
            raise RuntimeError("Transcript surface is not configured as translucent")
        if "border-radius: 14px" not in transcript.styleSheet():
            raise RuntimeError("Transcript does not have its rounded glass treatment")

        # The four fixed regions form the frame around the centre HUD. They use
        # translucent fills and fine dividers, but intentionally no drop-shadow
        # effects: shadows on layout-owned, full-height panels are clipped and
        # add needless work to every resize.
        frame_surfaces = {
            "header": getattr(window, "_header_panel", None),
            "left sidebar": getattr(window, "_left_panel", None),
            "right sidebar": getattr(window, "_right_panel", None),
            "footer": getattr(window, "_footer_panel", None),
        }
        for label, surface in frame_surfaces.items():
            if surface is None:
                raise RuntimeError(f"MINDER {label} surface was not retained")
            if surface.objectName() != "minderGlassSurface":
                raise RuntimeError(f"MINDER {label} is missing its glass identity")
            if not surface.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
                raise RuntimeError(f"MINDER {label} is not translucent")
            if surface.graphicsEffect() is not None:
                raise RuntimeError(f"MINDER {label} unexpectedly has a shadow effect")

        # Check the actual layout at its minimum supported window size and at
        # the normal starting size. The centre HUD must keep enough room for its
        # 300px minimum, and the sidebars must not overlap or escape the client.
        def check_layout(width: int, height: int, label: str) -> None:
            window.resize(width, height)
            app.processEvents()
            central = window.centralWidget()
            left = window._left_panel.geometry()
            centre = window._center_split.geometry()
            right = window._right_panel.geometry()
            bounds = central.rect()
            if centre.width() < 300:
                raise RuntimeError(
                    f"{label} layout leaves only {centre.width()}px for the centre HUD")
            if left.left() < bounds.left() or left.right() >= centre.left():
                raise RuntimeError(f"{label} left sidebar overlaps the centre HUD")
            if centre.right() >= right.left():
                raise RuntimeError(f"{label} centre HUD overlaps the right sidebar")
            if right.right() >= bounds.right() + 1:
                raise RuntimeError(f"{label} right sidebar exceeds the window")
            if window._header_panel.width() != central.width():
                raise RuntimeError(f"{label} header does not span the client width")
            if window._footer_panel.width() != central.width():
                raise RuntimeError(f"{label} footer does not span the client width")

        check_layout(window.minimumWidth(), window.minimumHeight(), "minimum-size")
        check_layout(980, 700, "default-size")
        app.processEvents()

        # Exercise the same queued signal path used by the voice worker thread.
        ui.set_state("LISTENING")
        app.processEvents()
        if window.hud.state != "LISTENING":
            raise RuntimeError("Thread-safe HUD state update was not delivered")

        # Skills must both explain themselves and refresh the live session
        # after an ON/OFF change. Patch persistence so this UI test never
        # touches the user's real plugin configuration.
        from unittest.mock import patch
        import memory.config_manager as config_manager
        sample_skill = {
            "name": "smoke_test_skill",
            "description": "A test skill that reports its own capabilities.",
            "file": "smoke_test_skill.py",
            "valid": True,
            "error": "",
            "enabled": False,
            "source_sha256": "test-source-hash",
        }
        sample_actions = [
            {
                "name": "open_app",
                "description": "Open an installed desktop application.",
                "valid": True,
            },
            {
                "name": "web_search",
                "description": "Search the public web.",
                "valid": True,
            },
        ]
        skill_reconnects = []
        original_get_plugins = window.get_plugins
        original_get_actions = window.get_actions
        original_skills_change = window.on_skills_change
        window.get_plugins = lambda: [sample_skill]
        window.get_actions = lambda: sample_actions
        window.on_skills_change = lambda: skill_reconnects.append(True)
        window._open_plugin_manager()
        skills_panel = window._plugin_manager_overlay
        texts = [
            widget.text()
            for widget in skills_panel.findChildren(QLabel)
        ]
        if not any("SKILLS & PLUGINS" in text for text in texts):
            raise RuntimeError("Skills panel is missing its user-facing heading")
        if not any("BUILT-IN ACTIONS" in text for text in texts):
            raise RuntimeError("Skills panel does not separate built-in actions")
        if not any("open_app" in text and "web_search" in text for text in texts):
            raise RuntimeError("Skills panel does not list the built-in action set")
        if not any("reports its own capabilities" in text for text in texts):
            raise RuntimeError("Skills panel does not show what each skill does")
        if not any(
            "1 VALID" in text and "0 ON" in text and "1 OFF" in text
            for text in texts
        ):
            raise RuntimeError("Skills panel does not show accurate activation counts")
        off_button = next(
            (button for button in skills_panel.findChildren(QPushButton)
             if button.text() == "OFF"),
            None,
        )
        if off_button is None:
            raise RuntimeError("Skills panel is missing the per-skill OFF control")
        with (
            patch.object(config_manager, "get_plugin_enabled", return_value=False),
            patch.object(config_manager, "save_plugin_enabled") as save_plugin,
        ):
            off_button.click()
            app.processEvents()
        if off_button.text() != "ON" or not save_plugin.called:
            raise RuntimeError("Skill toggle did not save and update its visible state")
        updated_counts = [
            widget.text()
            for widget in skills_panel.findChildren(QLabel)
        ]
        if not any(
            "1 VALID" in text and "1 ON" in text and "0 OFF" in text
            for text in updated_counts
        ):
            raise RuntimeError("Skills panel did not refresh counts after activation")
        if skill_reconnects != [True]:
            raise RuntimeError("Skill toggle did not request a context-preserving reconnect")
        skills_panel.close()
        window.get_plugins = original_get_plugins
        window.get_actions = original_get_actions
        window.on_skills_change = original_skills_change

        # Instantiate representative frosted-glass overlays without opening
        # devices, reading user memory or enabling any real plugin.
        glass_panels = [
            PluginManagerOverlay([], parent=window.centralWidget()),
            PluginSettingsOverlay([], parent=window.centralWidget()),
            CustomizeOverlay(parent=window.centralWidget()),
            ClipboardPanel(parent=window.centralWidget()),
            _CameraPreview(parent=window.centralWidget()),
            ConfirmBanner("Smoke test", "No action is attached.",
                          parent=window.centralWidget()),
        ]

        # These two panels normally inspect the user's saved memory and the
        # host's audio endpoints. Supply empty, read-only fixtures so CI checks
        # widget construction without reading personal data or opening devices.
        from unittest.mock import patch
        import core.audio_devices as audio_devices
        import dashboard.server as dashboard_server
        import memory.config_manager as config_manager
        import memory.memory_manager as memory_manager

        # In pipeline mode, the Customize panel must not imply its Gemini
        # prebuilt voice controls change the active provider TTS voice.
        with patch.object(config_manager, "get_provider_mode", return_value="pipeline"):
            pipeline_customize = CustomizeOverlay(parent=window.centralWidget())
            customize_text = " ".join(
                label.text()
                for label in pipeline_customize.findChildren(QLabel)
            )
            if (
                "GEMINI LIVE VOICE" not in customize_text
                or "ENGINE & PROVIDERS" not in customize_text
                or "SPEAKING" not in customize_text
            ):
                raise RuntimeError(
                    "Customize panel does not distinguish Gemini Live voice from pipeline TTS"
                )
            pipeline_customize.close()

        # Exercise the real Model & Providers overlay with empty config fixtures.
        # Provider prefetch hooks are disabled here so this is a strictly
        # offline UI construction test, not a device or endpoint probe.
        import importlib
        from providers import registry
        for kind in ("stt", "llm", "tts"):
            for declaration in registry.discover(kind):
                module = importlib.import_module(
                    f"providers.{declaration['_module']}"
                )
                if hasattr(module, "prefetch"):
                    module.prefetch = lambda _callback: None

        provider_panel = None
        with (
            patch.object(config_manager, "get_provider_mode",
                         return_value="pipeline"),
            patch.object(config_manager, "get_pipeline", return_value={}),
            patch.object(config_manager, "get_provider_config", return_value={}),
            patch.object(config_manager, "get_sidecar_provider", return_value=""),
            patch.object(config_manager, "get_coding_provider", return_value=""),
            patch.object(config_manager, "get_sidecar_first", return_value=False),
        ):
            provider_panel = ProvidersOverlay(parent=window.centralWidget())
            panel_copy = " ".join(
                label.text() for label in provider_panel.findChildren(QLabel)
            ).casefold()
            if "full voice use" not in panel_copy or "typed chat still works" not in panel_copy:
                raise RuntimeError(
                    "Model & Providers does not explain the HEARING/THINKING/SPEAKING setup"
                )
            pills = {
                button.text()
                for button in provider_panel.findChildren(QPushButton)
            }
            required_pills = {
                "Auto", "OpenRouter", "Ollama", "llama.cpp", "LM Studio",
                "OpenAI", "Anthropic", "ChatGPT",
                "Whisper Local", "Groq Whisper", "OpenAI Whisper",
                "System Voice", "Piper", "ElevenLabs", "xKiro",
            }
            if not required_pills.issubset(pills):
                raise RuntimeError(
                    "Model & Providers is missing provider quick picks: "
                    + ", ".join(sorted(required_pills - pills))
                )

            # Verify the HEARING and SPEAKING pills feed the same selected
            # service state as the full catalogue without touching real config.
            original_apply_entry = provider_panel._apply_entry
            original_fetch_models = provider_panel._fetch_models
            provider_panel._apply_entry = lambda _slot, _service: None
            provider_panel._fetch_models = lambda _service: None
            try:
                whisper_button = next(
                    b for b in provider_panel.findChildren(QPushButton)
                    if b.text() == "Whisper Local"
                )
                system_voice_button = next(
                    b for b in provider_panel.findChildren(QPushButton)
                    if b.text() == "System Voice"
                )
                whisper_button.click()
                if provider_panel._pipe.get("stt") != "whisper@local":
                    raise RuntimeError("Whisper Local quick pick did not select HEARING")
                system_voice_button.click()
                app.processEvents()
                if provider_panel._pipe.get("tts") != "system_tts@system":
                    raise RuntimeError("System Voice quick pick did not select SPEAKING")
            finally:
                provider_panel._apply_entry = original_apply_entry
                provider_panel._fetch_models = original_fetch_models

            # Whisper is a multi-backend provider: its hosted API entries can
            # be listed even when the optional local faster-whisper runtime is
            # absent. Selecting the local entry must still expose its installer.
            from PyQt6.QtWidgets import QVBoxLayout, QWidget
            import importlib.util
            real_find_spec = importlib.util.find_spec

            def without_local_whisper(name, *args, **kwargs):
                if name == "faster_whisper":
                    return None
                return real_find_spec(name, *args, **kwargs)

            whisper_settings = QWidget()
            whisper_layout = QVBoxLayout(whisper_settings)
            with patch(
                "importlib.util.find_spec",
                side_effect=without_local_whisper,
            ):
                provider_panel._fields_into(
                    whisper_layout, "stt", "whisper@local"
                )
            install_buttons = {
                button.text()
                for button in whisper_settings.findChildren(QPushButton)
            }
            if "INSTALL faster-whisper" not in install_buttons:
                raise RuntimeError(
                    "Whisper Local does not offer faster-whisper installation "
                    "when its local runtime is absent"
                )
            provider_panel._edits.pop("whisper@local", None)
            provider_panel._hidden.pop("whisper@local", None)
            provider_panel._status.pop("whisper@local", None)
            whisper_settings.close()

            if "THINKING OFF" not in provider_panel._footer.text():
                raise RuntimeError(
                    "Provider setup does not explain that an LLM is required"
                )
            provider_panel._pipe = {"llm": "test-llm"}
            provider_panel._update_footer()
            footer = provider_panel._footer.text()
            if "HEARING OFF" not in footer or "SPEAKING OFF" not in footer:
                raise RuntimeError(
                    "Provider setup does not explain missing voice input/output"
                )
            provider_panel._pipe = {
                "stt": "whisper@local",
                "llm": "openai_compat@openrouter",
                "tts": "system_tts@system",
            }
            provider_panel._update_footer()
            configured_footer = provider_panel._footer.text()
            if not all(token in configured_footer for token in (
                "CONFIGURED",
                "HEARING · Whisper on this computer",
                "THINKING · OpenRouter",
                "SPEAKING · This computer's own voices",
                "checked when the session connects",
            )):
                raise RuntimeError(
                    "Provider setup does not identify the real service behind "
                    "HEARING, THINKING and SPEAKING or overstates readiness: "
                    + configured_footer
                )

            unexpected = {"GitHub Copilot", "Codex"} & pills
            if unexpected:
                raise RuntimeError(
                    "Model & Providers exposed an inactive adapter as working: "
                    + ", ".join(sorted(unexpected))
                )

            from providers.base import Field
            provider_id = "openai_compat@openrouter"
            searchable_model = provider_panel._make_widget(
                provider_id,
                Field("model", "Model", kind="choice"),
                "",
            )
            completer = searchable_model.completer()
            if (
                completer is None
                or completer.filterMode() != Qt.MatchFlag.MatchContains
                or searchable_model.lineEdit().placeholderText()
                != "Search models or type a model ID"
            ):
                raise RuntimeError("Model selector is missing search and manual-ID guidance")

            auto_box = provider_panel._combo()
            auto_box.setEditable(True)
            model_rows = [
                ("auto", "Auto — best available FREE model"),
                ("deepseek/test-free", "DeepSeek test · FREE"),
            ]
            provider_panel._populate_model_combo(
                provider_id, auto_box, model_rows, "auto",
            )
            if (auto_box.currentData() != "auto"
                    or not auto_box.currentText().startswith("Auto")
                    or sum(auto_box.itemData(i) == "auto"
                           for i in range(auto_box.count())) != 1):
                raise RuntimeError(
                    "OpenRouter Auto did not keep one stable display option"
                )
            provider_panel._edits[provider_id] = {
                "model": (auto_box, Field("model", "Model", kind="choice"))
            }
            provider_panel._hidden[provider_id] = set()
            if provider_panel._values(provider_id).get("model") != "auto":
                raise RuntimeError("OpenRouter Auto did not persist its stable model ID")

            manual_box = provider_panel._combo()
            manual_box.setEditable(True)
            provider_panel._populate_model_combo(
                provider_id, manual_box, model_rows, "",
            )
            if manual_box.currentData() != "deepseek/test-free":
                raise RuntimeError(
                    "OpenRouter manual mode did not prefer an actual model"
                )

            auto_box.setEditText("custom/model-id")
            if provider_panel._values(provider_id).get("model") != "custom/model-id":
                raise RuntimeError("Editable model selector lost a manually typed model ID")

            provider_panel.close()
            provider_panel.deleteLater()
            provider_panel = None

        with (
            patch.object(audio_devices, "list_devices", return_value=[]),
            patch.object(audio_devices, "get_output_volume", return_value=None),
            patch.object(config_manager, "get_input_device", return_value=""),
            patch.object(config_manager, "get_output_device", return_value=""),
            patch.object(memory_manager, "all_entries_for_ui", return_value=[]),
        ):
            glass_panels.extend([
                AudioDeviceOverlay(parent=window.centralWidget()),
                MemoryOverlay(parent=window.centralWidget()),
            ])

        # The remote-access constructor normally checks Windows Firewall for
        # blocking rules. Keep this visual smoke test fully read-only and local.
        with patch.object(dashboard_server, "blocking_firewall_rules",
                          return_value=[]):
            glass_panels.append(RemoteKeyOverlay(
                "http://127.0.0.1:8765", "smoke-token",
                auto_login_url="http://127.0.0.1:8765/?smoke=1",
                expiry_secs=600, parent=window.centralWidget(),
            ))
        for panel in glass_panels:
            if panel.objectName() != "minderGlassSurface":
                raise RuntimeError(
                    f"{type(panel).__name__} did not receive the glass surface")
            if not panel.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
                raise RuntimeError(
                    f"{type(panel).__name__} is not configured as translucent")
            if panel.graphicsEffect() is None:
                raise RuntimeError(
                    f"{type(panel).__name__} is missing its depth shadow")
            countdown = getattr(panel, "_ctimer", None)
            if countdown is not None:
                countdown.stop()
            panel.close()
            panel.deleteLater()
        app.processEvents()

        print(f"[OK] Qt application: {QApplication.instance() is app}")
        print(f"[OK] Main window: {window.windowTitle()}")
        print("[OK] HUD and central content: constructed")
        print("[OK] Liquid Glass transcript surface: constructed")
        print("[OK] Four main-window frame surfaces: translucent")
        print("[OK] Minimum/default window layouts: non-overlapping")
        print("[OK] Queued state update: delivered")
        print("[OK] Text composer: keeps drafts unless the session accepts the send")
        print("[OK] HEARING state: HUD and microphone control reflect actual engine input")
        print("[OK] Nine glass overlays: constructed with safe fixtures")
        print("[OK] Skills UI: descriptions, ON/OFF persistence and session reconnect")
        print("[OK] HEARING, THINKING and SPEAKING quick provider choices: constructed")
        print("RESULT: MINDER DESKTOP UI STARTUP PASSED")
        return 0
    finally:
        if ui is not None:
            try:
                ui._win.close()
                ui._win.deleteLater()
            except Exception:
                pass
        if app is not None:
            try:
                app.processEvents()
                app.quit()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())

"""Headless startup smoke test for the actual MINDER Qt desktop window.

This test constructs the real HUD and main window, pumps Qt events, and checks a
thread-safe state update. It does not connect providers, open audio devices,
record from a microphone, access a camera, read personal memory or contact the
network. Audio and memory panels use empty fixtures.
"""
from __future__ import annotations

import asyncio
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main() -> int:
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))

    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication
    from ui import (
        AudioDeviceOverlay, ClipboardPanel, ConfirmBanner, CustomizeOverlay,
        JarvisUI, MemoryOverlay, PluginManagerOverlay, PluginSettingsOverlay,
        RemoteKeyOverlay, _CameraPreview,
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

        if not window.isVisible():
            raise RuntimeError("MINDER main window did not become visible")
        if not window.windowTitle().startswith("MINDER"):
            raise RuntimeError(f"Unexpected window title: {window.windowTitle()!r}")
        if window.hud is None or window.centralWidget() is None:
            raise RuntimeError("MINDER HUD or central window content was not constructed")

        transcript = getattr(window, "_log", None)
        if transcript is None:
            raise RuntimeError("MINDER transcript widget was not constructed")
        if transcript.objectName() != "minderGlassTranscript":
            raise RuntimeError("Transcript is missing its surface identity")
        if transcript.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
            raise RuntimeError("Transcript is translucent; the HUD would show through the text")
        sheet = transcript.styleSheet()
        compact = sheet.replace(" ", "")
        if "border-radius:14px" not in compact or "background:#" not in compact:
            raise RuntimeError("Transcript is not an opaque rounded surface")

        # The four frame regions stay opaque. A translucent frame lets the HUD
        # show through labels. Drop shadows stay off these layout panels because
        # Qt clips them.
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
                raise RuntimeError(f"MINDER {label} is missing its surface identity")
            if surface.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
                raise RuntimeError(f"MINDER {label} is translucent")
            if "background:#" not in surface.styleSheet().replace(" ", ""):
                raise RuntimeError(f"MINDER {label} has no solid background")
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

        from ui_workspace import SECTIONS
        for key, label in SECTIONS:
            button = window._nav_buttons.get(key)
            if button is None or button.text() != label:
                raise RuntimeError(f"Section {key} is missing its label")
            if button.icon().isNull():
                raise RuntimeError(f"Section {key} is missing its drawn icon")

        check_layout(window.minimumWidth(), window.minimumHeight(), "minimum-size")
        check_layout(980, 700, "default-size")
        app.processEvents()

        # Exercise the same queued signal path used by the voice worker thread.
        ui.set_state("LISTENING")
        app.processEvents()
        if window.hud.state != "LISTENING":
            raise RuntimeError("Thread-safe HUD state update was not delivered")

        # Exercise the real text-command dispatcher against a fake session.
        # This is offline and does not instantiate providers or send user data.
        from main import JarvisLive

        loop = asyncio.new_event_loop()
        loop_ready = threading.Event()

        def run_command_loop():
            asyncio.set_event_loop(loop)
            loop_ready.set()
            loop.run_forever()

        loop_thread = threading.Thread(
            target=run_command_loop, daemon=True, name="minder-text-dispatch-check"
        )
        loop_thread.start()
        if not loop_ready.wait(2):
            raise RuntimeError("Text-command test event loop did not start")

        try:
            delivered = threading.Event()
            received = []
            logs = []

            class FakeSession:
                async def send_client_content(self, *, turns, turn_complete=True):
                    received.append((turns, turn_complete))
                    delivered.set()

            worker = object.__new__(JarvisLive)
            worker._loop = loop
            worker.session = FakeSession()
            worker._wake_enabled = False
            worker._awake = True
            worker._wake_detector = SimpleNamespace(phrase="Hey MINDER")
            worker.ui = SimpleNamespace(write_log=logs.append)

            worker._on_text_command("Prueba de texto")
            if not delivered.wait(2):
                raise RuntimeError("Connected text command was not delivered")
            expected = ({
                "role": "user",
                "parts": [{"text": "Prueba de texto"}],
            }, True)
            if received != [expected]:
                raise RuntimeError(f"Unexpected text payload: {received!r}")

            worker.session = None
            worker._on_text_command("No enviar mientras conecta")
            if not any("espera" in line.lower() for line in logs):
                raise RuntimeError("Disconnected text command was discarded")
            pending = worker._outbound.pending()
            if len(pending) != 1 or pending[0]["text"] != "No enviar mientras conecta":
                raise RuntimeError(f"Queued text was not retained: {pending!r}")
            if len(received) != 1:
                raise RuntimeError("A message was sent before a session existed")

            failed = threading.Event()

            def capture_failure(message):
                logs.append(message)
                if "no llegó" in message.lower() or "could not be delivered" in message.lower():
                    failed.set()

            class BrokenSession:
                async def send_client_content(self, *, turns, turn_complete=True):
                    raise RuntimeError("controlled test failure")

            worker.ui = SimpleNamespace(write_log=capture_failure)
            worker.session = BrokenSession()
            worker._on_text_command("Prueba de error")
            if not failed.wait(2):
                raise RuntimeError("Asynchronous text delivery failure was not reported")

            worker._wake_enabled = True
            worker._awake = False
            worker.session = FakeSession()
            worker._on_text_command("No enviar mientras duerme")
            if not any("i'm asleep" in line.lower() for line in logs):
                raise RuntimeError("Wake-word sleep gate was not reported")
            if delivered.is_set() and len(received) != 1:
                raise RuntimeError("A sleeping assistant sent a typed command")

        finally:
            loop.call_soon_threadsafe(loop.stop)
            loop_thread.join(timeout=2)
            if loop_thread.is_alive():
                raise RuntimeError("Text-command test event loop did not stop")
            loop.close()

        # Restore a previously enabled wake-word preference only when the
        # detector actually starts. A stale preference must never leave MINDER
        # in SLEEPING with no worker listening to the microphone.
        wake_logs = []
        wake_states = []
        wake_worker = object.__new__(JarvisLive)
        wake_worker._wake_enabled = True
        wake_worker._awake = False
        wake_worker._wake_phrase = lambda: "Hey MINDER"
        wake_worker._ensure_wake_detector = lambda: False
        wake_worker.ui = SimpleNamespace(
            set_state=wake_states.append, write_log=wake_logs.append
        )
        if wake_worker._restore_wake_mode():
            raise RuntimeError("Unavailable wake detector was reported as restored")
        if wake_worker._wake_enabled or not wake_worker._awake:
            raise RuntimeError("Unavailable wake detector left MINDER asleep")
        if wake_states != ["LISTENING"]:
            raise RuntimeError(f"Wake fallback did not restore listening: {wake_states!r}")
        if not any("disabled for this session" in line for line in wake_logs):
            raise RuntimeError("Wake detector startup failure was not explained")

        ready_logs = []
        ready_states = []
        ready_worker = object.__new__(JarvisLive)
        ready_worker._wake_enabled = True
        ready_worker._awake = True
        ready_worker._wake_phrase = lambda: "Hey MINDER"
        ready_worker._ensure_wake_detector = lambda: True
        ready_worker.ui = SimpleNamespace(
            set_state=ready_states.append, write_log=ready_logs.append
        )
        if not ready_worker._restore_wake_mode():
            raise RuntimeError("A working wake detector was not restored")
        if ready_worker._awake or ready_states != ["SLEEPING"]:
            raise RuntimeError("Working wake detector did not enter sleeping mode")
        if not any("Hey MINDER" in line for line in ready_logs):
            raise RuntimeError("Active wake phrase was not reported")

        # Instantiate representative frosted-glass overlays without opening
        # devices, reading user memory, enabling plugins or taking any action.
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
            if panel.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
                raise RuntimeError(
                    f"{type(panel).__name__} is translucent")
            if "background:#" not in panel.styleSheet().replace(" ", ""):
                raise RuntimeError(
                    f"{type(panel).__name__} has no solid background")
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
        print("[OK] Opaque transcript surface: constructed")
        print("[OK] Four main-window frame surfaces: opaque")
        print("[OK] Minimum/default window layouts: non-overlapping")
        print("[OK] Queued state update: delivered")
        print("[OK] Text dispatch: connected, disconnected, failed, and asleep states")
        print("[OK] Wake restore: failure stays LISTENING; ready detector enters SLEEPING")
        print("[OK] Ten sections: labelled and drawn icons")
        print("[OK] Nine opaque overlays: constructed with safe fixtures")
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

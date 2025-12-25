import flet as ft
import serial
import sys
import glob
from threading import Thread
import time

# === Определение доступных портов ===
def serial_ports():
    if sys.platform.startswith('win'):
        ports = ['COM%s' % (i + 1) for i in range(256)]
    elif sys.platform.startswith('linux') or sys.platform.startswith('cygwin'):
        ports = glob.glob('/dev/tty[A-Za-z]*')
    elif sys.platform.startswith('darwin'):
        ports = glob.glob('/dev/tty.*')
    else:
        raise EnvironmentError('Unsupported platform')

    result = []
    for port in ports:
        try:
            s = serial.Serial(port, timeout=0.5)
            s.close()
            result.append(port)
        except (OSError, serial.SerialException):
            pass
    return result

speeds = ['1200', '2400', '4800', '9600', '19200', '38400', '57600', '115200']

# === Основное приложение ===
def main(page: ft.Page):
    page.title = "Управление LED через COM-порт"
    page.window_width = 400
    page.window_height = 300
    page.padding = 20

    ser = None  # объект последовательного порта

    # Элементы интерфейса
    port_dropdown = ft.Dropdown(
        label="Порт",
        options=[ft.dropdown.Option(port) for port in serial_ports()],
        width=200
    )

    speed_dropdown = ft.Dropdown(
        label="Скорость",
        options=[ft.dropdown.Option(s) for s in speeds],
        value='115200',
        width=200
    )

    status_text = ft.Text("Статус: не подключено", size=14)
    connect_btn = ft.ElevatedButton("Подключиться", width=200)

    def on_connect_click(e):
        nonlocal ser
        port = port_dropdown.value
        baud = speed_dropdown.value
        if not port or not baud:
            status_text.value = "Ошибка: выберите порт и скорость"
            status_text.color = "red"
            page.update()
            return

        try:
            if ser and ser.is_open:
                ser.close()
            ser = serial.Serial(port, int(baud), timeout=1)
            status_text.value = f"Подключено к {port}"
            status_text.color = "green"
            connect_btn.text = "Подключено"
            connect_btn.disabled = True
            port_dropdown.disabled = True
            speed_dropdown.disabled = True
        except Exception as ex:
            status_text.value = f"Ошибка: {ex}"
            status_text.color = "red"
            ser = None
        page.update()

    connect_btn.on_click = on_connect_click

    def send_command(cmd: bytes):
        nonlocal ser
        if ser and ser.is_open:
            try:
                ser.write(cmd)
                status_text.value = f"Отправлено: {cmd.decode()}"
                status_text.color = "blue"
            except Exception as ex:
                status_text.value = f"Ошибка отправки: {ex}"
                status_text.color = "red"
        else:
            status_text.value = "Порт не подключён!"
            status_text.color = "orange"
        page.update()

    btn_enable = ft.ElevatedButton("Включить (e)", on_click=lambda e: send_command(b'e'), width=120)
    btn_disable = ft.ElevatedButton("Выключить (d)", on_click=lambda e: send_command(b'd'), width=120)
    btn_blink = ft.ElevatedButton("Мигать (b)", on_click=lambda e: send_command(b'b'), width=120, bgcolor=ft.Colors.AMBER_400)

    # Сборка интерфейса
    page.add(
        ft.Column([
            ft.Text("Настройка подключения", size=18, weight="bold"),
            port_dropdown,
            speed_dropdown,
            connect_btn,
            status_text,
            ft.Divider(),
            ft.Text("Управление LED", size=18, weight="bold"),
            ft.Row([btn_enable, btn_disable], alignment=ft.MainAxisAlignment.CENTER),
            ft.Row([btn_blink], alignment=ft.MainAxisAlignment.CENTER),
            ft.Text("⚠️ Команда 'b' блокирует Arduino!", size=12, color=ft.Colors.RED_600)
        ], spacing=15)
    )

    # Автообновление списка портов при запуске
    def refresh_ports():
        ports = serial_ports()
        port_dropdown.options = [ft.dropdown.Option(p) for p in ports]
        if ports:
            port_dropdown.value = ports[0]
        page.update()

    refresh_ports()

# === Запуск ===
if __name__ == "__main__":
    ft.app(target=main)
import flet as ft
import serial
import sys
import glob
import cv2
from ultralytics import YOLO
from collections import deque
from datetime import datetime
from threading import Thread
import time
import base64
import os
import requests
from dotenv import load_dotenv


load_dotenv()


os.makedirs("detections", exist_ok=True)


BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")
TELEGRAM_API_URL = f'https://api.telegram.org/bot{BOT_TOKEN}' if BOT_TOKEN else None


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

# Настройки детекции
CONFIDENCE_THRESHOLD = 0.5
BUFFER_SIZE = 10
MIN_DETECTIONS = 7
WARNING_REPEAT_INTERVAL = 5


CLASS_NAMES_RU = {
    'gun': 'Огнестрельное оружие',
    'knife': 'Холодное оружие (нож)',
    'person_with_mask': 'Человек в маске'
}

def send_telegram_alert(image_path: str, class_name: str, detection_type: str = "первичная"):
    """Отправка фото и уведомления в Telegram"""
    if not TELEGRAM_API_URL or not CHAT_ID:
        print("⚠️ Telegram не настроен (отсутствуют BOT_TOKEN или CHAT_ID)")
        return False
    
    if not os.path.isfile(image_path):
        print(f"⚠️ Файл не найден: {image_path}")
        return False
    
    try:
        
        class_ru = CLASS_NAMES_RU.get(class_name, class_name)
        timestamp = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        
        caption = f"🚨 ТРЕВОГА! Обнаружена угроза!\n\n"
        caption += f"⚠️ Объект: {class_ru}\n"
        caption += f"🕐 Время: {timestamp}\n"
        caption += f"📊 Тип детекции: {detection_type}\n"
        caption += f"🔔 Статус: Сигнализация активирована"
        
        with open(image_path, 'rb') as img:
            response = requests.post(
                f"{TELEGRAM_API_URL}/sendPhoto",
                data={'chat_id': CHAT_ID, 'caption': caption[:1024]},
                files={'photo': img},
                timeout=10
            )
        
        if response.status_code == 200:
            print(f"✅ Уведомление отправлено в Telegram")
            return True
        else:
            print(f"❌ Ошибка Telegram API: {response.text}")
            return False
            
    except Exception as e:
        print(f"❌ Ошибка отправки в Telegram: {e}")
        return False


def main(page: ft.Page):
    page.title = "Система детекции угроз"
    page.window_width = 1000
    page.window_height = 700
    page.padding = 20


    ser = None
    cap = None
    model = None
    video_running = False
    alarm_active = False
    
    class_buffers = {
        'gun': deque(maxlen=BUFFER_SIZE),
        'knife': deque(maxlen=BUFFER_SIZE),
        'person_with_mask': deque(maxlen=BUFFER_SIZE)
    }
    
    class_status = {
        'gun': {'active': False, 'last_warning': None, 'alarm_sent': False},
        'knife': {'active': False, 'last_warning': None, 'alarm_sent': False},
        'person_with_mask': {'active': False, 'last_warning': None, 'alarm_sent': False}
    }

    
    # Секция подключения
    port_dropdown = ft.Dropdown(
        label="COM-порт",
        options=[ft.dropdown.Option(port) for port in serial_ports()],
        width=200
    )
    
    speed_dropdown = ft.Dropdown(
        label="Скорость",
        options=[ft.dropdown.Option(s) for s in speeds],
        value='115200',
        width=200
    )
    
    status_text = ft.Text("Статус: не подключено", size=12)
    connect_btn = ft.ElevatedButton("Подключиться к Arduino", width=200)
    
    # Видео поток
    video_image = ft.Image(
        width=640,
        height=480,
        fit=ft.ImageFit.CONTAIN,
    )
    
    # Кнопка отключения сигнализации
    alarm_btn = ft.ElevatedButton(
        "🔕 ОТКЛЮЧИТЬ СИГНАЛИЗАЦИЮ",
        width=300,
        height=60,
        bgcolor=ft.Colors.RED_700,
        color=ft.Colors.WHITE,
        disabled=True
    )
    
    # Индикаторы детекций
    detection_gun = ft.Container(
        content=ft.Text("🔫 Gun: ❌", size=14, weight="bold"),
        bgcolor=ft.Colors.GREY_800,
        padding=10,
        border_radius=5,
        width=180
    )
    
    detection_knife = ft.Container(
        content=ft.Text("🔪 Knife: ❌", size=14, weight="bold"),
        bgcolor=ft.Colors.GREY_800,
        padding=10,
        border_radius=5,
        width=180
    )
    
    detection_mask = ft.Container(
        content=ft.Text("😷 Mask: ❌", size=14, weight="bold"),
        bgcolor=ft.Colors.GREY_800,
        padding=10,
        border_radius=5,
        width=180
    )
    
    alarm_status = ft.Container(
        content=ft.Text("🔔 Сигнализация: ВЫКЛ", size=16, weight="bold"),
        bgcolor=ft.Colors.GREEN_700,
        padding=15,
        border_radius=5,
        width=300
    )
    
    # Статус Telegram
    telegram_status = ft.Text(
        "📱 Telegram: " + ("✅ Настроен" if TELEGRAM_API_URL and CHAT_ID else "❌ Не настроен"),
        size=11,
        color=ft.Colors.GREEN if (TELEGRAM_API_URL and CHAT_ID) else ft.Colors.RED
    )
    
    log_text = ft.Text("", size=11, selectable=True)
    
    
    def log_message(msg):
        """Добавить сообщение в лог"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_text.value = f"[{timestamp}] {msg}\n" + log_text.value
        if len(log_text.value) > 2000:
            log_text.value = log_text.value[:2000]
        page.update()
    
    def save_detection_photo(frame, class_name, is_repeat=False):
        """Сохранить фото детекции и отправить в Telegram"""
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        filename = f"detections/detection_{class_name}_{timestamp}.jpg"
        cv2.imwrite(filename, frame)
        log_message(f"📸 Фото сохранено: {filename}")
        
        detection_type = "повторная" if is_repeat else "первичная"
        if send_telegram_alert(filename, class_name, detection_type):
            log_message(f"📱 Уведомление отправлено в Telegram")
        else:
            log_message(f"⚠️ Не удалось отправить в Telegram")
    
    def send_arduino_command(cmd: bytes):
        """Отправить команду в Arduino"""
        nonlocal ser
        if ser and ser.is_open:
            try:
                ser.write(cmd)
                log_message(f"→ Arduino: {cmd.decode()}")
                return True
            except Exception as ex:
                log_message(f"❌ Ошибка отправки: {ex}")
                return False
        else:
            log_message("⚠️ Arduino не подключен!")
            return False
    
    def activate_alarm():
        """Активировать сигнализацию"""
        nonlocal alarm_active
        if not alarm_active:
            if send_arduino_command(b'e'):
                alarm_active = True
                alarm_status.bgcolor = ft.Colors.RED_700
                alarm_status.content.value = "🔔 Сигнализация: ВКЛ"
                alarm_btn.disabled = False
                page.update()
    
    def deactivate_alarm(e=None):
        """Отключить сигнализацию"""
        nonlocal alarm_active
        if send_arduino_command(b'd'):
            alarm_active = False
            alarm_status.bgcolor = ft.Colors.GREEN_700
            alarm_status.content.value = "🔔 Сигнализация: ВЫКЛ"
            alarm_btn.disabled = True
            
            for cls in class_status:
                class_status[cls]['alarm_sent'] = False
            
            page.update()
            log_message("✓ Сигнализация отключена")
    
    def update_detection_indicator(class_name, active):
        """Обновить индикатор детекции"""
        indicators = {
            'gun': (detection_gun, "🔫 Gun"),
            'knife': (detection_knife, "🔪 Knife"),
            'person_with_mask': (detection_mask, "😷 Mask")
        }
        
        if class_name in indicators:
            container, label = indicators[class_name]
            if active:
                container.bgcolor = ft.Colors.RED_700
                container.content.value = f"{label}: ⚠️ ОБНАРУЖЕНО"
            else:
                container.bgcolor = ft.Colors.GREY_800
                container.content.value = f"{label}: ❌"
            page.update()
    
    def check_and_warn(class_name, frame):
        """Проверить буфер и выдать предупреждение"""
        buffer = class_buffers[class_name]
        detections_count = sum(buffer)
        is_stable = detections_count >= MIN_DETECTIONS
        
        status = class_status[class_name]
        current_time = datetime.now()
        
        if is_stable:
            if not status['active']:
                log_message(f"⚠️ WARNING: {class_name} обнаружен!")
                status['active'] = True
                status['last_warning'] = current_time
                
               
                save_detection_photo(frame, class_name, is_repeat=False)
                
                
                if not status['alarm_sent']:
                    activate_alarm()
                    status['alarm_sent'] = True
                
                update_detection_indicator(class_name, True)
            else:
                # Повторное предупреждение
                if status['last_warning']:
                    elapsed = (current_time - status['last_warning']).total_seconds()
                    if elapsed >= WARNING_REPEAT_INTERVAL:
                        log_message(f"⚠️ WARNING: {class_name} всё ещё присутствует!")
                        status['last_warning'] = current_time
                        
                        save_detection_photo(frame, class_name, is_repeat=True)
        else:
            if status['active']:
                log_message(f"✓ {class_name} больше не обнаружен")
                status['active'] = False
                status['last_warning'] = None
                update_detection_indicator(class_name, False)
    
    def video_loop():
        """Основной цикл обработки видео"""
        nonlocal cap, video_running
        
        while video_running:
            ret, frame = cap.read()
            if not ret:
                log_message("❌ Ошибка чтения кадра")
                break
            
           
            results = model(frame, verbose=False)
            
           
            current_detections = {
                'gun': False,
                'knife': False,
                'person_with_mask': False
            }
            
           
            for box in results[0].boxes:
                confidence = float(box.conf[0])
                class_id = int(box.cls[0])
                class_name = results[0].names[class_id]
                
                if confidence >= CONFIDENCE_THRESHOLD:
                    current_detections[class_name] = True
            
           
            for class_name in class_buffers.keys():
                class_buffers[class_name].append(current_detections[class_name])
                check_and_warn(class_name, frame)
            
            annotated_frame = results[0].plot()
            _, buffer = cv2.imencode('.jpg', annotated_frame)
            img_base64 = base64.b64encode(buffer).decode()
            
            video_image.src_base64 = img_base64
            page.update()
            
            time.sleep(0.03) 
    
    def on_connect_click(e):
        """Обработка подключения к Arduino"""
        nonlocal ser, cap, model, video_running
        
        port = port_dropdown.value
        baud = speed_dropdown.value
        
        if not port or not baud:
            status_text.value = "❌ Выберите порт и скорость"
            status_text.color = "red"
            page.update()
            return
        
        try:
            # Подключение к Arduino
            if ser and ser.is_open:
                ser.close()
            ser = serial.Serial(port, int(baud), timeout=1)
            status_text.value = f"✓ Arduino подключен: {port}"
            status_text.color = "green"
            connect_btn.disabled = True
            port_dropdown.disabled = True
            speed_dropdown.disabled = True
            log_message(f"✓ Подключено к Arduino на {port}")
            
        
            log_message("📦 Загрузка модели YOLO...")
            model = YOLO("model/best.pt")
            log_message("✓ Модель YOLO загружена")
            log_message("📹 Запуск камеры...")
            cap = cv2.VideoCapture(0)
            
            if not cap.isOpened():
                raise Exception("Не удалось открыть камеру")
            
            log_message("✓ Камера активирована")
            log_message(f"🔍 Параметры: confidence >= {CONFIDENCE_THRESHOLD*100}%, {MIN_DETECTIONS}/{BUFFER_SIZE} кадров")
    
            video_running = True
            Thread(target=video_loop, daemon=True).start()
            
        except Exception as ex:
            status_text.value = f"❌ Ошибка: {ex}"
            status_text.color = "red"
            log_message(f"❌ Ошибка подключения: {ex}")
            ser = None
        
        page.update()
    
    connect_btn.on_click = on_connect_click
    alarm_btn.on_click = deactivate_alarm
    
    
    page.add(
        ft.Row([
            ft.Container(
                content=ft.Column([
                    ft.Text("⚙️ Подключение", size=18, weight="bold"),
                    port_dropdown,
                    speed_dropdown,
                    connect_btn,
                    status_text,
                    telegram_status,
                    ft.Divider(),
                    
                    ft.Text("🎯 Статус детекций", size=18, weight="bold"),
                    detection_gun,
                    detection_knife,
                    detection_mask,
                    ft.Divider(),
                    
                    alarm_status,
                    alarm_btn,
                    ft.Divider(),
                    
                    ft.Text("📋 Лог событий", size=14, weight="bold"),
                    ft.Container(
                        content=log_text,
                        bgcolor=ft.Colors.WHITE,
                        padding=10,
                        border_radius=5,
                        height=150,
                        width=300
                    )
                ], spacing=10, scroll=ft.ScrollMode.AUTO),
                width=350,
                padding=10
            ),
            
            ft.Container(
                content=ft.Column([
                    ft.Text("📹 Видео с камеры", size=18, weight="bold"),
                    ft.Container(
                        content=video_image,
                        bgcolor=ft.Colors.BLACK,
                        border_radius=5,
                        alignment=ft.alignment.center
                    )
                ], spacing=10, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                expand=True,
                padding=10
            )
        ], spacing=20, expand=True)
    )
    def refresh_ports():
        ports = serial_ports()
        port_dropdown.options = [ft.dropdown.Option(p) for p in ports]
        if ports:
            port_dropdown.value = ports[0]
        page.update()
    
    refresh_ports()
    log_message("🚀 Система запущена. Подключитесь к Arduino для начала работы.")


if __name__ == "__main__":
    ft.app(target=main)
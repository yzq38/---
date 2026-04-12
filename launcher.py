import tkinter as tk
from tkinter import messagebox, ttk
import os
import subprocess
import threading
import time
import re
import datetime
import gc
import psutil
import sys
import smtplib
import logging
import keyboard  # 新增：用于全局快捷键
import pyautogui  # 新增：用于屏幕识别
import cv2  # 新增：用于图像处理
import numpy as np  # 新增：用于图像处理

from PIL import ImageGrab, Image  # 导入PIL的Image


class SimpleScriptManager:
    def __init__(self, root):
        self.root = root
        self.root.title("脚本管理器")
        self.root.geometry("500x700")  # 稍微增加高度以容纳新信息

        self.script_folder = "test"
        if not os.path.exists(self.script_folder) and os.path.exists("测试"):
            self.script_folder = "测试"

        # 存储当前运行的脚本信息
        self.current_script = None
        self.current_chapter = None
        self.current_number = None
        self.is_running = False
        self.current_process = None

        # 异常检测相关变量
        self.consecutive_failures = 0
        self.max_consecutive_failures = 50
        self.last_output_time = time.time()
        self.last_operation_complete_time = time.time()  # 新增：记录最后一次检测到"游戏内操作完成"的时间
        self.output_timeout = 300  # 普通输出超时时间（5分钟）
        self.operation_timeout = 900  # 新增：游戏内操作完成超时时间（15分钟 = 900秒）
        self.email_sent = False

        # 新增：确定按钮检测相关变量
        self.confirm_button_template = None
        self.load_confirm_template()

        # 设置日志
        self.setup_logging()

        self.setup_ui()
        self.load_scripts()

        # 启动监控
        self.start_memory_monitor()
        self.start_exception_monitor()

        # 注册全局快捷键
        self.setup_hotkeys()

    def load_confirm_template(self):
        """加载确定按钮的模板图像 - 使用PIL方式，与地狱1.py相同"""
        try:
            # 尝试多个可能的路径
            possible_paths = ["确定.png", "confirm.png", "images/确定.png"]
            for template_path in possible_paths:
                if os.path.exists(template_path):
                    # 使用PIL读取图片并转换为灰度图 - 与地狱1.py完全相同的方法
                    pil_image = Image.open(template_path)
                    if pil_image.mode != 'L':
                        pil_image = pil_image.convert('L')

                    template = np.array(pil_image)

                    if template is not None:
                        self.confirm_button_template = template
                        h, w = template.shape
                        self.logger.info(f"成功加载确定按钮模板: {template_path}, 尺寸: {w}x{h}")
                        return True

            self.logger.warning(f"确定按钮模板文件不存在，已尝试路径: {possible_paths}")
            return False
        except Exception as e:

            return False

    def check_confirm_button(self):
        """检查屏幕上是否存在确定按钮 - 与地狱1.py的find_on_screen方法类似"""
        if self.confirm_button_template is None:
            self.logger.warning("确定按钮模板未加载，无法检测")
            return None

        try:
            # 截取屏幕 - 使用PIL的ImageGrab
            screenshot = ImageGrab.grab()

            # 转换为灰度图 - 与地狱1.py相同
            screenshot_gray = cv2.cvtColor(np.array(screenshot), cv2.COLOR_RGB2GRAY)

            template = self.confirm_button_template

            # 检查模板尺寸是否大于屏幕截图
            s_h, s_w = screenshot_gray.shape
            t_h, t_w = template.shape

            if t_h > s_h or t_w > s_w:
                self.logger.warning(f"模板尺寸 {t_w}x{t_h} 大于屏幕截图 {s_w}x{s_h}，无法匹配")
                return None

            # 模板匹配 - 使用与地狱1.py相同的方法
            result = cv2.matchTemplate(screenshot_gray, template, cv2.TM_CCOEFF_NORMED)
            min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

            # 设置置信度阈值
            confidence = 0.8
            if max_val >= confidence:
                h, w = template.shape
                center_x = max_loc[0] + w // 2
                center_y = max_loc[1] + h // 2

                self.logger.info(f"检测到确定按钮，位置: ({center_x}, {center_y}), 置信度: {max_val:.3f}")

                # 更新UI显示
                self.root.after(0, lambda: self.confirm_var.set(
                    f"确定按钮: 检测到 ({center_x}, {center_y}) 置信度:{max_val:.2f}"))

                return (center_x, center_y, max_val)
            else:
                self.logger.debug(f"确定按钮匹配度 {max_val:.3f} 低于阈值 {confidence}")
                self.root.after(0, lambda: self.confirm_var.set(
                    f"确定按钮: 未检测 ({max_val:.2f})"))
                return None

        except Exception as e:
            self.logger.error(f"检查确定按钮时出错: {e}")
            return None

    def click_confirm_button(self, pos):
        """点击确定按钮"""
        try:
            x, y, confidence = pos
            self.logger.info(f"点击确定按钮 at ({x}, {y})")

            # 移动鼠标并点击 - 使用pyautogui
            pyautogui.moveTo(x, y, duration=0.3)
            time.sleep(0.2)
            pyautogui.click()

            # 更新UI
            self.root.after(0, lambda: self.status_var.set(f"点击确定按钮 (置信度: {confidence:.2f})"))
            self.root.after(0, lambda: self.confirm_var.set(
                f"确定按钮: 已点击 {datetime.datetime.now().strftime('%H:%M:%S')}"))

            return True
        except Exception as e:
            self.logger.error(f"点击确定按钮失败: {e}")
            return False

    def handle_confirm_button_detected(self):
        """处理检测到确定按钮的情况 - 只点击确定按钮，不停止脚本"""
        self.logger.info("检测到确定按钮，进行处理")

        # 检查确定按钮
        confirm_pos = self.check_confirm_button()
        if confirm_pos:
            # 点击确定按钮
            if self.click_confirm_button(confirm_pos):
                self.logger.info("确定按钮点击完成，脚本将继续运行")
                # 更新UI
                self.root.after(0, lambda: self.status_var.set("确定按钮已点击，脚本继续运行"))
            else:
                self.logger.error("点击确定按钮失败")
        else:
            self.logger.info("未检测到确定按钮")

    def setup_logging(self):
        """设置日志记录"""
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler("script_manager.log", encoding='utf-8'),
                logging.StreamHandler()
            ]
        )
        self.logger = logging.getLogger(__name__)

    def setup_hotkeys(self):
        """设置全局快捷键"""
        try:
            # 清除可能存在的旧热键
            try:
                keyboard.remove_hotkey('y')
            except:
                pass

            # 注册Y键快捷键，使用更灵活的方式
            keyboard.add_hotkey('y', self.lajiacheng, suppress=False, timeout=1)

            # 也可以注册为无论什么情况都触发的紧急热键
            # 使用 on_press 监听作为备选方案
            keyboard.on_press_key('y', self.on_y_key_press)

            self.logger.info("快捷键 Y 已注册，用于执行快速加成操作")

            # 在UI上显示快捷键信息
            self.hotkey_var.set("快捷键: Y - 快速加成")
        except Exception as e:
            self.logger.error(f"注册快捷键失败: {e}")
            self.hotkey_var.set("快捷键注册失败")

    def on_y_key_press(self, event):
        """Y键按下的直接回调（备选方案）"""
        try:
            # 忽略重复触发的按键事件
            if hasattr(self, '_last_y_press'):
                if time.time() - self._last_y_press < 0.5:  # 0.5秒内不重复触发
                    return
            self._last_y_press = time.time()

            # 使用线程执行，避免阻塞键盘事件
            threading.Thread(target=self.lajiacheng, daemon=True).start()
        except Exception as e:
            self.logger.error(f"Y键回调出错: {e}")

    def lajiacheng(self):
        """执行快速加成操作（模拟游戏中的技能切换）"""
        self.logger.info("执行快速加成操作 (快捷键 Y)")

        # 在UI上显示执行状态
        self.root.after(0, lambda: self.status_var.set("执行快速加成操作..."))

        try:
            # 确保所有按键都释放（解决按键冲突）
            # 先释放可能按住的键
            for key in ['e', '3', '2', '4', '5', '6', 'c', 'x']:
                try:
                    keyboard.release(key)
                except:
                    pass

            time.sleep(0.1)  # 短暂等待确保按键释放

            # 执行一系列按键操作
            # 使用更稳定的方式，确保每个按键都完整执行
            def press_key_sequence(key, duration=0.06):
                keyboard.press(key)
                time.sleep(duration)
                keyboard.release(key)
                time.sleep(0.06)

            # 按 E
            press_key_sequence('e')

            # 按 3
            press_key_sequence('3')

            # 按 E
            press_key_sequence('e')

            # 按 2
            press_key_sequence('2')

            # 按 E
            press_key_sequence('e')

            # 按 4
            press_key_sequence('4')

            # 按 E
            press_key_sequence('e')

            # 按 5
            press_key_sequence('5')

            # 按 E
            press_key_sequence('e')

            # 按 6
            press_key_sequence('6')
            press_key_sequence('1')

            # 按 X 键
            press_key_sequence('x')

            # 使用 Windows API 模拟鼠标中键点击
            try:
                import ctypes
                user32 = ctypes.windll.user32
                # 模拟鼠标中键按下和释放
                user32.mouse_event(0x0020, 0, 0, 0, 0)  # 中键按下
                time.sleep(0.05)
                user32.mouse_event(0x0040, 0, 0, 0, 0)  # 中键释放
            except:
                # 如果 Windows API 失败，回退到 keyboard 库的方法
                press_key_sequence('middle')
            # 按 C 键
            time.sleep(2)
            press_key_sequence('c')
            time.sleep(4)
            press_key_sequence('5')
            self.logger.info("快速加成操作完成")
            self.root.after(0, lambda: self.status_var.set("快速加成操作完成"))

        except Exception as e:
            self.logger.error(f"执行快速加成操作失败: {e}")
            self.root.after(0, lambda: self.status_var.set(f"快速加成失败: {e}"))

    def setup_script_frame(self):
        """设置硬编码脚本页面"""
        # 创建一个框架用于容纳Canvas和Scrollbar
        container = tk.Frame(self.script_frame)
        container.pack(fill="both", expand=True, padx=10, pady=5)

        # 创建Canvas和Scrollbar
        self.script_canvas = tk.Canvas(container, bg="white")
        script_scrollbar = tk.Scrollbar(container, orient="vertical", command=self.script_canvas.yview)

        # 创建可滚动的框架
        self.script_scrollable_frame = tk.Frame(self.script_canvas)

        # 绑定框架尺寸变化事件
        self.script_scrollable_frame.bind(
            "<Configure>",
            lambda e: self.script_canvas.configure(scrollregion=self.script_canvas.bbox("all"))
        )

        # 将可滚动框架添加到Canvas
        self.script_canvas.create_window((0, 0), window=self.script_scrollable_frame, anchor="nw")
        self.script_canvas.configure(yscrollcommand=script_scrollbar.set)

        # 布局Canvas和Scrollbar
        self.script_canvas.pack(side="left", fill="both", expand=True)
        script_scrollbar.pack(side="right", fill="y")

        # 绑定鼠标滚轮事件
        self.script_canvas.bind("<MouseWheel>", self._on_script_mousewheel)
        self.script_scrollable_frame.bind("<MouseWheel>", self._on_script_mousewheel)

    def _on_script_mousewheel(self, event):
        """处理硬编码脚本页面的鼠标滚轮滚动"""
        self.script_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def setup_ui(self):
        # 主标题
        title_label = tk.Label(self.root, text="Script Manager", font=("Arial", 16, "bold"))
        title_label.pack(pady=10)

        # 时间显示和状态框架
        self.time_frame = tk.Frame(self.root)
        self.time_frame.pack(pady=5)

        self.current_time_var = tk.StringVar()
        self.current_time_var.set("当前时间: " + self.get_current_time())
        time_label = tk.Label(self.time_frame, textvariable=self.current_time_var,
                              font=("Arial", 10), fg="blue")
        time_label.pack()

        # 异常状态显示
        self.exception_var = tk.StringVar()
        self.exception_var.set("异常检测: 正常")
        exception_label = tk.Label(self.time_frame, textvariable=self.exception_var,
                                   font=("Arial", 9), fg="green")
        exception_label.pack()

        # 新增：游戏内操作状态显示
        self.operation_var = tk.StringVar()
        self.operation_var.set("最后操作: 等待中...")
        operation_label = tk.Label(self.time_frame, textvariable=self.operation_var,
                                   font=("Arial", 9), fg="orange")
        operation_label.pack()

        # 新增：确定按钮状态显示
        self.confirm_var = tk.StringVar()
        self.confirm_var.set("确定按钮: 未检测")
        confirm_label = tk.Label(self.time_frame, textvariable=self.confirm_var,
                                 font=("Arial", 9), fg="purple")
        confirm_label.pack()

        # 内存使用显示
        self.memory_var = tk.StringVar()
        self.memory_var.set("内存使用: 计算中...")
        memory_label = tk.Label(self.time_frame, textvariable=self.memory_var,
                                font=("Arial", 9), fg="green")
        memory_label.pack()

        # 快捷键显示
        self.hotkey_var = tk.StringVar()
        self.hotkey_var.set("快捷键: 注册中...")
        hotkey_label = tk.Label(self.time_frame, textvariable=self.hotkey_var,
                                font=("Arial", 9, "bold"), fg="purple")
        hotkey_label.pack()

        # 创建选项卡
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=5)

        # 硬编码脚本选项卡
        self.script_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.script_frame, text="硬编码脚本")

        # 设置硬编码脚本页面
        self.setup_script_frame()

        # 状态显示
        self.status_var = tk.StringVar()
        self.status_var.set("Ready")
        status_label = tk.Label(self.root, textvariable=self.status_var, font=("Arial", 10))
        status_label.pack(pady=5)

        # 添加控制按钮的框架
        button_frame = tk.Frame(self.root)
        button_frame.pack(pady=5)

        # 添加停止按钮
        self.stop_button = tk.Button(button_frame, text="Stop Auto-Run", command=self.stop_auto_run,
                                     width=15, height=1, font=("Arial", 10), state="disabled",
                                     bg="#ff6b6b", fg="white")
        self.stop_button.pack(side="left", padx=5)

        # 添加强制停止按钮
        self.force_stop_button = tk.Button(button_frame, text="Force Stop", command=self.force_stop,
                                           width=12, height=1, font=("Arial", 10), state="disabled",
                                           bg="#ff4757", fg="white")
        self.force_stop_button.pack(side="left", padx=5)

        # 添加清理内存按钮
        self.gc_button = tk.Button(button_frame, text="Clean Memory", command=self.clean_memory,
                                   width=12, height=1, font=("Arial", 10),
                                   bg="#2ed573", fg="white")
        self.gc_button.pack(side="left", padx=5)

        # 添加测试邮件按钮
        self.test_email_button = tk.Button(button_frame, text="Test Email", command=self.test_email,
                                           width=12, height=1, font=("Arial", 10),
                                           bg="#3742fa", fg="white")
        self.test_email_button.pack(side="left", padx=5)

        # 添加测试快捷键按钮
        self.test_hotkey_button = tk.Button(button_frame, text="Test Y Hotkey", command=self.lajiacheng,
                                            width=12, height=1, font=("Arial", 10),
                                            bg="#ffa502", fg="white")
        self.test_hotkey_button.pack(side="left", padx=5)

        # 添加测试确定按钮按钮
        self.test_confirm_button = tk.Button(button_frame, text="Test Confirm", command=self.test_confirm_detection,
                                             width=12, height=1, font=("Arial", 10),
                                             bg="#00b894", fg="white")
        self.test_confirm_button.pack(side="left", padx=5)

        # 更新时间显示
        self.update_time_display()

    def test_confirm_detection(self):
        """测试确定按钮检测功能"""
        self.logger.info("手动测试确定按钮检测")
        confirm_pos = self.check_confirm_button()
        if confirm_pos:
            x, y, conf = confirm_pos
            messagebox.showinfo("确定按钮检测", f"检测到确定按钮!\n位置: ({x}, {y})\n置信度: {conf:.3f}")
            self.click_confirm_button(confirm_pos)
        else:
            messagebox.showinfo("确定按钮检测", "未检测到确定按钮")

    def get_current_time(self):
        """获取当前时间字符串"""
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def update_time_display(self):
        """更新时间显示"""
        self.current_time_var.set("当前时间: " + self.get_current_time())
        self.root.after(1000, self.update_time_display)  # 每秒更新一次

    def get_memory_usage(self):
        """获取内存使用情况"""
        try:
            process = psutil.Process(os.getpid())
            memory_info = process.memory_info()
            return memory_info.rss / 1024 / 1024  # 转换为MB
        except:
            return 0

    def start_memory_monitor(self):
        """启动内存监控"""

        def monitor():
            while True:
                try:
                    memory_usage = self.get_memory_usage()
                    self.root.after(0, lambda: self.memory_var.set(f"内存使用: {memory_usage:.1f} MB"))
                    time.sleep(5)  # 每5秒更新一次
                except:
                    break

        memory_thread = threading.Thread(target=monitor, daemon=True)
        memory_thread.start()

    def start_exception_monitor(self):
        """启动异常检测监控"""

        def monitor():
            while True:
                try:
                    if self.is_running and self.current_process:
                        current_time = time.time()

                        # 检查是否有输出超时
                        if current_time - self.last_output_time > self.output_timeout:
                            self.handle_exception("脚本输出超时，可能已卡住")

                        # 新增：检查游戏内操作完成超时
                        elif current_time - self.last_operation_complete_time > self.operation_timeout:
                            self.handle_exception(f"超过{self.operation_timeout // 60}分钟未检测到游戏内操作完成")

                    time.sleep(30)  # 每30秒检查一次
                except Exception as e:
                    self.logger.error(f"异常监控出错: {e}")
                    time.sleep(60)

        exception_thread = threading.Thread(target=monitor, daemon=True)
        exception_thread.start()

    def clean_memory(self):
        """清理内存"""
        gc.collect()
        memory_usage = self.get_memory_usage()
        self.memory_var.set(f"内存已清理: {memory_usage:.1f} MB")
        messagebox.showinfo("Info", f"内存清理完成！当前使用: {memory_usage:.1f} MB")

    def capture_screenshot(self):
        """截取屏幕截图并保存"""
        try:
            # 获取当前时间作为文件名
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            screenshot_filename = f"screenshot_{timestamp}.png"

            # 截取全屏
            screenshot = ImageGrab.grab()

            # 保存截图到launcher同一目录
            screenshot.save(screenshot_filename, "PNG")

            self.logger.info(f"截图已保存: {screenshot_filename}")
            return screenshot_filename
        except Exception as e:
            self.logger.error(f"截图失败: {e}")
            return None

    def send_email_alert(self, subject, message, screenshot_path=None):
        """发送邮件警报 - 支持附件"""
        try:
            # 邮件配置 - 需要用户自行配置
            smtp_server = ""
            smtp_port = 587
            sender_email = ""  # 发送者邮箱
            sender_password = ""  # 邮箱授权码
            receiver_email = ""  # 接收者邮箱

            # 创建邮件内容
            from email.mime.multipart import MIMEMultipart
            from email.mime.text import MIMEText
            from email.mime.base import MIMEBase
            from email import encoders

            # 创建邮件对象
            msg = MIMEMultipart()
            msg['From'] = sender_email
            msg['To'] = receiver_email
            msg['Subject'] = subject

            # 添加邮件正文
            msg.attach(MIMEText(message, 'plain', 'utf-8'))

            # 如果有截图，添加为附件
            if screenshot_path and os.path.exists(screenshot_path):
                attachment = open(screenshot_path, "rb")
                part = MIMEBase('application', 'octet-stream')
                part.set_payload(attachment.read())
                encoders.encode_base64(part)
                part.add_header('Content-Disposition', f"attachment; filename= {os.path.basename(screenshot_path)}")
                msg.attach(part)
                attachment.close()

            # 发送邮件
            server = smtplib.SMTP(smtp_server, smtp_port)
            server.starttls()
            server.login(sender_email, sender_password)
            text = msg.as_string()
            server.sendmail(sender_email, receiver_email, text)
            server.quit()

            self.logger.info("邮件警报发送成功")
            return True

        except Exception as e:


            return False

    def test_email(self):
        """测试邮件发送功能"""
        test_subject = "脚本管理器测试邮件"
        test_message = f"""这是一封测试邮件，发送时间: {self.get_current_time()}

脚本管理器运行正常。
当前系统状态:
- 内存使用: {self.get_memory_usage():.1f} MB
- 异常检测: 正常
- 运行状态: {'运行中' if self.is_running else '已停止'}
- 最后操作完成时间: {self.get_last_operation_time()}

如果收到此邮件，说明邮件通知功能配置正确。
"""

        # 测试时也截取一张截图作为附件
        screenshot_file = self.capture_screenshot()

        if self.send_email_alert(test_subject, test_message, screenshot_file):
            messagebox.showinfo("测试邮件", "测试邮件发送成功！")
        else:
            messagebox.showerror("测试邮件",
                                 "测试邮件发送失败，请检查邮件配置。\n\n需要修改的配置项:\n- sender_email: 你的QQ邮箱\n- sender_password: QQ邮箱授权码")

    def get_last_operation_time(self):
        """获取最后操作完成时间的格式化字符串"""
        if self.last_operation_complete_time > 0:
            time_diff = time.time() - self.last_operation_complete_time
            time_str = datetime.datetime.fromtimestamp(self.last_operation_complete_time).strftime("%H:%M:%S")
            return f"{time_str} ({time_diff:.0f}秒前)"
        return "无记录"

    def handle_exception(self, exception_type):
        """处理异常情况"""
        self.logger.warning(f"检测到异常: {exception_type}")

        # 更新UI显示
        self.root.after(0, lambda: self.exception_var.set(f"异常检测: {exception_type}"))

        # 发送邮件警报（只在第一次检测到异常时发送）
        if not self.email_sent:
            # 在发送邮件前先截屏
            screenshot_file = self.capture_screenshot()

            subject = f"脚本异常警报 - {exception_type}"
            message = f"""
脚本管理器检测到异常情况：

异常类型: {exception_type}
检测时间: {self.get_current_time()}
当前脚本: {self.current_script or '无'}
连续失败次数: {self.consecutive_failures}
内存使用: {self.get_memory_usage():.1f} MB
最后操作完成时间: {self.get_last_operation_time()}

请及时检查脚本运行状态。

异常详情:
- 连续 {self.consecutive_failures} 次无法找到关卡选择
- 最后操作完成: {self.get_last_operation_time()}
- 脚本可能卡在某个状态无法继续
- 建议检查游戏窗口状态和网络连接
"""

            if self.send_email_alert(subject, message, screenshot_file):
                self.email_sent = True
                self.logger.info("异常警报邮件已发送")
            else:
                self.logger.error("异常警报邮件发送失败")

        # 强制停止当前脚本
        self.force_stop()

    def check_script_output(self, output_line):
        """检查脚本输出"""
        current_time = time.time()
        self.last_output_time = current_time

        # 更新最后操作完成时间 - 检测"游戏内操作完成"
        if "游戏内操作完成" in output_line:
            self.last_operation_complete_time = current_time
            self.root.after(0, lambda: self.operation_var.set(
                f"最后操作: {datetime.datetime.fromtimestamp(current_time).strftime('%H:%M:%S')}"))
            self.logger.info("检测到游戏内操作完成，更新时间戳")

        # 关键修改：当检测到"无法找到关卡选择，跳过本轮"时，立即检查确定按钮
        if "无法找到关卡选择，跳过本轮" in output_line:
            self.consecutive_failures += 1
            self.logger.warning(f"连续失败次数: {self.consecutive_failures}")

            # 更新UI显示当前失败次数
            self.root.after(0, lambda: self.exception_var.set(f"异常检测: 连续失败 {self.consecutive_failures} 次"))

            # 立即检查确定按钮（在新线程中执行，避免阻塞）- 只点击，不停止脚本
            threading.Thread(target=self.handle_confirm_button_detected, daemon=True).start()

            if self.consecutive_failures >= self.max_consecutive_failures:
                self.handle_exception("连续50次无法找到关卡选择")

        # 修改这里：添加更多成功匹配的关键词
        elif "找到关卡" in output_line or "成功进入关卡" in output_line or "开始执行关卡" in output_line:
            # 重置计数器
            self.consecutive_failures = 0
            self.email_sent = False
            self.root.after(0, lambda: self.exception_var.set("异常检测: 正常"))
            self.logger.info("检测到成功找到关卡，重置连续失败次数")

        # 检测其他异常模式
        error_patterns = ["错误:", "异常:", "失败:", "超时", "Error:", "Exception:"]
        if any(pattern in output_line for pattern in error_patterns):
            self.logger.warning(f"检测到错误输出: {output_line}")

    def parse_script_name(self, script_file):
        """解析脚本文件名，提取章节名和编号"""
        # 移除.py扩展名
        name = script_file[:-3]

        # 使用正则表达式匹配章节名和编号
        # 假设格式为：章节名+数字，例如：海岛2、森林3等
        match = re.match(r'([^\d]+)(\d+)', name)
        if match:
            chapter = match.group(1)  # 章节名
            number = int(match.group(2))  # 编号
            return chapter, number
        return None, None

    def find_next_script(self, chapter, current_number):
        """查找同一章节中编号更大的下一个脚本"""
        try:
            scripts = [f for f in os.listdir(self.script_folder) if f.endswith('.py')]
            next_script = None
            next_number = float('inf')  # 初始化为无穷大

            for script in scripts:
                script_chapter, script_number = self.parse_script_name(script)
                if (script_chapter == chapter and
                        script_number > current_number and
                        script_number < next_number):
                    next_script = script
                    next_number = script_number

            return next_script
        except Exception as e:
            print(f"Error finding next script: {str(e)}")
            return None

    def run_script(self, script_file):
        if self.is_running:
            messagebox.showwarning("Warning", "已有脚本正在运行，请等待完成或停止当前脚本")
            return

        result = messagebox.askyesno("Confirm", f"Run {script_file}?\nWill start in 10 seconds")
        if not result:
            return

        # 重置异常检测状态
        self.consecutive_failures = 0
        self.email_sent = False
        current_time = time.time()
        self.last_output_time = current_time
        self.last_operation_complete_time = current_time  # 新增：重置操作完成时间
        self.root.after(0, lambda: self.exception_var.set("异常检测: 正常"))
        self.root.after(0, lambda: self.operation_var.set("最后操作: 等待中..."))
        self.root.after(0, lambda: self.confirm_var.set("确定按钮: 未检测"))

        # 解析当前脚本信息
        chapter, number = self.parse_script_name(script_file)
        if chapter and number is not None:
            self.current_script = script_file
            self.current_chapter = chapter
            self.current_number = number

        self.is_running = True
        self.stop_button.config(state="normal")
        self.force_stop_button.config(state="normal")

        # 使用线程池而不是创建太多线程
        thread = threading.Thread(target=self.execute_with_countdown, args=(script_file,))
        thread.daemon = True  # 设置为守护线程
        thread.start()

    def execute_with_countdown(self, script_file):
        try:
            # 倒计时
            for i in range(10, 0, -1):
                if not self.is_running:
                    return
                self.root.after(0, lambda x=i: self.status_var.set(f"Starting in {x}s..."))
                time.sleep(1)

            if not self.is_running:
                return

            self.root.after(0, lambda: self.status_var.set("Running..."))

            # 使用相对路径运行，指定UTF-8编码
            self.current_process = subprocess.Popen(
                ["python", script_file],
                cwd=self.script_folder,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                bufsize=1,  # 行缓冲
                universal_newlines=True
            )

            # 启动输出监控线程
            output_thread = threading.Thread(target=self.monitor_process_output, daemon=True)
            output_thread.start()

            # 等待进程完成
            return_code = self.current_process.wait()

            if not self.is_running:
                return

            if return_code == 0:
                completion_time = self.get_current_time()
                self.root.after(0, lambda: self.status_var.set(f"Completed at {completion_time}"))

                # 输出完成时间到控制台
                print(f"\n=== 脚本执行完成 ===\n脚本: {script_file}\n完成时间: {completion_time}\n{'=' * 30}\n")

                # 查找并运行下一关
                if self.current_chapter and self.current_number is not None:
                    next_script = self.find_next_script(self.current_chapter, self.current_number)
                    if next_script:
                        self.root.after(0, lambda: self.status_var.set(f"Auto-running {next_script} in 10s..."))

                        # 在等待期间检查是否被停止
                        for i in range(10):
                            if not self.is_running:
                                return
                            time.sleep(1)

                        if not self.is_running:
                            return

                        # 更新当前脚本信息
                        self.current_script = next_script
                        chapter, number = self.parse_script_name(next_script)
                        if chapter and number is not None:
                            self.current_chapter = chapter
                            self.current_number = number

                        # 运行下一关
                        self.execute_script_directly(next_script)
                    else:
                        self.root.after(0, lambda: self.status_var.set("No next script found"))
                        self.stop_auto_run()
            else:
                error_time = self.get_current_time()
                self.root.after(0, lambda: self.status_var.set(f"Error at {error_time}"))
                self.stop_auto_run()

        except Exception as e:
            error_time = self.get_current_time()
            self.root.after(0, lambda: self.status_var.set(f"Error: {str(e)} at {error_time}"))
            self.stop_auto_run()

    def monitor_process_output(self):
        """监控子进程输出"""
        try:
            while self.current_process and self.current_process.poll() is None:
                if self.current_process.stdout:
                    output = self.current_process.stdout.readline()
                    if output:
                        print(output.strip())
                        # 检查输出中的异常模式
                        self.check_script_output(output.strip())
                time.sleep(0.1)

            # 检查标准错误输出
            if self.current_process and self.current_process.stderr:
                error_output = self.current_process.stderr.read()
                if error_output:
                    print(f"错误输出: {error_output}")
                    self.check_script_output(f"错误: {error_output}")

        except Exception as e:
            self.logger.error(f"输出监控出错: {e}")

    def execute_script_directly(self, script_file):
        """直接运行脚本（不显示确认对话框）"""
        try:
            if not self.is_running:
                return

            self.root.after(0, lambda: self.status_var.set(f"Running {script_file}..."))

            self.current_process = subprocess.Popen(
                ["python", script_file],
                cwd=self.script_folder,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
                bufsize=1
            )

            # 启动输出监控线程
            output_thread = threading.Thread(target=self.monitor_process_output, daemon=True)
            output_thread.start()

            # 等待进程完成
            return_code = self.current_process.wait()

            if not self.is_running:
                return

            if return_code == 0:
                completion_time = self.get_current_time()
                self.root.after(0, lambda: self.status_var.set(f"Completed at {completion_time}"))

                # 输出完成时间到控制台
                print(f"\n=== 脚本执行完成 ===\n脚本: {script_file}\n完成时间: {completion_time}\n{'=' * 30}\n")

                # 继续查找并运行下一关
                if self.current_chapter and self.current_number is not None:
                    next_script = self.find_next_script(self.current_chapter, self.current_number)
                    if next_script:
                        self.root.after(0, lambda: self.status_var.set(f"Auto-running {next_script} in 10s..."))

                        # 在等待期间检查是否被停止
                        for i in range(10):
                            if not self.is_running:
                                return
                            time.sleep(1)

                        if not self.is_running:
                            return

                        # 更新当前脚本信息
                        self.current_script = next_script
                        chapter, number = self.parse_script_name(next_script)
                        if chapter and number is not None:
                            self.current_chapter = chapter
                            self.current_number = number

                        # 运行下一关
                        self.execute_script_directly(next_script)
                    else:
                        self.root.after(0, lambda: self.status_var.set("No next script found"))
                        self.stop_auto_run()
            else:
                error_time = self.get_current_time()
                self.root.after(0, lambda: self.status_var.set(f"Error at {error_time}"))
                self.stop_auto_run()

        except Exception as e:
            error_time = self.get_current_time()
            self.root.after(0, lambda: self.status_var.set(f"Error: {str(e)} at {error_time}"))
            self.stop_auto_run()

    def stop_auto_run(self):
        """停止自动运行"""
        self.is_running = False
        self.current_script = None
        self.current_chapter = None
        self.current_number = None
        self.consecutive_failures = 0
        self.email_sent = False
        self.stop_button.config(state="disabled")
        self.force_stop_button.config(state="disabled")
        stop_time = self.get_current_time()
        self.root.after(0, lambda: self.status_var.set(f"Auto-run stopped at {stop_time}"))
        self.root.after(0, lambda: self.exception_var.set("异常检测: 已停止"))
        self.root.after(0, lambda: self.operation_var.set("最后操作: 已停止"))

    def force_stop(self):
        """强制停止当前运行的脚本"""
        if self.current_process and self.current_process.poll() is None:
            try:
                self.current_process.terminate()
                time.sleep(2)
                if self.current_process.poll() is None:
                    self.current_process.kill()
            except:
                pass

        self.stop_auto_run()
        force_stop_time = self.get_current_time()
        messagebox.showinfo("Info", f"脚本已强制停止\n时间: {force_stop_time}")

    def load_scripts(self):
        """加载硬编码脚本"""
        try:
            if not os.path.exists(self.script_folder):
                messagebox.showerror("Error", f"Folder '{self.script_folder}' not found!")
                return

            scripts = [f for f in os.listdir(self.script_folder) if f.endswith('.py')]

            if not scripts:
                messagebox.showwarning("Warning", "No Python scripts found in the folder!")
                return

            # 清空现有按钮
            for widget in self.script_scrollable_frame.winfo_children():
                widget.destroy()

            # 创建按钮
            for i, script in enumerate(scripts):
                btn = tk.Button(self.script_scrollable_frame,
                                text=script[:-3],
                                command=lambda s=script: self.run_script(s),
                                width=25,
                                height=2,
                                font=("Arial", 10))
                btn.grid(row=i, column=0, pady=5, padx=10, sticky="ew")

            # 配置列权重使按钮扩展
            self.script_scrollable_frame.columnconfigure(0, weight=1)

        except Exception as e:
            messagebox.showerror("Error", f"Load error: {str(e)}")

    def on_closing(self):
        """窗口关闭事件处理"""
        if self.is_running:
            if messagebox.askokcancel("Quit", "有脚本正在运行，确定要退出吗？"):
                self.force_stop()
                self.root.destroy()
        else:
            self.root.destroy()


if __name__ == "__main__":
    # 设置进程优先级
    try:
        import psutil

        p = psutil.Process(os.getpid())
        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except:
        pass

    root = tk.Tk()
    app = SimpleScriptManager(root)

    # 设置窗口关闭事件
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    root.mainloop()
